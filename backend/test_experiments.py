import unittest
from pathlib import Path
from tempfile import TemporaryDirectory
from unittest.mock import patch

from .database import UsageRepository
from .experiments import ExperimentInput, OutputMismatch, execute_workload, run_experiment
from .test_api import request, serve

JSON_HEADERS = {"Content-Type": "application/json"}


class ExperimentTest(unittest.TestCase):
    def test_reproducible_counts_and_output_verification(self):
        first = run_experiment(ExperimentInput())
        second = run_experiment(ExperimentInput())
        self.assertEqual(first["response_digest"], second["response_digest"])
        self.assertTrue(first["responses_match"])
        self.assertEqual(first["unique_requests"], 4)
        for stage, expected in (
            ("baseline", (12, 12, 0, 61, 36, 97)),
            ("cached", (12, 4, 8, 21, 12, 33)),
        ):
            measured = first[stage]
            self.assertEqual(tuple(measured[key] for key in (
                "requests", "executions", "cache_hits", "input_tokens", "output_tokens", "total_tokens",
            )), expected)
            self.assertGreater(measured["elapsed_ms"], 0)
        self.assertAlmostEqual(first["reductions_percent"]["executions"], 100 * 8 / 12)
        self.assertAlmostEqual(first["reductions_percent"]["total_tokens"], 100 * 64 / 97)
        self.assertIsNone(first["reductions_percent"]["cache_hits"])
        self.assertIsNone(first["conditional_estimates"])

    def test_conditional_estimates_include_cache_hit_energy_and_zero_factors(self):
        energy = {"wh_per_execution": 2, "wh_per_cache_hit": 0.25}
        energy_only = run_experiment(ExperimentInput(energy=energy))["conditional_estimates"]
        self.assertEqual(energy_only["baseline"], {"energy_kwh": 0.024})
        self.assertEqual(energy_only["cached"], {"energy_kwh": 0.01})
        both = run_experiment(ExperimentInput(
            energy=energy, water={"cooling_l_per_kwh": 0.5, "electricity_l_per_kwh": 0.25},
        ))["conditional_estimates"]
        self.assertAlmostEqual(both["baseline"]["total_water_l"], 0.018)
        self.assertAlmostEqual(both["cached"]["total_water_l"], 0.0075)
        self.assertAlmostEqual(both["reductions_percent"]["energy_kwh"], 100 * 14 / 24)
        zeros = run_experiment(ExperimentInput(
            energy={"wh_per_execution": 0, "wh_per_cache_hit": 0},
            water={"cooling_l_per_kwh": 0, "electricity_l_per_kwh": 0},
        ))["conditional_estimates"]
        self.assertEqual(zeros["cached"]["total_water_l"], 0)
        self.assertIsNone(zeros["reductions_percent"]["energy_kwh"])

    def test_response_mismatch_fails_experiment(self):
        def mismatch(workload, cache_enabled):
            summary, responses = execute_workload(workload, cache_enabled)
            if cache_enabled:
                responses[1] = "changed"
            return summary, responses

        with patch("backend.experiments.execute_workload", side_effect=mismatch):
            with self.assertRaises(OutputMismatch):
                run_experiment(ExperimentInput())


class ExperimentApiTest(unittest.TestCase):
    def test_api_persists_runs_after_restart_and_keeps_imported_usage(self):
        with TemporaryDirectory() as directory:
            db = Path(directory) / "experiment.sqlite3"
            with serve(db) as origin:
                def create(name):
                    body = ('{"name":"' + name + '","provider":"Other","model":"dummy"}').encode()
                    status, _, app = request(origin, "/api/applications", "POST", body, JSON_HEADERS)
                    self.assertEqual(status, 201)
                    return f"/api/applications/{app['id']}"

                first, second = create("Experiment app"), create("Unrelated app")
                path = "/optimization/experiments"
                first_endpoint = first + path
                self.assertEqual(request(origin, first_endpoint)[2], {"experiments": []})
                csv = b"date,requests,tokens,energy_kwh\n2026-01-01,10,50,9.8\n"
                self.assertEqual(request(origin, first + "/usage/import", "POST", csv, {"Content-Type": "text/csv"})[0], 200)

                for invalid in (
                    b'{"water":{"cooling_l_per_kwh":0.5,"electricity_l_per_kwh":0.25}}',
                    b'{"energy":{"wh_per_execution":1}}',
                    b'{"energy":{"wh_per_execution":-1,"wh_per_cache_hit":0}}',
                    b'{"energy":{"wh_per_execution":"1","wh_per_cache_hit":0}}',
                ):
                    self.assertEqual(request(origin, first_endpoint, "POST", invalid, JSON_HEADERS)[0], 422)
                with patch("backend.main.run_experiment", side_effect=OutputMismatch("Cached responses differ from the baseline.")):
                    response = request(origin, first_endpoint, "POST", b"{}", JSON_HEADERS)
                    self.assertEqual(response[0], 500)
                    self.assertIn("differ", response[2]["detail"])
                self.assertEqual(request(origin, first_endpoint)[2]["experiments"], [])

                status, _, passed = request(origin, first_endpoint, "POST", b"{}", JSON_HEADERS)
                self.assertEqual(status, 201)
                self.assertTrue(passed["responses_match"])
                status, _, estimated = request(origin, first_endpoint, "POST",
                    b'{"energy":{"wh_per_execution":2,"wh_per_cache_hit":0.25},"water":{"cooling_l_per_kwh":0.5,"electricity_l_per_kwh":0.25}}',
                    JSON_HEADERS)
                self.assertEqual(status, 201)
                self.assertEqual(request(origin, second + path)[2]["experiments"], [])
                self.assertEqual(request(origin, "/api/applications/999" + path)[0], 404)

            with serve(db) as origin:
                self.assertEqual(request(origin, first_endpoint)[2]["experiments"], [estimated, passed])
                summary = request(origin, first + "/dashboard/summary")[2]
                self.assertEqual((summary["days"], summary["requests"], summary["energy_kwh"]), (1, 10, 9.8))
                self.assertEqual(request(origin, first, "DELETE")[0], 204)
                self.assertEqual(UsageRepository(db).experiments(passed["application_id"]), [])


if __name__ == "__main__":
    unittest.main()
