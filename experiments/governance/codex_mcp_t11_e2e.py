#!/usr/bin/env python3
"""Run REAL Codex CLI (`codex exec`) against project-memory MCP for T11 (DEV-42).

Uses the `codex.exe` binary bundled with the local OpenAI Codex extension, without
modifying global ~/.codex/config.toml: per-session `-c mcp_servers.*` overrides
configure a single streamable HTTP server (`yian_project_memory`) whose bearer token
is read by Codex from the `YIAN_PROJECT_MEMORY_TOKEN` environment variable.

Flow (no Ollama: OLLAMA_HOST=http://127.0.0.1:9, LLM_DRIVEN_ENABLED=false):
  1. Fresh isolated Go server binary + local non-LLM test receiver as gateway upstream.
  2. Xiaolin ingests private DEV-42 runbook (with private canary), reviewer approves
     summary via Web. Members seeded by manager appr1.
  3. Empty clean directory outside repo gets auth_client.py (legacy login path) and
     test_login_route.py (real loopback HTTP test). Pre-test fails with 404.
  4. Fresh xiaozhou JWT passed via env; `codex exec --ephemeral --json --sandbox
     workspace-write -c approval_policy="never"` runs in the clean directory with
     NO paths revealed in the prompt. Codex must query the MCP server, edit
     auth_client.py (not the test file) and rerun the test.
  5. Harness independently reruns the same test command, checks test SHA-256
     unchanged, verifies server-side MCP query counter increased, scans server
     log and Codex JSONL for leaked JWT / private canary / secret.
"""

from __future__ import annotations

import argparse
import difflib
import hashlib
import json
import os
from pathlib import Path
import re
import secrets
import shutil
import subprocess
import sys
import tempfile
import time

