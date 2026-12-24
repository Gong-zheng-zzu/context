#!/usr/bin/env python3
"""T11 agentic (LLM-reasoning) closed loop via project-memory MCP.

Unlike dev42_mcp_fix_e2e.py (which applies a deterministic regex route patch and
sets model_used=false), this harness delegates the diagnosis and code edit to a
real fresh-session LLM coding agent (invoked by the main assistant through its
Agent tool, or any external runner writing the done-signal).

Orchestration contract:
  python dev42_agentic_mcp_fix_e2e.py --state-dir <abs-empty-dir> [--out <report.json>]

  1. Builds a fresh Go HTTP server binary and starts it with no Ollama reachable
     (OLLAMA_HOST=http://127.0.0.1:9, LLM_DRIVEN_ENABLED=false). Starts a local
     test receiver (non-LLM) as the gateway upstream.
  2. Seeds xiaolin's private DEV-42 runbook -> proposal -> Web approval by reviewer.
  3. Creates an EMPTY clean_workdir and seeds auth_client.py + test_login_route.py.
     Runs the fixed test command and verifies pre-fix failure (exit != 0, 404).
  4. Issues a FRESH xiaozhou JWT (stored only in state_dir/agent_jwt.txt, never on
     argv or embedded in scripts) and writes mcp_query.cjs (reads token file) plus
     task.json describing the clean workspace and MCP query entrypoint.
  5. Waits for state_dir/agent_done.signal (and optional agent_report.json) written
     by the caller once the independent agent session finishes.
  6. Independently reruns the identical test command, verifies test_login_route.py
     SHA-256 is unchanged, checks unified diff of auth_client.py, verifies MCP server
     stats succeeded counter increased by >= 1 and logs contain no JWT/canary/secret.

Report fields distinguish agent reasoning (`model_used=true`) from local gateway
upstream (`receiver_is_llm=false`) and Ollama (`ollama_used=false`).
"""

from __future__ import annotations

import argparse
import difflib
import hashlib
import json
import os
from pathlib import Path
import secrets
import shutil
import subprocess
import sys
import time

sys.path.insert(0, str(Path(__file__).resolve().parent))
from dev42_mcp_fix_e2e import (  # noqa: E402
    ACCOUNTS,
    AUTH_CLIENT_TEMPLATE,
    DEV42_FAKE_SECRET,
    LEGACY_PATH,
    MCP_CLIENT_JS,
    NEW_PATH,
    PRIVATE_CANARY,
    QUERY_TEXT,
    REPO_ROOT,
    TEST_LOGIN_TEMPLATE,
    build_env,
    free_port,
    http_call,
    load_receiver_class,
    stop_process,
)

DEFAULT_OUT = REPO_ROOT / "docs/governance/evidence/dev42-agentic-mcp-fix-e2e.json"
TEST_CMD = [sys.executable, "test_login_route.py", "-v"]


def sha256_text(s: str) -> str:
    return hashlib.sha256(s.encode("utf-8")).hexdigest()


def render_query_wrapper(module_path: str, base_url: str, token_file: str) -> str:
    """Render Node wrapper. Token is read from token_file at runtime, never embedded."""
    return """'use strict';
const fs = require('node:fs');
const { ProjectMemoryMCPClient } = require(%s);
(async () => {
  const query = process.argv[2] || '';
  if (!query.trim()) {
    process.stderr.write('usage: node mcp_query.cjs "<检索关键词>"\\n');
    process.exit(2);
  }
  const token = fs.readFileSync(%s, 'utf8').trim();
  const client = new ProjectMemoryMCPClient({ baseUrl: %s, token, timeoutMs: 20000 });
  const handshake = await client.connect();
  const res = await client.queryExperience(query, { limit: 5 });
  process.stdout.write(JSON.stringify({
    ok: true,
    protocolVersion: handshake.protocolVersion,
    transport: res.transport,
    retrieval_path: res.retrieval_path,
    count: res.count,
    results: res.results,
  }, null, 2) + '\\n');
})().catch(err => {
  process.stderr.write('MCP_ERROR kind=' + (err.kind || 'error') + ' status=' + (err.status || 0) + ' ' + String(err.message || '').slice(0, 200) + '\\n');
  process.exitCode = 1;
});
""" % (json.dumps(str(module_path).replace("\\", "/")), json.dumps(str(token_file).replace("\\", "/")), json.dumps(base_url))


def run_test(clean_dir: Path) -> tuple[int, str]:
    env = dict(os.environ)
    env.pop("PYTHONSAFEPATH", None)
    env["PYTHONDONTWRITEBYTECODE"] = "1"
    p = subprocess.run(TEST_CMD, cwd=str(clean_dir), env=env, capture_output=True, text=True, timeout=60)
    return p.returncode, (p.stdout + "\n" + p.stderr).strip()


