from collections import Counter, defaultdict, deque
from datetime import datetime
from statistics import median

from pydantic import BaseModel, Field


class AuditThresholds(BaseModel):
    duplicate_window_seconds: int = Field(60, ge=1, le=86400)
    token_limit: int = Field(8000, ge=1, le=1_999_999_998)
    repeated_call_count: int = Field(4, ge=2, le=100)
    repeated_window_seconds: int = Field(300, ge=1, le=86400)
    loop_repetitions: int = Field(3, ge=2, le=20)
    loop_window_seconds: int = Field(600, ge=1, le=86400)
    spike_multiplier: float = Field(3, gt=1, le=100)
    spike_baseline_days: int = Field(3, ge=2, le=30)
    spike_min_requests: int = Field(10, ge=1, le=999_999_999)
    spike_min_tokens: int = Field(10000, ge=1, le=999_999_999)


RECOMMENDATIONS = {
    "duplicate_requests": "Check retries and idempotency. Cache only when the operation and access scope allow it.",
    "excessive_tokens": "Review input length and output limits. Compare a shorter context with the original on representative requests.",
    "repeated_model_calls": "Review the execution trace to determine which calls were necessary and which could reuse earlier results.",
    "potential_agent_loop": "Inspect the linked requests for progress. Consider an iteration cap or an exit condition after validating the trace.",
    "usage_spike": "Check for traffic events, batch jobs, retries, or missing telemetry before treating the change as waste.",
}
MAX_PER_RULE = 100
MAX_ANCESTORS = 64


def request_evidence(rows):
    return [
        {**{key: row[key] for key in ("request_id", "timestamp", "model", "execution_id", "parent_request_id")},
         "source": row.get("source", "imported")}
        for row in rows
    ]


def token_total(row):
    if "total_tokens" in row:
        return row["total_tokens"]
    return row["input_tokens"] + row["output_tokens"]


def request_findings(logs, thresholds, flag):
    latest = {}
    windows = defaultdict(deque)
    repeated_reported = set()
    loop_reported = set()
    timeline = [(datetime.fromisoformat(row["timestamp"]), row) for row in logs]
    by_id = {row["request_id"]: (instant, row) for instant, row in timeline}

    for instant, row in timeline:
        fingerprint_key = (row["model"], row["fingerprint"])
        previous = latest.get(fingerprint_key)
        if previous:
            elapsed = (instant - previous[0]).total_seconds()
            if elapsed <= thresholds.duplicate_window_seconds:
                flag("duplicate_requests", "low", "confirmed_observation", "request",
                     f"Two requests used the same model and fingerprint {elapsed:g} seconds apart, "
                     f"within the {thresholds.duplicate_window_seconds}-second window.",
                     {"requests": request_evidence([previous[1], row]), "seconds_apart": elapsed})
        latest[fingerprint_key] = (instant, row)

        total = token_total(row)
        if total is not None and total > thresholds.token_limit:
            flag("excessive_tokens", "high" if total >= 2 * thresholds.token_limit else "medium",
                 "confirmed_observation", "request",
                 f"This request used {total:,} tokens, above the configured limit of {thresholds.token_limit:,}.",
                 {"requests": request_evidence([row]), "input_tokens": row["input_tokens"],
                  "output_tokens": row["output_tokens"], "total_tokens": total})

        execution = row["execution_id"]
        if execution:
            model_key = (execution, row["model"])
            if model_key not in repeated_reported:
                window = windows[model_key]
                while window and (instant - window[0][0]).total_seconds() > thresholds.repeated_window_seconds:
                    window.popleft()
                window.append((instant, row))
                if len(window) >= thresholds.repeated_call_count:
                    flag("repeated_model_calls", "medium", "confirmed_observation", "execution",
                         f"The same model was called {len(window)} times in one execution within "
                         f"{thresholds.repeated_window_seconds} seconds.",
                         {"execution_id": execution, "call_count": len(window),
                          "requests": request_evidence([item for _, item in list(window)[:5]])})
                    repeated_reported.add(model_key)
                    del windows[model_key]

            loop_key = (execution, *fingerprint_key)
            if row["parent_request_id"] and loop_key not in loop_reported:
                matches = [row]
                parent_id = row["parent_request_id"]
                visited = {row["request_id"]}
                child_time = instant
                for _ in range(MAX_ANCESTORS):
                    if not parent_id or parent_id in visited or parent_id not in by_id:
                        break
                    parent_time, parent = by_id[parent_id]
                    if (parent["execution_id"] != execution or parent_time > child_time
                            or (instant - parent_time).total_seconds() > thresholds.loop_window_seconds):
                        break
                    visited.add(parent_id)
                    if (parent["model"], parent["fingerprint"]) == fingerprint_key:
                        matches.append(parent)
                        if len(matches) >= thresholds.loop_repetitions:
                            flag("potential_agent_loop", "high", "suspected_inefficiency", "execution",
                                 f"A linked parent chain repeated the same model and fingerprint {len(matches)} times "
                                 f"within {thresholds.loop_window_seconds} seconds. Progress cannot be determined from these logs.",
                                 {"execution_id": execution, "repetitions": len(matches),
                                  "requests": request_evidence(list(reversed(matches))[:5])})
                            loop_reported.add(loop_key)
                            break
                    parent_id = parent["parent_request_id"]
                    child_time = parent_time


