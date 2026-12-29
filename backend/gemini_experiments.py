import json
import logging
import os
import ssl
from collections import OrderedDict
from contextlib import contextmanager
from dataclasses import dataclass
from datetime import datetime, timezone
from hashlib import sha256
from http.client import HTTPException, HTTPSConnection
from socket import gaierror
from threading import Lock
from time import monotonic, perf_counter_ns
from typing import Annotated, Literal
from urllib.error import HTTPError, URLError
from urllib.parse import quote, urlencode
from urllib.request import HTTPRedirectHandler, HTTPSHandler, Request, build_opener
from uuid import uuid4

from pydantic import Field, StringConstraints, field_validator

from .experiments import ExperimentInput, METRICS, estimate_phases, reduction_percent

DEFAULT_MODEL = "gemini-3.8-flash"
MAX_OUTPUT_TOKENS = 256
CACHE_TTL_SECONDS = 600
CACHE_LIMIT = 128
GEMINI_REST_URL = "https://generativelanguage.googleapis.com/v1beta/models/"
MAX_RESPONSE_BYTES = 1_048_576
MAX_ERROR_BYTES = 16_384
DEFAULT_TIMEOUT_SECONDS = 60
logger = logging.getLogger("uvicorn.error")
ModelName = Annotated[str, StringConstraints(strip_whitespace=True, pattern=r"^gemini-[A-Za-z0-9][A-Za-z0-9._-]{0,79}$")]
Prompt = Annotated[str, StringConstraints(strip_whitespace=True, min_length=1, max_length=4000)]


class GeminiExperimentInput(ExperimentInput):
    confirm_live: Literal[True]
    model: ModelName = DEFAULT_MODEL
    prompt: Prompt = Field(default="In one sentence, explain why response caching can reduce repeated computation.")

    @field_validator("confirm_live", mode="before")
    @classmethod
    def require_explicit_confirmation(cls, value):
        if value is not True:
            raise ValueError("Confirm the live Gemini request before running the experiment.")
        return value


class GeminiFailure(Exception):
    def __init__(self, status, message):
        super().__init__(message)
        self.status = status


def gemini_key():
    return os.environ.get("GEMINI_API_KEY", "").strip()


def provider_failure(code, error_detail=""):
    failure = describe_provider_failure(code)
    if error_detail:
        return GeminiFailure(failure.status, f"{failure} Provider details: {error_detail}.")
    return failure


def describe_provider_failure(code):
    if code == 429:
        return GeminiFailure(429, "Gemini rate limit or quota exceeded. Wait before trying again and check your project quota.")
    if code in (401, 403):
        return GeminiFailure(502, "Gemini rejected authentication or access. Check the backend API key and project permissions.")
    if code == 400:
        return GeminiFailure(502, "Gemini rejected the request (HTTP 400). Check the API key, selected model, and request settings.")
    if code == 404:
        return GeminiFailure(502, "Gemini could not find the selected model (HTTP 404). Check the model ID and project access.")
    if code == 402:
        return GeminiFailure(502, "Gemini requires payment or billing setup for this request (HTTP 402).")
    if code in (408, 504):
        return GeminiFailure(504, f"The upstream Gemini endpoint returned a timeout response (HTTP {code}).")
    if code == 503:
        return GeminiFailure(503, "Gemini is temporarily unavailable (HTTP 503).")
    return GeminiFailure(502, f"Gemini could not complete the provider request (upstream HTTP {code}).")


def safe_provider_detail(response):
    statuses = {
        "INVALID_ARGUMENT", "FAILED_PRECONDITION", "NOT_FOUND", "UNAUTHENTICATED",
        "PERMISSION_DENIED", "RESOURCE_EXHAUSTED", "UNAVAILABLE", "INTERNAL", "DEADLINE_EXCEEDED",
    }
    reasons = {
        "API_KEY_INVALID", "API_KEY_EXPIRED", "API_KEY_SERVICE_BLOCKED", "API_KEY_HTTP_REFERRER_BLOCKED",
        "API_KEY_IP_ADDRESS_BLOCKED", "SERVICE_DISABLED", "BILLING_DISABLED", "MODEL_NOT_FOUND",
        "RATE_LIMIT_EXCEEDED", "QUOTA_EXCEEDED", "FREE_TIER_VERIFICATION_REQUIRED",
    }
    try:
        raw = response.read(MAX_ERROR_BYTES + 1)
        body = json.loads(raw) if len(raw) <= MAX_ERROR_BYTES else None
    except (OSError, HTTPException, ValueError):
        return ""
    error = body.get("error") if isinstance(body, dict) else None
    if not isinstance(error, dict):
        return ""
    labels = []
    status = error.get("status")
    if isinstance(status, str) and status in statuses:
        labels.append(status)
    details = error.get("details")
    if isinstance(details, list):
        for detail in details:
            if isinstance(detail, dict) and detail.get("@type") == "type.googleapis.com/google.rpc.ErrorInfo":
                reason = detail.get("reason")
                if isinstance(reason, str) and reason in reasons and reason not in labels:
                    labels.append(reason)
    return ", ".join(labels)


