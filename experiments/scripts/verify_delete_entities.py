# -*- coding: utf-8 -*-
"""删除会话后，实体与关系是否同步清除（否则姓名会残留在图里）。"""

import io
import sys
import time

sys.stdout = io.TextIOWrapper(sys.stdout.buffer, encoding="utf-8")

import requests

BASE = "http://127.0.0.1:8088"
token = requests.post(BASE + "/api/auth/login", json={"user_id": "eval_user_001", "password": "demo123"}, timeout=10).json()["data"]["token"]
headers = {"Authorization": "Bearer " + token}


def counts():
    response = requests.get(BASE + "/api/v1/evidence/graph", headers=headers, timeout=30)
    return (response.json().get("data") or {}).get("counts") or {}


before = counts()
print("删除前:", before)

sid = "del-entity-%d" % int(time.time())
requests.post(BASE + "/api/v1/memory/ingest", headers=headers, timeout=60, json={
    "content": "赵德海老人主诉胸闷，服用阿司匹林，既往冠心病病史。",
    "session_id": sid, "persist": True})
mid = counts()
print("写入后:", mid)

requests.delete(BASE + "/api/sessions/" + sid, headers=headers, timeout=60)
after = counts()
print("删除后:", after)

print("\n实体是否回退:", after.get("entities") == before.get("entities"))
print("关系是否回退:", after.get("edges") == before.get("edges"))
print("情景是否回退:", after.get("episodes") == before.get("episodes"))
