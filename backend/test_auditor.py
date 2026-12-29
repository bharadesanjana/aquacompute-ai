import csv
import io
import json
import unittest
from pathlib import Path
from tempfile import TemporaryDirectory

from .auditor import AuditThresholds, run_audit
from .database import UsageRepository
from .request_csv import OPTIONAL, REQUIRED, parse_request_csv
from .test_api import request, serve

SYNTHETIC = Path(__file__).resolve().parents[1] / "public" / "demo" / "synthetic-request-logs.csv"
HEADERS = {"Content-Type": "text/csv"}


def audit(logs, daily=(), **thresholds):
    names = (
        "request_id", "timestamp", "model", "input_tokens", "output_tokens",
        "fingerprint", "execution_id", "parent_request_id", "latency_ms", "energy_kwh",
    )
    rows = sorted((dict(zip(names, row)) for row in logs), key=lambda row: (row["timestamp"], row["request_id"]))
    return run_audit(rows, daily, AuditThresholds(**thresholds))


def encoded(rows, headers):
    output = io.StringIO(newline="")
    writer = csv.writer(output)
    writer.writerow(headers)
    writer.writerows(rows)
    return output.getvalue().encode()


class DetectionTest(unittest.TestCase):
    def test_synthetic_logs_cover_each_rule(self):
        result = audit(parse_request_csv(SYNTHETIC.read_bytes()))
        self.assertEqual(result["counts"], {
            "duplicate_requests": 3, "excessive_tokens": 1, "repeated_model_calls": 1,
            "potential_agent_loop": 1, "usage_spike": 2,
        })
        self.assertEqual(result["coverage"]["spike_source"], "observed_request_logs")
        loop = next(finding for finding in result["findings"] if finding["rule"] == "potential_agent_loop")
        self.assertEqual(loop["classification"], "suspected_inefficiency")
        self.assertEqual(loop["severity"], "high")
        self.assertEqual(loop["evidence"]["repetitions"], 3)
        self.assertEqual([row["request_id"] for row in loop["evidence"]["requests"]], ["demo-4-0", "demo-4-1", "demo-4-2"])
        self.assertTrue(loop["reason"] and loop["recommendation"])
        self.assertTrue(all(finding["classification"] == "confirmed_observation"
                            for finding in result["findings"] if finding is not loop))

    def test_thresholds_and_disconnected_siblings(self):
        rows = parse_request_csv(SYNTHETIC.read_bytes())
        result = audit(rows, duplicate_window_seconds=1, token_limit=13000,
                       repeated_call_count=5, loop_repetitions=5, spike_multiplier=100)
        self.assertTrue(all(count == 0 for count in result["counts"].values()))
        disconnected = [row[:7] + ("demo-4-0",) + row[8:] if row[0] in {"demo-4-2", "demo-4-3"} else row
                        for row in rows]
        result = audit(disconnected)
        self.assertEqual(result["counts"]["potential_agent_loop"], 0)
        self.assertEqual(result["counts"]["repeated_model_calls"], 1)

    def test_daily_totals_only_detect_daily_spikes(self):
        daily = [{"date": f"2026-01-0{i}", "requests": count, "tokens": count * 1000}
                 for i, count in enumerate([2, 2, 2, 20], 1)]
        result = audit([], daily)
        self.assertEqual(result["coverage"], {
            "request_rows": 0, "daily_rows": 4, "spike_days": 4, "spike_source": "imported_daily_totals",
        })
        self.assertEqual(result["counts"]["usage_spike"], 2)
        self.assertTrue(all(finding["scope"] == "daily_aggregate" for finding in result["findings"]))
        with_logs = audit(parse_request_csv(SYNTHETIC.read_bytes()), daily)
        self.assertEqual(with_logs["coverage"]["spike_source"], "imported_daily_totals")
        self.assertEqual(with_logs["counts"]["usage_spike"], 2)

    def test_request_csv_rejects_invalid_or_sensitive_columns(self):
        valid = ("request-1", "2026-01-01T16:00:00+08:00", "model", "0", "12", "a" * 64, "0")
        parsed = parse_request_csv(encoded([valid], REQUIRED))
        self.assertEqual(parsed[0][1], "2026-01-01T08:00:00.000000+00:00")
        self.assertEqual(parsed[0][6:10], (None, None, 0.0, None))
        for row, headers in [
            (valid[:1] + ("2026-01-01T08:00:00",) + valid[2:], REQUIRED),
            (valid[:1] + ("2026-01-01T08:00:00+08:99",) + valid[2:], REQUIRED),
            (valid[:3] + ("-1",) + valid[4:], REQUIRED),
            (valid[:5] + ("raw prompt",) + valid[6:], REQUIRED),
            (valid + ("api-key",), REQUIRED + ("api_key",)),
            (valid + ("private text",), REQUIRED + ("prompt",)),
            (valid + ("run", "request-1", ""), REQUIRED + OPTIONAL),
        ]:
            with self.subTest(headers=headers, row=row):
                with self.assertRaises(ValueError):
                    parse_request_csv(encoded([row], headers))
        with self.assertRaisesRegex(ValueError, "duplicate request_id"):
            parse_request_csv(encoded([valid, valid], REQUIRED))