@dataclass(frozen=True)
class GeminiResponse:
    text: str
    input_tokens: int | None
    output_tokens: int | None
    total_tokens: int | None
    thinking_tokens: int | None


class NoRedirect(HTTPRedirectHandler):
    def redirect_request(self, req, fp, code, msg, headers, newurl):
        # The API key header must never be forwarded to a redirect target.
        return None


class GeminiConnectTimeout(TimeoutError):
    pass


class GeminiSendTimeout(TimeoutError):
    pass


class GeminiHTTPSConnection(HTTPSConnection):
    def connect(self):
        try:
            super().connect()
        except TimeoutError:
            raise GeminiConnectTimeout from None

    def send(self, data):
        try:
            super().send(data)
        except GeminiConnectTimeout:
            raise
        except TimeoutError:
            raise GeminiSendTimeout from None


class GeminiHTTPSHandler(HTTPSHandler):
    def __init__(self, context):
        super().__init__(context=context)
        self.tls_context = context

    def https_open(self, request):
        return self.do_open(GeminiHTTPSConnection, request, context=self.tls_context)


def gemini_timeout_seconds():
    raw = os.environ.get("GEMINI_TIMEOUT_SECONDS", str(DEFAULT_TIMEOUT_SECONDS))
    try:
        seconds = int(raw)
    except ValueError:
        seconds = 0
    if not 1 <= seconds <= 120:
        raise GeminiFailure(503, "Set GEMINI_TIMEOUT_SECONDS to a whole number from 1 to 120.")
    return seconds


def gemini_connection():
    key = gemini_key()
    if not key:
        raise GeminiFailure(503, "Set GEMINI_API_KEY in the backend environment and restart the API.")
    return key, build_opener(GeminiHTTPSHandler(ssl.create_default_context()), NoRedirect())


def gemini_rest(opener, key, path, body=None, *, query=None):
    headers = {"x-goog-api-key": key, "Accept": "application/json"}
    data = None
    if body is not None:
        headers["Content-Type"] = "application/json"
        data = json.dumps(body).encode("utf-8")
    url = GEMINI_REST_URL + path if path else GEMINI_REST_URL.rstrip("/")
    if query:
        url += "?" + urlencode(query)
    request = Request(url, data=data, headers=headers)
    timeout = gemini_timeout_seconds()
    started = monotonic()
    stage = "waiting for response headers"
    operation = "generation" if body is not None else "model metadata"

    try:
        with opener.open(request, timeout=timeout) as response:
            stage = "reading the response body"
            raw = response.read(MAX_RESPONSE_BYTES + 1)
    except HTTPError as error:
        with error:
            detail = safe_provider_detail(error)
        logger.warning("Gemini %s returned upstream HTTP %s after %.1fs%s", operation, error.code,
                       monotonic() - started, f" ({detail})" if detail else "")
        raise provider_failure(error.code, detail) from None
    except (OSError, HTTPException) as error:
        reason = error.reason if isinstance(error, URLError) else error
        if isinstance(reason, TimeoutError):
            if isinstance(reason, GeminiConnectTimeout):
                stage = "establishing the HTTPS connection"
            elif isinstance(reason, GeminiSendTimeout):
                stage = "sending the HTTPS request"
            logger.warning("Gemini %s local timeout while %s after %.1fs (socket timeout %ss)",
                           operation, stage, monotonic() - started, timeout)
            raise GeminiFailure(504, f"The backend's Gemini request timed out while {stage} (socket timeout {timeout}s).") from None
        logger.warning("Gemini %s transport failure while %s after %.1fs (%s)",
                       operation, stage, monotonic() - started, type(reason).__name__)
        if isinstance(reason, ssl.SSLCertVerificationError):
            raise GeminiFailure(502, "Gemini TLS certificate verification failed. Check the backend's trusted CA configuration.") from None
        if isinstance(reason, gaierror):
            raise GeminiFailure(502, "The backend could not resolve the Gemini HTTPS endpoint.") from None
        if isinstance(reason, PermissionError):
            raise GeminiFailure(502, "The backend's network policy denied the connection to Gemini.") from None
        raise GeminiFailure(502, "The backend could not reach Gemini. Check its network connection.") from None

    try:
        result = json.loads(raw) if len(raw) <= MAX_RESPONSE_BYTES else None
    except ValueError:
        result = None
    if not isinstance(result, dict):
        raise GeminiFailure(502, "Gemini returned an invalid response.")
    return result


