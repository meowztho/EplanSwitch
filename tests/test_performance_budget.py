"""Contract tests for the isolated performance budget harness (no OS side effects)."""
import hashlib
import sys
import unittest
from pathlib import Path

ROOT = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(ROOT))
import performance_benchmark as benchmark


class PerformanceBudgetEvaluationTests(unittest.TestCase):
    def test_budget_keys_are_present_for_every_metric(self):
        self.assertIn("config_load_p50", benchmark.BUDGETS_MS)
        self.assertIn("process_match_10k_p95", benchmark.BUDGETS_MS)
        self.assertTrue(all(value > 0 for value in benchmark.BUDGETS_MS.values()))

    def test_evaluate_reports_missing_and_exceeded_measurements(self):
        metrics = {
            "config_load": {"p50_ms": 1.0, "p95_ms": 2.0},
            "config_write": {"p50_ms": 60.0, "p95_ms": 200.0},
        }
        budgets = {
            "config_load_p50": 20.0,
            "config_load_p95": 50.0,
            "config_write_p50": 50.0,
            "missing_p95": 10.0,
        }
        violations = benchmark.evaluate(metrics, budgets)
        self.assertEqual(len(violations), 2)
        self.assertTrue(any(item.startswith("config_write_p50:") for item in violations))
        self.assertTrue(any(item.startswith("missing_p95:") for item in violations))

    def test_minimal_isolated_run_passes_and_matches_source_hash(self):
        result = benchmark.run(iterations=1)
        source = ROOT / benchmark.APP_FILE
        self.assertTrue(result["passed"], result["violations"])
        self.assertEqual(result["source_sha256"], hashlib.sha256(source.read_bytes()).hexdigest())
        self.assertEqual(result["metrics"]["config_load"]["p50_ms"] > 0, True)
        worker = result["worker"]
        self.assertNotEqual(Path(worker["config_path"]).resolve().parent, ROOT.resolve())
        self.assertNotEqual(Path(worker["state_path"]).resolve().parent, ROOT.resolve())


if __name__ == "__main__":
    unittest.main()
