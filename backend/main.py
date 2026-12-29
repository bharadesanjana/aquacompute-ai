import csv
import io
import os
import sqlite3
from contextlib import asynccontextmanager
from datetime import datetime, timezone
from pathlib import Path as FilePath
from typing import Annotated, Literal

from fastapi import APIRouter, Depends, FastAPI, HTTPException, Path, Query, Request, Response
from fastapi.concurrency import run_in_threadpool
from fastapi.middleware.cors import CORSMiddleware
from fastapi.exceptions import RequestValidationError
from fastapi.responses import JSONResponse, StreamingResponse
from fastapi.staticfiles import StaticFiles
from pydantic import BaseModel, StringConstraints

from .auditor import AuditThresholds, run_audit
from .auth import auth_routes
from .database import local_repository
from .demo_assistant import (
    LOCAL_MODELS_DISABLED, DemoAssistant, DemoComparisonError, DemoComparisonInput, DemoInput,
    local_models_enabled, run_demo_comparison,
)
from .experiments import ExperimentInput, OutputMismatch, run_experiment
from .gemini_experiments import (
    DEFAULT_MODEL, GeminiExperimentInput, GeminiFailure, GeminiResponseCache, gemini_key, google_provider,
    run_gemini_experiment,
)
from .optimization import generate_recommendations
from .request_csv import parse_request_csv
from .sustainability import AnalysisInput, analysis_stream
from .usage_csv import FIELDS, MAX_UPLOAD, parse_usage

Label = Annotated[str, StringConstraints(strip_whitespace=True, min_length=1, max_length=120)]
ApplicationId = Annotated[int, Path(ge=1, le=9_007_199_254_740_991)]


async def read_csv(request):
    content_type = request.headers.get("content-type", "").partition(";")[0].strip().lower()
    if content_type not in {"text/csv", "application/csv"}:
        raise HTTPException(415, "Send the CSV as a text/csv request body.")
    content = bytearray()
    async for chunk in request.stream():
        if len(content) + len(chunk) > MAX_UPLOAD:
            raise HTTPException(413, "Choose a CSV file up to 2 MB.")
        content.extend(chunk)
    return content


class ApplicationInput(BaseModel):
    name: Label
    provider: Label
    model: Label


class OptimizationReviewInput(BaseModel):
    status: Literal["reviewed", "accepted", "dismissed"]