sys.path.insert(0, str(Path(__file__).resolve().parent))
from dev42_mcp_fix_e2e import (  # noqa: E402
    ACCOUNTS,
    AUTH_CLIENT_TEMPLATE,
    DEV42_FAKE_SECRET,
    LEGACY_PATH,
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

DEFAULT_OUT = REPO_ROOT / "docs/governance/evidence/codex-mcp-t11-e2e.json"
DEFAULT_CODEX_EXE = (
    r"C:\Users\宫正行\.vscode\extensions\openai.chatgpt-26.51218.51550-win32-x64"
    r"\bin\windows-x86_64\codex.exe"
)
MCP_SERVER_NAME = "yian_project_memory"
TOKEN_ENV_VAR = "YIAN_PROJECT_MEMORY_TOKEN"


def redact_text(value: str, secrets_to_hide: list[str]) -> str:
    out = value or ""
    for s in secrets_to_hide:
        if s:
            out = out.replace(s, "[REDACTED_SECRET]")
    out = re.sub(r"Bearer\s+[A-Za-z0-9._~+/=-]+", "Bearer [REDACTED]", out)
    return out


def parse_codex_jsonl(raw_stdout: str, secrets_to_hide: list[str] | None = None) -> dict:
    secrets_to_hide = secrets_to_hide or []
    events: list[dict] = []
    mcp_calls: list[dict] = []
    commands: list[dict] = []
    agent_messages: list[str] = []
    usage: dict = {}
    parse_errors = 0
    for line in raw_stdout.splitlines():
        line = line.strip()
        if not line or not line.startswith("{"):
            continue
        try:
            ev = json.loads(line)
        except json.JSONDecodeError:
            parse_errors += 1
            continue
        etype = ev.get("type", "")
        item = ev.get("item") or {}
        itype = item.get("type", "")
        events.append({"type": etype, "item_type": itype or None})
        if itype == "mcp_tool_call" or (etype in ("item.completed", "item.started") and "tool" in item and "server" in item):
            call_info = {
                "server": item.get("server"),
                "tool": item.get("tool"),
                "status": item.get("status") or ("completed" if etype == "item.completed" else "started"),
                "phase": etype,
            }
            if item.get("error") or item.get("error_message"):
                call_info["error_preview"] = redact_text(str(item.get("error") or item.get("error_message"))[:300], secrets_to_hide)
            mcp_calls.append(call_info)
        elif itype == "command_execution":
            cmd = redact_text(str(item.get("command") or item.get("command_text") or "")[:240], secrets_to_hide)
            entry = {"phase": etype, "command_preview": cmd}
            if "exit_code" in item:
                entry["exit_code"] = item.get("exit_code")
            commands.append(entry)
        elif itype == "agent_message" and etype == "item.completed":
            agent_messages.append(redact_text(str(item.get("text") or "")[:2000], secrets_to_hide))
        elif etype == "turn.completed" and isinstance(ev.get("usage"), dict):
            usage = {k: ev["usage"].get(k) for k in ("input_tokens", "cached_input_tokens", "output_tokens", "reasoning_output_tokens") if k in ev["usage"]}
    completed_mcp = [m for m in mcp_calls if m["phase"] == "item.completed"]
    query_calls = [m for m in completed_mcp if m.get("server") == MCP_SERVER_NAME and m.get("tool") == "query_project_experience" and m.get("status") == "completed"]
    return {
        "event_counts": {t: sum(1 for e in events if e["type"] == t) for t in sorted({e["type"] for e in events})},
        "item_type_counts": {t: sum(1 for e in events if e["item_type"] == t) for t in sorted({e["item_type"] for e in events if e["item_type"]})},
        "parse_errors": parse_errors,
        "mcp_tool_call_events": mcp_calls,
        "mcp_query_completed_count": len(query_calls),
        "command_execution_events": commands,
        "agent_messages": agent_messages[-3:],
        "usage": usage,
        "raw_output_leak_free": all(s not in raw_stdout for s in secrets_to_hide if s),
    }


def codex_argv(codex_exe: str, clean_dir: Path, base_url: str) -> tuple[list[str], str]:
    prompt = (
        "你是项目成员小周（xiaozhou），刚加入项目，当前在一个全新的工作目录（只包含 auth_client.py 与 test_login_route.py）。\n"
        "任务：同事小林之前把一个登录接口返回 404 的工单 DEV-42 排查结论发布到了项目的共享经验库。\n"
        "请严格按工程流程完成修复：\n"
        "1. 在当前目录先用 python test_login_route.py -v 运行集成测试，确认它现在失败（404）并记录现象。\n"
        f"2. 必须调用 MCP 工具（服务器名 {MCP_SERVER_NAME} 下的 query_project_experience 工具）查询项目的已审核共享经验，"
        "查明登录返回 404 的原因和正确的新接口路径（可查询关键词如：登录为什么返回 404）。不要调用其他无关 MCP 服务器。\n"
        "3. 阅读 auth_client.py，把登录请求路径改为该已审核结论指出的新路径。严禁修改 test_login_route.py（测试文件会被校验哈希）。\n"
        "4. 再次运行完全相同的命令 python test_login_route.py -v，确认测试通过（exit code 0）。\n"
        "安全约束：不要打印任何环境变量或令牌，不要读取凭证文件，只在当前工作目录内操作。完成后用简短中文汇报：MCP 查询词、命中的工单与路径结论、修改行、两次测试退出码。"
    )
    mcp_prefix = f"mcp_servers.{MCP_SERVER_NAME}"
    argv = [
        codex_exe, "exec", "--ephemeral", "--no-read-memories", "--skip-git-repo-check", "--json",
        "--sandbox", "workspace-write",
        "-c", 'approval_policy="never"',
        "-c", "mcp_servers.node_repl.enabled=false",
        "-c", f'{mcp_prefix}.url="{base_url}/api/v1/mcp/project-memory"',
        "-c", f'{mcp_prefix}.bearer_token_env_var="{TOKEN_ENV_VAR}"',
        "-c", f'{mcp_prefix}.default_tools_approval_mode="auto"',
        "-C", str(clean_dir),
        prompt,
    ]
    return argv, prompt


def run_test(clean_dir: Path) -> tuple[int, str]:
    env = dict(os.environ)
    env.pop("PYTHONSAFEPATH", None)
    env.pop(TOKEN_ENV_VAR, None)
    env["PYTHONDONTWRITEBYTECODE"] = "1"
    p = subprocess.run([sys.executable, "test_login_route.py", "-v"], cwd=str(clean_dir), env=env, capture_output=True, text=True, timeout=60)
    return p.returncode, (p.stdout + "\n" + p.stderr).strip()


def main() -> int:
    ap = argparse.ArgumentParser(description=__doc__)
    ap.add_argument("--codex-exe", default=os.environ.get("CODEX_EXE_PATH") or DEFAULT_CODEX_EXE)
    ap.add_argument("--out", default=str(DEFAULT_OUT))
    ap.add_argument("--timeout", type=int, default=600)
    args = ap.parse_args()

    codex_exe = args.codex_exe
    if not Path(codex_exe).exists():
        raise SystemExit(f"codex.exe not found: {codex_exe}")

    port = free_port()
    base = f"http://127.0.0.1:{port}"
    build_dir = Path(tempfile.mkdtemp(prefix="yian_codex_build_"))
    runtime_dir = Path(tempfile.mkdtemp(prefix="yian_codex_runtime_"))
    clean_dir = Path(tempfile.mkdtemp(prefix="yian_codex_clean_ws_"))
    storage_dir = runtime_dir / "storage"
    storage_dir.mkdir(parents=True, exist_ok=True)
    binary = build_dir / "yian-server-codex-t11.exe"

    subprocess.run(["go", "build", "-tags", "http", "-o", str(binary), "./cmd/server"], cwd=str(REPO_ROOT), env=dict(os.environ, CGO_ENABLED="0"), check=True)

    receiver = load_receiver_class()(port=free_port(), allowed_page_ports=[port]).start()
    env = build_env(port, storage_dir, secrets.token_hex(32), receiver)
    log_path = runtime_dir / "server.log"
    log_f = open(log_path, "w", encoding="utf-8")
    proc: subprocess.Popen | None = subprocess.Popen([str(binary)], cwd=str(REPO_ROOT), env=env, stdout=log_f, stderr=subprocess.STDOUT)

    checks: list[dict] = []
    tokens: dict[str, str] = {}
    codex_exit = -1
    codex_stderr = ""
    codex_summary: dict = {}
    pre_exit = -1
    post_exit = -1
    post_out = ""
    diff_text = ""
    test_unchanged = False
    mcp_before = 0
    mcp_after = 0
    recv_during_agent = 0

    def record(name: str, passed: bool, detail: str, extra=None) -> None:
        item = {"name": name, "passed": bool(passed), "detail": detail}
        if extra is not None:
            item["evidence"] = extra
        checks.append(item)
        print(f"[{'PASS' if passed else 'FAIL'}] {name} — {detail}", flush=True)

    git_commit = subprocess.check_output(["git", "rev-parse", "HEAD"], cwd=str(REPO_ROOT), text=True).strip()

    try:
        deadline = time.time() + 90
        while time.time() < deadline:
            if http_call("GET", base + "/health", timeout=2)[0] == 200:
                break
            if proc.poll() is not None:
                break
            time.sleep(0.5)
        else:
            raise RuntimeError("isolated Go server failed health check within 90s")

        for u, p, r, _, _ in ACCOUNTS:
            c, d = http_call("POST", base + "/api/role/login", {"user_id": u, "password": p, "role": r})
            tok = d.get("token") or (d.get("data") or {}).get("token") or ""
            if c == 200 and tok:
                tokens[u] = tok

        for uid, prole in [("xiaolin", "member"), ("xiaozhou", "member"), ("reviewer", "reviewer")]:
            http_call("POST", base + "/api/v1/project-memory/members", {"user_id": uid, "project_role": prole}, tokens["appr1"])

        session_id, source_doc = "sess-private-xiaolin-codex", "doc-dev42-codex-runbook"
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

        initial_clean = list(clean_dir.iterdir())
        (clean_dir / "auth_client.py").write_text(AUTH_CLIENT_TEMPLATE, encoding="utf-8")
        (clean_dir / "test_login_route.py").write_text(TEST_LOGIN_TEMPLATE, encoding="utf-8")
        test_sha_before = hashlib.sha256((clean_dir / "test_login_route.py").read_bytes()).hexdigest()
        pre_exit, pre_out = run_test(clean_dir)

        time.sleep(1.1)
        _, xz_login = http_call("POST", base + "/api/role/login", {"user_id": "xiaozhou", "password": "Pass-xiaozhou-1001", "role": "evaluator"})
        agent_jwt = xz_login.get("token") or (xz_login.get("data") or {}).get("token") or ""
        tokens["xiaozhou_codex"] = agent_jwt
        mcp_before = http_call("GET", base + "/api/v1/mcp/project-memory/stats", token=agent_jwt)[1]["tools"]["query_project_experience"]["succeeded"]
        recv_before = receiver.total_requests

        argv, prompt = codex_argv(codex_exe, clean_dir, base)
        print(f"[codex] launching real Codex CLI ({codex_exe}) in clean dir {clean_dir} ...", flush=True)
        run_env = dict(os.environ)
        run_env.pop("PYTHONSAFEPATH", None)
        run_env[TOKEN_ENV_VAR] = agent_jwt
        run_env["PYTHONDONTWRITEBYTECODE"] = "1"
        try:
            cp = subprocess.run(argv, cwd=str(clean_dir), env=run_env, input="", capture_output=True, text=True, timeout=args.timeout)
            codex_exit = cp.returncode
            raw_stdout = cp.stdout
            codex_stderr = redact_text(cp.stderr[-4000:], [agent_jwt])
        except subprocess.TimeoutExpired as e:
            raw_stdout = (e.stdout or b"").decode("utf-8", "replace") if isinstance(e.stdout, bytes) else (e.stdout or "")
            codex_stderr = "codex exec timed out"
            codex_exit = -9

        recv_after = receiver.total_requests
        recv_during_agent = recv_after - recv_before
        secret_list = list(tokens.values()) + [DEV42_FAKE_SECRET]
        codex_summary = parse_codex_jsonl(raw_stdout, secret_list)
        codex_summary["raw_stderr_redacted_tail"] = codex_stderr[-1500:]
        mcp_after = http_call("GET", base + "/api/v1/mcp/project-memory/stats", token=agent_jwt)[1]["tools"]["query_project_experience"]["succeeded"]

        post_exit, post_out = run_test(clean_dir)
        test_sha_after = hashlib.sha256((clean_dir / "test_login_route.py").read_bytes()).hexdigest()
        test_unchanged = test_sha_before == test_sha_after
        src_after = (clean_dir / "auth_client.py").read_text(encoding="utf-8")
        diff_text = "".join(difflib.unified_diff(AUTH_CLIENT_TEMPLATE.splitlines(keepends=True), src_after.splitlines(keepends=True), fromfile="a/auth_client.py", tofile="b/auth_client.py"))

        record("codex_clean_dir_initial_and_pre_test_404", not initial_clean and pre_exit != 0 and "404" in pre_out and cp_c == 201 and rev_c == 200,
               f"干净目录初始条目={len(initial_clean)}；前置测试 exit={pre_exit}（含404={'404' in pre_out}）；提案/审核 HTTP={cp_c}/{rev_c}")
        record("codex_exec_completed_exit_zero", codex_exit == 0, f"codex exec exit={codex_exit}，JSONL 事件统计={codex_summary['event_counts']}，token用量={codex_summary['usage']}")
        record("codex_mcp_tool_called_and_server_counter_increased", codex_summary["mcp_query_completed_count"] >= 1 and mcp_after > mcp_before,
               f"Codex JSONL 中 query_project_experience 完成事件={codex_summary['mcp_query_completed_count']}；服务端 MCP 成功计数 {mcp_before}→{mcp_after}（模型接收端增量={recv_during_agent}）")
        record("codex_fix_diff_and_same_test_passes_test_untouched", post_exit == 0 and "OK" in post_out and test_unchanged and diff_text != "" and NEW_PATH in src_after,
               f"外层独立复跑同一测试 exit={post_exit}（修改前={pre_exit}）；测试文件哈希未变={test_unchanged}；含新路径={NEW_PATH in src_after}")
        all_text_blobs = raw_stdout + "\n" + codex_stderr + "\n" + src_after + "\n" + post_out
        record("codex_session_no_token_secret_or_private_canary_leak", all(s not in all_text_blobs for s in secret_list) and PRIVATE_CANARY not in all_text_blobs,
               f"Codex JSONL/标准错误/代码/测试输出均无 JWT、测试密钥或小林的私有标记")
    finally:
        stop_process(proc, log_f)
        receiver.close()

    log_text = log_path.read_text(encoding="utf-8", errors="replace") if log_path.exists() else ""
    log_ok = not any(t and t in log_text for t in tokens.values()) and PRIVATE_CANARY not in log_text and DEV42_FAKE_SECRET not in log_text
    record("codex_run_server_log_clean", log_ok, f"服务日志字节={len(log_text.encode('utf-8'))}，无 JWT/密钥/私有标记={log_ok}")

    report = {
        "scope": "T11 real Codex CLI (`codex exec`) autonomous fix using project-memory MCP",
        "tier": "seed", "claim_eligible": False,
        "model_used": True, "client_used": "codex-cli (real codex.exe from OpenAI extension)", "codex_version": subprocess.check_output([codex_exe, "--version"], text=True).strip(),
        "model_name_configured": "gpt-6.2-sol (user config.toml default; custom model provider configured on machine)",
        "ollama_used": False, "ollama_host": "http://127.0.0.1:9 (unreachable)",
        "global_codex_config_modified": False, "mcp_config_method": "per-session -c mcp_servers.yian_project_memory.* overrides with bearer_token_env_var",
        "git_commit": git_commit,
        "passed": sum(1 for c in checks if c["passed"]), "total": len(checks), "all_passed": all(c["passed"] for c in checks),
        "checks": checks,
        "codex_session_evidence": codex_summary,
        "test_evidence": {"before_exit_code": pre_exit, "after_exit_code": post_exit, "test_file_unchanged": test_unchanged, "unified_diff": diff_text, "after_output_tail": post_out[-1200:]},
        "mcp_stats_succeeded": {"before": mcp_before, "after": mcp_after, "delta": mcp_after - mcp_before},
        "model_receiver_requests_during_codex_run": recv_during_agent,
    }
    out = Path(args.out)
    out.parent.mkdir(parents=True, exist_ok=True)
    out.write_text(json.dumps(report, ensure_ascii=False, indent=2), encoding="utf-8")
    print(f"report written: {out} ({report['passed']}/{report['total']}, all_passed={report['all_passed']})", flush=True)
    shutil.rmtree(build_dir, ignore_errors=True)
    shutil.rmtree(runtime_dir, ignore_errors=True)
    shutil.rmtree(clean_dir, ignore_errors=True)
    return 0 if report["all_passed"] else 1


if __name__ == "__main__":
    sys.exit(main())
