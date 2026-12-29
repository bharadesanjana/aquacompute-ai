import csv
import io
import json
import socket
import threading
import time
import unittest
from contextlib import contextmanager
from pathlib import Path
from tempfile import TemporaryDirectory
from urllib.error import HTTPError
from urllib.request import Request, urlopen

import uvicorn

from .database import UsageRepository
from .main import create_app


class AuthenticatedOrigin(str):
    def __new__(cls, origin, cookie, user_id):
        value = super().__new__(cls, origin)
        value.cookie = cookie
        value.user_id = user_id
        return value


@contextmanager
def serve(path, *, authenticated=True, **app_options):
    app = create_app(UsageRepository(path), **app_options)
    with socket.socket() as listener:
        listener.bind(("127.0.0.1", 0))
        port = listener.getsockname()[1]
        server = uvicorn.Server(uvicorn.Config(app, log_level="critical"))
        worker = threading.Thread(target=server.run, kwargs={"sockets": [listener]}, daemon=True)
        worker.start()
        try:
            deadline = time.monotonic() + 5
            while not server.started and worker.is_alive() and time.monotonic() < deadline:
                time.sleep(0.01)
            if not server.started:
                raise RuntimeError("Test API did not start")
            origin = f"http://127.0.0.1:{port}"
            if authenticated:
                credentials = {"email": "regression@example.test", "password": "Local regression password"}
                headers = {"Content-Type": "application/json"}
                status, response, user = request(origin, "/api/auth/register", "POST",
                    json.dumps({**credentials, "display_name": "Regression test"}).encode(), headers)
                if status == 409:
                    status, response, user = request(origin, "/api/auth/login", "POST",
                        json.dumps(credentials).encode(), headers)
                if status not in (200, 201):
                    raise RuntimeError("Test account could not sign in")
                origin = AuthenticatedOrigin(origin, response["Set-Cookie"].split(";", 1)[0], user["id"])
            yield origin
        finally:
            server.should_exit = True
            worker.join(timeout=5)


def request(base, path, method="GET", data=None, headers=None):
    headers = dict(headers or {})
    if isinstance(base, AuthenticatedOrigin):
        headers.setdefault("Cookie", base.cookie)
    req = Request(base + path, method=method, data=data, headers=headers)
    try:
        result = urlopen(req, timeout=5)
    except HTTPError as error:
        result = error
    with result:
        raw = result.read().decode("utf-8")
        body = json.loads(raw) if raw and result.headers.get_content_type() == "application/json" else raw
        return result.status, result.headers, body


class ApiIntegrationTest(unittest.TestCase):
    def test_registration_import_reports_restart_and_delete(self):
        fields = {"name": "Local assistant", "provider": "OpenAI", "model": "Demo model"}
        headers = {"Content-Type": "application/json"}
        csv_headers = {"Content-Type": "text/csv"}
        with TemporaryDirectory() as directory:
            path = Path(directory) / "usage.sqlite3"
            with serve(path) as base:
                self.assertEqual(request(base, "/health")[2], {"status": "healthy"})
                self.assertEqual(request(base, "/api/applications")[2], [])
                status, _, app = request(base, "/api/applications", "POST", json.dumps(fields).encode(), headers)
                self.assertEqual(status, 201)
                url = f"/api/applications/{app['id']}"
                fields["name"] = "Renamed assistant"
                self.assertEqual(request(base, url, "PUT", json.dumps(fields).encode(), headers)[2]["name"], fields["name"])
                summary_url = url + "/dashboard/summary"
                self.assertIsNone(request(base, summary_url)[2]["energy_kwh"])
                import_url = url + "/usage/import"
                self.assertEqual(request(base, import_url, "POST", b"x")[0], 415)
                self.assertEqual(request(base, import_url, "POST", b"x" * 2_000_001, csv_headers)[0], 413)
                invalid = b"date,requests,tokens\n2026-02-01,8,10\n2026-02-30,5,5\n"
                self.assertEqual(request(base, import_url, "POST", invalid, csv_headers)[0], 422)
                self.assertEqual(request(base, summary_url)[2]["days"], 0)
                valid = b"date,requests,tokens,energy_kwh\n2026-02-02,5,20,\n2026-02-01,7,40,1.25\n"
                for _ in range(2):
                    self.assertEqual(request(base, import_url, "POST", valid, csv_headers)[2]["imported_days"], 2)
                duplicate = b"date,requests,tokens\n2026-02-01,1,2\n2026-02-01,3,4\n"
                self.assertEqual(request(base, import_url, "POST", duplicate, csv_headers)[0], 422)
                replacement = b"date,requests,tokens\n2026-02-02,9,100\n"
                self.assertEqual(request(base, import_url, "POST", replacement, csv_headers)[0], 200)
                status, response, _ = request(base, import_url, "OPTIONS", headers={
                    "Origin": "http://localhost:5173", "Access-Control-Request-Method": "POST",
                    "Access-Control-Request-Headers": "content-type",
                })
                self.assertEqual(status, 200)
                self.assertEqual(response["Access-Control-Allow-Origin"], "http://localhost:5173")
                self.assertEqual(request(base, import_url, "OPTIONS", headers={
                    "Origin": "https://unlisted.example", "Access-Control-Request-Method": "POST",
                })[0], 400)

            with serve(path) as base:
                self.assertEqual(request(base, url)[2], {"id": app["id"], **fields})
                self.assertEqual(request(base, summary_url)[2], {
                    "source": "imported", "days": 2, "first_date": "2026-02-01", "last_date": "2026-02-02",
                    "requests": 16, "tokens": 140, "energy_kwh": 1.25, "energy_days": 1,
                })
                rows = request(base, url + "/dashboard/trends")[2]["rows"]
                self.assertEqual([row["date"] for row in rows], ["2026-02-01", "2026-02-02"])
                self.assertIsNone(rows[1]["energy_kwh"])
                status, response, report = request(base, url + "/reports/usage.csv")
                self.assertEqual(status, 200)
                self.assertIn("attachment", response["Content-Disposition"])
                self.assertEqual(list(csv.DictReader(io.StringIO(report)))[1]["energy_kwh"], "")
                self.assertEqual(request(base, url, "DELETE")[0], 204)
                self.assertEqual(request(base, summary_url)[0], 404)
                self.assertEqual(UsageRepository(path).trends(app["id"]), [])


if __name__ == "__main__":
    unittest.main()