def create_app(repository=None, gemini_provider=google_provider):
    repo = repository if repository is not None else local_repository()
    serve_frontend = os.environ.get("AQUA_SERVE_FRONTEND") == "1"
    response_cache = GeminiResponseCache()
    demo = DemoAssistant(response_cache, gemini_provider)

    @asynccontextmanager
    async def lifespan(_app):
        await run_in_threadpool(repo.initialize)
        yield

    app = FastAPI(title="AquaCompute AI", version="3.0.0", lifespan=lifespan)
    origins = os.environ.get(
        "AQUA_CORS_ORIGINS",
        "http://localhost:5173,http://127.0.0.1:5173,http://localhost:4173,http://127.0.0.1:4173",
    )
    allowed_origins = {origin.strip() for origin in origins.split(",") if origin.strip() not in {"", "*"}}
    app.add_middleware(
        CORSMiddleware,
        allow_origins=sorted(allowed_origins),
        allow_credentials=True,
        allow_methods=["GET", "POST", "PUT", "DELETE"],
        allow_headers=["Content-Type"],
    )

    @app.middleware("http")
    async def protect_browser_requests(request, call_next):
        if not request.url.path.startswith("/api/"):
            return await call_next(request)
        origin = request.headers.get("origin")
        same_origin = f"{request.url.scheme}://{request.url.netloc}"
        if request.method in {"POST", "PUT", "DELETE", "PATCH"} and (
            (origin is not None and origin != same_origin and origin not in allowed_origins)
            or (origin is None and request.headers.get("sec-fetch-site") in {"same-site", "cross-site"})
        ):
            return JSONResponse({"detail": "This request origin is not allowed."}, status_code=403,
                                headers={"Cache-Control": "no-store"})
        response = await call_next(request)
        response.headers["Cache-Control"] = "no-store"
        return response

    @app.exception_handler(RequestValidationError)
    async def validation_error(_request, error):
        # Do not echo validation inputs, which can include passwords or prompts.
        fields = [{key: item[key] for key in ("loc", "msg", "type")} for item in error.errors()]
        return JSONResponse({"detail": fields}, status_code=422)

    account_router, current_user = auth_routes(repo)
    applications_api = APIRouter(prefix="/api/applications")

    def require_owned_application(app_id: ApplicationId, user=Depends(current_user)):
        item = repo.get_application(app_id, user["id"])
        if item is None:
            raise HTTPException(404, "Application not found.")
        return item

    owned_api = APIRouter(prefix="/{app_id}", dependencies=[Depends(require_owned_application)])

    async def store_csv(app_id, request, parse, store):
        content = await read_csv(request)
        try:
            rows = await run_in_threadpool(parse, content)
        except ValueError as error:
            raise HTTPException(422, str(error)) from error
        try:
            await run_in_threadpool(store, app_id, rows)
        except sqlite3.IntegrityError as error:
            if not await run_in_threadpool(repo.application_exists, app_id):
                raise HTTPException(404, "Application not found.") from error
            raise
        return len(rows)


    if not serve_frontend:
        @app.get("/")
        def home():
            return {"message": "Welcome to AquaCompute AI!", "status": "Backend is running"}

    @app.get("/health")
    def health_check():
        return {"status": "healthy"}

    @applications_api.get("")
    def applications(user=Depends(current_user)):
        return repo.list_applications(user["id"])

    @applications_api.post("", status_code=201)
    def register_application(data: ApplicationInput, user=Depends(current_user)):
        return repo.create_application(data.model_dump(), user["id"])

    @owned_api.get("")
    def application(item=Depends(require_owned_application)):
        return item

    @owned_api.put("")
    def update_application(app_id: ApplicationId, data: ApplicationInput, user=Depends(current_user)):
        item = repo.update_application(app_id, data.model_dump(), user["id"])
        if item is None:
            raise HTTPException(404, "Application not found.")
        return item

    @owned_api.delete("", status_code=204)
    def delete_application(app_id: ApplicationId, user=Depends(current_user)):
        if not repo.delete_application(app_id, user["id"]):
            raise HTTPException(404, "Application not found.")
        return Response(status_code=204)

    @owned_api.post("/usage/import")
    async def import_usage(app_id: ApplicationId, request: Request):
        count = await store_csv(app_id, request, parse_usage, repo.import_usage)
        return {"imported_days": count, "source": "imported"}

    @owned_api.post("/telemetry/import")
    async def import_telemetry(app_id: ApplicationId, request: Request):
        count = await store_csv(app_id, request, parse_request_csv, repo.import_requests)
        return {"imported_requests": count, "source": "imported"}

    @owned_api.get("/audit/findings")
    def audit_findings(app_id: ApplicationId, thresholds: Annotated[AuditThresholds, Query()]):
        return run_audit(repo.request_logs(app_id), repo.trends(app_id), thresholds)

    def optimizations_for(app_id):
        return generate_recommendations(
            repo.request_logs(app_id), repo.trends(app_id), repo.optimization_reviews(app_id),
        )

    @owned_api.get("/optimization/recommendations")
    def optimization_recommendations(app_id: ApplicationId):
        return optimizations_for(app_id)

    @owned_api.put("/optimization/recommendations/{rule}/status")
    def update_optimization_review(app_id: ApplicationId, rule: str, data: OptimizationReviewInput):
        recommendations = optimizations_for(app_id)["recommendations"]
        if not any(item["id"] == rule for item in recommendations):
            raise HTTPException(404, "No active recommendation for this rule.")
        saved = repo.save_optimization_review(
            app_id, rule, data.status, datetime.now(timezone.utc).isoformat(timespec="seconds"),
        )
        if saved is None:
            raise HTTPException(404, "Application not found.")
        return {"id": saved["rule"], "status": saved["status"], "updated_at": saved["updated_at"]}

    @owned_api.post("/sustainability/analysis")
    def sustainability_analysis(app_id: ApplicationId, options: AnalysisInput):
        inputs = {
            "logs": repo.request_logs(app_id),
            "daily": repo.trends(app_id),
            "reviews": repo.optimization_reviews(app_id),
            "water_factors": options.water.model_dump() if options.water is not None else None,
        }
        return StreamingResponse(
            analysis_stream(inputs), media_type="application/x-ndjson",
            headers={"Cache-Control": "no-store"},
        )

    @owned_api.get("/dashboard/summary")
    def summary(app_id: ApplicationId):
        return {"source": "imported", **repo.summary(app_id)}

    @owned_api.get("/optimization/experiments")
    def list_experiments(app_id: ApplicationId):
        return {"experiments": repo.experiments(app_id)}

    @owned_api.post("/optimization/experiments", status_code=201)
    def create_experiment(app_id: ApplicationId, assumptions: ExperimentInput):
        try:
            result = run_experiment(assumptions)
        except OutputMismatch as error:
            raise HTTPException(500, str(error)) from error
        record = repo.store_experiment(app_id, datetime.now(timezone.utc).isoformat(), result)
        if record is None:
            raise HTTPException(404, "Application not found.")
        return record

    @owned_api.get("/optimization/gemini-experiments")
    def list_gemini_experiments(app_id: ApplicationId):
        return {
            "key_configured": bool(gemini_key()), "default_model": DEFAULT_MODEL,
            "experiments": repo.experiments(app_id, "gemini"),
        }

    @owned_api.post("/optimization/gemini-experiments", status_code=201)
    def create_gemini_experiment(app_id: ApplicationId, options: GeminiExperimentInput):
        try:
            result, previews = run_gemini_experiment(repo, app_id, options, response_cache, gemini_provider)
        except GeminiFailure as error:
            raise HTTPException(error.status, str(error)) from error
        record = repo.store_experiment(app_id, datetime.now(timezone.utc).isoformat(), result)
        if record is None:
            raise HTTPException(404, "Application not found.")
        return {**record, "response_previews": previews}

    @owned_api.get("/dashboard/trends")
    def trends(app_id: ApplicationId):
        return {"source": "imported", "rows": repo.trends(app_id)}

    @owned_api.post("/demo/answer")
    def demo_answer(app_id: ApplicationId, options: DemoInput):
        return demo.answer(app_id, options)

    @owned_api.get("/demo/capabilities")
    def demo_capabilities(app_id: ApplicationId):
        enabled = local_models_enabled()
        return {"comparison_enabled": enabled, "comparison_disabled_reason": None if enabled else LOCAL_MODELS_DISABLED}

    @owned_api.post("/demo/comparison")
    def demo_comparison(app_id: ApplicationId, options: DemoComparisonInput):
        try:
            return run_demo_comparison(app_id, options)
        except DemoComparisonError as error:
            raise HTTPException(status_code=503, detail=str(error)) from error

    @owned_api.get("/reports/usage.csv")
    def report(app_id: ApplicationId):
        buffer = io.StringIO(newline="")
        writer = csv.DictWriter(buffer, fieldnames=FIELDS)
        writer.writeheader()
        writer.writerows(repo.trends(app_id))
        return Response(
            buffer.getvalue(),
            media_type="text/csv",
            headers={"Content-Disposition": f'attachment; filename="aquacompute-usage-{app_id}.csv"'},
        )

    applications_api.include_router(owned_api)
    app.include_router(account_router)
    app.include_router(applications_api)
    if serve_frontend:
        dist = FilePath(__file__).resolve().parent.parent / "dist"
        if not (dist / "index.html").is_file():
            raise RuntimeError("AQUA_SERVE_FRONTEND requires a built frontend. Run npm run build first.")
        app.mount("/", StaticFiles(directory=dist, html=True), name="frontend")
    return app


app = create_app()
