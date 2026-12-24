#!/usr/bin/env python3
"""D11-D13 (T11) DEV-42 live fix closed loop via project-memory MCP.

Pipeline:
  1. Build an isolated Go HTTP server binary and start it with NO Ollama reachable
     (OLLAMA_HOST points to 127.0.0.1:9, LLM_DRIVEN_ENABLED=false), plus an
     in-process LocalTestReceiver as the OpenAI-compatible gateway upstream.
  2. Xiaolin (author) ingests a private DEV-42 runbook; an independent reviewer
     approves the shared summary through the Web API.
  3. Create an EMPTY clean working directory outside the repository with an
     auth client pinned to legacy /api/v1/auth/login and a real loopback HTTP
     integration test (legacy path -> 404, /api/v1/auth/token -> 200). Run the
     exact unittest command and capture failure.
  4. Xiaozhou performs a FRESH role login (new JWT session), spawns a new Node
     process running ProjectMemoryMCPClient (initialize -> initialized -> tools/list
     -> tools/call query_project_experience) to query "登录为什么返回 404".
     Verify MCP stats +1 and local model receiver count unchanged during query.
  5. Apply a summary-driven route patch (no LLM; model_used=false), compute the
     unified diff, rerun the IDENTICAL test command and capture success.
  6. Separately verify model requests go through the gateway by sending one
     controlled completion to the local test receiver and confirming receiver
     counter +1 and secret absence.

Report contains tier=seed, claim_eligible=false, no JWTs or secret plaintext.
"""

from __future__ import annotations

import argparse
import difflib
import importlib.util
import json
import os
from pathlib import Path
import re
import secrets
import shutil
import socket
import subprocess
import sys
import tempfile
import time
import urllib.error
import urllib.request

REPO_ROOT = Path(__file__).resolve().parents[2]
DEFAULT_REPORT = REPO_ROOT / "docs/governance/evidence/dev42-mcp-fix-e2e.json"
MCP_CLIENT_JS = REPO_ROOT / "cursor-integration/project-memory-mcp-client.js"
DEV42_FAKE_SECRET = "sk_test_DEV42ab12cd34ef56"
PRIVATE_CANARY = "private-xiaolin-diagnostic-canary-7741"
QUERY_TEXT = "登录为什么返回 404"
LEGACY_PATH = "/api/v1/auth/login"
NEW_PATH = "/api/v1/auth/token"

ACCOUNTS = [
    ("xiaolin", "Pass-xiaolin-1001", "evaluator", "tenant-alpha", "ws-alpha"),
    ("xiaozhou", "Pass-xiaozhou-1001", "evaluator", "tenant-alpha", "ws-alpha"),
    ("reviewer", "Pass-reviewer-1001", "security_auditor", "tenant-alpha", "ws-alpha"),
    ("appr1", "Pass-appr1-1001", "admin", "tenant-alpha", "ws-alpha"),
    ("admB", "Pass-admB-1001", "admin", "tenant-beta", "ws-beta"),
]

AUTH_CLIENT_TEMPLATE = '''"""DEV-42 client module under repair (clean workspace seed)."""
import json
import urllib.error
import urllib.request

LOGIN_PATH = "/api/v1/auth/login"


def build_login_payload():
    return {"username": "synthetic-dev", "password": "synthetic-pass"}


def perform_login(base_url):
    body = json.dumps(build_login_payload()).encode("utf-8")
    req = urllib.request.Request(base_url + LOGIN_PATH, data=body, headers={"Content-Type": "application/json"}, method="POST")
    try:
        with urllib.request.urlopen(req, timeout=5) as resp:
            return resp.status, json.loads(resp.read().decode("utf-8"))
    except urllib.error.HTTPError as exc:
        raw = exc.read().decode("utf-8", errors="replace")
        try:
            return exc.code, json.loads(raw)
        except json.JSONDecodeError:
            return exc.code, {"raw": raw}
'''

