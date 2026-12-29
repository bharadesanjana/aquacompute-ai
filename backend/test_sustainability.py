import asyncio
import importlib.util
import json
import unittest
from pathlib import Path
from tempfile import TemporaryDirectory
from unittest.mock import patch

from .database import UsageRepository
from .sustainability import NODES, analysis_events, compiled_workflow, local_updates
from .test_api import request, serve
from .test_auditor import SYNTHETIC

JSON_HEADERS = {"Content-Type": "application/json"}


def run_analysis(base, app_id, options):
    status, headers, body = request(
        base, f"/api/applications/{app_id}/sustainability/analysis", "POST",
        json.dumps(options).encode(), JSON_HEADERS,
    )
    if status != 200:
        return status, body
    if headers.get_content_type() != "application/x-ndjson":
        raise AssertionError("Expected NDJSON")
    return status, [json.loads(line) for line in body.splitlines()]


class SustainabilityTest(unittest.TestCase):
    def test_workflow_stream_uses_existing_services_and_leaves_records_unchanged(self):
        with TemporaryDirectory() as directory:
            path = Path(directory) / "analysis.sqlite3"
            with serve(path) as base:
                status, _, app = request(base, "/api/applications", "POST",
                    b'{"name":"Test app","provider":"Other","model":"local"}', JSON_HEADERS)
                self.assertEqual(status, 201)
                prefix = f"/api/applications/{app['id']}"
                csv_headers = {"Content-Type": "text/csv"}
                daily_csv = b"date,requests,tokens,energy_kwh\n2026-01-01,10,20,9.8\n2026-01-02,12,24,\n"
                self.assertEqual(request(base, prefix + "/usage/import", "POST", daily_csv, csv_headers)[0], 200)
                self.assertEqual(request(base, prefix + "/telemetry/import", "POST", SYNTHETIC.read_bytes(), csv_headers)[0], 200)
                status, _, _ = request(
                    base, prefix + "/optimization/recommendations/duplicate_requests/status",
                    "PUT", b'{"status":"accepted"}', JSON_HEADERS,
                )
                self.assertEqual(status, 200)
                before_usage = request(base, prefix + "/dashboard/summary")[2]
                before_reviews = UsageRepository(path).optimization_reviews(app["id"])
                water = {"water": {"cooling_l_per_kwh": 0.5, "electricity_l_per_kwh": 0.25}}
                status, stream = run_analysis(base, app["id"], water)
                self.assertEqual(status, 200)
                self.assertIn(stream[0]["engine"], {"langgraph", "local"})
                self.assertEqual([(event["node"], event["status"]) for event in stream[1:-1]], [
                    (node, phase) for node, _ in NODES for phase in ("running", "completed")
                ])
                self.assertEqual(stream[-1]["type"], "result")
                result = stream[-1]["result"]
                self.assertEqual(result["audit"], request(base, prefix + "/audit/findings")[2])
                self.assertEqual(result["recommendations"], request(base, prefix + "/optimization/recommendations")[2]["recommendations"])
                self.assertEqual(result["water"]["energy_days"], 1)
                self.assertEqual(result["water"]["recorded_days"], 2)
                self.assertAlmostEqual(result["water"]["conditional_estimate"]["total_water_l"], 7.35)
                self.assertEqual(run_analysis(base, app["id"], water)[1][-1]["result"], result)
                self.assertIsNone(run_analysis(base, app["id"], {})[1][-1]["result"]["water"]["conditional_estimate"])
                self.assertEqual(run_analysis(base, app["id"], {"water": {"cooling_l_per_kwh": 0.5}})[0], 422)
                self.assertEqual(run_analysis(base, 999, {})[0], 404)
                self.assertEqual(request(base, prefix + "/dashboard/summary")[2], before_usage)
                self.assertEqual(UsageRepository(path).optimization_reviews(app["id"]), before_reviews)

                _, _, empty = request(base, "/api/applications", "POST",
                    b'{"name":"Empty","provider":"Other","model":"local"}', JSON_HEADERS)
                _, empty_events = run_analysis(base, empty["id"], water)
                self.assertEqual(empty_events[-1]["result"]["recommendations"], [])
                self.assertIsNone(empty_events[-1]["result"]["water"]["conditional_estimate"])

    def test_node_failure_leaves_prior_progress_and_no_partial_result(self):
        initial = {"logs": [], "daily": [], "reviews": {}, "water_factors": None}

        def broken(_state):
            raise ValueError("sensitive sample error")

        async def collect():
            return [event async for event in analysis_events(initial)]

        nodes = (NODES[0], (NODES[1][0], broken), NODES[2])
        with (
            patch("backend.sustainability.compiled_workflow", return_value=None),
            patch("backend.sustainability.NODES", nodes),
            self.assertLogs("uvicorn.error", "ERROR"),
        ):
            events = asyncio.run(collect())
        self.assertEqual(events[-1]["type"], "error")
        self.assertEqual(events[-1]["node"], "water_footprint_analyst")
        self.assertNotIn("sensitive", events[-1]["message"])
        self.assertNotIn("result", [event["type"] for event in events])
        self.assertIn({"type": "progress", "node": "efficiency_auditor", "status": "completed"}, events)

    @unittest.skipUnless(importlib.util.find_spec("langgraph"), "LangGraph dependency unavailable")
    def test_installed_langgraph_matches_local_analysis(self):
        initial = {"logs": [], "daily": [], "reviews": {}, "water_factors": None}

        async def compare():
            self.assertIsNotNone(compiled_workflow())
            events = [event async for event in analysis_events(initial)]
            self.assertEqual(events[0]["engine"], "langgraph")
            result = {}
            async for update in local_updates(initial):
                for value in update.values():
                    result.update(value)
            self.assertEqual(events[-1], {"type": "result", "result": result})

        asyncio.run(compare())


if __name__ == "__main__":
    unittest.main()
