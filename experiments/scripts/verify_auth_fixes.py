# -*- coding: utf-8 -*-
"""回归五处鉴权修复：伪造 demo 令牌、/mcp、批量 embedding、遗忘接口、删除证明。"""

import base64
import json
import sys

import requests

BASE = "http://127.0.0.1:8088"


def b64(raw: bytes) -> str:
    return base64.urlsafe_b64encode(raw).decode().rstrip("=")


def forged_demo_token() -> str:
    header = b64(json.dumps({"alg": "none", "typ": "JWT"}).encode())
    payload = b64(json.dumps({"user_id": "victim", "role": "demo", "exp": 4102444800}).encode())
    return header + "." + payload + "."


def call(method: str, path: str, **kwargs) -> int:
    try:
        return requests.request(method, BASE + path, timeout=10, **kwargs).status_code
    except Exception as error:  # noqa: BLE001
        print("  请求失败：%s" % error)
        return -1


def main() -> None:
    token = requests.post(BASE + "/api/auth/login",
                          json={"user_id": "eval_user_001", "password": "demo123"},
                          timeout=15).json()["data"]["token"]
    headers = {"Authorization": "Bearer " + token}
    forged = {"Authorization": "Bearer " + forged_demo_token()}
    payload = {"query": "血糖", "session_id": "probe", "limit": 1}

    checks = [
        ("伪造 demo 免签令牌访问 /api", call("POST", "/api/v1/memory/retrieve",
                                            json=payload, headers=forged), {401, 403}),
        ("正常令牌访问 /api", call("POST", "/api/v1/memory/retrieve",
                                   json=payload, headers=headers), {200}),
        ("无令牌访问 /mcp", call("POST", "/mcp", json={"jsonrpc": "2.0", "id": 1,
                                                       "method": "tools/list"}), {401, 403}),
        ("无令牌删他人记忆", call("DELETE", "/api/v1/unlearning/users/victim"), {401, 403}),
        ("护工删他人记忆", call("DELETE", "/api/v1/unlearning/users/victim",
                                headers=headers), {403}),
        ("删除证明不再返回伪造数据",
         call("GET", "/api/v1/tech_dashboard/deletion/sess-1/proof", headers=headers), {404, 501}),
        ("批量 embedding 未配置时鉴权先拦",
         call("POST", "/api/batch-embedding/submit", json={"file_url": "http://127.0.0.1/"}), {401, 403}),
        ("已登录访问未配置的批量 embedding",
         call("POST", "/api/batch-embedding/submit", json={"file_url": "http://127.0.0.1/"},
              headers=headers), {503, 403}),
    ]

    failed = 0
    for name, status, expected in checks:
        ok = status in expected
        failed += 0 if ok else 1
        print("  [%s] %-28s 实际 %s 期望 %s" % ("PASS" if ok else "FAIL", name,
                                                 status, sorted(expected)))
    print("结果：%d 项通过，%d 项失败" % (len(checks) - failed, failed))
    sys.exit(1 if failed else 0)


if __name__ == "__main__":
    main()
