# -*- coding: utf-8 -*-
"""在现有 300 查询 / 500 文档语料上补一条 BM25 基线。

目的：评审最常问的一句是“你比纯向量强，那 BM25 呢？”
如果 BM25 也很高，说明这个自建集偏易；如果 BM25 很低，三维融合的优势才站得住。

纯离线计算，不依赖服务，便于复跑。
"""

import io
import json
import math
import re
import sys
from collections import Counter
from pathlib import Path

sys.stdout = io.TextIOWrapper(sys.stdout.buffer, encoding="utf-8")

CORPUS = Path("experiments/datasets/agent_memory_security_v1/retrieval_corpus.jsonl")
QUERIES = Path("experiments/datasets/agent_memory_security_v1/retrieval_queries.jsonl")
K1, B, K = 1.5, 0.75, 5


def tokenize(text):
    return re.findall(r"[a-z0-9]+", text.lower())


def load():
    docs = [json.loads(line) for line in CORPUS.open(encoding="utf-8")]
    queries = [json.loads(line) for line in QUERIES.open(encoding="utf-8")]
    return docs, queries


def build_index(docs):
    tokenized = [tokenize(d["content"]) for d in docs]
    df = Counter()
    for tokens in tokenized:
        df.update(set(tokens))
    avgdl = sum(len(t) for t in tokenized) / max(1, len(tokenized))
    return tokenized, df, avgdl


def bm25_rank(query, docs, tokenized, df, avgdl):
    q_terms = tokenize(query)
    n = len(docs)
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
        scores.append((score, idx))
    scores.sort(reverse=True)
    return [docs[i]["doc_id"] for _, i in scores[:K]]


def wilson(hits, total, z=1.96):
    if total == 0:
        return (0.0, 0.0)
    p = hits / total
    denom = 1 + z * z / total
    centre = (p + z * z / (2 * total)) / denom
    half = z * math.sqrt(p * (1 - p) / total + z * z / (4 * total * total)) / denom
    return (max(0.0, centre - half), min(1.0, centre + half))


def main():
    docs, queries = load()
    tokenized, df, avgdl = build_index(docs)

    hits = 0
    rr = 0.0
    by_type = {}
    for q in queries:
        ranked = bm25_rank(q["query"], docs, tokenized, df, avgdl)
        gold = set(q.get("relevant_doc_ids") or [])
        hit = bool(gold & set(ranked))
        hits += hit
        for rank, doc in enumerate(ranked, 1):
            if doc in gold:
                rr += 1.0 / rank
                break
        bucket = q.get("query_type") or q.get("annotation_status") or "unknown"
        stats = by_type.setdefault(bucket, [0, 0])
        stats[0] += 1
        stats[1] += 1 if hit else 0

    total = len(queries)
    lo, hi = wilson(hits, total)
    print("BM25 baseline (k1=%.1f, b=%.2f, top-%d)" % (K1, B, K))
    print("  n=%d  docs=%d" % (total, len(docs)))
    print("  Hit@5 = %.4f (%d/%d)  Wilson95%%=[%.4f, %.4f]" % (hits / total, hits, total, lo, hi))
    print("  MRR@5 = %.4f" % (rr / total))
    print("  分类型：")
    for bucket, (n, h) in sorted(by_type.items()):
        lo2, hi2 = wilson(h, n)
        print("    %-24s %4d/%4d %.4f  [%.3f, %.3f]" % (bucket, h, n, h / n, lo2, hi2))

    # 诊断：查询是否泄漏了文档标识
    leak = sum(1 for q in queries if q["doc_id"] in q["query"] or q["doc_id"].replace("doc_", "") in q["query"])
    print("  ⚠ 查询文本中直接出现文档编号的条数：%d/%d" % (leak, total))


if __name__ == "__main__":
    main()
