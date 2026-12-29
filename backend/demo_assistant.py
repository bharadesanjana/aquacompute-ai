import json
import os
import re
from hashlib import sha256
from logging import getLogger
from math import hypot, isfinite
from threading import Lock
from time import perf_counter
from typing import Annotated
from urllib.error import URLError
from urllib.request import ProxyHandler, Request, build_opener
from uuid import UUID, uuid4

from pydantic import BaseModel, ConfigDict, Field, StringConstraints, field_validator

from .gemini_experiments import DEFAULT_MODEL, GeminiFailure, GeminiResponseCache, NoRedirect, gemini_key

FAQ = {
    "What does AquaCompute AI do?": "AquaCompute AI helps teams monitor AI workload usage, identify possible inefficiencies, and compare optimization experiments using available telemetry.",
    "How does response caching save compute?": "Response caching reuses an eligible answer for the same request. A cache hit skips another model call until the cached answer expires.",
    "How are water and energy figures calculated?": "Energy and water figures are estimates based on supplied measurements or explicit assumptions. Water estimates multiply energy by the supplied intensity factors.",
    "Does AquaCompute apply optimizations automatically?": "The Optimization Centre records human review decisions. Workload changes are implemented and validated separately.",
}
DEFAULT_QUESTION = "How does response caching save compute?"
FAQ_PARAPHRASES = {
    DEFAULT_QUESTION: (
        "How does caching save compute?",
        "Why does reusing an answer reduce model work?",
        "How does response caching reduce model calls?",
        "Why does response caching save computing resources?",
    ),
    "What does AquaCompute AI do?": (
        "What is AquaCompute AI used for?",
        "What can AquaCompute AI help with?",
    ),
    "How are water and energy figures calculated?": (
        "How does AquaCompute estimate energy use and water footprint?",
        "How do you estimate energy and water usage?",
        "How are energy and water estimates calculated?",
    ),
    "Does AquaCompute apply optimizations automatically?": (
        "Does AquaCompute automatically apply optimizations?",
        "Do optimizations need human approval?",
    ),
}
SMALL_OLLAMA_MODEL = "qwen2.5:0.5b"
LOCAL_MODELS_DISABLED = "The live comparison requires local Ollama and is disabled on this deployment."
EMBEDDING_MODEL = "qwen3-embedding:0.6b"
EMBEDDING_INSTRUCTION = (
    "Instruct: Identify questions that ask for the same answer, distinguishing related questions with different intents.\n"
    "Query: "
)
SEMANTIC_MIN_SIMILARITY = 0.82
SEMANTIC_MIN_MARGIN = 0.05
logger = getLogger("uvicorn.error")
UNKNOWN_ANSWER = "The sample FAQ covers AI workload monitoring, caching, resource estimates, and optimization review."
INSTRUCTIONS = (
    "You are AquaCompute AI’s demo assistant. Answer in at most three sentences. "
    "Use the FAQ below for questions about AquaCompute and answer general knowledge questions directly. "
    "Keep energy and water figures labeled as estimates.\n"
    + "\n".join(f"Q: {question}\nA: {answer}" for question, answer in FAQ.items())
)


class DemoInput(BaseModel):
    model_config = ConfigDict(extra="forbid")

    run_id: UUID
    question: Annotated[str, StringConstraints(min_length=1, max_length=500)]

    @field_validator("question")
    @classmethod
    def require_text(cls, value):
        if not value.strip():
            raise ValueError("Enter a question.")
        return value


class DemoComparisonInput(BaseModel):
    model_config = ConfigDict(extra="forbid")

    questions: Annotated[list[Annotated[str, StringConstraints(strip_whitespace=True, min_length=1, max_length=500)]],
                         Field(min_length=2, max_length=6)]


def loopback_json(url, body=None, *, timeout=None):
    data = json.dumps(body).encode() if body is not None else None
    request = Request(url, data=data, headers={"Content-Type": "application/json"})
    opener = build_opener(ProxyHandler({}), NoRedirect())
    with opener.open(request, timeout=timeout or (30 if data is not None else 2)) as response:
        raw = response.read(1_048_577)
    if len(raw) > 1_048_576:
        raise ValueError("Local model response exceeded the limit.")
    return json.loads(raw)


