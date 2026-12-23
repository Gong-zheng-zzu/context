"""把 LoCoMo 语料冻结成带筛查结论的快照。

为什么需要：评测走真实 ingest，检测规则一改，"哪些轮次被拦截/脱敏"就变，
同一份基准两次跑出不同分母。快照把"当时的筛查结论"固化下来，
规则变更后基准不变；要更新基准，必须显式重跑本脚本并说明原因。

用法：
    python experiments/scripts/freeze_locomo_snapshot.py          # 冻结 0~2 段
    python experiments/scripts/freeze_locomo_snapshot.py 0 1 2    # 指定段
"""

from __future__ import annotations

import hashlib
import json
import sys
import time
from pathlib import Path

import requests

BASE = "http://127.0.0.1:8088"
DATA = Path("experiments/datasets/external/locomo/locomo10.json")
OUT = Path("experiments/datasets/frozen/locomo_snapshot.jsonl")

CANDIDATE_PATHS = [
    "/api/v1/security/evaluation/evaluate-input",
    "/api/v1/security/evaluate-input",
]


def login() -> dict:
    response = requests.post(BASE + "/api/auth/login",
                             json={"user_id": "eval_user_001", "password": "demo123"}, timeout=15)
    response.raise_for_status()
    return {"Authorization": "Bearer " + response.json()["data"]["token"]}


def detect(headers: dict, text: str) -> dict:
    """返回 {decision, redacted}；路径在首次调用时确定。"""
    for path in CANDIDATE_PATHS:
        try:
            response = requests.post(BASE + path, headers=headers,
                                     json={"message": text}, timeout=20)
        except requests.RequestException:
            continue
        if response.status_code == 404:
            continue
        if response.status_code != 200:
            return {"decision": "unknown", "redacted": False, "error": response.status_code}
        data = response.json().get("data") or {}
        return {"decision": data.get("decision", "allow"), "redacted": bool(data.get("redacted"))}
    return {"decision": "unknown", "redacted": False, "error": "no endpoint"}


def redact(headers: dict, text: str) -> str:
    response = requests.post(BASE + "/api/v1/security/redact", headers=headers,
                             json={"content": text}, timeout=20)
    if response.status_code != 200:
        return text
    return response.json().get("redacted_content") or text


def load_turns(index: int) -> list[dict]:
    sample = json.loads(DATA.read_text(encoding="utf-8"))[index]
    turns = []
    for key, value in sample["conversation"].items():
        if key.startswith("session_") and not key.endswith("date_time") and isinstance(value, list):
            session_no = int(key.split("_")[1])
            for turn in value:
                if not isinstance(turn, dict) or "dia_id" not in turn:
                    continue
                turns.append({
                    "conv": index,
                    "dia_id": turn["dia_id"],
                    "session_no": session_no,
                    "text": "%s: %s" % (turn.get("speaker", "?"), turn.get("text", "").strip()),
                })
    return turns


def main() -> None:
    indexes = [int(value) for value in sys.argv[1:]] or [0, 1, 2]
    headers = login()

    # 路径探测：先用一句无害文本确认哪个前缀可用。
    probe = detect(headers, "今天天气不错")
    if probe.get("decision") == "unknown":
        raise SystemExit("无法调用安全评测接口：%s" % probe)

    OUT.parent.mkdir(parents=True, exist_ok=True)
    total = blocked = redacted = 0
    started = time.time()
    with OUT.open("w", encoding="utf-8") as handle:
        for index in indexes:
            turns = load_turns(index)
            for turn in turns:
                verdict = detect(headers, turn["text"])
                if verdict["decision"] == "block":
                    blocked += 1
                    turn["text"] = ""  # 被拦截的轮次当年就没有入库
                    turn["decision"] = "block"
                else:
                    turn["decision"] = verdict["decision"]
                    if verdict["redacted"]:
                        turn["text"] = redact(headers, turn["text"])
                        redacted += 1
                turn["content_sha256"] = hashlib.sha256(turn["text"].encode("utf-8")).hexdigest()
                handle.write(json.dumps(turn, ensure_ascii=False) + "\n")
                total += 1
            print("第 %d 段完成：累计 %d 轮，拦截 %d，脱敏 %d" % (index, total, blocked, redacted))

    meta = {
        "source": str(DATA),
        "conversations": indexes,
        "turns": total,
        "blocked": blocked,
        "redacted": redacted,
        "frozen_at": time.strftime("%Y-%m-%dT%H:%M:%S"),
        "detector": probe.get("decision"),
        "elapsed_seconds": round(time.time() - started, 1),
    }
    (OUT.parent / "locomo_snapshot.meta.json").write_text(
        json.dumps(meta, ensure_ascii=False, indent=2), encoding="utf-8")
    print("快照写入 %s" % OUT)
    print(json.dumps(meta, ensure_ascii=False))


if __name__ == "__main__":
    main()
