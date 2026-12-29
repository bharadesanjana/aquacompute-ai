from collections import defaultdict

from .auditor import AuditThresholds, run_audit, token_total

STRATEGIES = {
    "duplicate_requests": {
        "issue": "Duplicate requests",
        "solution": "Response caching",
        "expected_benefit": "A cache hit could avoid repeat inference for eligible requests.",
        "guidance": [
            "Check whether matching requests should return an identical response. Exclude requests with side effects, changing inputs, or incompatible access scopes.",
            "Key the cache on the model, input fingerprint, parameters, data version, and access scope. Define when entries expire or are invalidated.",
            "Test cached responses for freshness and quality, then compare request and token usage using measured cache hits.",
        ],
    },
    "excessive_tokens": {
        "issue": "Excessive token consumption",
        "solution": "Prompt and context optimization",
        "expected_benefit": "Shorter input context and tighter output limits could reduce token usage if quality holds.",
        "guidance": [
            "Examine input and output counts separately to locate the source of the overage.",
            "Trim stale turns, retrieve only relevant context, and set output limits suited to the task.",
            "Test revised prompts on representative cases and compare quality and token counts before adopting the changes.",
        ],
    },
    "repeated_model_calls": {
        "issue": "Repeated model calls",
        "solution": "Request deduplication",
        "expected_benefit": "Coalescing equivalent calls could reduce redundant execution while preserving necessary steps.",
        "guidance": [
            "Trace the execution and identify calls that serve the same purpose. Keep calls that use distinct inputs or advance the task.",
            "Use scoped idempotency keys and reuse an in-flight result for verified equivalent calls.",
            "Test retries and concurrent requests for correctness and compare actual model-call counts.",
        ],
    },
    "potential_agent_loop": {
        "issue": "Potential agent loops",
        "solution": "Execution limits and termination conditions",
        "expected_benefit": "Progress checks and bounded execution could prevent an agent from repeating work indefinitely.",
        "guidance": [
            "Inspect the linked requests to determine whether the agent made progress between repeated states.",
            "Define an iteration, token, or time budget and exit when progress stalls. Route incomplete outcomes to a safe fallback or human review.",
            "Replay both known loops and legitimate long-running tasks to validate the limits.",
        ],
    },
    "usage_spike": {
        "issue": "Unusual usage spikes",
        "solution": "Workload scheduling and rate management",
        "expected_benefit": "Queueing flexible work and smoothing bursts could reduce peak demand. Total usage may stay the same.",
        "guidance": [
            "Check whether traffic, batch jobs, retries, or gaps in reporting explain the spike.",
            "Stagger flexible jobs and set per-application concurrency limits with bounded retry backoff.",
            "Compare peak request rates, queue delays, and completion times after a controlled rollout.",
        ],
    },
}
SAMPLE_FINDINGS = 3
PRIORITY_ORDER = {"high": 0, "medium": 1, "low": 2}


def potential_savings(rule, findings, count, request_tokens, token_limit):
    if len(findings) != count:
        return None

    if rule == "duplicate_requests":
        matched_ids = {finding["evidence"]["requests"][1]["request_id"] for finding in findings}
        if not matched_ids <= request_tokens.keys():
            return None
        tokens = sum(request_tokens[request_id] for request_id in matched_ids)
        basis = ("Logged input and output tokens on the later fingerprint matches. This is an upper bound "
                 "if every match can safely be served from cache. Cache eligibility has not been tested.")
    elif rule == "excessive_tokens":
        tokens = sum(finding["evidence"]["total_tokens"] - token_limit for finding in findings)
        basis = ("Tokens above the audit limit on flagged requests. This assumes those requests can meet "
                 "their quality requirements at the limit.")
    else:
        return None

    return {"tokens": tokens, "basis": basis, "kind": "conditional_estimate"} if tokens > 0 else None


def generate_recommendations(logs, daily, reviews):
    return recommendations_from_audit(logs, run_audit(logs, daily, AuditThresholds()), reviews)


def recommendations_from_audit(logs, audit, reviews):
    grouped = defaultdict(list)
    for finding in audit["findings"]:
        grouped[finding["rule"]].append(finding)

    request_tokens = {row["request_id"]: total for row in logs if (total := token_total(row)) is not None}
    recommendations = [
        {
            "id": rule,
            **STRATEGIES[rule],
            "priority": findings[0]["severity"],
            "finding_count": audit["counts"][rule],
            "findings": findings[:SAMPLE_FINDINGS],
            "potential_savings": potential_savings(
                rule, findings, audit["counts"][rule], request_tokens, audit["thresholds"]["token_limit"],
            ),
            "review": reviews.get(rule, {"status": "pending", "updated_at": None}),
        }
        for rule, findings in grouped.items()
    ]
    recommendations.sort(key=lambda item: PRIORITY_ORDER[item["priority"]])
    return {"coverage": audit["coverage"], "recommendations": recommendations}