def local_model():
    servers = (
        ("Ollama", "http://127.0.0.1:11434/api/tags", "models", "name"),
        ("LM Studio", "http://127.0.0.1:1234/v1/models", "data", "id"),
    )
    for provider, url, collection, field in servers:
        try:
            models = loopback_json(url).get(collection, [])
            names = [row[field] for row in models if isinstance(row.get(field), str)
                     and "embed" not in row[field].lower()
                     and not row[field].lower().startswith("all-minilm")]
            if names:
                if provider == "Ollama" and SMALL_OLLAMA_MODEL in names:
                    return provider, SMALL_OLLAMA_MODEL
                return provider, names[0]
        except (URLError, OSError, ValueError, TypeError, AttributeError):
            continue
    return None


def local_generate(provider, model, prompt):
    if provider == "Ollama":
        return loopback_json("http://127.0.0.1:11434/api/generate", {
            "model": model, "prompt": prompt, "stream": False,
            "options": {"num_ctx": 2048, "num_predict": 160},
        }).get("response", "")
    return loopback_json("http://127.0.0.1:1234/v1/chat/completions", {
        "model": model, "messages": [{"role": "user", "content": prompt}],
        "stream": False, "max_tokens": 160,
    })["choices"][0]["message"]["content"]


def normalize(question):
    return " ".join(question.lower().split()).removesuffix("?").rstrip()


def local_models_enabled():
    return os.environ.get("AQUA_ENABLE_LOCAL_MODELS", "1") == "1"


def embed_question(question, *, keep_alive=0):
    if not local_models_enabled():
        return None
    try:
        result = loopback_json("http://127.0.0.1:11434/api/embed", {
            "model": EMBEDDING_MODEL, "input": EMBEDDING_INSTRUCTION + question,
            "truncate": False, "keep_alive": keep_alive, "options": {"num_ctx": 1024},
        }, timeout=10)
        vector = result["embeddings"][0]
        if not isinstance(vector, list) or not vector:
            return None
        if not all(type(value) in (float, int) and isfinite(value) for value in vector):
            return None
        length = hypot(*vector)
        if not length or not isfinite(length):
            return None
        return tuple(value / length for value in vector)
    except (OSError, ValueError, TypeError, KeyError, IndexError, OverflowError):
        return None


def semantic_constraints(question):
    numbers = tuple(re.findall(r"[+-]?\d+(?:[.,]\d+)*", question))
    negated = bool(re.search(r"\b(?:no|not|never|without)\b|n['’]t\b", question))
    return numbers, negated


def token_digests(question):
    return tuple(sha256(word.encode()).digest() for word in re.findall(r"\w+", question))


def single_token_substitution(left, right):
    # Nearly identical questions can ask for opposite actions or different entities.
    return len(left) == len(right) >= 3 and sum(a != b for a, b in zip(left, right)) == 1


FAQ_INTENTS = {
    normalize(variant): canonical
    for canonical, paraphrases in FAQ_PARAPHRASES.items()
    for variant in (canonical, *paraphrases)
}


def generation_question(question):
    return FAQ_INTENTS.get(normalize(question)) or " ".join(question.split())


def demo_prompt(question):
    return f"{INSTRUCTIONS}\n\nQuestion: {question}"


class DemoComparisonError(RuntimeError):
    pass


