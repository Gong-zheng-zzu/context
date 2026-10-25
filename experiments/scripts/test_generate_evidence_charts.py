import json
import subprocess
import sys
import tempfile
import unittest
from pathlib import Path


ROOT = Path(__file__).resolve().parents[2]
SCRIPT = ROOT / "experiments" / "scripts" / "generate_evidence_charts.py"


class EvidenceChartsTest(unittest.TestCase):
    def test_generator_creates_evidence_manifest_and_all_core_views(self):
        with tempfile.TemporaryDirectory() as temp:
            result = subprocess.run(
                [sys.executable, "-c", f"import sys; sys.path.insert(0, {str(ROOT / 'experiments' / 'scripts')!r}); import generate_evidence_charts as m; m.main({str(Path(temp))!r})"],
                cwd=ROOT,
                capture_output=True,
                text=True,
            )
            self.assertEqual(result.returncode, 0, result.stderr)
            manifest_path = Path(temp) / "chart_manifest.json"
            self.assertTrue(manifest_path.exists())
            manifest = json.loads(manifest_path.read_text(encoding="utf-8"))
            names = {Path(item["file"]).name for item in manifest["artifacts"]}
            expected = {
                "security_ablation_comparison.png",
                "retrieval_quality_comparison.png",
                "retrieval_latency_comparison.png",
                "causal_quality_comparison.png",
                "cross_store_deletion_verification.png",
                "evaluation_readiness.png",
                "dataset_inventory.png",
            }
            self.assertTrue(expected.issubset(names))
            for item in manifest["artifacts"]:
                self.assertTrue((Path(temp) / Path(item["file"]).name).exists())
                self.assertIn("evidence_level", item)
                self.assertIn("note", item)


if __name__ == "__main__":
    unittest.main()
