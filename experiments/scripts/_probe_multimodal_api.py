# -*- coding: utf-8 -*-
"""探测登录方式与多模态路由可用性。"""

import io
import json
import sys

sys.stdout = io.TextIOWrapper(sys.stdout.buffer, encoding="utf-8")

import requests

BASE = "http://127.0.0.1:8088"

for path, payload in (
    ("/api/auth/login", {"username": "eval_user_001", "password": "demo123"}),
    ("/api/auth/login", {"user_id": "eval_user_001", "password": "demo123"}),
):
    try:
        response = requests.post(BASE + path, json=payload, timeout=10)
        print(path, json.dumps(payload), "->", response.status_code, response.text[:200])
    except Exception as error:
        print("ERR", error)

try:
    response = requests.post(BASE + "/api/v1/multimodal/image/fixture-evaluation", timeout=10)
    print("fixture-evaluation (no auth) ->", response.status_code, response.text[:160])
except Exception as error:
    print("ERR", error)
