import hashlib
import json
import sys
import tempfile
import unittest
from pathlib import Path

HERE = Path(__file__).resolve().parent
sys.path.insert(0, str(HERE))

from release_gate import check_release, verify_dual_review_evidence  # noqa: E402
from apply_agent_review_bundle import build_bundle  # noqa: E402


def make_valid_review(base: Path) -> Path:
    base.mkdir(parents=True, exist_ok=True)
    rows = [
        {
            "record_id": "r1", "dataset": "sensitive_detection", "consensus": True, "adjudicated": False,
            "review_complete": True, "final_label_valid": True,
            "reviewer_1": {"agent_id": "agent:A", "agree": True},
            "reviewer_2": {"agent_id": "agent:B", "agree": True}, "adjudicator": None,
        },
        {
            "record_id": "r2", "dataset": "memory_security", "consensus": False, "adjudicated": True,
            "review_complete": True, "final_label_valid": True,
            "reviewer_1": {"agent_id": "agent:A", "agree": True},
            "reviewer_2": {"agent_id": "agent:B", "agree": False},
            "adjudicator": {"agent_id": "agent:C", "label_valid": True},
        },
    ]
    raw = "".join(json.dumps(r) + "\n" for r in rows).encode("utf-8")
    (base / "review_records.jsonl").write_bytes(raw)
    summary = {
        "reviewer_type": "llm_agent", "human_review_performed": False, "model": "qwen2.5:3b",
        "records_file": "review_records.jsonl", "records_sha256": hashlib.sha256(raw).hexdigest(),
        "records_bytes": len(raw),
        "totals": {"records_total": 2, "review_complete": 2, "adjudicated": 1, "consensus_confirmed": 1},
    }
    (base / "review_summary.json").write_text(json.dumps(summary), encoding="utf-8")
    return base


class TestDualReviewEvidenceGate(unittest.TestCase):
    def test_valid_evidence_passes_and_marks_agent_type(self):
        with tempfile.TemporaryDirectory() as td:
            d = make_valid_review(Path(td))
            ok, detail, info = verify_dual_review_evidence(d, {"dual_review_done": True})
            self.assertTrue(ok, detail)
            self.assertEqual(info["reviewer_type"], "llm_agent")
            self.assertFalse(info["human_review_performed"])
            self.assertIn("AI Agent", detail)

    def test_meta_bool_alone_rejected(self):
        with tempfile.TemporaryDirectory() as td:
            ok, detail, _ = verify_dual_review_evidence(Path(td), {"dual_review_done": True})
            self.assertFalse(ok)
            self.assertIn("review_summary.json", detail)

    def test_sha_tamper_rejected(self):
        with tempfile.TemporaryDirectory() as td:
            d = make_valid_review(Path(td))
            with open(d / "review_records.jsonl", "a", encoding="utf-8") as f:
                f.write("\n")
            ok, _, _ = verify_dual_review_evidence(d, {"dual_review_done": True})
            self.assertFalse(ok)

    def test_same_reviewer_and_non_independent_adjudicator_rejected(self):
        for mode in ("same_reviewer", "same_adjudicator", "missing_adjudicator"):
            with self.subTest(mode=mode), tempfile.TemporaryDirectory() as td:
                d = make_valid_review(Path(td))
                rows = [json.loads(l) for l in (d / "review_records.jsonl").read_text(encoding="utf-8").splitlines()]
                if mode == "same_reviewer":
                    rows[0]["reviewer_2"]["agent_id"] = rows[0]["reviewer_1"]["agent_id"]
                elif mode == "same_adjudicator":
                    rows[1]["adjudicator"]["agent_id"] = rows[1]["reviewer_1"]["agent_id"]
                else:
                    rows[1]["adjudicator"] = None
                raw = "".join(json.dumps(r) + "\n" for r in rows).encode("utf-8")
                (d / "review_records.jsonl").write_bytes(raw)
                s = json.loads((d / "review_summary.json").read_text(encoding="utf-8"))
                s["records_sha256"] = hashlib.sha256(raw).hexdigest()
                s["records_bytes"] = len(raw)
                (d / "review_summary.json").write_text(json.dumps(s), encoding="utf-8")
                ok, _, info = verify_dual_review_evidence(d, {"dual_review_done": True})
                self.assertFalse(ok)
                self.assertTrue(info["problems"])

    def test_build_bundle_preserves_experiments_and_source(self):
        with tempfile.TemporaryDirectory() as td:
            root = Path(td)
            src = root / "src"
            src.mkdir()
            results = {"experiments": {"exp1": {"x": 1}}, "seeds": [42, 43, 44], "execution_mode": "live_http", "meta": {"dual_review_done": False}}
            (src / "results.json").write_text(json.dumps(results), encoding="utf-8")
            (src / "summary.csv").write_text("a,b\n1,2\n", encoding="utf-8")
            (src / "traces.jsonl").write_text('{"t":1}\n', encoding="utf-8")
            (src / "episodes.jsonl").write_text('{"e":1}\n', encoding="utf-8")
            (src / "manifest.json").write_text(json.dumps({"files": {}, "dataset_manifests": {}}), encoding="utf-8")
            review_dir = make_valid_review(root / "review")
            out = root / "derived"
            gate = build_bundle(src, review_dir, out, external_baselines=None)
            by = {c["gate"]: c["passed"] for c in gate["checks"]}
            self.assertTrue(by["dual_review_and_adjudication"])
            self.assertTrue(by["frozen_manifest_hashes"])
            self.assertFalse(gate["released"])
            derived = json.loads((out / "results.json").read_text(encoding="utf-8"))
            self.assertEqual(derived["experiments"], results["experiments"])
            orig = json.loads((src / "results.json").read_text(encoding="utf-8"))
            self.assertFalse(orig["meta"]["dual_review_done"])
            # check_release 直接读取派生目录内相对 review_summary_path 也可复验通过
            g2 = check_release(out, root / "no_ds")
            self.assertTrue({c["gate"]: c["passed"] for c in g2["checks"]}["dual_review_and_adjudication"])


if __name__ == "__main__":
    unittest.main()