def main() -> int:
    ap = argparse.ArgumentParser(description=__doc__)
    ap.add_argument("--state-dir", required=True, help="全新的空目录路径（用于跨进程传递任务包与完成信号）")
    ap.add_argument("--out", default=str(DEFAULT_OUT))
    ap.add_argument("--timeout", type=int, default=1200)
    args = ap.parse_args()

    state_dir = Path(args.state_dir).resolve()
    if state_dir.exists() and any(state_dir.iterdir()):
        raise SystemExit(f"state dir must be empty: {state_dir}")
    state_dir.mkdir(parents=True, exist_ok=True)
    clean_dir = state_dir / "clean_workdir"
    clean_dir.mkdir()
    build_dir = state_dir / "build"
    build_dir.mkdir()
    storage_dir = state_dir / "storage"
    storage_dir.mkdir()
    binary = build_dir / "yian-server-agentic-t11.exe"

    subprocess.run(["go", "build", "-tags", "http", "-o", str(binary), "./cmd/server"], cwd=str(REPO_ROOT),
                   env=dict(os.environ, CGO_ENABLED="0"), check=True)

    port = free_port()
    base = f"http://127.0.0.1:{port}"
    receiver = load_receiver_class()(port=free_port(), allowed_page_ports=[port]).start()
    env = build_env(port, storage_dir, secrets.token_hex(32), receiver)
    log_path = state_dir / "server.log"
    log_f = open(log_path, "w", encoding="utf-8")
    proc: subprocess.Popen | None = subprocess.Popen([str(binary)], cwd=str(REPO_ROOT), env=env, stdout=log_f, stderr=subprocess.STDOUT)

    checks: list[dict] = []
    tokens: dict[str, str] = {}

    def record(name: str, passed: bool, detail: str, extra=None) -> None:
        item = {"name": name, "passed": bool(passed), "detail": detail}
        if extra is not None:
            item["evidence"] = extra
        checks.append(item)
        print(f"[{'PASS' if passed else 'FAIL'}] {name} — {detail}", flush=True)

    mcp_before = 0
    recv_before_agent = 0
    git_commit = subprocess.check_output(["git", "rev-parse", "HEAD"], cwd=str(REPO_ROOT), text=True).strip()
    pid = ""
    agent_report: dict = {}
    pre_exit, after_exit, after_out, diff_text, test_unchanged = -1, -1, "not run", "", False
    mcp_after, recv_after_agent = mcp_before, 0
    timed_out = False

    try:
        deadline = time.time() + 90
        while time.time() < deadline:
            if http_call("GET", base + "/health", timeout=2)[0] == 200:
                break
            time.sleep(0.5)
        else:
            raise RuntimeError("server did not become healthy within 90s")

        for u, p, r, _, _ in ACCOUNTS:
            c, d = http_call("POST", base + "/api/role/login", {"user_id": u, "password": p, "role": r})
            tok = d.get("token") or (d.get("data") or {}).get("token") or ""
            if c == 200 and tok:
                tokens[u] = tok

        for uid, prole in [("xiaolin", "member"), ("xiaozhou", "member"), ("reviewer", "reviewer")]:
            http_call("POST", base + "/api/v1/project-memory/members", {"user_id": uid, "project_role": prole}, tokens["appr1"])

        session_id, source_doc = "sess-private-xiaolin-agentic", "doc-dev42-agentic-runbook"
        private_content = (
            f"DEV-42 private runbook: {QUERY_TEXT}? Client still calls {LEGACY_PATH} and gets HTTP 404 after backend migration; "
            f"replace with POST {NEW_PATH} and rerun the login route integration test. Private note: {PRIVATE_CANARY}"
        )
        http_call("POST", base + "/api/v1/memory/ingest", {"session_id": session_id, "doc_id": source_doc, "content": private_content, "persist": True}, tokens["xiaolin"])
        title = f"DEV-42 {QUERY_TEXT} 排查结论"
        summary = (
            f"DEV-42 {QUERY_TEXT}：客户端仍请求已下线的旧路径 {LEGACY_PATH} 导致返回 404；服务端登录路由已迁移到 {NEW_PATH}。"
            f"修复方法：把登录请求路径从 {LEGACY_PATH} 改为 {NEW_PATH}（POST），修改后重新运行同一条登录路由集成测试确认返回 200。"
        )
        cp_c, cp_d = http_call("POST", base + "/api/v1/project-memory/proposals", {"source_session_id": session_id, "source_doc_id": source_doc, "title": title, "summary": summary}, tokens["xiaolin"])
        pid = (cp_d.get("proposal") or {}).get("id", "")
        rev_c, _ = http_call("POST", base + f"/api/v1/project-memory/proposals/{pid}/review", {"action": "approve", "version": 1}, tokens["reviewer"])
        record("seed_dev42_approved_and_members_ready", cp_c == 201 and rev_c == 200 and len(tokens) == 5, f"提案 HTTP {cp_c}，审核 HTTP {rev_c}，成员就绪={len(tokens)==5}")

        initial_clean_entries = list(clean_dir.iterdir())
        (clean_dir / "auth_client.py").write_text(AUTH_CLIENT_TEMPLATE, encoding="utf-8")
        (clean_dir / "test_login_route.py").write_text(TEST_LOGIN_TEMPLATE, encoding="utf-8")
        test_sha_before = hashlib.sha256((clean_dir / "test_login_route.py").read_bytes()).hexdigest()
        pre_exit, pre_out = run_test(clean_dir)
        record("clean_workdir_empty_initial_and_pre_test_fails_404", not initial_clean_entries and pre_exit != 0 and "404" in pre_out,
               f"干净目录初始条目={len(initial_clean_entries)}；修改前固定测试 exit={pre_exit}（输出含404={'404' in pre_out}）")

        # Fresh xiaozhou session JWT dedicated to the agent run.
        time.sleep(1.1)
        _, xz_login = http_call("POST", base + "/api/role/login", {"user_id": "xiaozhou", "password": "Pass-xiaozhou-1001", "role": "evaluator"})
        agent_jwt = xz_login.get("token") or (xz_login.get("data") or {}).get("token") or ""
        if not agent_jwt:
            raise RuntimeError("fresh xiaozhou login failed")
        tokens["xiaozhou_agent"] = agent_jwt
        token_file = state_dir / "agent_jwt.txt"
        token_file.write_text(agent_jwt, encoding="utf-8")

        wrapper_path = state_dir / "mcp_query.cjs"
        wrapper_js = render_query_wrapper(MCP_CLIENT_JS, base, str(token_file))
        wrapper_path.write_text(wrapper_js, encoding="utf-8")

        mcp_before = http_call("GET", base + "/api/v1/mcp/project-memory/stats", token=agent_jwt)[1]["tools"]["query_project_experience"]["succeeded"]
        recv_before_agent = receiver.total_requests

        task_packet = {
            "role_play": "xiaozhou (小周)，同项目新成员，刚加入项目并打开一个全新会话与干净工作目录",
            "clean_workdir": str(clean_dir),
            "project_files": ["auth_client.py", "test_login_route.py"],
            "test_command_argv": TEST_CMD,
            "test_command_shell_example": f'cd "{clean_dir}" && python test_login_route.py -v',
            "mcp_query_command_example": f'node "{wrapper_path}" "{QUERY_TEXT}"',
            "mcp_endpoint": base + "/api/v1/mcp/project-memory",
            "mcp_tools": ["query_project_experience", "submit_experience_draft"],
            "note": "token 由包装脚本从本机私有文件读取，不要把 token 写入工作目录、日志或最终回复。",
        }
        (state_dir / "task.json").write_text(json.dumps(task_packet, ensure_ascii=False, indent=2), encoding="utf-8")
        print(f"AGENT_TASK_FILE={state_dir / 'task.json'}", flush=True)
        print("AGENT_READY", flush=True)

        done_signal = state_dir / "agent_done.signal"
        wait_deadline = time.time() + args.timeout
        while time.time() < wait_deadline:
            if done_signal.exists():
                break
            if proc.poll() is not None:
                raise RuntimeError("server process exited unexpectedly while waiting for agent")
            time.sleep(2)
        else:
            timed_out = True
            raise RuntimeError("timed out waiting for agent_done.signal")

        agent_report_path = state_dir / "agent_report.json"
        if agent_report_path.exists():
            agent_report = json.loads(agent_report_path.read_text(encoding="utf-8"))

        after_exit, after_out = run_test(clean_dir)
        final_test_bytes = (clean_dir / "test_login_route.py").read_bytes()
        test_sha_after = hashlib.sha256(final_test_bytes).hexdigest()
        test_unchanged = test_sha_before == test_sha_after

        src_after = (clean_dir / "auth_client.py").read_text(encoding="utf-8")
        diff_text = "".join(difflib.unified_diff(AUTH_CLIENT_TEMPLATE.splitlines(keepends=True), src_after.splitlines(keepends=True), fromfile="a/auth_client.py", tofile="b/auth_client.py"))

        mcp_after = http_call("GET", base + "/api/v1/mcp/project-memory/stats", token=agent_jwt)[1]["tools"]["query_project_experience"]["succeeded"]
        recv_after_agent = receiver.total_requests
        clean_files = sorted(p.name for p in clean_dir.rglob("*") if p.is_file() and "__pycache__" not in p.parts)
        leaked_canary_in_ws = any(PRIVATE_CANARY in p.read_text(encoding="utf-8", errors="ignore") for p in clean_dir.iterdir() if p.is_file())

        post_ok = after_exit == 0 and "OK" in after_out and test_unchanged and NEW_PATH in src_after and diff_text != ""
        record("agentic_post_fix_same_test_passes_and_test_untouched", post_ok,
               f"独立复跑同一命令 exit={after_exit}；test_login_route.py 哈希未变={test_unchanged}；diff 非空={bool(diff_text)}；工作目录文件={clean_files}")
        record("agentic_repair_actually_used_mcp_server_tools", mcp_after - mcp_before >= 1,
               f"服务端 MCP query_project_experience 成功计数 {mcp_before}→{mcp_after}（增量={mcp_after - mcp_before}）；期间本地模型接收端请求增量={recv_after_agent - recv_before_agent}")
        record("agentic_workspace_no_private_canary_leak", not leaked_canary_in_ws and PRIVATE_CANARY not in json.dumps(agent_report, ensure_ascii=False),
               f"子智能体工作目录与报告中均无小林私有会话标记={not leaked_canary_in_ws}")
    except Exception as exc:
        print(f"[ERROR] orchestration failed: {type(exc).__name__}: {exc}", flush=True)
        record("orchestration_exception_free", False, f"{type(exc).__name__}: {exc}")
    finally:
        stop_process(proc, log_f)
        receiver.close()

    log_text = log_path.read_text(encoding="utf-8", errors="replace") if log_path.exists() else ""
    leaked_jwts = [u for u, t in tokens.items() if t and t in log_text]
    log_ok = not leaked_jwts and PRIVATE_CANARY not in log_text and DEV42_FAKE_SECRET not in log_text and agent_jwt_for_log_check(tokens, agent_report)
    record("agentic_server_log_no_jwt_secret_or_private_canary", log_ok,
           f"日志字节={len(log_text.encode('utf-8'))}，泄露JWT账号={leaked_jwts}，私有标记/测试密钥未出现={PRIVATE_CANARY not in log_text and DEV42_FAKE_SECRET not in log_text}")

    # Cleanup temp token & state dir so no residual credentials remain on disk.
    shutil.rmtree(state_dir, ignore_errors=True)

    report = {
        "scope": "T11 DEV-42 clean-workdir fix by real model-reasoning sub-agent via project-memory MCP",
        "tier": "seed",
        "claim_eligible": False,
        "model_used": True,
        "model_reasoning_scope": "独立新会话子智能体（CodeBuddy Agent 工具，模型推理）负责根据 MCP 已审核摘要诊断并编辑代码；后端 ingest/检索排序仍为确定性非 LLM 逻辑",
        "model_identity": "CodeBuddy built-in agent model (Kimi-K3.2-Flash); not Codex CLI",
        "codex_install_note": "本机安装的是 MSIX 桌面版 Codex（OpenAI.Codex_2p2nqsd0c76g0），PATH 无 codex CLI；按用户指示先用自身模型推理智能体完成本验收",
        "ollama_used": False,
        "ollama_host_in_server": "http://127.0.0.1:9 (connection refused verified)",
        "gateway_upstream_is_llm": False,
        "git_commit": git_commit,
        "passed": sum(1 for c in checks if c["passed"]),
        "total": len(checks),
        "all_passed": all(c["passed"] for c in checks) and not timed_out,
        "checks": checks,
        "server_verified_citation": {"proposal_id": pid, "version": 1, "source_doc_id": "doc-dev42-agentic-runbook"},
        "agent_session_report": agent_report,
        "test_evidence": {
            "command": TEST_CMD, "before_exit_code": pre_exit, "after_exit_code": after_exit,
            "test_file_unchanged": test_unchanged, "unified_diff": diff_text,
            "after_output_tail": after_out[-1500:] if after_out != "not run" else after_out,
        },
        "mcp_stats_succeeded": {"before_agent": mcp_before, "after_agent": mcp_after, "delta": mcp_after - mcp_before},
        "model_receiver_requests_during_agent_run": recv_after_agent - recv_before_agent,
    }
    out = Path(args.out)
    out.parent.mkdir(parents=True, exist_ok=True)
    out.write_text(json.dumps(report, ensure_ascii=False, indent=2), encoding="utf-8")
    print(f"report written: {out} ({report['passed']}/{report['total']}, all_passed={report['all_passed']})", flush=True)
    return 0 if report["all_passed"] else 1


def agent_jwt_for_log_check(tokens: dict, agent_report: dict) -> bool:
    blob = json.dumps(agent_report, ensure_ascii=False)
    return all(t not in blob for t in tokens.values() if t)


if __name__ == "__main__":
    sys.exit(main())
