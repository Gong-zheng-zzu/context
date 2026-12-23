# -*- coding: utf-8 -*-
"""逐个探活前端页面依赖的接口，区分「真接口」与「404 只能靠假数据」。"""

import io
import sys

sys.stdout = io.TextIOWrapper(sys.stdout.buffer, encoding="utf-8")

import requests

BASE = "http://127.0.0.1:8088"


def token() -> str:
    response = requests.post(BASE + "/api/auth/login", json={"user_id": "eval_user_001", "password": "demo123"}, timeout=10)
    response.raise_for_status()
    return "Bearer " + response.json()["data"]["token"]


def main() -> None:
    headers = {"Authorization": token()}
    probes = [
        "/api/v1/evidence/graph",
        "/api/v1/evidence/summary",
        "/api/v1/audit/verify",
        "/api/v1/audit/traces/",
        "/api/v1/causal/extract",
        "/api/v1/causal/reviews",
        "/api/v1/tech_dashboard/metrics/pccm_realtime",
        "/api/v1/multimodal/image/deidentify",
        "/api/v1/model-unlearning/status",
        "/api/v1/retrieval/risk-rerank",
        "/api/v1/security/ablation",
    ]
    for path in probes:
        method = "POST" if path.endswith(("extract", "rerank", "deidentify", "verify")) else "GET"
        try:
            if method == "GET":
                response = requests.get(BASE + path, headers=headers, timeout=10)
            else:
                response = requests.post(BASE + path, headers=headers, json={}, timeout=10)
            print("%-4s %-46s %s" % (method, path, response.status_code))
        except Exception as error:  # noqa: BLE001
            print("%-4s %-46s ERR %s" % (method, path, type(error).__name__))


if __name__ == "__main__":
    main()
