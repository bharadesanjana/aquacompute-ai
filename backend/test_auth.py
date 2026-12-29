import hashlib
import json
import unittest
from pathlib import Path
from tempfile import TemporaryDirectory
from unittest.mock import patch

from .auth import AuthRepository
from .database import UsageRepository
from .test_api import request, serve

APP = {"name": "Private assistant", "provider": "Other", "model": "local"}
PASSWORD = "This is a long test password."


def api(base, path, method="GET", payload=None, *, cookie=None, origin=None, csv=None):
    headers = {}
    if cookie:
        headers["Cookie"] = cookie
    if origin:
        headers["Origin"] = origin
    body = None
    if payload is not None:
        headers["Content-Type"] = "application/json"
        body = json.dumps(payload).encode()
    if csv is not None:
        headers["Content-Type"] = "text/csv"
        body = csv
    return request(base, path, method, body, headers)


def register(base, email):
    status, headers, user = api(base, "/api/auth/register", "POST", {
        "email": email, "display_name": "Test account", "password": PASSWORD,
    })
    return status, headers, user


def cookie(headers):
    return headers["Set-Cookie"].split(";", 1)[0]


class AuthenticationTest(unittest.TestCase):
    def test_registration_login_session_rotation_profile_expiry_and_logout(self):
        with TemporaryDirectory() as directory:
            database = Path(directory) / "auth.sqlite3"
            repo = UsageRepository(database)
            with serve(database, authenticated=False) as base:
                self.assertEqual(api(base, "/api/auth/me")[0], 401)
                self.assertEqual(api(base, "/api/applications")[0], 401)
                invalid = "bad-pass"
                status, _, error = api(base, "/api/auth/register", "POST", {
                    "email": "invalid", "display_name": "", "password": invalid,
                })
                self.assertEqual(status, 422)
                self.assertNotIn(invalid, json.dumps(error))
                status, headers, user = register(base, " Test@Example.test ")
                self.assertEqual(status, 201)
                self.assertEqual(user["email"], "test@example.test")
                self.assertNotIn("password", json.dumps(user))
                self.assertIn("HttpOnly", headers["Set-Cookie"])
                self.assertIn("SameSite=strict", headers["Set-Cookie"])
                self.assertIn("Max-Age=604800", headers["Set-Cookie"])
                self.assertEqual(headers["Cache-Control"], "no-store")
                first_cookie = cookie(headers)
                user_row = AuthRepository(repo).get_user(user["email"])
                self.assertNotEqual(user_row["password_hash"], PASSWORD)
                self.assertTrue(user_row["password_hash"].startswith("scrypt-32768-8-3$"))
                token = first_cookie.split("=", 1)[1]
                with repo.transaction() as db:
                    self.assertEqual(db.execute("SELECT token_hash FROM sessions").fetchone()[0],
                                     hashlib.sha256(token.encode()).hexdigest())
                self.assertEqual(register(base, "test@example.test")[0], 409)
                wrong = api(base, "/api/auth/login", "POST",
                            {"email": user["email"], "password": "A different password."})
                absent = api(base, "/api/auth/login", "POST",
                             {"email": "absent@example.test", "password": "A different password."})
                self.assertEqual((wrong[0], wrong[2]), (absent[0], absent[2]))
                self.assertEqual(wrong[0], 401)
                self.assertEqual(api(base, "/api/auth/me", "PUT", {"display_name": "Injected"},
                                     cookie=first_cookie, origin="http://evil.example")[0], 403)
                status, _, updated = api(base, "/api/auth/me", "PUT", {"display_name": "Updated"},
                                         cookie=first_cookie, origin="http://localhost:5173")
                self.assertEqual((status, updated["display_name"]), (200, "Updated"))
                status, second_headers, _ = api(base, "/api/auth/login", "POST",
                    {"email": user["email"], "password": PASSWORD}, cookie=first_cookie)
                self.assertEqual(status, 200)
                second_cookie = cookie(second_headers)
                self.assertNotEqual(first_cookie, second_cookie)
                self.assertEqual(api(base, "/api/auth/me", cookie=first_cookie)[0], 401)

            with serve(database, authenticated=False) as base:
                self.assertEqual(api(base, "/api/auth/me", cookie=second_cookie)[2]["display_name"], "Updated")
                status, headers, _ = api(base, "/api/auth/logout", "POST", cookie=second_cookie)
                self.assertEqual(status, 200)
                self.assertIn("Max-Age=0", headers["Set-Cookie"])
                self.assertEqual(api(base, "/api/auth/me", cookie=second_cookie)[0], 401)
                with patch.dict("os.environ", {"AQUA_SECURE_COOKIES": "1"}):
                    status, secure_headers, _ = api(base, "/api/auth/login", "POST",
                        {"email": user["email"], "password": PASSWORD})
                self.assertEqual(status, 200)
                self.assertIn("Secure", secure_headers["Set-Cookie"])
                secure = cookie(secure_headers)
                with repo.transaction() as db:
                    db.execute("UPDATE sessions SET expires_at = 0")
                self.assertEqual(api(base, "/api/auth/me", cookie=secure)[0], 401)

    def test_other_account_cannot_access_any_application_route(self):
        with TemporaryDirectory() as directory, serve(Path(directory) / "auth.sqlite3", authenticated=False) as base:
            _, owner_headers, _ = register(base, "owner@example.test")
            _, other_headers, _ = register(base, "other@example.test")
            owner = cookie(owner_headers)
            other = cookie(other_headers)
            status, _, app = api(base, "/api/applications", "POST", APP, cookie=owner)
            self.assertEqual(status, 201)
            root = f"/api/applications/{app['id']}"
            daily = b"date,requests,tokens,energy_kwh\n2026-01-01,1,10,9.8\n"
            self.assertEqual(api(base, root + "/usage/import", "POST", csv=daily, cookie=owner)[0], 200)
            self.assertEqual(api(base, root + "/optimization/experiments", "POST", {}, cookie=owner)[0], 201)
            self.assertEqual(api(base, "/api/applications", cookie=other)[2], [])
            self.assertEqual(api(base, "/api/applications", cookie=owner)[2], [app])
            for child in ("", "/dashboard/summary", "/dashboard/trends", "/reports/usage.csv", "/audit/findings",
                          "/optimization/recommendations", "/optimization/experiments", "/optimization/gemini-experiments"):
                with self.subTest(path=child):
                    self.assertEqual(api(base, root + child, cookie=owner)[0], 200)
                    self.assertEqual(api(base, root + child, cookie=other)[0], 404)
                    self.assertEqual(api(base, root + child)[0], 401)
            for child, method, data, contents in (
                ("", "PUT", APP, None), ("", "DELETE", None, None),
                ("/usage/import", "POST", None, daily), ("/telemetry/import", "POST", None, b"request_id\n"),
                ("/optimization/recommendations/duplicate_requests/status", "PUT", {"status": "accepted"}, None),
                ("/optimization/experiments", "POST", {}, None),
                ("/optimization/gemini-experiments", "POST", {"confirm_live": True}, None),
                ("/sustainability/analysis", "POST", {}, None),
            ):
                with self.subTest(path=child, method=method):
                    self.assertEqual(api(base, root + child, method, data, cookie=other, csv=contents)[0], 404)
                    self.assertEqual(api(base, root + child, method, data, csv=contents)[0], 401)
            self.assertEqual(api(base, root + "/dashboard/summary", cookie=owner)[2]["energy_kwh"], 9.8)
            self.assertEqual(len(api(base, root + "/optimization/experiments", cookie=owner)[2]["experiments"]), 1)

    def test_legacy_data_is_private_until_explicitly_assigned_and_ids_never_reused(self):
        with TemporaryDirectory() as directory:
            database = Path(directory) / "legacy.sqlite3"
            repo = UsageRepository(database)
            with repo.transaction() as db:
                db.executescript("""
                    CREATE TABLE applications(id INTEGER PRIMARY KEY, name TEXT, provider TEXT, model TEXT);
                    CREATE TABLE daily_usage(
                        application_id INTEGER REFERENCES applications(id) ON DELETE CASCADE,
                        date DATE, requests BIGINT, tokens BIGINT, energy_kwh DOUBLE PRECISION,
                        PRIMARY KEY (application_id, date)
                    );
                    INSERT INTO applications VALUES (25, 'Legacy', 'Other', 'local');
                    INSERT INTO daily_usage VALUES(25, '2026-01-01', 1, 10, 9.8);
                """)
            with serve(database, authenticated=False) as base:
                _, owner_headers, owner = register(base, "verified@example.test")
                _, other_headers, other = register(base, "separate@example.test")
                first, second = cookie(owner_headers), cookie(other_headers)
                root = "/api/applications/25"
                self.assertEqual(api(base, root, cookie=first)[0], 404)
                self.assertEqual(repo.unowned_applications(), [{"id": 25, "name": "Legacy"}])
                self.assertTrue(repo.assign_legacy_application(25, owner["id"]))
                self.assertFalse(repo.assign_legacy_application(25, other["id"]))
                self.assertEqual(api(base, root + "/dashboard/summary", cookie=first)[2]["energy_kwh"], 9.8)
                self.assertEqual(api(base, root + "/dashboard/summary", cookie=second)[0], 404)
                self.assertEqual(api(base, root, "DELETE", cookie=first)[0], 204)
                status, _, new = api(base, "/api/applications", "POST", APP, cookie=second)
                self.assertEqual(status, 201)
                self.assertGreater(new["id"], 25)


if __name__ == "__main__":
    unittest.main()
