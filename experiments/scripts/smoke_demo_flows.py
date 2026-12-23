# -*- coding: utf-8 -*-
"""演示动线冒烟：确认三条主线的接口当前是否真的可用。"""

import io
import sys

sys.stdout = io.TextIOWrapper(sys.stdout.buffer, encoding="utf-8")

import requests

BASE = "http://127.0.0.1:8088"


def login() -> str:
    response = requests.post(BASE + "/api/auth/login", json={"user_id": "eval_user_001", "password": "demo123"}, timeout=10)
    response.raise_for_status()
    return "Bearer " + response.json()["data"]["token"]


def main() -> None:
    token = login()
    headers = {"Authorization": token}
    checks = [
        ("检索/证据图", "GET", "/api/v1/evidence/graph", None),
        ("生命周期状态", "GET", "/api/v1/lifecycle/status", None),
        ("敏感信息评估", "POST", "/api/v1/security/evaluate-input", {"input": "患者电话13812345678，身份证110101199003074512", "sample_id": "smoke-1"}),
        ("会话列表", "GET", "/api/v1/sessions?user_id=eval_user_001", None),
        ("审计/证明", "GET", "/api/v1/deletion/proofs?user_id=eval_user_001", None),
    ]
    for name, method, path, payload in checks:
        try:
            if method == "GET":
                response = requests.get(BASE + path, headers=headers, timeout=15)
            else:
                response = requests.post(BASE + path, headers=headers, json=payload, timeout=20)
            body = response.text[:120].replace("\n", " ")
            print("%-14s %s %s  %s" % (name, method, response.status_code, body))
        except Exception as error:  # noqa: BLE001
            print("%-14s %s ERR %s" % (name, method, type(error).__name__))


if __name__ == "__main__":
    main()
