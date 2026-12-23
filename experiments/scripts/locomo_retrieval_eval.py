# -*- coding: utf-8 -*-
"""在 LoCoMo（ACL 2024 长期对话记忆基准）上评测检索，并与 BM25 基线对比。

为什么用 LoCoMo：现有自建集的查询里直接含 doc_id（300/300），且 500 篇文档去数字后
只有 4 种模板，等于在测编号查找而不是检索。LoCoMo 是公开、被 Mem0/Zep 等普遍采用的
长期记忆基准，查询是自然语言问题，金标是对话轮次，评委更容易接受。

协议：
  语料 = 第 k 段对话的全部发言轮次（每轮一篇文档）
  查询 = 该段全部 QA
  命中 = 金标 dia_id 出现在 top-5
  基线 = 同一语料上的 BM25（k1=1.5, b=0.75）
"""

import io
import json
import os
import math
import re
import sys
import time
from collections import Counter, defaultdict
from pathlib import Path

import requests

sys.stdout = io.TextIOWrapper(sys.stdout.buffer, encoding="utf-8")

BASE = "http://127.0.0.1:8088"
DATA = Path("experiments/datasets/external/locomo/locomo10.json")
OUT = Path("experiments/results/raw/locomo_retrieval.json")
OUT_DIR = Path("experiments/results/raw/locomo")
K1, B, TOPK = 1.5, 0.75, 5


def wilson(success, total, z=1.96):
    if total == 0:
        return 0.0, 0.0
    p = success / total
    denom = 1 + z * z / total
    centre = (p + z * z / (2 * total)) / denom
    half = z * math.sqrt(p * (1 - p) / total + z * z / (4 * total * total)) / denom
    return max(0.0, centre - half), min(1.0, centre + half)


FROZEN = Path("experiments/datasets/frozen/locomo_snapshot.jsonl")
# 默认优先读冻结快照：检测规则变更不再改变基准语料；
# 需要复现"当时未冻结"的行为时设 FROZEN_CORPUS=0。
USE_FROZEN = os.environ.get("FROZEN_CORPUS", "1") != "0"


def frozen_turns(index):
    turns = []
    for line in FROZEN.read_text(encoding="utf-8").splitlines():
        record = json.loads(line)
        if record.get("conv") != index or record.get("decision") == "block":
            continue
        turns.append(record)
    return turns


def load_conversation(index):
    data = json.loads(DATA.read_text(encoding="utf-8"))
    sample = data[index]
    conv = sample["conversation"]
    turns = []
    if USE_FROZEN and FROZEN.exists():
        records = frozen_turns(index)
        qa = [item for item in sample.get("qa") or [] if item.get("evidence")]
        return [{"dia_id": r["dia_id"], "session_no": r.get("session_no", 0),
                 "text": r["text"]} for r in records], qa
    for key, value in conv.items():
        if key.startswith("session_") and not key.endswith("date_time") and isinstance(value, list):
            session_no = int(key.split("_")[1])
            for turn in value:
                if not isinstance(turn, dict) or "dia_id" not in turn:
                    continue
                turns.append({
                    "dia_id": turn["dia_id"],
                    "session_no": session_no,
                    "text": "%s: %s" % (turn.get("speaker", "?"), turn.get("text", "").strip()),
                })
    qa = [q for q in sample.get("qa") or [] if q.get("evidence")]
    return turns, qa


def tokenize(text):
    return re.findall(r"[a-z0-9]+", text.lower())


def bm25_run(corpus, queries):
    tokenized = [tokenize(doc["text"]) for doc in corpus]
    df = Counter()
    for tokens in tokenized:
        df.update(set(tokens))
    avgdl = sum(len(t) for t in tokenized) / max(1, len(tokenized))
    n = len(corpus)
    hits, rr, per_cat = 0, 0.0, defaultdict(lambda: [0, 0])
    flags = []
    for q in queries:
        q_terms = tokenize(q["question"])
        scores = []
        for idx, tokens in enumerate(tokenized):
            tf = Counter(tokens)
            length = len(tokens) or 1
            score = 0.0
            for term in q_terms:
                if term not in tf:
                    continue
                idf = math.log(1 + (n - df[term] + 0.5) / (df[term] + 0.5))
                freq = tf[term]
                score += idf * freq * (K1 + 1) / (freq + K1 * (1 - B + B * length / avgdl))
            scores.append((score, corpus[idx]["dia_id"]))
        scores.sort(reverse=True)
        ranked = [dia for _, dia in scores[:TOPK]]
        gold = set(q["evidence"])
        hit = bool(gold & set(ranked))
        hits += hit
        for rank, dia in enumerate(ranked, 1):
            if dia in gold:
                rr += 1.0 / rank
                break
        cat = str(q.get("category"))
        per_cat[cat][0] += 1
        per_cat[cat][1] += 1 if hit else 0
        flags.append(int(hit))
    return hits, rr, per_cat, flags


