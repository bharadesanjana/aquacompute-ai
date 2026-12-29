import json
import unittest
from itertools import count
from pathlib import Path
from tempfile import TemporaryDirectory
from unittest.mock import patch
from uuid import uuid4

from .demo_assistant import DEFAULT_QUESTION
from .gemini_experiments import GeminiFailure, GeminiResponse
from .test_api import request, serve


class DemoTest(unittest.TestCase):
    def test_hosted_demo_disables_loopback_models(self):
        with (
            TemporaryDirectory() as folder,
            patch.dict("os.environ", {"AQUA_ENABLE_LOCAL_MODELS": "0", "GEMINI_API_KEY": ""}),
            patch("backend.demo_assistant.loopback_json") as loopback,
            serve(Path(folder) / "hosted.sqlite3") as api,
        ):
            path = self.make_app(api)
            capabilities = request(api, path.replace("/answer", "/capabilities"))[2]
            self.assertFalse(capabilities["comparison_enabled"])
            payload = json.dumps({"questions": ["What is caching?", "Explain caching"]}).encode()
            status, _, error = request(api, path.replace("/answer", "/comparison"), "POST", payload, self.headers)
            self.assertEqual(status, 503)
            self.assertIn("requires local Ollama", error["detail"])
            answer = self.ask(api, path, str(uuid4()), "An unmapped question?")
            self.assertTrue(answer["synthetic"])
            self.assertIn("Local models are disabled", answer["note"])
            loopback.assert_not_called()

    def test_comparison_uses_same_workload_and_fresh_isolated_cache(self):
        questions = ["What causes ocean tides?", "Why do ocean tides happen?", "When is the next high tide?"]
        transport_calls = []
        vectors = {
            questions[0][:-1].lower(): [1, 0],
            questions[1][:-1].lower(): [0.96, 0.28],
            questions[2][:-1].lower(): [0, 1],
        }

        def ollama(url, body, **kwargs):
            transport_calls.append((url, body))
            if url.endswith("/embed"):
                question = body["input"].split("Query: ", 1)[1]
                return {"embeddings": [vectors.get(question, [0, 1])]}
            return {"done": True, "response": body["prompt"].split("Question: ")[-1]}

        with (
            TemporaryDirectory() as folder,
            patch("backend.demo_assistant.loopback_json", side_effect=ollama),
            patch("backend.demo_assistant.perf_counter", side_effect=count(step=0.01)),
            serve(Path(folder) / "qa.sqlite3") as api,
        ):
            path = self.make_app(api).replace("/answer", "/comparison")
            payload = json.dumps({"questions": questions}).encode()
            status, _, result = request(api, path, "POST", payload, self.headers)
            self.assertEqual(status, 200)
            self.assertEqual(request(str(api), path, "POST", payload, self.headers)[0], 401)
            self.assertEqual([row["question"] for row in result["off"]["questions"]], questions)
            self.assertEqual([row["question"] for row in result["on"]["questions"]], questions)
            self.assertEqual([row["cache_status"] for row in result["off"]["questions"]], ["bypassed"] * 3)
            on_rows = result["on"]["questions"]
            self.assertEqual([row["cache_status"] for row in on_rows], ["miss", "hit", "miss"])
            self.assertEqual((on_rows[1]["cache_match"], on_rows[1]["answer"]), ("semantic", on_rows[0]["answer"]))
            self.assertEqual((result["off"]["generation_calls"], result["on"]["generation_calls"],
                              result["on"]["calls_avoided"]), (3, 2, 1))
            self.assertEqual((result["off"]["generation_ms"], result["off"]["embedding_and_cache_ms"]),
                             (30.0, 0.0))
            self.assertEqual((result["on"]["generation_ms"], result["on"]["embedding_and_cache_ms"]),
                             (20.0, 50.0))
            generations = [body for url, body in transport_calls if url.endswith("/generate")]
            self.assertEqual(sum(bool(body["prompt"]) for body in generations), 5)
            self.assertEqual(len({json.dumps(body["options"]) for body in generations}), 1)
            self.assertEqual(len({body["model"] for body in generations}), 1)
            repeat = request(api, path, "POST", payload, self.headers)[2]
            self.assertEqual(repeat["on"]["generation_calls"], 2)

    def test_gemini_miss_hit_and_fresh_run(self):
        from contextlib import contextmanager

        calls = []

        @contextmanager
        def provider():
            def generate(model, prompt):
                calls.append(model)
                return GeminiResponse("A cached answer.", 4, 3, 7, 0)
            yield generate

        with TemporaryDirectory() as folder, patch.dict("os.environ", {"GEMINI_API_KEY": "mock-only"}):
            with serve(Path(folder) / "qa.sqlite3", gemini_provider=provider) as api:
                path = self.make_app(api)
                run_id = str(uuid4())
                first = self.ask(api, path, run_id)
                second = self.ask(api, path, run_id)
                self.assertEqual((first["cache_status"], first["model_calls"], first["provider"]), ("miss", 1, "Gemini"))
                self.assertEqual((second["cache_status"], second["model_calls"], second["answer"]), ("hit", 0, first["answer"]))
                self.assertEqual(len(calls), 1)
                self.assertEqual(self.ask(api, path, str(uuid4()))["cache_status"], "miss")
                self.assertEqual(len(calls), 2)
                other = self.make_app(api)
                self.assertEqual(self.ask(api, other, run_id)["cache_status"], "miss")
                self.assertEqual(request(str(api), path, "POST", self.body(run_id), self.headers)[0], 401)

    def test_503_local_and_synthetic_fallbacks(self):
        from contextlib import contextmanager

        @contextmanager
        def provider():
            def unavailable(model, prompt):
                raise GeminiFailure(503, "Gemini is temporarily unavailable (HTTP 503).")
            yield unavailable

        with TemporaryDirectory() as folder, patch.dict("os.environ", {"GEMINI_API_KEY": "mock-only"}):
            with serve(Path(folder) / "qa.sqlite3", gemini_provider=provider) as api:
                path = self.make_app(api)
                with (
                    patch("backend.demo_assistant.local_model", return_value=("Ollama", "local-test")),
                    patch("backend.demo_assistant.local_generate", return_value="Local answer") as local,
                ):
                    run_id = str(uuid4())
                    answer = self.ask(api, path, run_id)
                    self.assertEqual((answer["provider"], answer["model_calls"], answer["synthetic"]), ("Ollama", 2, False))
                    self.assertEqual(self.ask(api, path, run_id)["model_calls"], 0)
                    local.assert_called_once()
                with patch("backend.demo_assistant.local_model", return_value=None):
                    run_id = str(uuid4())
                    first = self.ask(api, path, run_id)
                    second = self.ask(api, path, run_id)
                    self.assertTrue(first["synthetic"])
                    self.assertEqual((first["synthetic_calls"], second["synthetic_calls"], second["model_calls"]), (1, 0, 0))
                    self.assertEqual(first["answer"], second["answer"])

    def test_ollama_prefers_small_model_and_generates_once(self):
        with (
            TemporaryDirectory() as folder,
            patch.dict("os.environ", {"GEMINI_API_KEY": ""}),
            patch("backend.demo_assistant.loopback_json", side_effect=[
                {"models": [{"name": "qwen2.5:7b"}, {"name": "qwen2.5:0.5b"}]},
                {"response": "Local FAQ answer."},
            ]) as transport,
            serve(Path(folder) / "qa.sqlite3") as api,
        ):
            path = self.make_app(api)
            run_id = str(uuid4())
            question = "How does caching save compute?"
            first = self.ask(api, path, run_id, question)
            second = self.ask(api, path, run_id, "Why does reusing an answer reduce model work?")
            self.assertEqual((first["provider"], first["model"], first["synthetic"]), ("Ollama", "qwen2.5:0.5b", False))
            self.assertEqual((first["cache_status"], first["model_calls"]), ("miss", 1))
            self.assertEqual((second["cache_status"], second["model_calls"], second["answer"]), ("hit", 0, first["answer"]))
            self.assertEqual(second["cache_match"], "faq_paraphrase")
            self.assertEqual(self.ask(api, path, run_id, question)["cache_match"], "exact")
            formatted = self.ask(api, path, run_id, "  HOW does caching   save compute ")
            self.assertEqual(formatted["cache_match"], "normalized")
            self.assertEqual(transport.call_count, 2)
            url, payload = transport.call_args.args
            self.assertEqual(url, "http://127.0.0.1:11434/api/generate")
            self.assertEqual(payload["model"], first["model"])

    def test_unknown_questions_use_their_own_cache_entries(self):
        with (
            TemporaryDirectory() as folder,
            patch.dict("os.environ", {"GEMINI_API_KEY": ""}),
            patch("backend.demo_assistant.embed_question", return_value=None),
            patch("backend.demo_assistant.local_model", return_value=("Ollama", "local-test")),
            patch("backend.demo_assistant.local_generate", side_effect=["Identity answer", "Location answer"]) as generate,
            serve(Path(folder) / "qa.sqlite3") as api,
        ):
            path = self.make_app(api)
            run_id = str(uuid4())
            first = self.ask(api, path, run_id, "who r u")
            second = self.ask(api, path, run_id, "where r u?")
            self.assertEqual((first["cache_status"], second["cache_status"]), ("miss", "miss"))
            self.assertEqual((first["answer"], second["answer"]), ("Identity answer", "Location answer"))
            normalized = self.ask(api, path, run_id, " WHO   R U? ")
            self.assertEqual((normalized["cache_match"], normalized["answer"]), ("normalized", first["answer"]))
            self.assertEqual(generate.call_count, 2)

    def test_semantic_hits_do_not_generate_and_respect_scope(self):
        with (
            TemporaryDirectory() as folder,
            patch.dict("os.environ", {"GEMINI_API_KEY": ""}),
            patch("backend.demo_assistant.embed_question", side_effect=[
                (1.0, 0.0), (0.96, 0.28), (0.6, 0.8), (1.0, 0.0), (1.0, 0.0),
            ]) as embed,
            patch("backend.demo_assistant.local_model", return_value=("Ollama", "local-test")),
            patch("backend.demo_assistant.local_generate", side_effect=[
                "Definition", "Install instructions", "New run", "Other application",
            ]) as generate,
            serve(Path(folder) / "qa.sqlite3") as api,
        ):
            path = self.make_app(api)
            run_id = str(uuid4())
            first = self.ask(api, path, run_id, "What is Python language?")
            second = self.ask(api, path, run_id, "Define Python language")
            third = self.ask(api, path, run_id, "How do I install Python?")
            self.assertEqual((first["cache_status"], first["model_calls"]), ("miss", 1))
            self.assertEqual((second["cache_match"], second["answer"], second["model_calls"]),
                             ("semantic", first["answer"], 0))
            self.assertEqual((third["cache_status"], third["model_calls"]), ("miss", 1))
            self.assertEqual(self.ask(api, path, run_id, " WHAT IS PYTHON LANGUAGE ")["cache_match"], "normalized")
            self.assertEqual(embed.call_count, 3)
            self.assertEqual(self.ask(api, path, str(uuid4()), "Define Python language")["cache_status"], "miss")
            self.assertEqual(self.ask(api, self.make_app(api), run_id, "Define Python language")["cache_status"], "miss")
            self.assertEqual(generate.call_count, 4)

    def test_ai_definition_reuses_answer_but_build_question_generates(self):
        with (
            TemporaryDirectory() as folder,
            patch.dict("os.environ", {"GEMINI_API_KEY": ""}),
            patch("backend.demo_assistant.embed_question", side_effect=[
                (1.0, 0.0), (0.928, 0.373), (0.627, 0.779),
            ]) as embed,
            patch("backend.demo_assistant.local_model", return_value=("Ollama", "local-test")),
            patch("backend.demo_assistant.local_generate", side_effect=[
                "A plain-language explanation.", "Steps to build a model.",
            ]) as generate,
            serve(Path(folder) / "qa.sqlite3") as api,
        ):
            path = self.make_app(api)
            run_id = str(uuid4())
            first = self.ask(api, path, run_id, "Explain AI in simple terms")
            second = self.ask(api, path, run_id, "What is AI? Explain it simply")
            third = self.ask(api, path, run_id, "How do I build an AI model?")
            self.assertEqual((first["cache_status"], first["model_calls"]), ("miss", 1))
            self.assertEqual((second["cache_match"], second["answer"], second["model_calls"]),
                             ("semantic", first["answer"], 0))
            self.assertEqual((third["cache_status"], third["model_calls"]), ("miss", 1))
            self.assertNotEqual(first["answer"], third["answer"])
            self.assertEqual((embed.call_count, generate.call_count), (3, 2))

    def test_semantic_similarity_does_not_override_single_word_change(self):
        with (
            TemporaryDirectory() as folder,
            patch.dict("os.environ", {"GEMINI_API_KEY": ""}),
            patch("backend.demo_assistant.embed_question", return_value=(1.0, 0.0)),
            patch("backend.demo_assistant.local_model", return_value=("Ollama", "local-test")),
            patch("backend.demo_assistant.local_generate", side_effect=["Enable steps", "Disable steps"]) as generate,
            serve(Path(folder) / "qa.sqlite3") as api,
        ):
            path = self.make_app(api)
            run_id = str(uuid4())
            first = self.ask(api, path, run_id, "How do I enable caching?")
            second = self.ask(api, path, run_id, "How do I disable caching?")
            self.assertEqual((first["cache_status"], second["cache_status"]), ("miss", "miss"))
            self.assertEqual(generate.call_count, 2)

    headers = {"Content-Type": "application/json"}

    def make_app(self, api):
        fields = json.dumps({"name": "Demo test", "model": "local", "provider": "Other"}).encode()
        status, _, app = request(api, "/api/applications", "POST", fields, self.headers)
        self.assertEqual(status, 201)
        return f"/api/applications/{app['id']}/demo/answer"

    def body(self, run_id, question=DEFAULT_QUESTION):
        return json.dumps({"run_id": run_id, "question": question}).encode()

    def ask(self, api, path, run_id, question=DEFAULT_QUESTION):
        status, _, answer = request(api, path, "POST", self.body(run_id, question), self.headers)
        self.assertEqual(status, 200)
        return answer