def run_demo_comparison(app_id, options):
    if not local_models_enabled():
        raise DemoComparisonError(LOCAL_MODELS_DISABLED)
    generate_url = "http://127.0.0.1:11434/api/generate"
    settings = {"num_ctx": 2048, "num_predict": 160, "temperature": 0, "seed": 42}
    keep_alive = "5m"
    timings = {}
    run_id = uuid4()
    comparison = DemoAssistant(GeminiResponseCache(), None)
    generation_seconds = 0.0

    def embed(question):
        return embed_question(question, keep_alive=keep_alive)

    def ollama(prompt):
        try:
            result = loopback_json(generate_url, {
                "model": SMALL_OLLAMA_MODEL, "prompt": prompt, "stream": False,
                "options": settings, "keep_alive": keep_alive,
            })
            if isinstance(result, dict) and result.get("done") is True:
                return result
        except (OSError, ValueError):
            pass
        raise DemoComparisonError(f"Ollama could not complete the comparison with {SMALL_OLLAMA_MODEL}.")

    def generate(question):
        nonlocal generation_seconds
        started = perf_counter()
        answer = ollama(demo_prompt(question)).get("response")
        generation_seconds += perf_counter() - started
        if not isinstance(answer, str) or not answer.strip():
            raise DemoComparisonError("Ollama returned an empty comparison answer.")
        return {"answer": answer, "model_calls": 1, "synthetic_calls": 0, "synthetic": False}

    for mode in ("off", "on"):
        # Prime both models before each timed pass. An empty generation prompt only loads the model.
        embed("Warm up the local embedding model.")
        ollama("")
        rows = []
        generation_seconds = 0.0
        lookup_seconds = 0.0
        started = perf_counter()
        for question in options.questions:
            row_start = perf_counter()
            generation_before = generation_seconds
            if mode == "off":
                result = {**generate(generation_question(question)), "cache_status": "bypassed", "cache_match": None}
            else:
                result = comparison.answer(app_id, DemoInput(run_id=run_id, question=question),
                                           generate=generate, embed=embed)
            elapsed = perf_counter() - row_start
            if mode == "on":
                # Everything outside generation in the cached path is cache handling,
                # including normalization, embedding, matching and updating the cache.
                lookup_seconds += max(0.0, elapsed - (generation_seconds - generation_before))
            rows.append({
                "question": question, "answer": result["answer"], "cache_status": result["cache_status"],
                "cache_match": result["cache_match"], "generation_calls": result["model_calls"],
                "elapsed_ms": round(elapsed * 1000, 2),
            })
        timings[mode] = {
            "questions": rows, "generation_calls": sum(row["generation_calls"] for row in rows),
            "calls_avoided": sum(row["cache_status"] == "hit" for row in rows),
            "elapsed_ms": round((perf_counter() - started) * 1000, 2),
            "generation_ms": round(generation_seconds * 1000, 2),
            "embedding_and_cache_ms": round(lookup_seconds * 1000, 2),
        }
    return {"provider": "Ollama", "model": SMALL_OLLAMA_MODEL, "embedding_model": EMBEDDING_MODEL, **timings}