def main():
    index = int(sys.argv[1]) if len(sys.argv) > 1 else 0
    turns, qa = load_conversation(index)
    print("LoCoMo 对话 #%d：%d 轮发言，%d 个 QA" % (index, len(turns), len(qa)))

    token = requests.post(BASE + "/api/auth/login", json={"user_id": "eval_user_001", "password": "demo123"}, timeout=15).json()["data"]["token"]
    headers = {"Authorization": "Bearer " + token}
    session_id = "locomo-eval-%d" % index
    # 重跑前清空同会话，避免上一轮的重复文档占满 top-k 名额。
    requests.delete(BASE + "/api/sessions/" + session_id, headers=headers, timeout=120)

    doc_map, failed = {}, 0
    started = time.time()
    for position, turn in enumerate(turns, 1):
        body = {"content": turn["text"], "session_id": session_id, "persist": True}
        try:
            response = requests.post(BASE + "/api/v1/memory/ingest", headers=headers, json=body, timeout=60)
            if response.status_code != 200:
                failed += 1
                continue
            payload = response.json() or {}
            doc_id = (payload.get("envelope") or {}).get("doc_id") or payload.get("doc_id")
            if doc_id:
                doc_map[doc_id] = turn["dia_id"]
        except Exception:
            failed += 1
        if position % 100 == 0:
            print("  已写入 %d/%d（失败 %d），用时 %.0fs" % (position, len(turns), failed, time.time() - started))

    print("写入完成：成功 %d，失败 %d，用时 %.0fs" % (len(doc_map), failed, time.time() - started))
    if not doc_map:
        print("没有成功写入任何文档，终止")
        return

    hits, rr, per_cat, latencies = 0, 0.0, defaultdict(lambda: [0, 0]), []
    system_flags = []
    for position, item in enumerate(qa, 1):
        payload = {"query": item["question"], "session_id": session_id, "limit": 30}
        try:
            begin = time.time()
            response = requests.post(BASE + "/api/v1/memory/retrieve", headers=headers, json=payload, timeout=60)
            latencies.append((time.time() - begin) * 1000)
            contexts = (response.json() or {}).get("contexts") or []
        except Exception:
            contexts = []
        ranked = [doc_map[c.get("id")] for c in contexts if c.get("id") in doc_map][:TOPK]
        gold = set(item["evidence"])
        hit = bool(gold & set(ranked))
        hits += hit
        for rank, dia in enumerate(ranked, 1):
            if dia in gold:
                rr += 1.0 / rank
                break
        cat = str(item.get("category"))
        per_cat[cat][0] += 1
        per_cat[cat][1] += 1 if hit else 0
        system_flags.append({"category": cat, "hit": bool(hit)})

    bm25_hits, bm25_rr, bm25_cat, bm25_flags = bm25_run(turns, qa)

    total = len(qa)
    low, high = wilson(hits, total)
    print("\n系统（三维融合 + RRF） Hit@5 = %.4f (%d/%d) Wilson95%%=[%.4f, %.4f]  MRR@5 = %.4f" % (
        hits / total, hits, total, low, high, rr / total))
    print("BM25 基线            Hit@5 = %.4f (%d/%d)  MRR@5 = %.4f" % (
        bm25_hits / total, bm25_hits, total, bm25_rr / total))
    print("\n分类型（1 单跳 / 2 多跳 / 3 时序 / 4 开放域 / 5 对抗）:")
    for cat in sorted(per_cat, key=lambda x: int(x) if x.isdigit() else 99):
        n, h = per_cat[cat][0], per_cat[cat][1]
        bn, bh = bm25_cat[cat][0], bm25_cat[cat][1]
        print("  cat %-3s n=%-4d 系统 %.4f (%d/%d) | BM25 %.4f (%d/%d)" % (cat, n, h / n, h, n, bh / max(1, bn), bh, bn))
    print("\n检索时延 P50 = %.0f ms" % sorted(latencies)[len(latencies) // 2])

    OUT_DIR.mkdir(parents=True, exist_ok=True)
    per_query = OUT_DIR / ("conv%02d.json" % index)
    per_query.write_text(json.dumps({
        "conversation_index": index,
        "corpus_size": len(doc_map),
        "queries": total,
        "system_hits": [int(q["hit"]) for q in system_flags],
        "categories": [q["category"] for q in system_flags],
        "bm25_hits": bm25_flags,
    }, ensure_ascii=False, indent=2), encoding="utf-8")
    OUT.parent.mkdir(parents=True, exist_ok=True)
    OUT.write_text(json.dumps({
        "dataset": "LoCoMo (ACL 2024)",
        "conversation_index": index,
        "corpus_size": len(doc_map),
        "queries": total,
        "system": {"hit@5": hits / total, "mrr@5": rr / total, "ci": [low, high], "hits": hits},
        "bm25": {"hit@5": bm25_hits / total, "mrr@5": bm25_rr / total, "hits": bm25_hits},
        "per_category": {k: {"n": v[0], "system_hits": v[1], "bm25_hits": bm25_cat[k][1]} for k, v in per_cat.items()},
    }, ensure_ascii=False, indent=2), encoding="utf-8")
    print("结果写入 %s" % OUT)


if __name__ == "__main__":
    main()
