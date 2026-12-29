import json
import logging
from functools import lru_cache
from typing import TypedDict

from fastapi.concurrency import run_in_threadpool
from pydantic import BaseModel, ConfigDict

from .auditor import AuditThresholds, run_audit
from .optimization import recommendations_from_audit
from .water import WaterAssumptions, estimate_water

logger = logging.getLogger("uvicorn.error")


class AnalysisInput(BaseModel):
    model_config = ConfigDict(extra="forbid")

    water: WaterAssumptions | None = None


class AnalysisState(TypedDict, total=False):
    logs: list[dict]
    daily: list[dict]
    reviews: dict
    water_factors: dict | None
    audit: dict
    water: dict
    recommendations: list[dict]


def efficiency_auditor(state: AnalysisState):
    return {"audit": run_audit(state["logs"], state["daily"], AuditThresholds())}


def water_footprint_analyst(state: AnalysisState):
    energy = [row["energy_kwh"] for row in state["daily"] if row["energy_kwh"] is not None]
    subtotal = sum(energy) if energy else None
    factors = state["water_factors"]
    conditional = None
    if subtotal is not None and factors is not None:
        conditional = estimate_water(subtotal, WaterAssumptions.model_validate(factors))
    return {"water": {
        "energy_kwh": subtotal,
        "energy_days": len(energy),
        "recorded_days": len(state["daily"]),
        "factors": factors,
        "conditional_estimate": conditional,
    }}


def optimization_agent(state: AnalysisState):
    recommendations = recommendations_from_audit(state["logs"], state["audit"], state["reviews"])
    return {"recommendations": recommendations["recommendations"]}


NODES = (
    ("efficiency_auditor", efficiency_auditor),
    ("water_footprint_analyst", water_footprint_analyst),
    ("optimization_agent", optimization_agent),
)


@lru_cache(maxsize=1)
def compiled_workflow():
    try:
        from langgraph.graph import END, START, StateGraph
    except ModuleNotFoundError as error:
        if error.name != "langgraph":
            raise
        return None

    builder = StateGraph(AnalysisState)
    previous = START
    for name, function in NODES:
        builder.add_node(name, function)
        builder.add_edge(previous, name)
        previous = name
    return builder.add_edge(previous, END).compile()


async def local_updates(inputs):
    state = dict(inputs)
    for name, function in NODES:
        update = await run_in_threadpool(function, state)
        state.update(update)
        yield {name: update}


async def graph_updates(graph, inputs):
    from langsmith import tracing_context

    with tracing_context(enabled=False):
        async for update in graph.astream(inputs, stream_mode="updates"):
            yield update


async def analysis_events(inputs):
    result = {}
    node = None
    try:
        graph = await run_in_threadpool(compiled_workflow)
        engine = "langgraph" if graph is not None else "local"
        yield {"type": "started", "engine": engine}
        updates = graph_updates(graph, inputs) if graph is not None else local_updates(inputs)
        node = NODES[0][0]
        yield {"type": "progress", "node": node, "status": "running"}
        index = 0
        async for update in updates:
            if index >= len(NODES) or set(update) != {node}:
                raise RuntimeError("Unexpected sustainability workflow update")
            result.update(update[node])
            yield {"type": "progress", "node": node, "status": "completed"}
            index += 1
            if index < len(NODES):
                node = NODES[index][0]
                yield {"type": "progress", "node": node, "status": "running"}

        if index != len(NODES):
            raise RuntimeError("Sustainability workflow ended before all nodes completed")
        yield {"type": "result", "result": result}
    except Exception:
        logger.exception("Sustainability analysis failed at node %s", node or "startup")
        yield {"type": "error", "node": node, "message": "Sustainability analysis failed. Check the backend log and try again."}


async def analysis_stream(inputs):
    async for event in analysis_events(inputs):
        yield json.dumps(event, allow_nan=False) + "\n"
