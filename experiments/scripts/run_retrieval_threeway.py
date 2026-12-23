# -*- coding: utf-8 -*-
"""三源消融：vector / vector+bm25 / three_way 在同一批查询上的配对比较。

为什么能逐查询配对：`/api/v1/memory/retrieve` 的 retrieval_metadata 里带有
`source_rankings`（每个来源对每个候选文档给出的名次），因此一次请求即可同时得到
单路排名与融合排名，不需要分别调用三套服务，也不存在跨请求的语料漂移。

协议：
  语料 = LoCoMo 某段对话的全部发言轮次（每轮一篇文档，写入真实 /memory/ingest）
  查询 = 该段的全部 QA（金标为 dia_id）
  配置 = ① vector  ② bm25  ③ vector+bm25  ④ three_way（系统默认）
  指标 = Hit@5、MRR@5；three_way 与 vector 做精确 McNemar

用法：
    python experiments/scripts/run_retrieval_threeway.py --convs 0,1,2
"""

from __future__ import annotations

import argparse
import json
import os
import math
import sys
import time
from pathlib import Path

import requests

BASE = "http://127.0.0.1:8088"
DATA = Path("experiments/datasets/external/locomo/locomo10.json")
OUT = Path("experiments/results/retrieval_threeway.json")
K = 60.0
TOPK = 5
SOURCES = ["vector", "bm25", "graph_2hop"]
# 与服务端 SourceWeights 保持一致：等权（降权 0.5 已实测无收益）。
WEIGHTS = {"vector": 1.0, "bm25": 1.0, "graph_2hop": 1.0}


def wilson(success: int, total: int, z: float = 1.96):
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


def load_conversation(index: int):
    data = json.loads(DATA.read_text(encoding="utf-8"))
    sample = data[index]
    turns = []
    if USE_FROZEN and FROZEN.exists():
        records = frozen_turns(index)
        qa = [item for item in sample.get("qa") or [] if item.get("evidence")]
        return [{"dia_id": r["dia_id"], "session_no": r.get("session_no", 0),
                 "text": r["text"]} for r in records], qa
    for key, value in sample["conversation"].items():
        if key.startswith("session_") and not key.endswith("date_time") and isinstance(value, list):
            for turn in value:
                if not isinstance(turn, dict) or "dia_id" not in turn:
                    continue
                turns.append({
                    "dia_id": turn["dia_id"],
                    "text": "%s: %s" % (turn.get("speaker", "?"), turn.get("text", "").strip()),
                })
    qa = [item for item in sample.get("qa") or [] if item.get("evidence")]
    return turns, qa


def login() -> dict:
    token = requests.post(BASE + "/api/auth/login",
                          json={"user_id": "eval_user_001", "password": "demo123"}, timeout=15).json()["data"]["token"]
    return {"Authorization": "Bearer " + token}


def ingest(headers: dict, session_id: str, turns: list[dict]) -> dict:
    requests.delete(BASE + "/api/sessions/" + session_id, headers=headers, timeout=180)
    mapping, failed = {}, 0
    started = time.time()
    for position, turn in enumerate(turns, 1):
        try:
            response = requests.post(BASE + "/api/v1/memory/ingest", headers=headers, timeout=60,
                                     json={"content": turn["text"], "session_id": session_id, "persist": True})
            if response.status_code != 200:
                failed += 1
                continue
            payload = response.json() or {}
            doc_id = (payload.get("envelope") or {}).get("doc_id") or payload.get("doc_id")
            if doc_id:
                mapping[doc_id] = turn["dia_id"]
        except Exception:
            failed += 1
        if position % 200 == 0:
            print("    写入 %d/%d（失败 %d）%.0fs" % (position, len(turns), failed, time.time() - started))
    print("    写入完成 %d/%d，失败 %d，%.0fs" % (len(mapping), len(turns), failed, time.time() - started))
    return mapping


