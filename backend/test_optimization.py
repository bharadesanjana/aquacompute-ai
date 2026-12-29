import json
import unittest
from pathlib import Path
from tempfile import TemporaryDirectory

from .database import UsageRepository
from .test_api import request, serve
from .test_auditor import HEADERS, SYNTHETIC


class OptimizationTest(unittest.TestCase):
    def test_recommendations_and_review_persistence(self):
        fields = {"name": "Optimization test", "provider": "Other", "model": "example-model"}
        json_headers = {"Content-Type": "application/json"}
        with TemporaryDirectory() as directory:
            database = Path(directory) / "optimization.sqlite3"
            with serve(database) as base:
                def create(name):
                    status, _, app = request(base, "/api/applications", "POST",
                                             json.dumps({**fields, "name": name}).encode(), json_headers)
                    self.assertEqual(status, 201)
                    return f"/api/applications/{app['id']}"

                first, second, daily = (create(name) for name in ("First", "Second", "Daily"))
                suffix = "/optimization/recommendations"
                endpoint = first + suffix
                review_url = endpoint + "/duplicate_requests/status"
                self.assertEqual(request(base, endpoint)[2]["recommendations"], [])
                self.assertEqual(request(base, review_url, "PUT", b'{"status":"accepted"}', json_headers)[0], 404)

                for path in (first, second):
                    self.assertEqual(request(base, path + "/telemetry/import", "POST",
                                             SYNTHETIC.read_bytes(), HEADERS)[0], 200)

                data = request(base, endpoint)[2]["recommendations"]
                by_rule = {item["id"]: item for item in data}
                self.assertEqual({key: item["solution"] for key, item in by_rule.items()}, {
                    "duplicate_requests": "Response caching",
                    "excessive_tokens": "Prompt and context optimization",
                    "repeated_model_calls": "Request deduplication",
                    "potential_agent_loop": "Execution limits and termination conditions",
                    "usage_spike": "Workload scheduling and rate management",
                })
                self.assertTrue(all(item["guidance"] and item["findings"] and item["expected_benefit"]
                                    for item in data))
                self.assertEqual(by_rule["potential_agent_loop"]["priority"], "high")
                self.assertEqual(by_rule["duplicate_requests"]["potential_savings"]["tokens"], 360)
                self.assertEqual(by_rule["excessive_tokens"]["potential_savings"]["tokens"], 4500)
                self.assertEqual(by_rule["excessive_tokens"]["potential_savings"]["kind"], "conditional_estimate")
                for rule in ("repeated_model_calls", "potential_agent_loop", "usage_spike"):
                    self.assertIsNone(by_rule[rule]["potential_savings"])

                self.assertEqual(request(base, review_url, "PUT", b'{"status":"implemented"}', json_headers)[0], 422)
                for status in ("reviewed", "accepted", "dismissed"):
                    code, _, response = request(base, review_url, "PUT",
                                                json.dumps({"status": status}).encode(), json_headers)
                    self.assertEqual(code, 200)
                    self.assertEqual(response["status"], status)
                    self.assertTrue(response["updated_at"].endswith("+00:00"))

                csv_data = b"date,requests,tokens\n2026-01-01,1,200\n2026-01-02,2,300\n2026-01-03,1,200\n2026-01-04,20,20000\n"
                self.assertEqual(request(base, daily + "/usage/import", "POST", csv_data, HEADERS)[0], 200)
                aggregate_result = request(base, daily + suffix)[2]["recommendations"]
                self.assertEqual([item["id"] for item in aggregate_result], ["usage_spike"])
                self.assertIsNone(aggregate_result[0]["potential_savings"])

            with serve(database) as base:
                for path, status in ((first, "dismissed"), (second, "pending")):
                    items = request(base, path + suffix)[2]["recommendations"]
                    duplicate = next(item for item in items if item["id"] == "duplicate_requests")
                    self.assertEqual(duplicate["review"]["status"], status)
                app_id = int(first.rsplit("/", 1)[1])
                repo = UsageRepository(database)
                self.assertEqual(len(repo.request_logs(app_id)), 18)
                self.assertEqual(request(base, first, "DELETE")[0], 204)
                self.assertEqual(repo.optimization_reviews(app_id), {})
                self.assertEqual(request(base, first + suffix)[0], 404)
                self.assertEqual(request(base, daily + "/dashboard/summary")[2]["days"], 4)


if __name__ == "__main__":
    unittest.main()