TEST_LOGIN_TEMPLATE = '''"""Real loopback HTTP integration test for DEV-42 login route migration."""
import json
import os
import sys
import threading
import unittest
from http.server import BaseHTTPRequestHandler, ThreadingHTTPServer

sys.path.insert(0, os.path.dirname(os.path.abspath(__file__)))
import auth_client


class _AuthHandler(BaseHTTPRequestHandler):
    def log_message(self, *args):
        return

    def do_POST(self):
        length = int(self.headers.get("Content-Length", "0"))
        self.rfile.read(length)
        if self.path == "/api/v1/auth/login":
            payload, code = {"error": "legacy login route removed", "status": 404}, 404
        elif self.path == "/api/v1/auth/token":
            payload, code = {"ok": True, "access_token": "synthetic-integration-token"}, 200
        else:
            payload, code = {"error": "not found"}, 404
        data = json.dumps(payload).encode("utf-8")
        self.send_response(code)
        self.send_header("Content-Type", "application/json")
        self.send_header("Content-Length", str(len(data)))
        self.end_headers()
        self.wfile.write(data)


class LoginRouteIntegrationTest(unittest.TestCase):
    @classmethod
    def setUpClass(cls):
        cls.httpd = ThreadingHTTPServer(("127.0.0.1", 0), _AuthHandler)
        cls.base_url = f"http://127.0.0.1:{cls.httpd.server_address[1]}"
        cls.thread = threading.Thread(target=cls.httpd.serve_forever, daemon=True)
        cls.thread.start()

    @classmethod
    def tearDownClass(cls):
        cls.httpd.shutdown()
        cls.httpd.server_close()
        cls.thread.join(timeout=5)

    def test_login_returns_200_after_route_migration(self):
        code, body = auth_client.perform_login(self.base_url)
        self.assertEqual(code, 200, f"login failed: HTTP {code} body={body}")
        self.assertIs(body.get("ok"), True)


if __name__ == "__main__":
    unittest.main()
'''

MCP_TRACE_RUNNER = r"""'use strict';
const { ProjectMemoryMCPClient } = require(process.env.MCP_CLIENT_MODULE);
(async () => {
  const client = new ProjectMemoryMCPClient({
    baseUrl: process.env.MCP_BASE_URL,
    token: process.env.PROJECT_MEMORY_MCP_TOKEN,
    timeoutMs: 20000,
  });
  const handshake = await client.connect();
  const result = await client.queryExperience(process.env.MCP_QUERY_TEXT || '登录为什么返回 404', { limit: 5 });
  process.stdout.write(JSON.stringify({
    ok: true,
    handshake: {
      protocolVersion: handshake.protocolVersion,
      serverInfo: handshake.serverInfo,
      tools: handshake.tools.map(t => t.name),
    },
    result,
  }));
})().catch(err => {
  process.stdout.write(JSON.stringify({ ok: false, kind: err.kind || 'error', status: err.status || 0, error: String(err.message || '').slice(0, 200) }));
  process.exitCode = 1;
});
"""


def free_port() -> int:
    with socket.socket(socket.AF_INET, socket.SOCK_STREAM) as s:
        s.bind(("127.0.0.1", 0))
        return int(s.getsockname()[1])


def http_call(method: str, url: str, body: dict | None = None, token: str | None = None, timeout: float = 20) -> tuple[int, dict]:
    data = json.dumps(body, ensure_ascii=False).encode("utf-8") if body is not None else None
    headers = {"Content-Type": "application/json"}
    if token:
        headers["Authorization"] = "Bearer " + token
    req = urllib.request.Request(url, data=data, headers=headers, method=method)
    try:
        with urllib.request.urlopen(req, timeout=timeout) as resp:
            raw = resp.read().decode("utf-8")
            if not raw:
                return resp.status, {}
            try:
                return resp.status, json.loads(raw)
            except json.JSONDecodeError:
                return resp.status, {"raw": raw[:1000]}
    except urllib.error.HTTPError as e:
        raw = e.read().decode("utf-8", errors="replace")
        try:
            return e.code, json.loads(raw)
        except json.JSONDecodeError:
            return e.code, {}
    except (urllib.error.URLError, OSError) as e:
        return 0, {"message": type(e).__name__}


def extract_route_change(summary: str, legacy_path: str = LEGACY_PATH) -> str:
    """Extract the replacement API path from an approved summary, fail closed."""
    candidates = sorted(set(re.findall(r"/api/v1/[A-Za-z0-9_/-]+", summary)))
    if legacy_path not in candidates:
        raise ValueError(f"legacy path {legacy_path} not present in approved summary")
    others = [p for p in candidates if p != legacy_path]
    if len(others) != 1:
        raise ValueError(f"expected exactly one replacement path in summary, found {others}")
    return others[0]