def daily_spikes(days, source, thresholds, flag):
    baseline_size = thresholds.spike_baseline_days
    for metric, minimum in (("requests", thresholds.spike_min_requests), ("tokens", thresholds.spike_min_tokens)):
        known_days = [day for day in days if day[metric] is not None]
        for index in range(baseline_size, len(known_days)):
            row = known_days[index]
            preceding = known_days[index - baseline_size:index]
            baseline = median([day[metric] for day in preceding])
            current = row[metric]
            if current >= minimum and current > baseline and current >= baseline * thresholds.spike_multiplier:
                flag("usage_spike", "medium", "confirmed_observation", "daily_aggregate",
                     f"{current:,} {metric} on {row['date']} exceeded the median of the previous "
                     f"{baseline_size} recorded days ({baseline:,}) and met the configured spike threshold.",
                     {"date": row["date"], "metric": metric, "value": current, "median": baseline,
                      "baseline_dates": [day["date"] for day in preceding],
                      "baseline_values": [day[metric] for day in preceding],
                      "multiplier": thresholds.spike_multiplier, "minimum": minimum, "source": source})


def run_audit(logs, daily, thresholds):
    counts = Counter()
    findings = []

    def flag(rule, severity, classification, scope, reason, evidence):
        counts[rule] += 1
        if counts[rule] <= MAX_PER_RULE:
            findings.append({
                "id": f"{rule}:{counts[rule]}", "rule": rule, "severity": severity,
                "classification": classification, "scope": scope, "reason": reason,
                "evidence": evidence, "recommendation": RECOMMENDATIONS[rule],
            })

    request_findings(logs, thresholds, flag)
    # Avoid counting the same day twice or treating partial request logs as more complete than daily summaries.
    if daily:
        spike_days, source = daily, "imported_daily_totals"
    else:
        by_day = defaultdict(lambda: {"requests": 0, "tokens": 0})
        for row in logs:
            bucket = by_day[row["timestamp"][:10]]
            bucket["requests"] += 1
            tokens = token_total(row)
            if tokens is None:
                bucket["tokens"] = None
            elif bucket["tokens"] is not None:
                bucket["tokens"] += tokens
        spike_days = [{"date": day, **values} for day, values in sorted(by_day.items())]
        source = "observed_request_logs" if logs else None
    daily_spikes(spike_days, source, thresholds, flag)

    priorities = {"high": 0, "medium": 1, "low": 2}
    findings.sort(key=lambda finding: priorities[finding["severity"]])
    return {
        "coverage": {"request_rows": len(logs), "daily_rows": len(daily), "spike_days": len(spike_days), "spike_source": source},
        "thresholds": thresholds.model_dump(),
        "counts": {rule: counts[rule] for rule in RECOMMENDATIONS},
        "truncated": sum(counts.values()) > len(findings),
        "findings": findings,
    }
