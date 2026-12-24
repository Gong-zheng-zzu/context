#!/usr/bin/env python3
"""IDE extension project-memory MCP client live E2E against a real Go server.

Exercises the compiled TypeScript client (cursor-integration/vscode-extension/out/projectMemoryMcp.js,
default axios HTTP transport) through two phases separated by real Web review:
  phase1: local allowlist / identity-spoof / missing-token guards, pre-approval invisibility,
          submit_experience_draft -> pending_review.
  Web:    author self-review denied (403), independent reviewer approves (200).
  phase2: peer retrieves approved summary over MCP (retrieval_path=mcp), non-member denied (403),
          workspace override denied (403), no private canary or JWT leaks.

Builds an isolated server binary in a temp dir (never overwrites bin/yian-server.exe) and
disables Ollama/LLM explicitly. Writes tier=seed, claim_eligible=false evidence.
"""

from __future__ import annotations

import argparse
import json
import os
from pathlib import Path
import shutil
import subprocess
import sys
import tempfile
import time

REPO_ROOT = Path(__file__).resolve().parents[2]
sys.path.insert(0, str(Path(__file__).resolve().parent))

from project_memory_d10_e2e import (  # noqa: E402
    LOGIN_SPECS,
    SCOPES,
    build_env,
    free_port,
    http_call,
    start_process,
    stop_process,
)

EXT_DIR = REPO_ROOT / "cursor-integration/vscode-extension"
DRIVER_JS = EXT_DIR / "test/liveProjectMemoryE2e.js"
DEFAULT_REPORT = REPO_ROOT / "docs/governance/evidence/ide-plugin-mcp-e2e.json"

PRIVATE_CANARY = "private-diagnostic-note-9911"
SOURCE_SESSION = "dev42-xiaolin-private-session"
SOURCE_DOC = "dev42-source-doc"
DRAFT_TITLE = "DEV-42 login 404 migration fix (VS Code MCP)"
DRAFT_SUMMARY = "DEV-42 login 404: replace legacy /api/v1/auth/login with /api/v1/auth/token and rerun route regression."


def sanitize_for_report(value, secrets_to_hide: list[str]):
    if isinstance(value, str):
        out = value
        for s in secrets_to_hide:
            if s:
                out = out.replace(s, "<REDACTED_JWT>")
        return out
    if isinstance(value, list):
        return [sanitize_for_report(v, secrets_to_hide) for v in value]
    if isinstance(value, dict):
        return {k: sanitize_for_report(v, secrets_to_hide) for k, v in value.items()}
    return value


def run_node_phase(phase: str, cfg: dict) -> dict:
    env = os.environ.copy()
    env["IDE_E2E_CONFIG"] = json.dumps(cfg, ensure_ascii=False)
    proc = subprocess.run(
        ["node", str(DRIVER_JS), phase],
        cwd=str(EXT_DIR),
        env=env,
        capture_output=True,
        text=True,
        timeout=90,
    )
    if proc.returncode != 0:
        raise RuntimeError(f"node driver {phase} failed rc={proc.returncode}: {proc.stderr[-500:]}")
    return json.loads(proc.stdout)