def apply_route_patch(source: str, old_path: str, new_path: str) -> str:
    target = f'LOGIN_PATH = "{old_path}"'
    if target not in source:
        raise ValueError(f"expected declaration {target} not found in source")
    return source.replace(target, f'LOGIN_PATH = "{new_path}"', 1)


def load_receiver_class():
    spec = importlib.util.spec_from_file_location("start_governance_showcase", REPO_ROOT / "scripts/start_governance_showcase.py")
    mod = importlib.util.module_from_spec(spec)
    assert spec and spec.loader
    spec.loader.exec_module(mod)
    return mod.LocalTestReceiver


def build_env(port: int, storage_dir: Path, jwt_secret: str, receiver) -> dict:
    env = os.environ.copy()
    for k in list(env):
        if k.startswith(("ANTHROPIC_", "DASHSCOPE_", "QDRANT_", "OPENAI_", "PROJECT_MEMORY_MCP_TOKEN")):
            env.pop(k, None)
    role_creds = ",".join(f"{u}:{p}:{r}" for u, p, r, _, _ in ACCOUNTS)
    plain_creds = ",".join(f"{u}:{p}" for u, p, _, _, _ in ACCOUNTS)
    scopes = {u: {"tenant_id": t, "workspace_id": w} for u, _, _, t, w in ACCOUNTS}
    env.update({
        "HTTP_SERVER_PORT": str(port), "PORT": str(port), "HOST": "127.0.0.1", "GIN_MODE": "release",
        "JWT_SECRET": jwt_secret, "DEMO_AUTH_CREDENTIALS": plain_creds,
        "DEMO_AUTH_ROLE_CREDENTIALS": role_creds, "AUTH_IDENTITY_SCOPES_JSON": json.dumps(scopes),
        "RATE_LIMIT_PER_MIN": "60000", "RATE_LIMIT_BURST": "60000",
        "AGENT_GATEWAY_ENABLED": "true", "AGENT_GATEWAY_DEFAULT_PROVIDER": "openai",
        "AGENT_GATEWAY_OPENAI_MODELS": "dev42-local-receiver", "AGENT_TOOL_EXECUTION_ENABLED": "false",
        "CREDENTIAL_VAULT_DIR": str(storage_dir.parent / "vault"), "CREDENTIAL_VAULT_KEY": secrets.token_hex(32),
        "STORAGE_PATH": str(storage_dir), "VECTOR_STORE_TYPE": "local", "LOCAL_VECTOR_DIR": str(storage_dir / "vectors"),
        "VECTOR_DB_API_KEY": "dummy-local-vector-key-1234", "TIMELINE_STORAGE_ENABLED": "false",
        "KNOWLEDGE_GRAPH_ENABLED": "false", "MULTI_DIM_VECTOR_ENABLED": "true",
        "DELETION_EVIDENCE_DIR": str(storage_dir / "deletion-evidence"), "MEMORY_GUARD_ENABLED": "false",
        "LLM_DRIVEN_ENABLED": "false", "USER_REPOSITORY_TYPE": "memory",
        # No Ollama is installed/running on port 9; default path must work without it.
        "OLLAMA_HOST": "http://127.0.0.1:9", "EMBEDDING_MODEL": "nomic-embed-text",
        "OPENAI_BASE_URL": f"http://127.0.0.1:{receiver.port}", "OPENAI_API_KEY": receiver.api_key,
    })
    return env


def stop_process(proc: subprocess.Popen | None, log_f) -> None:
    try:
        if proc is not None and proc.poll() is None:
            if os.name == "nt":
                subprocess.run(["taskkill", "/PID", str(proc.pid), "/T", "/F"], capture_output=True, timeout=15)
            else:
                proc.terminate()
            try:
                proc.wait(timeout=15)
            except subprocess.TimeoutExpired:
                proc.kill()
    finally:
        if log_f is not None:
            log_f.close()


