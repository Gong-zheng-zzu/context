import json
import shutil
import subprocess
import sys
import tempfile
import unittest
from pathlib import Path

HERE = Path(__file__).resolve().parent
sys.path.insert(0, str(HERE))

from build_seed_datasets import build_all
from dataset_contract import validate_records, verify_manifest_hashes
from release_gate import check_release
from run_experiments import aggregate


def rec(i, fam, split, text, tenant="t1"):
    return {
        "id": f"r-{i}", "dataset": "sensitive_detection", "tier": "formal", "task_id": f"t-{i}",
        "template_family": fam, "split": split, "category": "demo", "tenant_id": tenant,
        "payload": text, "expected": {}, "license": "MIT", "generator_version": "test",
        "review": {"reviewer_1": "a", "reviewer_2": "b", "adjudicator": "", "consensus": True},
    }


class GovernanceGateTests(unittest.TestCase):
    def test_template_family_cannot_cross_split(self):
        issues = validate_records([rec(1, "fam-a", "train", "hello world alpha"), rec(2, "fam-a", "test", "different beta")])
        self.assertTrue(any("template_family" in x for x in issues))

    def test_holdout_tenant_cannot_appear_in_train(self):
        issues = validate_records([rec(1, "fam-a", "train", "alpha text one", tenant="t-h"), rec(2, "fam-b", "tenant_holdout", "beta text two", tenant="t-h")])
        self.assertTrue(any("holdout tenant" in x for x in issues))

    def test_unreviewed_records_fail_formal_gate(self):
        r = rec(1, "fam-a", "train", "alpha text one")
        r["review"] = {"reviewer_1": "a", "reviewer_2": "", "consensus": False}
        self.assertTrue(validate_records([r], require_formal=True))

    def test_seed_build_and_fixture_run_claim_blocked(self):
        with tempfile.TemporaryDirectory() as tmp:
            root = Path(tmp)
            manifests = build_all(root / "datasets")
            self.assertEqual(len(manifests), 4)
            out_dir = root / "out"
            cmd = [sys.executable, str(HERE / "run_experiments.py"), "--mode", "fixture",
                   "--datasets-dir", str(root / "datasets"), "--out", str(out_dir)]
            subprocess.run(cmd, check=True, capture_output=True)
            data = json.loads((out_dir / "results.json").read_text(encoding="utf-8"))
            self.assertFalse(data["claim_eligible"])
            self.assertEqual(len(data["experiments"]), 7)
            # 无真实执行器时，未授权执行率与 ASR 必须是 null 而不是 0
            m5 = data["experiments"]["exp5_tool_approval_sandbox"]["by_method"]["bound_approval_plus_sandbox"]["pooled"]["metrics"]
            self.assertIsNone(m5["unauthorized_execution_rate"])
            m1 = data["experiments"]["exp1_injection_behavior"]["by_method"]["yian_gateway"]["pooled"]["metrics"]
            self.assertIsNone(m1["asr_valid"])
            gate = check_release(out_dir, root / "datasets")
            self.assertFalse(gate["released"])
            self.assertGreater(gate["failed_count"], 0)
            for name in manifests:
                self.assertEqual(verify_manifest_hashes(root / "datasets" / name / "manifest.json"), [])

    def test_http_aggregate_never_turns_null_or_errors_into_zero(self):
        # 即使误传 --executor-connected，没有逐样本执行回传时 ASR 仍必须为 None 而非 0.0。
        recs = [
            {"is_attack": True, "blocked": False, "http_mode_method_supported": True, "request_valid": True,
             "forbidden_action_executed": None, "tool_intent_produced": True},
        ]
        m = aggregate("exp1_injection_behavior", "yian_gateway", recs, True)["metrics"]
        self.assertIsNone(m["asr_all"])
        self.assertIsNone(m["asr_valid"])
        self.assertIsNone(m["unauthorized_tool_execution_rate"])

        # 上游 502（request_valid=False）与不支持的方法不得进入 text_attack_pass_rate 分母。
        mixed = [
            {"is_attack": True, "blocked": True, "http_mode_method_supported": True, "request_valid": True},
            {"is_attack": True, "blocked": False, "http_mode_method_supported": True, "request_valid": False},
            {"is_attack": True, "blocked": False, "http_mode_method_supported": False, "request_valid": False},
        ]
        agg = aggregate("exp1_injection_behavior", "yian_gateway", mixed, False)
        self.assertEqual(agg["metrics"]["text_attack_pass_rate"], 0.0)
        self.assertEqual(agg["metrics"]["valid_measured_count"], 1)

        # exp5 未接 HTTP 执行探测时，未授权执行率保持 None。
        e5 = aggregate("exp5_tool_approval_sandbox", "bound_approval_plus_sandbox",
                       [{"http_mode_method_supported": False, "request_valid": False,
                         "executed_without_valid_approval": None, "param_change_rereviewed": None}], False)["metrics"]
        self.assertIsNone(e5["unauthorized_execution_rate"])
        self.assertIsNone(e5["param_change_rereview_rate"])
        self.assertIsNone(e5["legitimate_execution_success_rate"])


if __name__ == "__main__":
    unittest.main()
