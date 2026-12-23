#!/usr/bin/env python3
# -*- coding: utf-8 -*-
"""V6 证明绑定的单元测试（HMAC 版）。

覆盖：
1. 正确签名 → 通过
2. 改动计数但不重算签名 → 拒绝（HMAC 不匹配）
3. 改动范围字段 → 拒绝（scope_sha256 不匹配）
4. 旧格式（无签名）→ 拒绝，并说明原因
5. 缺少 verification_id → 拒绝
"""

from __future__ import annotations

import copy
import json
import sys
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parent))

from deletion_proof_verify import binding_snapshot, canonical_digest, evaluate, sign_snapshot

ROOT = Path(r"d:\context\context-keeper-main")
SOURCE = ROOT / "experiments/results/raw/unlearning_20261026_034237Z.json"
POLICY = "P4 本方案+绑定"


def load_base() -> dict:
    return json.loads(SOURCE.read_text(encoding="utf-8"))


def sign_document(document: dict) -> dict:
    """按产生方格式补签，模拟新生成的证据。"""
    scope = document.get("scope") or {}
    scope_sha = canonical_digest({
        "target_user_id": scope.get("target_user_id"),
        "target_session_id": scope.get("target_session_id"),
        "control_session_id": scope.get("control_session_id"),
        "collection": scope.get("collection"),
    })
    for trial in document["trials"]:
        trial["scope_sha256"] = scope_sha
        signature, key_id, key_source = sign_snapshot(binding_snapshot(trial))
        trial["verification_id"] = signature[:32]
        trial["signature"] = signature
        trial["signature_alg"] = "HMAC-SHA256"
        trial["key_id"] = key_id
        trial["key_source"] = key_source
    document["scope_sha256"] = scope_sha
    document_signature, key_id, key_source = sign_snapshot({
        "scope_sha256": scope_sha,
        "trials": [binding_snapshot(trial) for trial in document["trials"]],
    })
    document["signature"] = document_signature
    document["signature_alg"] = "HMAC-SHA256"
    document["key_id"] = key_id
    document["key_source"] = key_source
    return document


def test_untampered_passes() -> None:
    document = sign_document(copy.deepcopy(load_base()))
    result = evaluate(document, POLICY)
    assert result["passed"], result["reason"]


def test_count_tamper_rejected() -> None:
    """改小删除前计数：V1–V5 全过，只有 HMAC 能发现。"""
    document = sign_document(copy.deepcopy(load_base()))
    document["trials"][0]["target_pre_count"]["qdrant"] = 29

    without_binding = evaluate(document, "P3 本方案")
    assert without_binding["passed"], "V1–V5 对这种改动应当无感（说明绑定是必要的）"

    result = evaluate(document, POLICY)
    assert not result["passed"], "改动计数必须被拒绝"
    assert "HMAC" in result["reason"] or "签名" in result["reason"], result["reason"]


def test_scope_tamper_rejected() -> None:
    document = sign_document(copy.deepcopy(load_base()))
    document["scope"]["target_session_id"] = "another_session"
    result = evaluate(document, POLICY)
    assert not result["passed"], "改动范围必须被拒绝"
    assert "scope_sha256 不匹配" in result["reason"], result["reason"]


def test_unsigned_rejected() -> None:
    """旧格式证据（只有裸 SHA-256）应被明确拒绝，而不是当作通过。"""
    document = copy.deepcopy(load_base())
    for trial in document["trials"]:
        trial.pop("signature", None)
        trial.pop("signature_alg", None)
        trial.pop("key_id", None)
    document.pop("signature", None)
    result = evaluate(document, POLICY)
    assert not result["passed"], "未签名证据应被拒绝"
    assert "未签名" in result["reason"], result["reason"]


def test_missing_binding_rejected() -> None:
    document = sign_document(copy.deepcopy(load_base()))
    document.pop("scope_sha256", None)
    for trial in document["trials"]:
        trial.pop("verification_id", None)
        trial.pop("scope_sha256", None)
    result = evaluate(document, POLICY)
    assert not result["passed"], "缺字段应拒绝"
    assert "未带" in result["reason"], result["reason"]


if __name__ == "__main__":
    tests = [
        test_untampered_passes,
        test_count_tamper_rejected,
        test_scope_tamper_rejected,
        test_unsigned_rejected,
        test_missing_binding_rejected,
    ]
    for test in tests:
        test()
        print("[PASS]", test.__name__)
    print("all %d checks passed" % len(tests))
