# -*- coding: utf-8 -*-
"""并发与短时稳定性检查（补局限四里的「并发未测」）。

口径：
- 20 个并发客户端，持续 30 秒，请求同一个图像脱敏接口；
- 记录每请求时延与错误，输出 p50/p95/p99、吞吐与错误率；
- 不承诺长稳（小时级），只给出短时并发下的可用性证据。
"""

from __future__ import annotations

import io
import statistics
import sys
import threading
import time
from pathlib import Path

sys.stdout = io.TextIOWrapper(sys.stdout.buffer, encoding="utf-8")

import requests

BASE = "http://127.0.0.1:8088"
DURATION = 30
CONCURRENCY = 20

sys.path.insert(0, str(Path(__file__).parent))
from multimodal_eval import _scene  # noqa: E402


def login() -> dict:
    response = requests.post(BASE + "/api/auth/login", json={"user_id": "eval_user_001", "password": "demo123"}, timeout=10)
    response.raise_for_status()
    return {"Authorization": "Bearer " + response.json()["data"]["token"]}


def main() -> None:
    headers = login()
    png, _ = _scene("dense", seed=20260203)
    latencies: list = []
    errors: list = []
    lock = threading.Lock()
    stop_at = time.time() + DURATION

    def worker() -> None:
        session = requests.Session()
        local_latency = []
        local_error = []
        while time.time() < stop_at:
            started = time.perf_counter()
            try:
                response = session.post(
                    BASE + "/api/v1/multimodal/image/deidentify",
                    headers=headers,
                    files={"image": ("scene.png", png, "image/png")},
                    timeout=30,
                )
                elapsed = (time.perf_counter() - started) * 1000
                if response.status_code != 200:
                    local_error.append(response.status_code)
                else:
                    local_latency.append(elapsed)
            except Exception as error:  # noqa: BLE001
                local_error.append(type(error).__name__)
        with lock:
            latencies.extend(local_latency)
            errors.extend(local_error)

    threads = [threading.Thread(target=worker) for _ in range(CONCURRENCY)]
    started = time.time()
    for thread in threads:
        thread.start()
    for thread in threads:
        thread.join()
    elapsed = time.time() - started

    latencies.sort()
    total = len(latencies) + len(errors)
    p50 = latencies[int(len(latencies) * 0.50) - 1]
    p95 = latencies[int(len(latencies) * 0.95) - 1]
    p99 = latencies[int(len(latencies) * 0.99) - 1]

    print("并发客户端:", CONCURRENCY, "持续:", "%.1fs" % elapsed)
    print("总请求:", total, "成功:", len(latencies), "失败:", len(errors))
    print("错误率: %.3f%%" % (len(errors) / total * 100 if total else 0))
    print("吞吐: %.1f req/s" % (total / elapsed))
    print("时延 p50 %.0f ms / p95 %.0f ms / p99 %.0f ms / 最大 %.0f ms" % (p50, p95, p99, latencies[-1]))
    if errors:
        from collections import Counter
        print("错误分布:", Counter(errors).most_common(5))


if __name__ == "__main__":
    main()
