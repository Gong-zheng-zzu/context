# -*- coding: utf-8 -*-
"""下载并解析 LoCoMo（ACL 2024，长期对话记忆基准），转成可入库的语料与查询。

只做数据准备与结构校验，不写库、不改服务。
"""

import io
import json
import sys
from pathlib import Path

import requests

sys.stdout = io.TextIOWrapper(sys.stdout.buffer, encoding="utf-8")

RAW = "https://raw.githubusercontent.com/snap-research/locomo/main/data/locomo10.json"
OUT = Path("experiments/datasets/external/locomo/locomo10.json")


def download():
    OUT.parent.mkdir(parents=True, exist_ok=True)
    if OUT.exists() and OUT.stat().st_size > 100_000:
        print("已存在，跳过下载：%s (%.1f KB)" % (OUT, OUT.stat().st_size / 1024))
        return
    response = requests.get(RAW, timeout=60)
    response.raise_for_status()
    OUT.write_bytes(response.content)
    print("下载完成：%s (%.1f KB)" % (OUT, OUT.stat().st_size / 1024))


def summarize():
    data = json.loads(OUT.read_text(encoding="utf-8"))
    print("样本数:", len(data))
    sample = data[0]
    print("顶层键:", list(sample.keys())[:12])

    conversation = sample.get("conversation") or {}
    session_keys = [k for k in conversation.keys() if k.startswith("session_") and not k.endswith("date_time")]
    total_turns = 0
    for key in session_keys:
        turns = conversation[key] or []
        total_turns += len(turns)
    print("第一段对话：%d 个 session，%d 轮发言" % (len(session_keys), total_turns))
    first_turns = conversation[session_keys[0]][:3]
    print("首 session 样例:", json.dumps(first_turns, ensure_ascii=False)[:300])

    qa = sample.get("qa") or []
    print("第一段 QA 数:", len(qa))
    print("QA 样例:", json.dumps(qa[0], ensure_ascii=False)[:300] if qa else "无")

    categories = {}
    for item in qa:
        categories[item.get("category")] = categories.get(item.get("category"), 0) + 1
    print("类别分布:", categories)

    totals = [len(s.get("qa") or []) for s in data]
    print("每段 QA 数:", totals, "总计", sum(totals))


if __name__ == "__main__":
    download()
    summarize()
