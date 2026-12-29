import csv
import io
import re
from datetime import datetime, timezone

REQUIRED = ("request_id", "timestamp", "model", "input_tokens", "output_tokens", "fingerprint", "latency_ms")
OPTIONAL = ("execution_id", "parent_request_id", "energy_kwh")


def identifier(value, name, optional=False):
    if optional and not value:
        return None
    if not re.fullmatch(r"[A-Za-z0-9][A-Za-z0-9_./:@-]{0,119}", value):
        raise ValueError(f"{name} must be a compact identifier (up to 120 characters)")
    return value


def timestamp(value):
    if not re.fullmatch(r"\d{4}-\d{2}-\d{2}T\d{2}:\d{2}:\d{2}(?:\.\d{1,6})?(?:Z|[+-](?:[01]\d|2[0-3]):[0-5]\d)", value):
        raise ValueError("timestamp must be ISO 8601 with a UTC offset or Z")
    try:
        return datetime.fromisoformat(value).astimezone(timezone.utc).isoformat(timespec="microseconds")
    except (ValueError, OverflowError) as error:
        raise ValueError("timestamp is outside the supported calendar or offset range") from error


def tokens(value, name):
    if not re.fullmatch(r"[0-9]{1,9}", value):
        raise ValueError(f"{name} must be an integer from 0 to 999999999")
    return int(value)


def decimal(value, name):
    if not re.fullmatch(r"[0-9]{1,12}(?:\.[0-9]{1,12})?", value):
        raise ValueError(f"{name} must be a non-negative decimal")
    return float(value)


def parse_request_csv(content):
    try:
        reader = csv.reader(io.StringIO(content.decode("utf-8-sig"), newline=""), strict=True)
    except UnicodeDecodeError as error:
        raise ValueError("Upload a UTF-8 CSV file.") from error
    seen = set()
    parsed = []
    try:
        columns = [value.strip().lower() for value in next(reader, [])]
        if len(columns) != len(set(columns)) or not set(REQUIRED) <= set(columns) <= set(REQUIRED + OPTIONAL):
            raise ValueError("Use the request telemetry template columns. Raw prompts, credentials and extra columns are not accepted.")
        for row in reader:
            if not row:
                continue
            try:
                if len(row) != len(columns):
                    raise ValueError("wrong number of columns")
                fields = dict(zip(columns, (value.strip() for value in row)))
                request_id = identifier(fields["request_id"], "request_id")
                parent = identifier(fields.get("parent_request_id", ""), "parent_request_id", optional=True)
                if request_id in seen:
                    raise ValueError("duplicate request_id in this file")
                if request_id == parent:
                    raise ValueError("parent_request_id must differ from request_id")
                fingerprint = fields["fingerprint"].lower()
                if not re.fullmatch(r"[a-f0-9]{64}", fingerprint):
                    raise ValueError("fingerprint must be a 64-character SHA-256 hex digest")
                energy = fields.get("energy_kwh", "")
                parsed.append((
                    request_id, timestamp(fields["timestamp"]), identifier(fields["model"], "model"),
                    tokens(fields["input_tokens"], "input_tokens"), tokens(fields["output_tokens"], "output_tokens"),
                    fingerprint, identifier(fields.get("execution_id", ""), "execution_id", optional=True),
                    parent, decimal(fields["latency_ms"], "latency_ms"),
                    decimal(energy, "energy_kwh") if energy else None,
                ))
                seen.add(request_id)
            except ValueError as error:
                raise ValueError(f"CSV line {reader.line_num}: {error}") from error
    except csv.Error as error:
        raise ValueError(f"Malformed CSV near line {reader.line_num}.") from error
    if not parsed:
        raise ValueError("Include at least one request row.")
    return parsed
