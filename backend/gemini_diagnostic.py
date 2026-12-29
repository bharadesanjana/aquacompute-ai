import json
from argparse import ArgumentParser
from time import perf_counter

from pydantic import TypeAdapter, ValidationError

from .gemini_experiments import (
    DEFAULT_MODEL, GEMINI_REST_URL, GeminiFailure, ModelName, gemini_timeout_seconds,
    generation_body, generation_path, google_provider,
)

PROBE_PROMPT = "Reply with OK."


def main(argv=None):
    parser = ArgumentParser(description="Send a single Gemini REST generation request without writing to SQLite.")
    parser.add_argument("--model", default=DEFAULT_MODEL)
    parser.add_argument("--confirm-live", action="store_true", help="Authorize one live request that may use quota.")
    args = parser.parse_args(argv)
    if not args.confirm_live:
        parser.error("pass --confirm-live to authorize one provider request")
    try:
        model = TypeAdapter(ModelName).validate_python(args.model)
    except ValidationError:
        parser.error("enter a valid Gemini model ID")
    try:
        timeout = gemini_timeout_seconds()
        with google_provider() as generate:
            print(f"POST {GEMINI_REST_URL}{generation_path(model)}", flush=True)
            print("Headers: x-goog-api-key: [redacted]; Content-Type: application/json; Accept: application/json", flush=True)
            print(f"Body: {json.dumps(generation_body(PROBE_PROMPT))}", flush=True)
            print(f"TLS verification enabled; socket timeout: {timeout}s; generation requests: 1.", flush=True)
            start = perf_counter()
            try:
                response = generate(model, PROBE_PROMPT)
            finally:
                print(f"Elapsed: {perf_counter() - start:.3f}s", flush=True)
    except GeminiFailure as error:
        print(str(error))
        return 1

    print("Gemini returned usable text." if response.text.strip() else "Gemini responded without usable text.")
    for label, count in (
        ("Prompt tokens", response.input_tokens), ("Output tokens", response.output_tokens),
        ("Thinking tokens", response.thinking_tokens), ("Total tokens", response.total_tokens),
    ):
        print(f"{label}: {count if count is not None else 'unavailable'}")
    return 0 if response.text.strip() else 1


if __name__ == "__main__":
    raise SystemExit(main())