def subset_order(rankings: dict, sources: list[str], doc_map: dict,
                 weights: dict | None = None) -> list[str]:
    """按指定来源子集的 RRF 分数排序，返回 dia_id 序列。"""
    used = weights if weights is not None else WEIGHTS
    scores: dict[str, float] = {}
    for source in sources:
        weight = used.get(source, 1.0)
        for doc_id, rank in (rankings.get(source) or {}).items():
            scores[doc_id] = scores.get(doc_id, 0.0) + weight / (K + float(rank))
    ordered = sorted(scores.items(), key=lambda pair: (-pair[1], pair[0]))
    return [doc_map[doc_id] for doc_id, _ in ordered if doc_id in doc_map]


def hit_and_rr(ranked: list[str], gold: set[str]) -> tuple[bool, float]:
    top = ranked[:TOPK]
    if gold & set(top):
        for position, dia in enumerate(top, 1):
            if dia in gold:
                return True, 1.0 / position
        return True, 0.0
    return False, 0.0


def main() -> None:
    parser = argparse.ArgumentParser()
    parser.add_argument("--convs", default="0,1,2")
    parser.add_argument("--limit", type=int, default=30)
    args = parser.parse_args()

    headers = login()
    # three_way_equal 与 three_way 用同一份 rankings 只换权重，
    # 这样"降权是否有用"是同一请求内的配对比较，不受语料重灌影响。
    equal = {"vector": 1.0, "bm25": 1.0, "graph_2hop": 1.0}
    configs = {
        "vector_only": (["vector"], WEIGHTS),
        "bm25_only": (["bm25"], WEIGHTS),
        "vector_bm25": (["vector", "bm25"], WEIGHTS),
        "three_way": (["vector", "bm25", "graph_2hop"], WEIGHTS),
        "three_way_equal": (["vector", "bm25", "graph_2hop"], equal),
    }
    stats = {name: {"hits": 0, "rr": 0.0, "flags": []} for name in configs}
    per_category: dict[str, list[int]] = {}
    flags_path = Path("experiments/results/raw/threeway_flags_%s.jsonl" % args.convs.replace(",", "-"))
    flags_path.parent.mkdir(parents=True, exist_ok=True)
    flags_file = flags_path.open("w", encoding="utf-8")
    total, missing_rankings = 0, 0
    started = time.time()

    for conv_index in [int(item) for item in args.convs.split(",") if item.strip()]:
        turns, qa = load_conversation(conv_index)
        session_id = "locomo-threeway-%d" % conv_index
        print("对话 #%d：%d 轮，%d 查询" % (conv_index, len(turns), len(qa)))
        doc_map = ingest(headers, session_id, turns)
        if not doc_map:
            print("  写入全失败，跳过")
            continue

        for position, item in enumerate(qa, 1):
            # limit 只控制返回行数，分路排名来自融合阶段的全量候选，
            # 因此取 5 行即可，避免为了拿到排名而多传 25 条正文。
            response = requests.post(BASE + "/api/v1/memory/retrieve", headers=headers, timeout=60,
                                     json={"query": item["question"], "session_id": session_id, "limit": 5})
            payload = response.json() or {}
            rankings = (payload.get("retrieval_metadata") or {}).get("source_rankings") or {}
            if not rankings:
                missing_rankings += 1
            gold = set(item["evidence"])
            total += 1
            category = str(item.get("category"))

            for name, (sources, weights) in configs.items():
                ranked = subset_order(rankings, sources, doc_map, weights)
                hit, rr = hit_and_rr(ranked, gold)
                stats[name]["hits"] += int(hit)
                stats[name]["rr"] += rr
                stats[name]["flags"].append(bool(hit))

            per_category.setdefault(category, [0, 0])
            per_category[category][0] += 1
            per_category[category][1] += int(stats["three_way"]["flags"][-1])

            # 逐查询落盘，便于分段运行后再合并，也便于复核独中样本
            flags_file.write(json.dumps({
                "conv": conv_index,
                "query": item["question"],
                "category": category,
                "gold": sorted(gold),
                "vector": stats["vector_only"]["flags"][-1],
                "bm25": stats["bm25_only"]["flags"][-1],
                "vector_bm25": stats["vector_bm25"]["flags"][-1],
                "three_way": stats["three_way"]["flags"][-1],
            }, ensure_ascii=False) + "\n")
            flags_file.flush()

            if position % 100 == 0:
                print("    查询 %d/%d，%.0fs" % (position, len(qa), time.time() - started))

    flags_file.close()
    if total == 0:
        raise SystemExit("没有完成任何查询")

    summary = {}
    for name, data in stats.items():
        hit = data["hits"]
        low, high = wilson(hit, total)
        summary[name] = {"n": total, "hit": hit, "hit_at_5": hit / total,
                         "ci": [low, high], "mrr_at_5": data["rr"] / total}

    def mcnemar(first: str, second: str) -> dict:
        only_first = sum(1 for a, b in zip(stats[first]["flags"], stats[second]["flags"]) if a and not b)
        only_second = sum(1 for a, b in zip(stats[first]["flags"], stats[second]["flags"]) if b and not a)
        total_discordant = only_first + only_second
        if total_discordant == 0:
            return {"a_only": 0, "b_only": 0, "discordant": 0, "p_value": 1.0}
        tail = sum(math.comb(total_discordant, k)
                   for k in range(0, min(only_first, only_second) + 1)) / (2 ** total_discordant)
        return {"a_only": only_first, "b_only": only_second,
                "discordant": total_discordant, "p_value": min(1.0, 2 * tail)}

    # 精确 McNemar：three_way vs vector_only
    b = sum(1 for a, c in zip(stats["three_way"]["flags"], stats["vector_only"]["flags"]) if a and not c)
    c_count = sum(1 for a, c in zip(stats["three_way"]["flags"], stats["vector_only"]["flags"]) if c and not a)
    discordant = b + c_count
    if discordant == 0:
        p_value = 1.0
    else:
        tail = sum(math.comb(discordant, k) for k in range(0, min(b, c_count) + 1)) / (2 ** discordant)
        p_value = min(1.0, 2 * tail)

    result = {
        "generated_at": time.strftime("%Y-%m-%dT%H:%M:%S"),
        "dataset": "LoCoMo（公开基准）",
        "conversations": args.convs,
        "candidate_pool_limit": args.limit,
        "rrf_k": K,
        "topk": TOPK,
        "queries": total,
        "queries_without_rankings": missing_rankings,
        "summary": summary,
        "mcnemar_three_way_vs_vector": {
            "three_way_only": b, "vector_only_only": c_count,
            "discordant": discordant, "p_value": p_value,
        },
        # 同一份 rankings 上"图谱降权 0.5"与"等权"的配对比较
        "mcnemar_three_way_weighted_vs_equal": mcnemar("three_way", "three_way_equal"),
        "delta_pp_weighted_vs_equal":
            (summary["three_way"]["hit_at_5"] - summary["three_way_equal"]["hit_at_5"]) * 100,
        "delta_pp_vs_vector": (summary["three_way"]["hit_at_5"] - summary["vector_only"]["hit_at_5"]) * 100,
        "per_category_three_way": {
            key: {"n": value[0], "hit": value[1], "hit_at_5": value[1] / value[0]}
            for key, value in sorted(per_category.items())
        },
    }
    OUT.write_text(json.dumps(result, ensure_ascii=False, indent=2), encoding="utf-8")

    print("\n查询 %d 条，缺分路排名的请求 %d 次" % (total, missing_rankings))
    for name in ["vector_only", "bm25_only", "vector_bm25", "three_way", "three_way_equal"]:
        row = summary[name]
        print("  %-16s Hit@5=%.4f (%d/%d) MRR=%.4f CI=[%.4f, %.4f]"
              % (name, row["hit_at_5"], row["hit"], row["n"], row["mrr_at_5"], row["ci"][0], row["ci"][1]))
    weighted = result["mcnemar_three_way_weighted_vs_equal"]
    print("  降权 0.5 − 等权 = %+.2f pp，McNemar p=%.4g（独中 %d : %d）"
          % (result["delta_pp_weighted_vs_equal"], weighted["p_value"],
             weighted["a_only"], weighted["b_only"]))
    print("  three_way − vector = %+.2f pp，McNemar p=%.4g（独中 %d : %d）"
          % (result["delta_pp_vs_vector"], p_value, b, c_count))
    print("已写入 %s" % OUT)


if __name__ == "__main__":
    main()
