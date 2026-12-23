# -*- coding: utf-8 -*-
"""并发阶梯：1 / 10 / 30 / 50 并发下的检索吞吐与尾延迟。

只测读路径（/api/v1/memory/retrieve），因为它是演示与线上最高频的调用；
写路径含向量化与图写入，延迟量级不同，不混在一张表里。
"""

import io
import json
import statistics
import sys
import time
from concurrent.futures import ThreadPoolExecutor, as_completed
from pathlib import Path

import requests

sys.stdout = io.TextIOWrapper(sys.stdout.buffer, encoding="utf-8")

BASE = "http://127.0.0.1:8088"
OUT = Path("experiments/results/concurrency_ladder.json")
LEVELS = [1, 10, 30, 50]
REQUESTS_PER_LEVEL = 80
QUERY = {"query": "张秀兰老人的血糖记录", "limit": 5}


def percentile(values, p):
    if not values:
        return 0.0
    ordered = sorted(values)
    index = min(len(ordered) - 1, int(round((p / 100) * (len(ordered) - 1))))
    return ordered[index]


def main():
    token = requests.post(BASE + "/api/auth/login",
                          json={"user_id": "eval_user_001", "password": "demo123"}, timeout=15).json()["data"]["token"]
    headers = {"Authorization": "Bearer " + token}
    session_id = "concurrency-probe"
    requests.post(BASE + "/api/v1/memory/ingest", headers=headers, timeout=60,
                  json={"content": "张秀兰老人餐后血糖 9.2，已嘱低糖饮食。", "session_id": session_id, "persist": True})

    results = []
    for level in LEVELS:
        payload = dict(QUERY)
        payload["session_id"] = session_id
        latencies, errors = [], 0
        started = time.time()

        def one():
            begin = time.time()
            try:
                response = requests.post(BASE + "/api/v1/memory/retrieve", headers=headers,
                                         json=payload, timeout=30)
                return (time.time() - begin) * 1000, response.status_code
            except Exception:
                return (time.time() - begin) * 1000, 0

        with ThreadPoolExecutor(max_workers=level) as pool:
            futures = [pool.submit(one) for _ in range(REQUESTS_PER_LEVEL)]
            for future in as_completed(futures):
                cost, status = future.result()
                latencies.append(cost)
                if status != 200:
                    errors += 1

        elapsed = time.time() - started
        row = {
            "concurrency": level,
            "requests": REQUESTS_PER_LEVEL,
            "qps": round(REQUESTS_PER_LEVEL / elapsed, 2),
            "p50_ms": round(percentile(latencies, 50), 1),
            "p95_ms": round(percentile(latencies, 95), 1),
            "p99_ms": round(percentile(latencies, 99), 1),
            "mean_ms": round(statistics.mean(latencies), 1),
            "error_rate": round(errors / REQUESTS_PER_LEVEL, 4),
        }
        results.append(row)
        print("并发 %-3d QPS %6.2f  P50 %6.1f  P95 %6.1f  P99 %6.1f  错误率 %.2f%%" % (
            level, row["qps"], row["p50_ms"], row["p95_ms"], row["p99_ms"], row["error_rate"] * 100))

    OUT.parent.mkdir(parents=True, exist_ok=True)
    OUT.write_text(json.dumps({"endpoint": "/api/v1/memory/retrieve", "results": results},
                              ensure_ascii=False, indent=2), encoding="utf-8")
    print("\n写入 %s" % OUT)


if __name__ == "__main__":
    main()
