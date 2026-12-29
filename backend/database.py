import os
import sqlite3
import json
from contextlib import contextmanager
from pathlib import Path


class UsageRepository:
    def __init__(self, path):
        self.path = Path(path)

    @contextmanager
    def transaction(self):
        connection = sqlite3.connect(self.path)
        connection.row_factory = sqlite3.Row
        try:
            connection.execute("PRAGMA foreign_keys = ON")
            with connection:
                yield connection
        finally:
            connection.close()

    def initialize(self):
        self.path.parent.mkdir(parents=True, exist_ok=True)
        with self.transaction() as db:
            db.executescript("""
                BEGIN IMMEDIATE;
                CREATE TABLE IF NOT EXISTS users (
                    id INTEGER PRIMARY KEY AUTOINCREMENT,
                    email TEXT NOT NULL UNIQUE,
                    display_name TEXT NOT NULL,
                    password_hash TEXT NOT NULL,
                    created_at TEXT NOT NULL
                );
                CREATE TABLE IF NOT EXISTS sessions (
                    token_hash TEXT PRIMARY KEY,
                    user_id INTEGER NOT NULL REFERENCES users(id) ON DELETE CASCADE,
                    expires_at INTEGER NOT NULL
                );
                CREATE INDEX IF NOT EXISTS session_expiry ON sessions (expires_at);
                CREATE TABLE IF NOT EXISTS applications (
                    id INTEGER PRIMARY KEY AUTOINCREMENT,
                    name TEXT NOT NULL,
                    provider TEXT NOT NULL,
                    model TEXT NOT NULL,
                    owner_id INTEGER REFERENCES users(id)
                );
                CREATE TABLE IF NOT EXISTS application_id_sequence (
                    singleton INTEGER PRIMARY KEY CHECK (singleton = 1),
                    last_id INTEGER NOT NULL
                );
                INSERT OR IGNORE INTO application_id_sequence (singleton, last_id)
                SELECT 1, MAX(COALESCE((SELECT MAX(id) FROM applications), 0),
                              COALESCE((SELECT seq FROM sqlite_sequence WHERE name = 'applications'), 0));
                CREATE TABLE IF NOT EXISTS daily_usage (
                    application_id INTEGER NOT NULL REFERENCES applications(id) ON DELETE CASCADE,
                    date DATE NOT NULL,
                    requests BIGINT NOT NULL CHECK (requests >= 0),
                    tokens BIGINT NOT NULL CHECK (tokens >= 0),
                    energy_kwh DOUBLE PRECISION CHECK (energy_kwh >= 0),
                    PRIMARY KEY (application_id, date)
                );
                CREATE TABLE IF NOT EXISTS request_telemetry (
                    application_id INTEGER NOT NULL REFERENCES applications(id) ON DELETE CASCADE,
                    request_id TEXT NOT NULL,
                    timestamp TEXT NOT NULL,
                    model TEXT NOT NULL,
                    input_tokens BIGINT NOT NULL CHECK (input_tokens >= 0),
                    output_tokens BIGINT NOT NULL CHECK (output_tokens >= 0),
                    fingerprint TEXT NOT NULL,
                    execution_id TEXT,
                    parent_request_id TEXT,
                    latency_ms DOUBLE PRECISION NOT NULL CHECK (latency_ms >= 0),
                    energy_kwh DOUBLE PRECISION CHECK (energy_kwh >= 0),
                    PRIMARY KEY (application_id, request_id)
                );
                CREATE INDEX IF NOT EXISTS request_telemetry_app_time
                    ON request_telemetry (application_id, timestamp, request_id);
                CREATE TABLE IF NOT EXISTS optimization_reviews (
                    application_id INTEGER NOT NULL REFERENCES applications(id) ON DELETE CASCADE,
                    rule TEXT NOT NULL,
                    status TEXT NOT NULL CHECK (status IN ('reviewed', 'accepted', 'dismissed')),
                    updated_at TEXT NOT NULL,
                    PRIMARY KEY (application_id, rule)
                );
                CREATE TABLE IF NOT EXISTS optimization_experiments (
                    id INTEGER PRIMARY KEY AUTOINCREMENT,
                    application_id INTEGER NOT NULL REFERENCES applications(id) ON DELETE CASCADE,
                    created_at TEXT NOT NULL,
                    result_json TEXT NOT NULL
                );
                CREATE INDEX IF NOT EXISTS experiments_application_id
                    ON optimization_experiments (application_id, id);
                CREATE TABLE IF NOT EXISTS gemini_request_telemetry (
                    application_id INTEGER NOT NULL REFERENCES applications(id) ON DELETE CASCADE,
                    request_id TEXT NOT NULL,
                    timestamp TEXT NOT NULL,
                    model TEXT NOT NULL,
                    input_tokens BIGINT,
                    output_tokens BIGINT,
                    total_tokens BIGINT,
                    fingerprint TEXT NOT NULL,
                    execution_id TEXT NOT NULL,
                    latency_ms DOUBLE PRECISION NOT NULL CHECK (latency_ms >= 0),
                    PRIMARY KEY (application_id, request_id)
                );
                CREATE INDEX IF NOT EXISTS gemini_telemetry_app_time
                    ON gemini_request_telemetry (application_id, timestamp);
            """)
            if "owner_id" not in {row["name"] for row in db.execute("PRAGMA table_info(applications)")}:
                db.execute("ALTER TABLE applications ADD COLUMN owner_id INTEGER REFERENCES users(id)")
            db.execute("CREATE INDEX IF NOT EXISTS applications_owner ON applications (owner_id, id)")

    def list_applications(self, owner_id):
        with self.transaction() as db:
            return [dict(row) for row in db.execute(
                "SELECT id, name, provider, model FROM applications WHERE owner_id = ? ORDER BY id", (owner_id,),
            )]

    def get_application(self, app_id, owner_id):
        with self.transaction() as db:
            row = db.execute(
                "SELECT id, name, provider, model FROM applications WHERE id = ? AND owner_id = ?", (app_id, owner_id),
            ).fetchone()
            return dict(row) if row else None

    def application_exists(self, app_id):
        with self.transaction() as db:
            return db.execute("SELECT 1 FROM applications WHERE id = ?", (app_id,)).fetchone() is not None

    def create_application(self, application, owner_id):
        with self.transaction() as db:
            app_id = db.execute(
                "UPDATE application_id_sequence SET last_id = last_id + 1 WHERE singleton = 1 RETURNING last_id"
            ).fetchone()["last_id"]
            row = db.execute(
                """INSERT INTO applications (id, name, provider, model, owner_id)
                   VALUES (:id, :name, :provider, :model, :owner_id) RETURNING id, name, provider, model""",
                {**application, "id": app_id, "owner_id": owner_id},
            ).fetchone()
            return dict(row)

    def update_application(self, app_id, application, owner_id):
        with self.transaction() as db:
            row = db.execute(
                """UPDATE applications SET name = :name, provider = :provider, model = :model
                   WHERE id = :id AND owner_id = :owner_id RETURNING id, name, provider, model""",
                {**application, "id": app_id, "owner_id": owner_id},
            ).fetchone()
            return dict(row) if row else None

    def delete_application(self, app_id, owner_id):
        with self.transaction() as db:
            return db.execute("DELETE FROM applications WHERE id = ? AND owner_id = ?", (app_id, owner_id)).rowcount == 1

    def unowned_applications(self):
        with self.transaction() as db:
            return [dict(row) for row in db.execute(
                "SELECT id, name FROM applications WHERE owner_id IS NULL ORDER BY id"
            )]

    def assign_legacy_application(self, app_id, owner_id):
        with self.transaction() as db:
            return db.execute(
                "UPDATE applications SET owner_id = ? WHERE id = ? AND owner_id IS NULL", (owner_id, app_id),
            ).rowcount == 1

    def import_usage(self, app_id, rows):
        with self.transaction() as db:
            db.executemany(
                """
                INSERT INTO daily_usage (application_id, date, requests, tokens, energy_kwh)
                VALUES (?, ?, ?, ?, ?)
                ON CONFLICT (application_id, date) DO UPDATE
                SET requests = excluded.requests, tokens = excluded.tokens, energy_kwh = excluded.energy_kwh
                """,
                [(app_id, *row) for row in rows],
            )

    def trends(self, app_id):
        with self.transaction() as db:
            rows = db.execute(
                "SELECT date, requests, tokens, energy_kwh FROM daily_usage WHERE application_id = ? ORDER BY date",
                (app_id,),
            )
            return [dict(row) for row in rows]

    def import_requests(self, app_id, rows):
        with self.transaction() as db:
            db.executemany("""
                INSERT INTO request_telemetry (
                    application_id, request_id, timestamp, model, input_tokens, output_tokens,
                    fingerprint, execution_id, parent_request_id, latency_ms, energy_kwh
                ) VALUES (?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?)
                ON CONFLICT (application_id, request_id) DO UPDATE SET
                    timestamp = excluded.timestamp, model = excluded.model,
                    input_tokens = excluded.input_tokens, output_tokens = excluded.output_tokens,
                    fingerprint = excluded.fingerprint, execution_id = excluded.execution_id,
                    parent_request_id = excluded.parent_request_id, latency_ms = excluded.latency_ms,
                    energy_kwh = excluded.energy_kwh
                """, ((app_id, *row) for row in rows))

    def request_logs(self, app_id):
        with self.transaction() as db:
            rows = db.execute("""
                SELECT application_id, request_id, timestamp, model, input_tokens, output_tokens,
                       input_tokens + output_tokens AS total_tokens, fingerprint, execution_id,
                       parent_request_id, latency_ms, energy_kwh, 'imported' AS source
                FROM request_telemetry WHERE application_id = ?
                UNION ALL
                SELECT application_id, request_id, timestamp, model, input_tokens, output_tokens,
                       total_tokens, fingerprint, execution_id, NULL, latency_ms, NULL, 'gemini'
                FROM gemini_request_telemetry WHERE application_id = ?
                ORDER BY timestamp, request_id, source
                """, (app_id, app_id))
            return [dict(row) for row in rows]

    def record_gemini_request(self, app_id, telemetry):
        with self.transaction() as db:
            row = db.execute("""
                INSERT INTO gemini_request_telemetry (
                    application_id, request_id, timestamp, model, input_tokens, output_tokens,
                    total_tokens, fingerprint, execution_id, latency_ms
                )
                SELECT id, :request_id, :timestamp, :model, :input_tokens, :output_tokens,
                       :total_tokens, :fingerprint, :execution_id, :latency_ms
                FROM applications WHERE id = :application_id
                RETURNING request_id
            """, {**telemetry, "application_id": app_id}).fetchone()
            return row is not None

    def optimization_reviews(self, app_id):
        with self.transaction() as db:
            return {
                row["rule"]: {"status": row["status"], "updated_at": row["updated_at"]}
                for row in db.execute(
                    "SELECT rule, status, updated_at FROM optimization_reviews WHERE application_id = ?",
                    (app_id,),
                )
            }

    def save_optimization_review(self, app_id, rule, status, updated_at):
        with self.transaction() as db:
            row = db.execute("""
                INSERT INTO optimization_reviews (application_id, rule, status, updated_at)
                SELECT id, ?, ?, ? FROM applications WHERE id = ?
                ON CONFLICT (application_id, rule) DO UPDATE
                    SET status = excluded.status, updated_at = excluded.updated_at
                RETURNING rule, status, updated_at
            """, (rule, status, updated_at, app_id)).fetchone()
            return dict(row) if row else None

    def summary(self, app_id):
        with self.transaction() as db:
            row = db.execute("""
                SELECT COUNT(*) AS days, MIN(date) AS first_date, MAX(date) AS last_date,
                       COALESCE(SUM(requests), 0) AS requests, COALESCE(SUM(tokens), 0) AS tokens,
                       SUM(energy_kwh) AS energy_kwh, COUNT(energy_kwh) AS energy_days
                FROM daily_usage WHERE application_id = ?
            """, (app_id,)).fetchone()
            return dict(row)


    @staticmethod
    def experiment_record(row):
        return {
            "id": row["id"], "application_id": row["application_id"], "created_at": row["created_at"],
            **json.loads(row["result_json"]),
        }

    def store_experiment(self, app_id, created_at, result):
        with self.transaction() as db:
            row = db.execute("""
                INSERT INTO optimization_experiments (application_id, created_at, result_json)
                SELECT id, ?, ? FROM applications WHERE id = ?
                RETURNING *
            """, (created_at, json.dumps(result, allow_nan=False), app_id)).fetchone()
            return self.experiment_record(row) if row else None

    def experiments(self, app_id, kind="synthetic"):
        with self.transaction() as db:
            rows = db.execute("""
                SELECT * FROM optimization_experiments WHERE application_id = ?
                    AND json_extract(result_json, '$.kind') = ?
                ORDER BY id DESC LIMIT 20
            """, (app_id, kind))
            return [self.experiment_record(row) for row in rows]


def local_repository():
    default = Path(__file__).resolve().parent / "data" / "aquacompute.sqlite3"
    configured = os.environ.get("AQUA_DB_PATH", "").strip()
    return UsageRepository(Path(configured).expanduser() if configured else default)
