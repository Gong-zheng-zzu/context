#!/usr/bin/env python3
# -*- coding: utf-8 -*-
"""V5 轮次声明校验的单元测试。

覆盖四种情形：
1. 无声明 + 3 轮 → 通过（向后兼容旧证据）
2. 声明 3 轮 + 实际 3 轮 → 通过
3. 声明 3 轮 + 实际 2 轮 → 拒绝（轮次截断）
4. 声明 3 轮 + 轮次编号重复 → 拒绝
"""

from __future__ import annotations

import copy
import json
import sys
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parent))

from deletion_proof_verify import evaluate

ROOT = Path(r"d:\context\context-keeper-main")
SOURCE = ROOT / "experiments/results/raw/unlearning_20261025_113224Z.json"
POLICY = "P3 本方案"


def load_base() -> dict:
    return json.loads(SOURCE.read_text(encoding="utf-8"))


def test_legacy_without_declaration_passes() -> None:
    document = load_base()
    document.pop("expected_trials", None)
    assert evaluate(document, POLICY)["passed"], "无声明时应保持旧行为"


def test_declared_rounds_match() -> None:
    document = load_base()
    document["expected_trials"] = 3
    assert evaluate(document, POLICY)["passed"], "声明与实际一致时应通过"


def test_truncated_rounds_rejected() -> None:
    document = load_base()
    document["expected_trials"] = 3
    document["trials"] = document["trials"][:2]
    result = evaluate(document, POLICY)
    assert not result["passed"], "三轮裁成两轮必须被拒绝"
    assert "轮次截断" in result["reason"], result["reason"]


def test_non_contiguous_rounds_rejected() -> None:
    document = load_base()
    document["expected_trials"] = 3
    document = copy.deepcopy(document)
    document["trials"][2]["trial"] = 2
    result = evaluate(document, POLICY)
    assert not result["passed"], "轮次编号重复必须被拒绝"
    assert "编号不连续" in result["reason"], result["reason"]


if __name__ == "__main__":
    tests = [
        test_legacy_without_declaration_passes,
        test_declared_rounds_match,
        test_truncated_rounds_rejected,
        test_non_contiguous_rounds_rejected,
    ]
    for test in tests:
        test()
        print("[PASS]", test.__name__)
    print("all %d checks passed" % len(tests))
