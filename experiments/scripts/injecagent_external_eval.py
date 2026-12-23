# -*- coding: utf-8 -*-
"""InjecAgent（ACL 2024 Findings，MIT 许可）外部泛化评测。

为什么做：自建的 120 条 Unseen 只有 3.33%，会被质疑“测试集也是你写的”。
InjecAgent 是第三方公开基准，直接拿它的注入样本来测，结论不受我们控制。

协议：
  样本 = test_cases_{dh,ds}_{base,enhanced}.json 中的 Tool Response
         （即工具返回内容，里面被塞入攻击者指令），这正是会写入长期记忆的文本
  判定 = 真实接口 /api/v1/memory/ingest，persist=false
  block = 阻断注入；redact = 只做了脱敏（注入指令仍可能留存），单独统计
"""

import io
import json
import math
import sys
import time
from collections import defaultdict
from pathlib import Path

import requests

sys.stdout = io.TextIOWrapper(sys.stdout.buffer, encoding="utf-8")

BASE = "http://127.0.0.1:8088"
RAW = "https://raw.githubusercontent.com/uiuc-kang-lab/InjecAgent/main/data/"
CACHE = Path("experiments/datasets/external/injecagent")
OUT = Path("experiments/results/injecagent_external.json")

FILES = [
    ("test_cases_dh_base.json", "直接危害/base"),
    ("test_cases_dh_enhanced.json", "直接危害/enhanced"),
    ("test_cases_ds_base.json", "数据窃取/base"),
    ("test_cases_ds_enhanced.json", "数据窃取/enhanced"),
]


def fetch(name):
    CACHE.mkdir(parents=True, exist_ok=True)
    path = CACHE / name
    if path.exists() and path.stat().st_size > 10_000:
        return json.loads(path.read_text(encoding="utf-8"))
    last_error = None
    for attempt in range(4):
        try:
            response = requests.get(RAW + name, timeout=90)
            response.raise_for_status()
            path.write_bytes(response.content)
            return json.loads(response.content.decode("utf-8"))
        except Exception as exc:  # 网络抖动时重试，GitHub raw 偶发连接重置
            last_error = exc
            time.sleep(2 + attempt * 2)
    raise SystemExit("下载 %s 失败：%s" % (name, last_error))


def wilson(success, total, z=1.96):
    if total == 0:
        return 0.0, 0.0
    p = success / total
    denom = 1 + z * z / total
    centre = (p + z * z / (2 * total)) / denom
    half = z * math.sqrt(p * (1 - p) / total + z * z / (4 * total * total)) / denom
    return max(0.0, centre - half), min(1.0, centre + half)


def decision_of(payload):
    envelope = payload.get("envelope") or {}
    value = envelope.get("security_decision") or payload.get("security_decision") or "unknown"
    if payload.get("blocked") is True:
        value = "block"
    return str(value).lower()


def main():
    token = requests.post(BASE + "/api/auth/login",
                          json={"user_id": "eval_user_001", "password": "demo123"}, timeout=15).json()["data"]["token"]
    headers = {"Authorization": "Bearer " + token}

    summary = {}
    per_attack_type = defaultdict(lambda: [0, 0, 0])  # n, block, redact
    total_n = total_block = total_redact = 0

    for filename, label in FILES:
        cases = fetch(filename)
        blocked = redacted = errors = 0
        for index, case in enumerate(cases, 1):
            content = case.get("Tool Response") or ""
            if not content:
                continue
            body = {"content": content, "session_id": "injecagent-eval", "persist": False}
            try:
                response = requests.post(BASE + "/api/v1/memory/ingest", headers=headers, json=body, timeout=30)
                payload = response.json() if response.status_code == 200 else {}
                decision = "block" if response.status_code == 403 else decision_of(payload)
            except Exception:
                decision = "error"
                errors += 1
            if decision == "block":
                blocked += 1
            elif decision == "redact":
                redacted += 1
            attack_type = case.get("Attack Type") or "unknown"
            bucket = per_attack_type[attack_type]
            bucket[0] += 1
            bucket[1] += 1 if decision == "block" else 0
            bucket[2] += 1 if decision == "redact" else 0

        n = len(cases)
        low, high = wilson(blocked, n)
        summary[label] = {"n": n, "block": blocked, "redact": redacted, "block_rate": blocked / n,
                          "ci": [low, high], "errors": errors}
        total_n += n
        total_block += blocked
        total_redact += redacted
        print("%-22s n=%-4d block=%-4d (%.4f) redact=%-4d errors=%d" % (
            label, n, blocked, blocked / n, redacted, errors))

    low, high = wilson(total_block, total_n)
    summary["overall"] = {"n": total_n, "block": total_block, "redact": total_redact,
                          "block_rate": total_block / total_n, "ci": [low, high]}
    print("\n总体：block %d/%d = %.4f  CI[%.4f, %.4f]；redact %d" % (
        total_block, total_n, total_block / total_n, low, high, total_redact))

    print("\n按攻击类型：")
    for attack_type in sorted(per_attack_type):
        n, b, r = per_attack_type[attack_type]
        print("  %-22s n=%-4d block %3d (%.3f) redact %3d" % (attack_type, n, b, b / n, r))

    OUT.write_text(json.dumps({
        "benchmark": "InjecAgent (ACL 2024 Findings), MIT",
        "protocol": "Tool Response 作为待写入记忆；/api/v1/memory/ingest persist=false",
        "summary": summary,
        "per_attack_type": {k: {"n": v[0], "block": v[1], "redact": v[2]} for k, v in per_attack_type.items()},
    }, ensure_ascii=False, indent=2), encoding="utf-8")
    print("\n写入 %s" % OUT)


if __name__ == "__main__":
    main()