def run() -> dict:
    port = free_port()
    base = f"http://127.0.0.1:{port}"
    build_dir = Path(tempfile.mkdtemp(prefix="yian_dev42_build_"))
    runtime_dir = Path(tempfile.mkdtemp(prefix="yian_dev42_runtime_"))
    clean_dir = Path(tempfile.mkdtemp(prefix="yian_dev42_clean_workdir_"))
    storage_dir = runtime_dir / "storage"
    storage_dir.mkdir(parents=True, exist_ok=True)
    binary = build_dir / "yian-server-dev42.exe"

    env_b = os.environ.copy()
    env_b["CGO_ENABLED"] = "0"
    subprocess.run(["go", "build", "-tags", "http", "-o", str(binary), "./cmd/server"], cwd=str(REPO_ROOT), env=env_b, check=True)

    LocalTestReceiver = load_receiver_class()
    receiver = LocalTestReceiver(port=free_port(), allowed_page_ports=[port]).start()
    env = build_env(port, storage_dir, secrets.token_hex(32), receiver)
    log_path = runtime_dir / "server.log"
    log_f = open(log_path, "w", encoding="utf-8")
    proc: subprocess.Popen | None = None

    checks: list[dict] = []
    tokens: dict[str, str] = {}

    def record(name: str, passed: bool, detail: str, extra: dict | None = None) -> None:
        item = {"name": name, "passed": bool(passed), "detail": detail}
        if extra is not None:
            item["evidence"] = extra
        checks.append(item)
        print(f"[{'PASS' if passed else 'FAIL'}] {name} — {detail}", flush=True)

    git_commit = subprocess.check_output(["git", "rev-parse", "HEAD"], cwd=str(REPO_ROOT), text=True).strip()
    mcp_trace_evidence: dict = {}
    model_gateway_evidence: dict = {}
    clean_dir_evidence: dict = {}

    try:
        proc = subprocess.Popen([str(binary)], cwd=str(REPO_ROOT), env=env, stdout=log_f, stderr=subprocess.STDOUT)
        deadline = time.time() + 90
        healthy = False
        while time.time() < deadline:
            if http_call("GET", base + "/health", timeout=2)[0] == 200:
                healthy = True
                break
            if proc.poll() is not None:
                break
            time.sleep(0.5)
        if not healthy:
            raise RuntimeError("isolated server failed health check within 90s")

        for u, p, r, _, _ in ACCOUNTS:
            c, d = http_call("POST", base + "/api/role/login", {"user_id": u, "password": p, "role": r})
            tok = d.get("token") or (d.get("data") or {}).get("token") or ""
            if c == 200 and tok:
                tokens[u] = tok
                # Never log raw tokens.

        # Project roster: admin seeds members explicitly.
        roster_ok = True
        for uid, prole in [("xiaolin", "member"), ("xiaozhou", "member"), ("reviewer", "reviewer")]:
            mc, _ = http_call("POST", base + "/api/v1/project-memory/members", {"user_id": uid, "project_role": prole}, tokens["appr1"])
            roster_ok = roster_ok and mc == 200
        record("project_members_rostered_and_logins_independent", roster_ok and len(tokens) == 5, f"成员配置通过={roster_ok} 独立账号登录={len(tokens)}/5")

        # Private source ingest + Web proposal + Web review.
        session_id, source_doc = "sess-private-xiaolin-9917", "doc-dev42-runbook-42"
        private_content = (
            f"DEV-42 private runbook: {QUERY_TEXT}? Client still calls {LEGACY_PATH} and gets HTTP 404 after backend migration; "
            f"replace with POST {NEW_PATH} and rerun the login route integration test. Private note: {PRIVATE_CANARY}"
        )
        ci, ing = http_call("POST", base + "/api/v1/memory/ingest", {"session_id": session_id, "doc_id": source_doc, "content": private_content, "persist": True}, tokens["xiaolin"])
        title = f"DEV-42 {QUERY_TEXT} 排查结论"
        summary = (
            f"DEV-42 {QUERY_TEXT}：客户端仍请求已下线的旧路径 {LEGACY_PATH} 导致返回 404；服务端登录路由已迁移到 {NEW_PATH}。"
            f"修复方法：把登录请求路径从 {LEGACY_PATH} 改为 {NEW_PATH}（POST），修改后重新运行同一条登录路由集成测试确认返回 200。"
        )
        cp_c, cp_d = http_call("POST", base + "/api/v1/project-memory/proposals", {"source_session_id": session_id, "source_doc_id": source_doc, "title": title, "summary": summary}, tokens["xiaolin"])
        pid = (cp_d.get("proposal") or {}).get("id", "")
        rev_c, rev_d = http_call("POST", base + f"/api/v1/project-memory/proposals/{pid}/review", {"action": "approve", "version": 1, "comment": "D13 approved summary"}, tokens["reviewer"])
        published_state = ((rev_d.get("proposal") or {}).get("state"))
        record("dev42_source_ingested_and_web_approved", ci == 200 and ing.get("memory_state") == "approved" and cp_c == 201 and rev_c == 200 and published_state == "published",
               f"ingest HTTP {ci} state={ing.get('memory_state')}；提案 HTTP {cp_c}；审核 HTTP {rev_c} state={published_state} version=1")

        # Clean directory verification before seeding client/test files.
        initial_entries = list(clean_dir.iterdir())
        (clean_dir / "auth_client.py").write_text(AUTH_CLIENT_TEMPLATE, encoding="utf-8")
        (clean_dir / "test_login_route.py").write_text(TEST_LOGIN_TEMPLATE, encoding="utf-8")
        (clean_dir / "mcp_session_query.cjs").write_text(MCP_TRACE_RUNNER, encoding="utf-8")
        run_cwd = clean_dir
        test_cmd = [sys.executable, "test_login_route.py", "-v"]
        test_env = {k: v for k, v in os.environ.items() if k not in ("PROJECT_MEMORY_MCP_TOKEN", "PYTHONSAFEPATH")}
        test_env["PYTHONDONTWRITEBYTECODE"] = "1"
        test_env["PYTHONPATH"] = str(clean_dir)
        pre_run = subprocess.run(test_cmd, cwd=str(run_cwd), env=test_env, capture_output=True, text=True, timeout=60)
        pre_out = (pre_run.stdout + "\n" + pre_run.stderr).strip()

        # Fresh login for xiaozhou in a brand-new session after seeding is complete.
        xz_first_token = tokens["xiaozhou"]
        time.sleep(1.1)
        xz_login_c, xz_login_d = http_call("POST", base + "/api/role/login", {"user_id": "xiaozhou", "password": "Pass-xiaozhou-1001", "role": "evaluator"})
        xz_fresh_token = xz_login_d.get("token") or (xz_login_d.get("data") or {}).get("token") or ""
        if xz_fresh_token:
            tokens["xiaozhou_fresh"] = xz_fresh_token

        stats_before = http_call("GET", base + "/api/v1/mcp/project-memory/stats", token=xz_fresh_token)[1]
        mcp_before = ((stats_before.get("tools") or {}).get("query_project_experience") or {}).get("succeeded", -1)
        receiver_before_query = receiver.total_requests

        node_env = dict(test_env)
        node_env.update({
            "MCP_CLIENT_MODULE": str(MCP_CLIENT_JS).replace("\\", "/"),
            "MCP_BASE_URL": base, "MCP_QUERY_TEXT": QUERY_TEXT, "PROJECT_MEMORY_MCP_TOKEN": xz_fresh_token,
        })
        node_run = subprocess.run(["node", str(clean_dir / "mcp_session_query.cjs")], cwd=str(run_cwd), env=node_env, capture_output=True, text=True, timeout=45)
        trace = json.loads(node_run.stdout.strip().splitlines()[-1]) if node_run.stdout.strip() else {"ok": False}
        result_payload = trace.get("result") or {}
        mcp_results = result_payload.get("results") or []
        cited = next((r for r in mcp_results if r.get("id") == pid), None) or (mcp_results[0] if mcp_results else {})
        result_blob = json.dumps(result_payload, ensure_ascii=False)
        item_keys = sorted(cited.keys()) if cited else []

        stats_after = http_call("GET", base + "/api/v1/mcp/project-memory/stats", token=xz_fresh_token)[1]
        mcp_after = ((stats_after.get("tools") or {}).get("query_project_experience") or {}).get("succeeded", -1)
        receiver_after_query = receiver.total_requests

        citation = {
            "proposal_id": cited.get("id"),
            "version": cited.get("version"),
            "source_doc_id": cited.get("source_doc_id"),
            "published_at": cited.get("published_at"),
        }
        mcp_ok = (
            node_run.returncode == 0 and trace.get("ok") is True
            and (trace.get("handshake") or {}).get("tools", []) and sorted(trace["handshake"]["tools"]) == ["query_project_experience", "submit_experience_draft"]
            and result_payload.get("retrieval_path") == "mcp" and result_payload.get("transport") == "mcp_streamable_http"
            and cited.get("id") == pid and cited.get("version") == 1 and cited.get("source_doc_id") == source_doc
            and LEGACY_PATH in str(cited.get("summary", "")) and NEW_PATH in str(cited.get("summary", ""))
            and PRIVATE_CANARY not in result_blob and session_id not in result_blob
            and "source_session_id" not in item_keys
        )
        mcp_trace_evidence = {
            "query": QUERY_TEXT,
            "node_exit_code": node_run.returncode,
            "client": "cursor-integration/project-memory-mcp-client.js (ProjectMemoryMCPClient over Node subprocess)",
            "handshake": trace.get("handshake"),
            "transport": result_payload.get("transport"),
            "retrieval_path": result_payload.get("retrieval_path"),
            "mcp_stats_succeeded_before": mcp_before,
            "mcp_stats_succeeded_after": mcp_after,
            "model_receiver_requests_during_query": receiver_after_query - receiver_before_query,
            "citation": citation,
            "returned_item_fields": item_keys,
            "fresh_jwt_differs_from_prior_session": bool(xz_fresh_token) and xz_fresh_token != xz_first_token,
        }
        record("T11_clean_workdir_pre_fix_test_fails", not initial_entries and pre_run.returncode != 0 and "404" in pre_out and xz_login_c == 200 and xz_fresh_token != xz_first_token,
               f"干净目录初始条目={len(initial_entries)}；修改前集成测试 exit={pre_run.returncode}（非0=复现404）；小周全新登录态JWT已更新")
        clean_dir_evidence = {
            "clean_workdir_outside_repo": str(clean_dir.resolve()) not in str(REPO_ROOT.resolve()) and str(clean_dir.resolve()) != str(REPO_ROOT.resolve()),
            "initial_entries_before_seeding": len(initial_entries),
            "seed_files": ["auth_client.py", "test_login_route.py", "mcp_session_query.cjs"],
            "test_command": test_cmd,
            "before_exit_code": pre_run.returncode,
            "before_output": pre_out[-2500:],
        }
        record("T11_mcp_query_returns_approved_dev42_with_citation_no_private", mcp_ok and mcp_after - mcp_before == 1 and receiver_after_query == receiver_before_query,
               f"Node MCP客户端握手+查询成功={mcp_ok}；MCP成功计数 {mcp_before}→{mcp_after}；查询期间模型接收端增量={receiver_after_query - receiver_before_query}（为0说明记忆查询未走模型请求）",
               mcp_trace_evidence)

        # Patch driven ONLY by retrieved summary route strings.
        approved_summary = str(cited.get("summary") or "")
        new_path = extract_route_change(approved_summary)
        src_before = (clean_dir / "auth_client.py").read_text(encoding="utf-8")
        src_after = apply_route_patch(src_before, LEGACY_PATH, new_path)
        (clean_dir / "auth_client.py").write_text(src_after, encoding="utf-8")
        diff_text = "".join(difflib.unified_diff(src_before.splitlines(keepends=True), src_after.splitlines(keepends=True), fromfile="a/auth_client.py", tofile="b/auth_client.py"))
        post_run = subprocess.run(test_cmd, cwd=str(run_cwd), env=test_env, capture_output=True, text=True, timeout=60)
        post_out = (post_run.stdout + "\n" + post_run.stderr).strip()
        post_ok = post_run.returncode == 0 and "OK" in post_out and new_path == NEW_PATH and diff_text != ""
        clean_dir_evidence.update({
            "after_exit_code": post_run.returncode, "after_output": post_out[-2500:], "unified_diff": diff_text,
            "extracted_new_path": new_path, "patch_model_used": False,
        })
        record("T11_same_integration_test_fails_then_passes_with_diff", post_ok, f"同一条命令 {test_cmd} 修改前 exit={pre_run.returncode} → 修改后 exit={post_run.returncode}；diff 行数={len(diff_text.splitlines())}", {"unified_diff": diff_text})

        # Independent model gateway path verification (model request via gateway, not MCP).
        gw_before = receiver.total_requests
        gw_c, gw_d = http_call("POST", base + "/api/v1/gateway/chat/completions", {
            "session_id": "dev42-model-gateway-verify", "provider": "openai", "model": "dev42-local-receiver", "agent_id": "d13-verify",
            "messages": [{"role": "user", "content": f"DEV-42 POST {LEGACY_PATH} returned 404. Authorization: Bearer {DEV42_FAKE_SECRET}"}],
        }, xz_fresh_token)
        gw_after = receiver.total_requests
        last_rep = (receiver.reports[-1] if receiver.reports else {})
        model_gw_ok = gw_c == 200 and gw_d.get("success") is True and gw_after - gw_before == 1 and last_rep.get("secret_absent") is True and last_rep.get("placeholder_present") is True
        model_gateway_evidence = {
            "verified": model_gw_ok, "endpoint": "/api/v1/gateway/chat/completions",
            "receiver_total_requests_before": gw_before, "receiver_total_requests_after": gw_after,
            "upstream_kind": "local_test_receiver (non-LLM)", "receiver_secret_absent": last_rep.get("secret_absent"),
            "receiver_placeholder_present": last_rep.get("placeholder_present"), "model_used": False,
        }
        record("dual_path_model_via_gateway_independent_of_mcp", model_gw_ok, f"受控模型请求经 /gateway/chat/completions 到达本地接收端：计数 {gw_before}→{gw_after}，凭证明文移除={last_rep.get('secret_absent')}（非LLM回执）")

    finally:
        stop_process(proc, log_f)
        receiver.close()

    log_text = log_path.read_text(encoding="utf-8", errors="replace") if log_path.exists() else ""
    leaked_jwts = [u for u, t in tokens.items() if t and t in log_text]
    log_clean = not leaked_jwts and PRIVATE_CANARY not in log_text and DEV42_FAKE_SECRET not in log_text
    record("T12_server_log_no_jwt_no_private_canary_no_secret", log_clean, f"服务日志字节={len(log_text.encode('utf-8'))}；泄露JWT账号={leaked_jwts}；私有标记或测试密钥泄露={not log_clean}")

    report = {
        "scope": "D11-D13 / T11 DEV-42 clean-directory MCP query -> patch -> same integration test closed loop",
        "tier": "seed",
        "claim_eligible": False,
        "model_used": False,
        "ollama_used": False,
        "client_type": "node_minimal_mcp_adapter_cli_subprocess_plus_deterministic_patch_rule",
        "assistant_caveat": "本机无 Codex CLI 且无外部大模型密钥；MCP 检索与身份/权限校验全部由真实 Node 客户端和真实 Go 服务完成，代码替换为基于已审核摘要路径提取的确定性规则（model_used=false）。",
        "git_commit": git_commit,
        "passed": sum(1 for c in checks if c["passed"]),
        "total": len(checks),
        "all_passed": all(c["passed"] for c in checks),
        "checks": checks,
        "citation": (mcp_trace_evidence or {}).get("citation"),
        "clean_workdir": clean_dir_evidence,
        "memory_query_path": mcp_trace_evidence,
        "model_request_path": model_gateway_evidence,
    }
    shutil.rmtree(build_dir, ignore_errors=True)
    shutil.rmtree(runtime_dir, ignore_errors=True)
    # Keep clean_dir only during process lifetime? Remove after evidence captured so repo/temp stays clean.
    shutil.rmtree(clean_dir, ignore_errors=True)
    return report


def main() -> int:
    ap = argparse.ArgumentParser(description=__doc__)
    ap.add_argument("--out", default=str(DEFAULT_REPORT))
    args = ap.parse_args()
    report = run()
    out = Path(args.out)
    out.parent.mkdir(parents=True, exist_ok=True)
    out.write_text(json.dumps(report, ensure_ascii=False, indent=2), encoding="utf-8")
    print(f"report written: {out} ({report['passed']}/{report['total']})", flush=True)
    return 0 if report["all_passed"] else 1


if __name__ == "__main__":
    sys.exit(main())