def reported_count(usage, field):
    value = usage.get(field)
    return value if type(value) is int and 0 <= value <= 2**53 - 1 else None


def generation_path(model):
    return quote(model, safe="") + ":generateContent"


def generation_body(prompt):
    return {
        "contents": [{"parts": [{"text": prompt}]}],
        "generationConfig": {"maxOutputTokens": MAX_OUTPUT_TOKENS},
    }


@contextmanager
def google_provider():
    key, opener = gemini_connection()

    def generate(model, prompt):
        result = gemini_rest(opener, key, generation_path(model), generation_body(prompt))
        candidates = result.get("candidates") or []
        try:
            candidate = candidates[0] if candidates else {}
            parts = (candidate.get("content") or {}).get("parts") or []
            text = "".join(part["text"] for part in parts
                           if not part.get("thought") and isinstance(part.get("text"), str))
        except (AttributeError, IndexError, KeyError, TypeError):
            raise GeminiFailure(502, "Gemini returned an invalid response.") from None
        usage = result.get("usageMetadata")
        if not isinstance(usage, dict):
            usage = {}
        return GeminiResponse(
            text, reported_count(usage, "promptTokenCount"), reported_count(usage, "candidatesTokenCount"),
            reported_count(usage, "totalTokenCount"), reported_count(usage, "thoughtsTokenCount"),
        )

    yield generate


def check_gemini_model():
    key, opener = gemini_connection()
    model = gemini_rest(opener, key, quote(DEFAULT_MODEL, safe=""))
    return "generateContent" in (model.get("supportedGenerationMethods") or [])


def list_generation_models():
    key, opener = gemini_connection()
    models = set()
    followed = set()
    query = {}
    while True:
        page = gemini_rest(opener, key, "", query=query)
        for model in page.get("models") or []:
            if not isinstance(model, dict):
                continue
            name = model.get("name")
            if isinstance(name, str) and name.startswith("models/gemini-") and "generateContent" in (model.get("supportedGenerationMethods") or []):
                models.add(name.removeprefix("models/"))
        token = page.get("nextPageToken")
        if not token:
            return sorted(models)
        if not isinstance(token, str) or token in followed:
            raise GeminiFailure(502, "Gemini returned an invalid model list page token.")
        followed.add(token)
        query = {"pageToken": token}


class GeminiResponseCache:
    def __init__(self):
        self.entries = OrderedDict()
        self.lock = Lock()

    def get(self, app_id, fingerprint):
        key = (app_id, fingerprint)
        with self.lock:
            item = self.entries.get(key)
            if item is None:
                return None
            expires, text = item
            if expires <= monotonic():
                del self.entries[key]
                return None
            self.entries.move_to_end(key)
            return text

    def put(self, app_id, fingerprint, text):
        key = (app_id, fingerprint)
        with self.lock:
            self.entries[key] = (monotonic() + CACHE_TTL_SECONDS, text)
            self.entries.move_to_end(key)
            while len(self.entries) > CACHE_LIMIT:
                self.entries.popitem(last=False)

    def matching_entries(self, app_id, prefix):
        with self.lock:
            now = monotonic()
            return [
                (fingerprint, value)
                for (owner, fingerprint), (expires, value) in self.entries.items()
                if owner == app_id and fingerprint.startswith(prefix) and expires > now
            ]


