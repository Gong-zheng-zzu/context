#!/usr/bin/env python3
"""Contract checks for D19 comprehension-test kit and honest unexecuted status."""

from __future__ import annotations

import json
from pathlib import Path
import re
import unittest

REPO_ROOT = Path(__file__).resolve().parents[2]
KIT = REPO_ROOT / "docs/governance/d19-comprehension-test-kit.md"
STATUS = REPO_ROOT / "docs/governance/evidence/d19-comprehension-status.json"


class D19ComprehensionKitTests(unittest.TestCase):
    def setUp(self):
        self.text = KIT.read_text(encoding="utf-8")
        self.status = json.loads(STATUS.read_text(encoding="utf-8"))

    def test_status_is_explicitly_unexecuted_and_not_claim_eligible(self):
        self.assertEqual(self.status["status"], "未执行")
        self.assertFalse(self.status["executed"])
        self.assertEqual(self.status["participants_completed"], 0)
        self.assertIsNone(self.status["independent_all_three_correct"])
        self.assertFalse(self.status["claim_eligible"])
        self.assertIn("未执行", self.text)
        self.assertIn("严禁由 AI", self.text)

    def test_timeline_segments_cover_exact_90_seconds_with_plan_boundaries(self):
        # Match rows like | 0–10 秒 | 10s |
        rows = re.findall(r"\|\s*(\d+)[–-](\d+)\s*秒\s*\|\s*(\d+)s\s*\|", self.text)
        self.assertEqual(len(rows), 5, f"expected 5 timeline segments, got {rows}")
        spans = [(int(a), int(b), int(d)) for a, b, d in rows]
        self.assertEqual([s[1] - s[0] for s in spans], [s[2] for s in spans])
        self.assertEqual(spans[0][0], 0)
        self.assertEqual(spans[-1][1], 90)
        for prev, nxt in zip(spans, spans[1:]):
            self.assertEqual(prev[1], nxt[0])
        self.assertEqual([s[1] for s in spans], [10, 30, 65, 85, 90])

    def test_three_plan_questions_and_rubrics_and_three_blank_forms(self):
        for kw in ("AI 看到了什么", "同事继承了什么", "撤权改变了什么"):
            self.assertIn(kw, self.text)
        for pid in ("P1", "P2", "P3"):
            self.assertIn(f"### 被试 {pid}", self.text)
        self.assertIn("至少 2 人", self.text)
        # Quote fields must remain blank placeholders (not filled sample answers).
        self.assertIn("____________________________________________________________", self.text)


if __name__ == "__main__":
    unittest.main()
