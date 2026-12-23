# -*- coding: utf-8 -*-
"""用 GET 复核审计接口是否真的可用（上一轮用 POST 探活，属测试侧错误）。"""

import io
import json
import sys
import time

sys.stdout = io.TextIOWrapper(sys.stdout.buffer, encoding="utf-8")

import requests

BASE = "http://127.0.0.1:8088"
token = requests.post(BASE + "/api/auth/login", json={"user_id": "eval_user_001", "password": "demo123"}, timeout=10).json()["data"]["token"]
headers = {"Authorization": "Bearer " + token}

print("== GET /api/v1/audit/verify ==")
response = requests.get(BASE + "/api/v1/audit/verify", headers=headers, timeout=30)
print(response.status_code, response.text[:600])

sid = "audit-probe-%d" % int(time.time())
ingest = requests.post(BASE + "/api/v1/memory/ingest", headers=headers, timeout=60, json={
    "content": "张秀兰老人主诉头晕，血压 150/95，已通知值班护士。",
    "session_id": sid, "persist": True})
body = ingest.json()
trace_id = body.get("trace_id") or ""
print("\n写入:", ingest.status_code, "trace_id=", trace_id)

if trace_id:
    print("\n== GET /api/v1/audit/traces/{id} ==")
    response = requests.get(BASE + "/api/v1/audit/traces/" + trace_id, headers=headers, timeout=30)
    print(response.status_code)
    try:
        print(json.dumps(response.json(), ensure_ascii=False)[:800])
    except Exception:
        print(response.text[:400])

print("\n== GET /api/v1/audit/traces/不存在的ID ==")
response = requests.get(BASE + "/api/v1/audit/traces/trace-does-not-exist", headers=headers, timeout=30)
print(response.status_code, response.text[:300])