class DemoAssistant:
    def __init__(self, cache, gemini_provider):
        self.cache = cache
        self.gemini_provider = gemini_provider
        self.locks = tuple(Lock() for _ in range(16))

    def semantic_match(self, application_id, prefix, embedding, constraints, tokens):
        candidates = []
        for key, entry in self.cache.matching_entries(application_id, prefix):
            saved = entry["embedding"]
            if saved is not None and entry["constraints"] == constraints and len(saved) == len(embedding):
                similarity = sum(left * right for left, right in zip(embedding, saved))
                candidates.append((similarity, key, entry["tokens"]))
        candidates.sort(key=lambda candidate: candidate[:2], reverse=True)
        if not candidates:
            logger.debug("Demo semantic app=%s scope=%s decision=no eligible cached vector", application_id, prefix)
            return None
        best, key, saved_tokens = candidates[0]
        margin = best - candidates[1][0] if len(candidates) > 1 else None
        decision = "accepted"
        if best < SEMANTIC_MIN_SIMILARITY:
            decision = "below threshold"
        elif single_token_substitution(tokens, saved_tokens):
            decision = "single-token substitution"
        elif margin is not None and margin < SEMANTIC_MIN_MARGIN:
            decision = "ambiguous"
        logger.debug(
            "Demo semantic app=%s scope=%s candidate=%s score=%.4f threshold=%.4f margin=%s decision=%s",
            application_id, prefix, key, best, SEMANTIC_MIN_SIMILARITY, margin, decision,
        )
        if decision != "accepted":
            return None
        return self.cache.get(application_id, key)

    def answer(self, application_id, options, *, generate=None, embed=None):
        generate = self.generate if generate is None else generate
        embed = embed_question if embed is None else embed
        question = options.question
        normalized = normalize(question)
        intent = FAQ_INTENTS.get(normalized)
        exact_digest = sha256(question.encode()).hexdigest()
        normalized_digest = sha256(normalized.encode()).hexdigest()
        scope = f"faq:{sha256(intent.encode()).hexdigest()}" if intent else f"question:{normalized_digest}"
        prefix = f"faq-demo-v4:{options.run_id}:"
        fingerprint = prefix + scope
        with self.locks[hash((application_id, options.run_id)) % len(self.locks)]:
            cached = self.cache.get(application_id, fingerprint)
            logger.debug(
                "Demo cache app=%s run=%s intent=%s key=%s status=%s",
                application_id, options.run_id, intent or "unmapped", fingerprint,
                "hit" if cached is not None else "miss",
            )
            if cached is not None:
                if cached["exact_digest"] == exact_digest:
                    match = "exact"
                elif cached["normalized_digest"] == normalized_digest:
                    match = "normalized"
                else:
                    match = "faq_paraphrase"
                return {**cached["response"], "cache_status": "hit", "cache_match": match,
                        "model_calls": 0, "synthetic_calls": 0}
            embedding = embed(normalized) if intent is None and normalized else None
            logger.debug("Demo embedding app=%s key=%s model=%s dimensions=%s",
                         application_id, fingerprint, EMBEDDING_MODEL, len(embedding or ()))
            constraints = semantic_constraints(normalized) if embedding is not None else None
            tokens = token_digests(normalized) if embedding is not None else ()
            if embedding is not None:
                cached = self.semantic_match(application_id, prefix + "question:", embedding, constraints, tokens)
                if cached is not None:
                    return {**cached["response"], "cache_status": "hit", "cache_match": "semantic",
                            "model_calls": 0, "synthetic_calls": 0}
            result = generate(generation_question(question))
            response = {
                key: value for key, value in result.items() if key not in {"model_calls", "synthetic_calls"}
            }
            self.cache.put(application_id, fingerprint, {
                "response": response, "exact_digest": exact_digest, "normalized_digest": normalized_digest,
                "embedding": embedding if not result["synthetic"] else None,
                "constraints": constraints,
                "tokens": tokens,
            })
            logger.debug("Demo cache saved app=%s key=%s vector=%s", application_id, fingerprint,
                         embedding is not None and not result["synthetic"])
            return {**result, "cache_status": "miss", "cache_match": None}

    def generate(self, question):
        prompt = demo_prompt(question)
        model_calls = 0
        note = "Gemini is not configured."
        if gemini_key():
            try:
                with self.gemini_provider() as generate:
                    model_calls += 1
                    answer = generate(DEFAULT_MODEL, prompt).text
                if answer.strip():
                    return {"answer": answer, "provider": "Gemini", "model": DEFAULT_MODEL,
                            "synthetic": False, "model_calls": model_calls, "synthetic_calls": 0}
                note = "Gemini returned no usable text."
            except GeminiFailure as error:
                note = str(error)
        local_enabled = local_models_enabled()
        local = local_model() if local_enabled else None
        if local:
            provider, model = local
            model_calls += 1
            try:
                answer = local_generate(provider, model, prompt)
                if isinstance(answer, str) and answer.strip():
                    return {"answer": answer, "provider": provider, "model": model, "note": note,
                            "synthetic": False, "model_calls": model_calls, "synthetic_calls": 0}
            except (URLError, OSError, ValueError, TypeError, AttributeError, KeyError, IndexError):
                pass
            note += " The local model did not provide a usable response."
        elif local_enabled:
            note += " No local model was available."
        else:
            note += " Local models are disabled on this deployment."
        answer = FAQ.get(question, UNKNOWN_ANSWER)
        return {"answer": answer, "provider": "Built-in FAQ", "model": None, "synthetic": True,
                "note": note, "model_calls": model_calls, "synthetic_calls": 1}