class AuditApiTest(unittest.TestCase):
    def test_import_audit_restarts_and_preserves_daily_usage(self):
        fields = {"name": "Audit test", "provider": "Other", "model": "example-model"}
        with TemporaryDirectory() as directory:
            path = Path(directory) / "audit.sqlite3"
            previous = UsageRepository(path)
            # Seed the pre-Phase-5 tables and records before startup.
            with previous.transaction() as db:
                db.executescript("""
                    CREATE TABLE applications (id INTEGER PRIMARY KEY, name TEXT, provider TEXT, model TEXT);
                    CREATE TABLE daily_usage (
                        application_id INTEGER REFERENCES applications(id) ON DELETE CASCADE,
                        date DATE, requests BIGINT, tokens BIGINT, energy_kwh DOUBLE PRECISION,
                        PRIMARY KEY (application_id, date)
                    );
                    INSERT INTO applications VALUES (1, 'Existing app', 'Other', 'model');
                    INSERT INTO daily_usage VALUES (1, '2026-01-01', 40, 1200, 9.8);
                """)
            with serve(path) as base:
                self.assertTrue(previous.assign_legacy_application(1, base.user_id))
                status, _, app = request(base, "/api/applications", "POST", json.dumps(fields).encode(),
                                         {"Content-Type": "application/json"})
                self.assertEqual(status, 201)
                root = f"/api/applications/{app['id']}"
                findings = root + "/audit/findings"
                upload = root + "/telemetry/import"
                self.assertEqual(request(base, findings)[2]["findings"], [])
                self.assertEqual(request(base, findings + "?spike_multiplier=1")[0], 422)
                invalid = SYNTHETIC.read_bytes().replace(b"demo-4-11,", b"demo-4-10,")
                self.assertEqual(request(base, upload, "POST", invalid, HEADERS)[0], 422)
                self.assertEqual(request(base, findings)[2]["coverage"]["request_rows"], 0)
                for _ in range(2):
                    self.assertEqual(request(base, upload, "POST", SYNTHETIC.read_bytes(), HEADERS)[2], {
                        "imported_requests": 18, "source": "imported",
                    })
                self.assertEqual(request(base, findings + "?token_limit=13000")[2]["counts"]["excessive_tokens"], 0)
                self.assertEqual(request(base, "/api/applications/1/audit/findings")[2]["coverage"]["request_rows"], 0)
                self.assertEqual(request(base, "/api/applications/999/audit/findings")[0], 404)
            with serve(path) as base:
                result = request(base, findings)[2]
                self.assertEqual(result["coverage"]["request_rows"], 18)
                self.assertEqual(result["counts"]["potential_agent_loop"], 1)
                self.assertEqual(request(base, root + "/dashboard/summary")[2]["days"], 0)
                self.assertEqual(request(base, "/api/applications/1/dashboard/summary")[2]["energy_kwh"], 9.8)
                self.assertEqual(request(base, root, "DELETE")[0], 204)
                self.assertEqual(previous.request_logs(app["id"]), [])


if __name__ == "__main__":
    unittest.main()
