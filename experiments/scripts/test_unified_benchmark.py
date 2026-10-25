import json
import tempfile
import unittest
from pathlib import Path

import build_unified_dataset as builder
import run_unified_benchmark as runner
import unified_benchmark_gate as gate


class UnifiedBenchmarkTests(unittest.TestCase):
    def test_builder_creates_linked_task_views_and_disjoint_families(self):
        with tempfile.TemporaryDirectory() as temp:
            root = Path(temp)
            manifest = builder.build(root)
            self.assertEqual(manifest["files"]["events"]["records"], 2000)
            self.assertEqual(manifest["task_views"]["causal"]["test"], 100)
            self.assertFalse(manifest["eligible_for_formal_report"])
            views = runner.load_views(root / "manifest.json", manifest)
            event_ids = {row["event_id"] for row in views["events"]}
            self.assertEqual(len(event_ids), 2000)
            self.assertEqual(len(views["retrieval_corpus"]), 500)
            self.assertEqual(len(views["retrieval_queries"]), 300)
            self.assertEqual(len(views["deletion"]), 100)

    def test_fixture_runner_is_fail_closed_and_writes_contract_outputs(self):
        with tempfile.TemporaryDirectory() as temp:
            dataset_root = Path(temp) / "dataset"
            run_root = Path(temp) / "run"
            manifest = builder.build(dataset_root)
            summary = runner.run_fixture(dataset_root / "manifest.json", manifest, runner.load_views(dataset_root / "manifest.json", manifest), run_root, 20261025)
            self.assertTrue(summary["passed_contract"])
            self.assertFalse(summary["formal_report_eligible"])
            self.assertTrue((run_root / "summary.json").is_file())
            self.assertTrue((run_root / "metrics.csv").is_file())
            self.assertTrue((run_root / "report.html").is_file())
            payload = json.loads((run_root / "summary.json").read_text(encoding="utf-8"))
            self.assertTrue(all(item["status"] == "not_run" for item in payload["suites"]))

    def test_manifest_hash_mismatch_is_rejected(self):
        with tempfile.TemporaryDirectory() as temp:
            root = Path(temp)
            builder.build(root)
            events = root / "events.jsonl"
            events.write_text(events.read_text(encoding="utf-8") + "\n", encoding="utf-8")
            with self.assertRaises(ValueError):
                runner.load_manifest(root / "manifest.json")

    def test_formal_gate_rejects_unreviewed_manifest_and_fixture_run(self):
        with tempfile.TemporaryDirectory() as temp:
            root = Path(temp)
            manifest = builder.build(root / "dataset")
            run_root = root / "run"
            runner.run_fixture(root / "dataset" / "manifest.json", manifest, runner.load_views(root / "dataset" / "manifest.json", manifest), run_root, 20261025)
            report = gate.evaluate(root / "dataset" / "manifest.json", run_root)
            self.assertFalse(report["passed"])
            self.assertIn("not formal-report eligible", report["reason"])


if __name__ == "__main__":
    unittest.main()