def main() -> int:
    ap = argparse.ArgumentParser(description=__doc__)
    ap.add_argument("--out", default=str(DEFAULT_REPORT), help="脱敏 JSON 证据输出路径")
    args = ap.parse_args()

    checks: list[dict] = []

    def record(name: str, passed: bool, detail: str, extra: dict | None = None) -> None:
        item = {"name": name, "passed": bool(passed), "detail": detail}
        if extra is not None:
            item["evidence"] = extra
        checks.append(item)
        print(f"[{'PASS' if passed else 'FAIL'}] {name} — {detail}", flush=True)

    # 1. Compile the TypeScript extension client fresh.
    subprocess.run(["npm", "run", "compile"], cwd=str(EXT_DIR), shell=(os.name == "nt"), check=True)

    build_dir = Path(tempfile.mkdtemp(prefix="yian_ide_mcp_build_"))
    runtime_dir = Path(tempfile.mkdtemp(prefix="yian_ide_mcp_runtime_"))
    storage_dir = runtime_dir / "storage"
    storage_dir.mkdir(parents=True, exist_ok=True)
    binary = build_dir / "yian-server-ide-mcp.exe"
    env_b = dict(os.environ, CGO_ENABLED="0")
    print("[ide-mcp] building isolated server binary ...", flush=True)
    subprocess.run(["go", "build", "-tags", "http", "-o", str(binary), "./cmd/server"], cwd=str(REPO_ROOT), env=env_b, check=True)

    port = free_port()
    base = f"http://127.0.0.1:{port}"
    env = build_env(port, storage_dir, os.urandom(32).hex())
    proc = log_f = None
    tokens: list[str] = []
    t0 = time.time()

    try:
        proc, log_f = start_process(binary, port, env, runtime_dir / "server.log")
        tokens_by_user: dict[str, str] = {}
        for u, p, r in LOGIN_SPECS:
            c, d = http_call("POST", base + "/api/role/login", {"user_id": u, "password": p, "role": r})
            tok = d.get("token") or (d.get("data") or {}).get("token") or ""
            if c == 200 and tok:
                tokens_by_user[u] = tok
                tokens.append(tok)
        required_users = ["xiaolin", "xiaozhou", "reviewer", "appr1", "reqA"]
        record("independent_logins", all(u in tokens_by_user for u in required_users), f"所需5角色全部登录成功（总登录账号数={len(tokens_by_user)}）")

        adm_t = tokens_by_user["appr1"]
        for uid, prole in [("xiaolin", "member"), ("xiaozhou", "member"), ("reviewer", "reviewer")]:
            http_call("POST", base + "/api/v1/project-memory/members", {"user_id": uid, "project_role": prole}, adm_t)
        _, members_body = http_call("GET", base + "/api/v1/project-memory/members", token=adm_t)
        active = {m.get("user_id") for m in members_body.get("members", []) if m.get("status") == "active"}
        record("member_roster_ready", {"xiaolin", "xiaozhou", "reviewer"}.issubset(active), f"激活成员={sorted(active)}")

        xlin_t = tokens_by_user["xiaolin"]
        rev_t = tokens_by_user["reviewer"]
        ci, ingest = http_call("POST", base + "/api/v1/memory/ingest", {
            "session_id": SOURCE_SESSION,
            "doc_id": SOURCE_DOC,
            "content": f"DEV-42 handoff runbook: legacy POST /api/v1/auth/login returns 404 after route migration; client must call POST /api/v1/auth/token and rerun route regression. {PRIVATE_CANARY}",
            "persist": True,
        }, xlin_t)
        record("private_source_ingested", ci == 200 and ingest.get("memory_state") == "approved", f"ingest HTTP {ci} decision={ingest.get('decision')} state={ingest.get('memory_state')}")

        base_cfg = {
            "baseUrl": base,
            "authorJwt": xlin_t,
            "peerJwt": tokens_by_user["xiaozhou"],
            "nonMemberJwt": tokens_by_user["reqA"],
            "nonMemberUser": "reqA",
            "query": "DEV-42",
            "sourceSessionId": SOURCE_SESSION,
            "sourceDocId": SOURCE_DOC,
            "title": DRAFT_TITLE,
            "summary": DRAFT_SUMMARY,
            "privateCanary": PRIVATE_CANARY,
        }
        p1 = run_node_phase("phase1", base_cfg)
        record(
            "client_local_guards",
            p1.get("tool_allowlist_blocked") is True and p1.get("identity_spoof_blocked") is True and p1.get("auth_missing_blocked") is True,
            f"非白名单工具拦截={p1.get('tool_allowlist_blocked')}，身份伪造参数拦截={p1.get('identity_spoof_blocked')}，缺JWT拦截={p1.get('auth_missing_blocked')}",
            {k: p1.get(k) for k in ("tool_allowlist_blocked", "identity_spoof_blocked", "auth_missing_blocked")},
        )
        pid = str(p1.get("proposal_id") or "")
        record(
            "mcp_draft_pending_and_invisible",
            p1.get("draft_submitted") is True and p1.get("draft_state") == "pending_review"
            and p1.get("pre_approval_count") == 0 and p1.get("pending_approval_count") == 0 and bool(pid),
            f"MCP提交草稿state={p1.get('draft_state')}，批准前/待审中同伴MCP查询count={p1.get('pre_approval_count')}/{p1.get('pending_approval_count')}",
            {"draft_state": p1.get("draft_state"), "publication_status": p1.get("draft_publication_status"), "transport": p1.get("pre_approval_transport")},
        )

        self_c, _ = http_call("POST", base + f"/api/v1/project-memory/proposals/{pid}/review", {"action": "approve", "version": 1}, xlin_t)
        ap_c, ap_body = http_call("POST", base + f"/api/v1/project-memory/proposals/{pid}/review", {"action": "approve", "version": 1, "comment": "reviewed via web"}, rev_t)
        record("web_review_enforced", self_c == 403 and ap_c == 200, f"作者自批HTTP {self_c}，独立审核员Web批准HTTP {ap_c}")

        p2 = run_node_phase("phase2", base_cfg)
        record(
            "post_approval_mcp_visible_to_peer",
            p2.get("post_approval_count") == 1 and p2.get("retrieval_path") == "mcp" and p2.get("transport") == "mcp_streamable_http"
            and p2.get("summary_contains_fix") is True and p2.get("markdown_has_title") is True,
            f"批准后同伴MCP查询count={p2.get('post_approval_count')} retrieval_path={p2.get('retrieval_path')}，Markdown含标题={p2.get('markdown_has_title')}",
            {k: p2.get(k) for k in ("post_approval_count", "retrieval_path", "transport")},
        )
        record(
            "nonmember_and_workspace_override_denied",
            p2.get("nonmember_status") == 403 and p2.get("nonmember_token_leaked") is False and p2.get("workspace_override_status") == 403,
            f"非成员MCP查询status={p2.get('nonmember_status')}（错误信息含JWT={p2.get('nonmember_token_leaked')}），跨workspace参数status={p2.get('workspace_override_status')}",
        )
        record(
            "no_private_canary_exposure",
            p2.get("canary_leaked") is False and p2.get("markdown_no_private_canary") is True,
            f"MCP结果泄露私有标记={p2.get('canary_leaked')}，Markdown泄露={not p2.get('markdown_no_private_canary')}",
        )
    finally:
        stop_process(proc, log_f)
        shutil.rmtree(build_dir, ignore_errors=True)
        shutil.rmtree(runtime_dir, ignore_errors=True)

    all_passed = bool(checks) and all(c["passed"] for c in checks)
    report = {
        "experiment": "ide_plugin_mcp_e2e",
        "tier": "seed",
        "claim_eligible": False,
        "single_machine": True,
        "model_used": False,
        "ollama_required": False,
        "all_passed": all_passed,
        "duration_seconds": round(time.time() - t0, 2),
        "client": "cursor-integration/vscode-extension/out/projectMemoryMcp.js (compiled TS, default axios transport)",
        "checks": checks,
    }
    cleaned = sanitize_for_report(report, tokens)
    raw = json.dumps(cleaned, ensure_ascii=False, indent=2)
    leak = any(tok and tok in raw for tok in tokens)
    report["token_leak_in_report"] = leak
    out_path = Path(args.out)
    out_path.parent.mkdir(parents=True, exist_ok=True)
    out_path.write_text(json.dumps(report if leak else cleaned, ensure_ascii=False, indent=2) + "\n", encoding="utf-8")
    print(f"[ide-mcp] all_passed={all_passed} report={out_path}", flush=True)
    return 0 if all_passed and not leak else 1


if __name__ == "__main__":
    raise SystemExit(main())
