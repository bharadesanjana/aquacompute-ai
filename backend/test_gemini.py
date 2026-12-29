import json
import unittest
from contextlib import contextmanager, redirect_stdout
from pathlib import Path
from tempfile import TemporaryDirectory
from io import BytesIO, StringIO
from ssl import CERT_REQUIRED, SSLCertVerificationError
from urllib.error import HTTPError, URLError
from unittest.mock import MagicMock, patch

from .database import UsageRepository
from .gemini_diagnostic import main as diagnose_generation
from .gemini_experiments import (
    GeminiConnectTimeout, GeminiFailure, GeminiResponse, GeminiSendTimeout,
    check_gemini_model, google_provider, list_generation_models, provider_failure,
)
from .test_api import request, serve

HEADERS = {"Content-Type": "application/json"}


def create_application(origin, name):
    status, _, app = request(
        origin, "/api/applications", "POST",
        json.dumps({"name": name, "provider": "Google", "model": "gemini-test"}).encode(), HEADERS,
    )
    if status != 201:
        raise AssertionError(app)
    return f"/api/applications/{app['id']}", app["id"]


def execute(origin, url, **options):
    return request(origin, url, "POST", json.dumps(options).encode(), HEADERS)


class GeminiTest(unittest.TestCase):
    def test_mocked_live_comparison_cache_isolation_and_persistence(self):
        calls = []

        @contextmanager
        def provider():
            def generate(model, prompt):
                calls.append((model, prompt))
                return GeminiResponse("mock response", 6, 3, 11, 2)
            yield generate

        with TemporaryDirectory() as directory:
            database = Path(directory) / "gemini.sqlite3"
            with serve(database, gemini_provider=provider) as origin:
                app, app_id = create_application(origin, "Gemini workspace")
                other, _ = create_application(origin, "Separate workspace")
                suffix = "/optimization/gemini-experiments"
                url = app + suffix
                self.assertEqual(request(origin, url)[2]["experiments"], [])
                self.assertEqual(execute(origin, url, model="gemini-test")[0], 422)
                self.assertEqual(execute(origin, url, confirm_live=False)[0], 422)
                self.assertEqual(execute(origin, url, confirm_live=1)[0], 422)
                self.assertEqual(calls, [])

                options = {"confirm_live": True, "model": "gemini-test", "prompt": "local test prompt"}
                status, _, run = execute(origin, url, **options)
                self.assertEqual(status, 201)
                self.assertEqual((run["baseline"]["executions"], run["cached"]["executions"]), (2, 1))
                self.assertEqual((run["baseline"]["total_tokens"], run["cached"]["total_tokens"]), (22, 11))
                self.assertEqual((run["baseline"]["thinking_tokens"], run["cached"]["thinking_tokens"]), (4, 2))
                self.assertEqual(run["cached"]["cache_hits"], 1)
                self.assertTrue(run["responses_match"])
                self.assertIsNone(run["conditional_estimates"])
                self.assertTrue(all(value > 0 for value in run["baseline"]["provider_latency_ms"]))
                self.assertEqual(run["response_previews"]["cached"], ["mock response", "mock response"])

                warm = execute(origin, url, **options, energy={"wh_per_execution": 2, "wh_per_cache_hit": 0.25},
                               water={"cooling_l_per_kwh": 1, "electricity_l_per_kwh": 0})[2]
                self.assertEqual((warm["cache_status"], warm["cached"]["cache_hits"], warm["cached"]["total_tokens"]),
                                 ("warm", 2, 0))
                self.assertEqual(warm["conditional_estimates"]["cached"]["total_water_l"], 0.0005)
                self.assertEqual(set(warm["conditional_estimates"]["assumptions"]), {"energy", "water"})
                self.assertEqual(execute(origin, other + suffix, **options)[2]["cache_status"], "cold")
                self.assertEqual(execute(origin, url, **{**options, "prompt": "different input"})[2]["cache_status"], "cold")
                self.assertEqual(execute(origin, url, **{**options, "model": "gemini-different"})[2]["cache_status"], "cold")
                self.assertEqual(len(calls), 14)

                findings = request(origin, app + "/audit/findings?token_limit=10")[2]
                self.assertEqual(findings["coverage"]["request_rows"], 11)
                self.assertEqual(findings["counts"]["excessive_tokens"], 11)
                self.assertEqual(findings["findings"][0]["evidence"]["requests"][0]["source"], "gemini")
                self.assertEqual(request(origin, app + "/optimization/experiments")[2]["experiments"], [])

            with serve(database, gemini_provider=provider) as origin:
                history = request(origin, url)[2]["experiments"]
                self.assertEqual(len(history), 4)
                self.assertEqual(next(item for item in history if item["id"] == run["id"])["baseline"]["total_tokens"], 22)
                self.assertNotIn("response_previews", history[-1])
                self.assertNotIn(options["prompt"], json.dumps(history))
                self.assertNotIn("mock response", json.dumps(history))
                repo = UsageRepository(database)
                self.assertEqual(len(repo.request_logs(app_id)), 11)
                self.assertEqual(request(origin, app, "DELETE")[0], 204)
                self.assertEqual(repo.request_logs(app_id), [])

    def test_missing_usage_mismatch_and_rate_limit(self):
        calls = 0

        @contextmanager
        def provider():
            def generate(_model, prompt):
                nonlocal calls
                calls += 1
                if prompt == "limit" and calls == 5:
                    raise provider_failure(429)
                return GeminiResponse(f"mock response {calls}", None, 3, None, None)
            yield generate

        with TemporaryDirectory() as directory:
            database = Path(directory) / "gemini.sqlite3"
            with serve(database, gemini_provider=provider) as origin:
                app, app_id = create_application(origin, "Gemini workspace")
                url = app + "/optimization/gemini-experiments"
                run = execute(origin, url, confirm_live=True, prompt="different answers")[2]
                self.assertFalse(run["responses_match"])
                self.assertIsNone(run["baseline"]["total_tokens"])
                self.assertIsNone(run["reductions_percent"]["total_tokens"])
                status, _, error = execute(origin, url, confirm_live=True, prompt="limit")
                self.assertEqual(status, 429)
                self.assertIn("quota", error["detail"])
                self.assertEqual(len(request(origin, url)[2]["experiments"]), 1)
                self.assertEqual(len(UsageRepository(database).request_logs(app_id)), 4)
                audit = request(origin, app + "/audit/findings")[2]
                self.assertEqual(audit["counts"]["excessive_tokens"], 0)

    def test_rest_adapter_uses_verified_tls_and_provider_usage(self):
        transport = MagicMock()
        payload = {
            "candidates": [{"content": {"parts": [
                {"thought": True, "text": "internal"}, {"text": "mock "}, {"text": "response"},
            ]}}],
            "usageMetadata": {
                "promptTokenCount": 6, "candidatesTokenCount": 3, "totalTokenCount": 11, "thoughtsTokenCount": 2,
            },
        }
        transport.open.return_value = BytesIO(json.dumps(payload).encode())
        with patch("backend.gemini_experiments.build_opener", return_value=transport) as build, \
                patch.dict("os.environ", {"GEMINI_API_KEY": "mock-secret"}):
            with google_provider() as generate:
                self.assertEqual(generate("gemini-test", "mock input"), GeminiResponse("mock response", 6, 3, 11, 2))
        tls, redirects = build.call_args.args
        self.assertEqual(tls._context.verify_mode, CERT_REQUIRED)
        self.assertTrue(tls._context.check_hostname)
        self.assertIsNone(redirects.redirect_request(None, None, 302, None, None, "https://example.invalid"))
        request_args = transport.open.call_args
        sent = request_args.args[0]
        self.assertEqual(sent.get_method(), "POST")
        self.assertEqual(sent.full_url, "https://generativelanguage.googleapis.com/v1beta/models/gemini-test:generateContent")
        self.assertEqual(sent.get_header("X-goog-api-key"), "mock-secret")
        self.assertEqual(json.loads(sent.data)["contents"], [{"parts": [{"text": "mock input"}]}])
        self.assertEqual(json.loads(sent.data)["generationConfig"], {"maxOutputTokens": 256})
        self.assertEqual(request_args.kwargs["timeout"], 60)

    def test_model_probe_and_safe_rest_errors(self):
        transport = MagicMock()
        transport.open.return_value = BytesIO(b'{"supportedGenerationMethods":["generateContent"]}')
        with patch("backend.gemini_experiments.build_opener", return_value=transport), \
                patch.dict("os.environ", {"GEMINI_API_KEY": "mock-secret"}):
            self.assertTrue(check_gemini_model())
            sent = transport.open.call_args.args[0]
            self.assertEqual(sent.get_method(), "GET")
            self.assertIsNone(sent.data)
            self.assertNotIn("mock-secret", sent.full_url)
            for error, status, detail in (
                (HTTPError(sent.full_url, 429, "mock-secret", {}, None), 429, "quota"),
                (HTTPError(sent.full_url, 504, "mock-secret", {}, None), 504, "upstream Gemini endpoint"),
                (HTTPError(sent.full_url, 404, "mock-secret", {}, None), 502, "selected model"),
                (URLError(SSLCertVerificationError("mock-secret")), 502, "certificate verification failed"),
                (URLError(GeminiConnectTimeout("mock-secret")), 504, "establishing the HTTPS connection"),
                (URLError(GeminiSendTimeout("mock-secret")), 504, "sending the HTTPS request"),
                (TimeoutError("mock-secret"), 504, "waiting for response headers"),
            ):
                transport.open.side_effect = error
                with self.subTest(status=status, detail=detail), self.assertRaises(GeminiFailure) as failure:
                    check_gemini_model()
                self.assertEqual(failure.exception.status, status)
                self.assertIn(detail, str(failure.exception))
                self.assertNotIn("mock-secret", str(failure.exception))

    def test_body_timeout_is_configurable_and_never_retries(self):
        transport = MagicMock()
        transport.open.return_value.__enter__.return_value.read.side_effect = TimeoutError("mock-secret")
        with (
            patch("backend.gemini_experiments.build_opener", return_value=transport),
            patch.dict("os.environ", {"GEMINI_API_KEY": "mock-secret", "GEMINI_TIMEOUT_SECONDS": "75"}),
            self.assertLogs("uvicorn.error", "WARNING") as logs,
        ):
            with self.assertRaisesRegex(GeminiFailure, r"reading the response body \(socket timeout 75s\)"):
                check_gemini_model()
        self.assertEqual(transport.open.call_count, 1)
        self.assertEqual(transport.open.call_args.kwargs["timeout"], 75)
        self.assertNotIn("mock-secret", " ".join(logs.output))

    def test_unconfigured_backend_returns_safe_error(self):
        with TemporaryDirectory() as directory, patch.dict("os.environ", {"GEMINI_API_KEY": ""}):
            with serve(Path(directory) / "gemini.sqlite3") as origin:
                app, _ = create_application(origin, "Gemini workspace")
                url = app + "/optimization/gemini-experiments"
                self.assertFalse(request(origin, url)[2]["key_configured"])
                status, _, error = execute(origin, url, confirm_live=True)
                self.assertEqual(status, 503)
                self.assertIn("GEMINI_API_KEY", error["detail"])

    def test_timeout_reports_actual_request_number_and_does_not_retry(self):
        for failure_at in (1, 2, 3):
            calls = []

            @contextmanager
            def provider():
                def generate(model, prompt):
                    calls.append(model)
                    if len(calls) == failure_at:
                        raise GeminiFailure(504, "Timed out waiting for response headers.")
                    return GeminiResponse("mock response", 6, 3, 11, 2)
                yield generate

            with self.subTest(request=failure_at), TemporaryDirectory() as directory:
                database = Path(directory) / "gemini.sqlite3"
                with serve(database, gemini_provider=provider) as origin:
                    app, app_id = create_application(origin, "Gemini test")
                    url = app + "/optimization/gemini-experiments"
                    status, _, error = execute(origin, url, confirm_live=True)
                    self.assertEqual(status, 504)
                    phase = "cached phase" if failure_at == 3 else "baseline"
                    self.assertIn(f"Provider request {failure_at} ({phase})", error["detail"])
                    self.assertEqual(len(calls), failure_at)
                    self.assertEqual(len(UsageRepository(database).request_logs(app_id)), failure_at - 1)
                    self.assertEqual(request(origin, url)[2]["experiments"], [])

    def test_list_models_only_uses_get_and_handles_pagination(self):
        opener = MagicMock()
        opener.open.side_effect = [
            BytesIO(b'{"models":[{"name":"models/gemini-3.8-flash","supportedGenerationMethods":["generateContent"]}],"nextPageToken":"next+page"}'),
            BytesIO(b'{"models":[{"name":"models/gemini-embedding","supportedGenerationMethods":["embedContent"]}]}'),
        ]
        with (
            patch("backend.gemini_experiments.build_opener", return_value=opener),
            patch.dict("os.environ", {"GEMINI_API_KEY": "mock-secret"}),
        ):
            self.assertEqual(list_generation_models(), ["gemini-3.8-flash"])
        first, second = (call.args[0] for call in opener.open.call_args_list)
        self.assertEqual(first.get_method(), "GET")
        self.assertEqual(second.get_method(), "GET")
        self.assertTrue(second.full_url.endswith("/models?pageToken=next%2Bpage"))
        self.assertNotIn("mock-secret", second.full_url)

    def test_diagnostic_posts_once_and_only_discloses_allowlisted_provider_details(self):
        opener = MagicMock()
        error = {
            "error": {
                "status": "UNAVAILABLE", "message": "mock-secret raw upstream message",
                "details": [
                    {"@type": "type.googleapis.com/google.rpc.ErrorInfo", "reason": "SERVICE_DISABLED",
                     "metadata": {"key": "mock-secret"}},
                    {"@type": "type.googleapis.com/google.rpc.ErrorInfo", "reason": "MOCK_SECRET"},
                ],
            },
        }
        opener.open.side_effect = HTTPError("https://example.invalid", 503, "raw", {}, BytesIO(json.dumps(error).encode()))
        output = StringIO()
        with (
            patch("backend.gemini_experiments.build_opener", return_value=opener),
            patch.dict("os.environ", {"GEMINI_API_KEY": "mock-secret"}),
            self.assertLogs("uvicorn.error", "WARNING") as logs,
            redirect_stdout(output),
        ):
            self.assertEqual(diagnose_generation(["--model", "gemini-3.8-flash", "--confirm-live"]), 1)
        opener.open.assert_called_once()
        self.assertEqual(opener.open.call_args.args[0].get_method(), "POST")
        for text in (output.getvalue(), " ".join(logs.output)):
            self.assertIn("UNAVAILABLE, SERVICE_DISABLED", text)
            self.assertNotIn("mock-secret", text)
            self.assertNotIn("MOCK_SECRET", text)


if __name__ == "__main__":
    unittest.main()
