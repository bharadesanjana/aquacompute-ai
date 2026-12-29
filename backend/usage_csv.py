import csv
import io
import re
from datetime import date

FIELDS = ("date", "requests", "tokens", "energy_kwh")
MAX_UPLOAD = 2_000_000


def parse_usage(content: bytes):
    try:
        source = content.decode("utf-8-sig")
    except UnicodeDecodeError as error:
        raise ValueError("Upload a UTF-8 CSV file.") from error

    reader = csv.reader(io.StringIO(source, newline=""), strict=True)
    rows, dates = [], set()
    try:
        headers = tuple(field.strip().lower() for field in next(reader, []))
        if headers not in (FIELDS, FIELDS[:3]):
            raise ValueError("Use date,requests,tokens with an optional energy_kwh column.")
        for row in reader:
            if not row:
                continue
            try:
                if len(row) != len(headers):
                    raise ValueError("wrong number of columns")
                day, requests, tokens, *energy = (value.strip() for value in row)
                if not re.fullmatch(r"\d{4}-\d{2}-\d{2}", day):
                    raise ValueError("date must be YYYY-MM-DD")
                if not all(re.fullmatch(r"[0-9]{1,9}", value) for value in (requests, tokens)):
                    raise ValueError("requests and tokens must be integers from 0 to 999999999")
                energy_text = energy[0] if energy else ""
                if energy_text and not re.fullmatch(r"[0-9]{1,12}(?:\.[0-9]{1,12})?", energy_text):
                    raise ValueError("energy_kwh must be a non-negative decimal or blank")
                parsed_day = date.fromisoformat(day).isoformat()
                if parsed_day in dates:
                    raise ValueError("duplicate date")
            except ValueError as error:
                raise ValueError(f"CSV line {reader.line_num}: {error}") from error
            dates.add(parsed_day)
            rows.append((parsed_day, int(requests), int(tokens), float(energy_text) if energy_text else None))
    except csv.Error as error:
        raise ValueError(f"Malformed CSV near line {reader.line_num}.") from error
    if not rows:
        raise ValueError("Include at least one usage row.")
    return rows