def run_gemini_experiment(repo, app_id, options, cache, provider=google_provider):
    fingerprint = sha256(json.dumps(
        ["gemini-cache-v2", GEMINI_REST_URL, options.model, generation_body(options.prompt)],
        separators=(",", ":"), sort_keys=True,
    ).encode()).hexdigest()
    execution_id = "gemini-" + uuid4().hex
    previews = {}
    status = "cold"
    request_number = 0

    with provider() as generate:
        def phase(use_cache):
            nonlocal status, request_number
            phase_started = perf_counter_ns()
            totals = {key: 0 for key in ("input_tokens", "output_tokens", "total_tokens", "thinking_tokens")}
            request_latencies = []
            texts = []
            cache_hits = executions = 0
            cached_text = cache.get(app_id, fingerprint) if use_cache else None
            if use_cache and cached_text is not None:
                status = "warm"

            for _ in range(2):
                if cached_text is not None:
                    texts.append(cached_text)
                    cache_hits += 1
                    continue

                started_at = datetime.now(timezone.utc).isoformat(timespec="microseconds")
                started = perf_counter_ns()
                request_number += 1
                phase_name = "cached phase" if use_cache else "baseline"
                logger.info("Gemini experiment %s starting provider request %d (%s)",
                            execution_id, request_number, phase_name)
                try:
                    response = generate(options.model, options.prompt)
                except GeminiFailure as error:
                    logger.warning("Gemini experiment %s provider request %d (%s) failed after %.1fs (API status %d)",
                                   execution_id, request_number, phase_name,
                                   (perf_counter_ns() - started) / 1_000_000_000, error.status)
                    raise GeminiFailure(error.status, f"Provider request {request_number} ({phase_name}): {error}") from None
                latency = (perf_counter_ns() - started) / 1_000_000
                telemetry = {
                    "request_id": "gemini-" + uuid4().hex, "timestamp": started_at,
                    "model": options.model, "fingerprint": fingerprint, "execution_id": execution_id,
                    "latency_ms": latency, "input_tokens": response.input_tokens,
                    "output_tokens": response.output_tokens, "total_tokens": response.total_tokens,
                }
                if not repo.record_gemini_request(app_id, telemetry):
                    raise GeminiFailure(404, "Application not found.")
                if not response.text.strip():
                    raise GeminiFailure(502, f"Provider request {request_number} ({phase_name}): Gemini returned no usable text. The prompt may have been blocked or the output limit reached.")
                executions += 1
                request_latencies.append(latency)
                for key, total in totals.items():
                    count = getattr(response, key)
                    totals[key] = total + count if total is not None and count is not None else None
                texts.append(response.text)
                if use_cache:
                    cached_text = response.text
                    cache.put(app_id, fingerprint, cached_text)

            return {
                **totals, "requests": len(texts), "executions": executions, "cache_hits": cache_hits,
                "elapsed_ms": (perf_counter_ns() - phase_started) / 1_000_000,
                "provider_latency_ms": request_latencies,
            }, texts

        baseline, previews["baseline"] = phase(False)
        cached, previews["cached"] = phase(True)

    result = {
        "kind": "gemini", "workload_version": "gemini-cache-v2", "model": options.model,
        "cache_status": status, "responses_match": previews["baseline"] == previews["cached"],
        "baseline": baseline, "cached": cached,
        "reductions_percent": {
            key: reduction_percent(baseline[key], cached[key]) if cached[key] is not None else None
            for key in (*METRICS, "thinking_tokens")
        },
        "conditional_estimates": estimate_phases(baseline, cached, options),
    }
    return result, previews


if __name__ == "__main__":
    from argparse import ArgumentParser

    parser = ArgumentParser(description="Check Gemini model metadata without generating content.")
    parser.add_argument("--list-models", action="store_true", help="List models advertising generateContent support.")
    args = parser.parse_args()
    try:
        print(f"Python Gemini socket timeout: {gemini_timeout_seconds()}s.")
        if args.list_models:
            models = list_generation_models()
            print("Gemini models advertising generateContent support:")
            print("\n".join(models) or "(none)")
        supported = check_gemini_model()
    except GeminiFailure as error:
        raise SystemExit(str(error)) from None
    if not supported:
        raise SystemExit(f"Gemini returned model metadata without generateContent support for {DEFAULT_MODEL}.")
    print(f"Authenticated model metadata for {DEFAULT_MODEL} advertises generateContent support.")
