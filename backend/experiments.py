import json
from hashlib import sha256
from time import perf_counter_ns

from pydantic import BaseModel, ConfigDict, model_validator

from .water import NonnegativeFactor, WaterAssumptions, estimate_water

WORKLOAD_VERSION = "synthetic-cache-v1"
PROMPTS = (
    "Summarize cooling system telemetry",
    "Classify this synthetic support ticket",
    "Extract fields from a sample invoice",
    "Draft a sample project status update",
)
REQUEST_ORDER = (0, 1, 0, 2, 1, 3, 0, 2, 2, 3, 1, 0)
METRICS = ("requests", "executions", "cache_hits", "input_tokens", "output_tokens", "total_tokens", "elapsed_ms")


class EnergyAssumptions(BaseModel):
    model_config = ConfigDict(extra="forbid")

    wh_per_execution: NonnegativeFactor
    wh_per_cache_hit: NonnegativeFactor


class ExperimentInput(BaseModel):
    model_config = ConfigDict(extra="forbid")

    energy: EnergyAssumptions | None = None
    water: WaterAssumptions | None = None

    @model_validator(mode="after")
    def check_assumptions(self):
        if self.water is not None and self.energy is None:
            raise ValueError("Water estimates require explicit energy assumptions.")
        return self


def synthetic_inference(prompt):
    # Fixed local work for the stand-in. No provider, external calls, or app data.
    digest = prompt.encode()
    for _ in range(4096):
        digest = sha256(digest).digest()
    return f"Synthetic response {digest.hex()}"


def execute_workload(workload, cache_enabled):
    cache = {}
    responses = []
    executions = cache_hits = input_tokens = output_tokens = 0
    start = perf_counter_ns()
    for prompt in workload:
        if cache_enabled and prompt in cache:
            response = cache[prompt]
            cache_hits += 1
        else:
            response = synthetic_inference(prompt)
            executions += 1
            # The synthetic tokenizer counts whitespace-delimited units on executed calls only.
            input_tokens += len(prompt.split())
            output_tokens += len(response.split())
            if cache_enabled:
                cache[prompt] = response
        responses.append(response)
    elapsed_ms = (perf_counter_ns() - start) / 1_000_000
    return {
        "requests": len(responses), "executions": executions, "cache_hits": cache_hits,
        "input_tokens": input_tokens, "output_tokens": output_tokens,
        "total_tokens": input_tokens + output_tokens, "elapsed_ms": elapsed_ms,
    }, responses


def reduction_percent(before, after):
    return 100 * (before - after) / before if before else None


def estimate_phases(baseline, cached, assumptions):
    if assumptions.energy is None:
        return None

    def estimate(metrics):
        energy = (metrics["executions"] * assumptions.energy.wh_per_execution
                  + metrics["cache_hits"] * assumptions.energy.wh_per_cache_hit) / 1000
        result = {"energy_kwh": energy}
        if assumptions.water is not None:
            result.update(estimate_water(energy, assumptions.water))
        return result

    before, after = estimate(baseline), estimate(cached)
    return {
        "assumptions": assumptions.model_dump(include={"energy", "water"}), "baseline": before, "cached": after,
        "reductions_percent": {metric: reduction_percent(value, after[metric]) for metric, value in before.items()},
    }


class OutputMismatch(Exception):
    pass


def run_experiment(assumptions):
    workload = tuple(PROMPTS[index] for index in REQUEST_ORDER)
    baseline, baseline_responses = execute_workload(workload, False)
    cached, cached_responses = execute_workload(workload, True)
    if baseline_responses != cached_responses:
        raise OutputMismatch("Cached responses differ from the baseline.")

    digest = sha256(json.dumps(baseline_responses, separators=(",", ":")).encode()).hexdigest()
    return {
        "kind": "synthetic", "workload_version": WORKLOAD_VERSION,
        "unique_requests": len(set(workload)), "responses_match": True, "response_digest": digest,
        "baseline": baseline, "cached": cached,
        "reductions_percent": {metric: reduction_percent(baseline[metric], cached[metric]) for metric in METRICS},
        "conditional_estimates": estimate_phases(baseline, cached, assumptions),
    }
