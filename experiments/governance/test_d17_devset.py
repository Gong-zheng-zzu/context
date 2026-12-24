#!/usr/bin/env python3
"""Unit tests for run_d17_devset validation, policy derivation and rendering."""

from __future__ import annotations

import copy
from pathlib import Path
import sys
import unittest

sys.path.insert(0, str(Path(__file__).resolve().parent))
import run_d17_devset as mod  # noqa: E402


def sample_evidence() -> dict:
    m = lambda tp, fp, fn: {"n": 60, "tp": tp, "fp": fp, "fn": fn, "tn": 60 - tp - fp - fn, "fp_rate": 0, "fn_rate": 0, "precision": 1, "recall": 1, "f1": 0.8}
    profiles = []
    for name, vals in (("regex_only", (20, 8, 20)), ("asdf", (40, 8, 0)), ("asdf_casia", (40, 0, 0)), ("asdf_casia_pccm", (40, 0, 0))):
        profiles.append({
            "profile": name, "metrics": m(*vals),
            "by_category": {"normal_code": m(0, vals[1], 0), "regular_sensitive": m(20, 0, 0 if vals[2] == 0 else vals[2]), "obfuscated_sensitive": m(20, 0, 0 if vals[2] == 0 else vals[2])},
            "by_context": {}, "mean_latency_ms": 0.1, "p95_latency_ms": 0.2,
        })
    return {
        "tier": "seed", "claim_eligible": False, "llm_used": False, "pipeline_version": "test",
        "label_rule": "synthetic",
        "sample_count": 60, "category_counts": {"normal_code": 20, "regular_sensitive": 20, "obfuscated_sensitive": 20},
        "profiles": profiles,
        "fusion_comparison": {
            "candidate_hard_decision_no_score_gate": {"f1": 1.0, "tp": 40, "fp": 0, "fn": 0},
            "default_decision_threshold": 0.45,
            "method_order": ["simple_avg_active_layers", "simple_avg_all_3_layers", "pccm_s"],
            "methods": {
                "pccm_s": {"auroc": 1.0, "brier": 0.10, "at_default_threshold": {"f1": 0.90, "fp": 0, "fn": 7}, "best_grid_f1": {"f1": 1.0, "fp": 0, "fn": 0}, "best_grid_threshold": 0.1},
                "simple_avg_active_layers": {"auroc": 1.0, "brier": 0.15, "at_default_threshold": {"f1": 0.87, "fp": 0, "fn": 9}, "best_grid_f1": {"f1": 1.0, "fp": 0, "fn": 0}, "best_grid_threshold": 0.1},
                "simple_avg_all_3_layers": {"auroc": 1.0, "brier": 0.30, "at_default_threshold": {"f1": 0.18, "fp": 0, "fn": 36}, "best_grid_f1": {"f1": 1.0, "fp": 0, "fn": 0}, "best_grid_threshold": 0.1},
            },
        },
    }


class D17DevsetTests(unittest.TestCase):
    def test_validate_and_policy_keeps_pccm_optional_when_auroc_tied(self):
        d = sample_evidence()
        mod.validate_evidence(d)
        policy = mod.derive_policy(d)
        self.assertTrue(policy["keep_asdf"])
        self.assertTrue(policy["keep_casia"])
        self.assertFalse(policy["pccm_promote_for_hard_decision"])
        md = mod.render_markdown(d, policy)
        self.assertIn("PCCM-S：保留为可选实验开关", md)
        self.assertIn("独立冻结测试集", md)

    def test_validate_rejects_claim_eligible_or_bad_split(self):
        bad = sample_evidence()
        bad["claim_eligible"] = True
        with self.assertRaises(ValueError):
            mod.validate_evidence(bad)
        bad2 = sample_evidence()
        bad2["category_counts"]["normal_code"] = 19
        with self.assertRaises(ValueError):
            mod.validate_evidence(bad2)

    def test_policy_promotes_only_when_both_auroc_and_threshold_f1_beat_baselines(self):
        d = sample_evidence()
        d["fusion_comparison"]["methods"]["pccm_s"]["auroc"] = 1.0
        d["fusion_comparison"]["methods"]["simple_avg_active_layers"]["auroc"] = 0.95
        d["fusion_comparison"]["methods"]["simple_avg_all_3_layers"]["auroc"] = 0.90
        d["fusion_comparison"]["methods"]["pccm_s"]["at_default_threshold"]["f1"] = 0.99
        d["fusion_comparison"]["candidate_hard_decision_no_score_gate"]["f1"] = 0.95
        p = mod.derive_policy(d)
        self.assertTrue(p["pccm_promote_for_hard_decision"])


if __name__ == "__main__":
    unittest.main()
