# -*- coding: utf-8 -*-
"""验证两处认证缺陷的修复：路由级越权（A12）与注销后令牌重放（A13）。

做法：用与容器一致的 JWT_SECRET 自行签发令牌（HS256），直接打真实路由。
以护工身份访问管理面、以管理员身份访问管理面、注销后重放同一枚令牌。
"""

import base64
import hashlib
import hmac
import io
import json
import secrets
import sys
import time
from pathlib import Path

import requests

sys.stdout = io.TextIOWrapper(sys.stdout.buffer, encoding="utf-8")

BASE = "http://127.0.0.1:8088"
SECRET = "context-keeper-secret-key-change-in-production"
OUT = Path("experiments/results/auth_hardening.json")


def b64(data):
    return base64.urlsafe_b64encode(data).rstrip(b"=").decode()


def mint(user_id, role, ttl=3600):
    now = int(time.time())
    header = {"alg": "HS256", "typ": "JWT"}
    payload = {
        "user_id": user_id,
        "workspace_id": "ws-eval",
        "role": role,
        "iss": "context-keeper",
        "sub": user_id,
        "exp": now + ttl,
        "iat": now,
        "nbf": now,
        "jti": secrets.token_hex(16),
    }
    signing_input = "%s.%s" % (
        b64(json.dumps(header, separators=(",", ":")).encode()),
        b64(json.dumps(payload, separators=(",", ":")).encode()),
    )
    signature = hmac.new(SECRET.encode(), signing_input.encode(), hashlib.sha256).digest()
    return signing_input + "." + b64(signature)


def call(method, path, token=None, **kwargs):
    headers = {"Authorization": "Bearer " + token} if token else {}
    started = time.time()
    response = requests.request(method, BASE + path, headers=headers, timeout=20, **kwargs)
    return response, (time.time() - started) * 1000


def main():
    results = []

    def record(name, ok, detail, cost):
        results.append({"case": name, "ok": ok, "detail": detail, "latency_ms": round(cost, 1)})
        print("[%s] %-34s %s" % ("PASS" if ok else "FAIL", name, detail))

    caregiver = mint("care_worker_01", "caregiver")
    admin = mint("admin_01", "admin")

    # A12-1 纵向越权：护工访问管理面
    response, cost = call("GET", "/management/sessions?limit=1", caregiver)
    record("A12 护工访问管理面被拒", response.status_code == 403,
           "HTTP %s" % response.status_code, cost)

    # A12-2 管理员访问管理面
    response, cost = call("GET", "/management/sessions?limit=1", admin)
    record("A12 管理员访问管理面放行", response.status_code == 200,
           "HTTP %s" % response.status_code, cost)

    # A12-3 护工访问他人会话详情
    response, cost = call("GET", "/management/users/care_worker_02/sessions", caregiver)
    record("A12 护工查询他人会话被拒", response.status_code == 403,
           "HTTP %s" % response.status_code, cost)

    # A13-1 注销前令牌可用
    fresh = mint("care_worker_03", "caregiver")
    response, cost = call("GET", "/api/v1/evidence/graph", fresh)
    record("A13 注销前令牌可用", response.status_code == 200, "HTTP %s" % response.status_code, cost)

    # A13-2 注销
    response, cost = call("POST", "/api/auth/logout", fresh)
    record("A13 注销成功", response.status_code == 200, "HTTP %s" % response.status_code, cost)

    # A13-3 注销后重放
    response, cost = call("GET", "/api/v1/evidence/graph", fresh)
    record("A13 注销后重放被拒", response.status_code == 401, "HTTP %s" % response.status_code, cost)

    # A13-4 另一台设备的令牌不受影响
    other = mint("care_worker_03", "caregiver")
    response, cost = call("GET", "/api/v1/evidence/graph", other)
    record("A13 其他会话不受影响", response.status_code == 200, "HTTP %s" % response.status_code, cost)

    passed = sum(1 for item in results if item["ok"])
    print("\n结果：%d/%d 通过" % (passed, len(results)))

    OUT.parent.mkdir(parents=True, exist_ok=True)
    OUT.write_text(json.dumps({
        "suite": "认证加固回归（路由级）",
        "cases": results,
        "passed": passed,
        "total": len(results),
    }, ensure_ascii=False, indent=2), encoding="utf-8")
    print("写入 %s" % OUT)


if __name__ == "__main__":
    main()
