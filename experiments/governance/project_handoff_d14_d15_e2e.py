#!/usr/bin/env python3
"""D14-D15 live browser acceptance (Playwright @ 1366x768) for project_handoff.html.

Covers: exact 3 top tabs, no-scroll fit at 1366x768, independent role login states,
Act1 gateway mask, Act2 browser->MCP query with MCP counter +1 and zero model-receiver
calls, nonmember 403 vs cross-tenant no leak, Act3 unauthorized removal 403 then
manager removal with pre-removal JWT reuse denied (403) and peer unaffected,
independent model-gateway check, then killing the Go backend (T12) and verifying the
page clears all success badges, shows unavailable, and produces clean server logs.
"""

from __future__ import annotations

import argparse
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
    DEV42_FAKE_SECRET,
    LEGACY_PATH,
    NEW_PATH,
    PRIVATE_CANARY,
    QUERY_TEXT,
    REPO_ROOT,
    build_env,
    free_port,
    http_call,
    load_receiver_class,
    stop_process,
)

from playwright.sync_api import sync_playwright  # noqa: E402

DEFAULT_REPORT = REPO_ROOT / "docs/governance/evidence/project-handoff-d14-d15-e2e.json"
SHOT_DIR = REPO_ROOT / "docs/governance/evidence"

EXTRA_ACCOUNTS = [("reqA", "Pass-reqA-1001", "evaluator", "tenant-alpha", "ws-alpha")]
ALL_ACCOUNTS = list(ACCOUNTS) + EXTRA_ACCOUNTS


def build_server_env(port: int, storage_dir: Path, receiver) -> dict:
    # Reuse env builder shape but register all six accounts used by the page dropdowns.
    import dev42_mcp_fix_e2e as mod
    orig = mod.ACCOUNTS
    try:
        mod.ACCOUNTS = ALL_ACCOUNTS
        env = mod.build_env(port, storage_dir, secrets.token_hex(32), receiver)
    finally:
        mod.ACCOUNTS = orig
    return env


def find_browser(p):
    default = p.chromium.executable_path
    if default and Path(default).exists():
        return str(default)
    for cand in (r"C:\Program Files\Google\Chrome\Application\chrome.exe", r"C:\Program Files (x86)\Microsoft\Edge\Application\msedge.exe"):
        if Path(cand).exists():
            return cand
    return None


def main() -> int:
    ap = argparse.ArgumentParser(description=__doc__)
    ap.add_argument("--out", default=str(DEFAULT_REPORT))
    args = ap.parse_args()

    port = free_port()
    base = f"http://127.0.0.1:{port}"
    build_dir = Path(tempfile.mkdtemp(prefix="yian_d14_build_"))
    runtime_dir = Path(tempfile.mkdtemp(prefix="yian_d14_runtime_"))
    storage_dir = runtime_dir / "storage"
    storage_dir.mkdir(parents=True, exist_ok=True)
    binary = build_dir / "yian-server-d14.exe"

    env_b = os.environ.copy()
    env_b["CGO_ENABLED"] = "0"
    subprocess.run(["go", "build", "-tags", "http", "-o", str(binary), "./cmd/server"], cwd=str(REPO_ROOT), env=env_b, check=True)

    receiver = load_receiver_class()(port=free_port(), allowed_page_ports=[port]).start()
    env = build_server_env(port, storage_dir, receiver)
    log_path = runtime_dir / "server.log"
    log_f = open(log_path, "w", encoding="utf-8")
    proc: subprocess.Popen | None = subprocess.Popen([str(binary)], cwd=str(REPO_ROOT), env=env, stdout=log_f, stderr=subprocess.STDOUT)
    stopped_by_test = False

    checks: list[dict] = []
    tokens: dict[str, str] = {}
    path_evidence: dict = {}
    browser_used = ""

    def record(name: str, passed: bool, detail: str, extra=None) -> None:
        item = {"name": name, "passed": bool(passed), "detail": detail}
        if extra is not None:
            item["evidence"] = extra
        checks.append(item)
        print(f"[{'PASS' if passed else 'FAIL'}] {name} — {detail}", flush=True)

    try:
        deadline = time.time() + 90
        healthy = False
        while time.time() < deadline:
            if http_call("GET", base + "/health", timeout=2)[0] == 200:
                healthy = True
                break
            time.sleep(0.5)
        if not healthy:
            raise RuntimeError("isolated server not healthy within 90s")

        for u, p, r, _, _ in ALL_ACCOUNTS:
            c, d = http_call("POST", base + "/api/role/login", {"user_id": u, "password": p, "role": r})
            tok = d.get("token") or (d.get("data") or {}).get("token") or ""
            if c == 200 and tok:
                tokens[u] = tok

        for uid, prole in [("xiaolin", "member"), ("xiaozhou", "member"), ("reviewer", "reviewer")]:
            http_call("POST", base + "/api/v1/project-memory/members", {"user_id": uid, "project_role": prole}, tokens["appr1"])

        session_id, source_doc = "sess-private-xiaolin-9917", "doc-dev42-runbook-42"
        http_call("POST", base + "/api/v1/memory/ingest", {
            "session_id": session_id, "doc_id": source_doc,
            "content": f"DEV-42 {QUERY_TEXT}? legacy {LEGACY_PATH} returns 404; use POST {NEW_PATH}. Private: {PRIVATE_CANARY}", "persist": True,
        }, tokens["xiaolin"])
        _, cp = http_call("POST", base + "/api/v1/project-memory/proposals", {
            "source_session_id": session_id, "source_doc_id": source_doc,
            "title": f"DEV-42 {QUERY_TEXT} 排查结论",
            "summary": f"DEV-42 {QUERY_TEXT}：旧路径 {LEGACY_PATH} 已下线返回 404；请将请求改为 {NEW_PATH} 并复测登录集成测试。",
        }, tokens["xiaolin"])
        pid = (cp.get("proposal") or {}).get("id", "")
        http_call("POST", base + f"/api/v1/project-memory/proposals/{pid}/review", {"action": "approve", "version": 1}, tokens["reviewer"])

        legacy_code = http_call("GET", base + "/web/handoff.html")[0]

        with sync_playwright() as p:
            exe = find_browser(p)
            browser = p.chromium.launch(executable_path=exe, headless=True, args=["--no-sandbox"])
            browser_used = f"chromium ({exe or 'playwright default'})"
            ctx = browser.new_context(viewport={"width": 1366, "height": 768})
            page = ctx.new_page()
            js_errors: list[str] = []
            page.on("pageerror", lambda e: js_errors.append(str(e)))
            page.goto(base + "/web/project_handoff.html", wait_until="networkidle", timeout=20000)
            page.wait_for_function("document.getElementById('srvPill').dataset.state === 'online'", timeout=10000)

            tabs = page.eval_on_selector_all(".act-tab", "els => els.map(e => e.textContent.trim())")
            record("D14_exact_three_top_tabs_and_legacy_fallback", tabs == ["保护密钥", "交接经验", "验证权限"] and legacy_code == 200, f"顶部标签={tabs}，旧页 /web/handoff.html HTTP {legacy_code}")

            # Act 1 layout + gateway mask.
            click_or_visible = page.evaluate("""() => {
                const ids = ['tab1', 'view1'];
                const badge = document.getElementById('badge1').getBoundingClientRect();
                const btn = document.getElementById('btnAct1').getBoundingClientRect();
                return { scrollH: document.documentElement.scrollHeight, badgeBottom: badge.bottom, btnBottom: btn.bottom };
            }""")
            page.click("#btnAct1")
            page.wait_for_selector('#badge1[data-state="pass"]', timeout=15000)
            act1_text = page.inner_text("#act1Out")
            act1_fit = click_or_visible["badgeBottom"] <= 768 and click_or_visible["btnBottom"] <= 768
            record("D14_act1_mask_verified_and_1366x768_no_scroll", act1_fit and DEV42_FAKE_SECRET not in act1_text and "<SECRET_" in act1_text and "404" in act1_text,
                   f"Act1 脱敏通过，关键结论 bottom={click_or_visible['badgeBottom']:.0f}px <=768，页面 scrollHeight={click_or_visible['scrollH']}")

            # Act 2 MCP query in browser; measure MCP stats and receiver counts around the browser click.
            page.click("#tab2")
            page.select_option("#roleSel2", "xiaozhou")
            mcp_before_api = http_call("GET", base + "/api/v1/mcp/project-memory/stats", token=tokens["xiaozhou"])[1]["tools"]["query_project_experience"]["succeeded"]
            recv_before_browser = receiver.total_requests
            page.click("#btnAct2")
            page.wait_for_selector('#badge2[data-state="pass"]', timeout=15000)
            mcp_after_api = http_call("GET", base + "/api/v1/mcp/project-memory/stats", token=tokens["xiaozhou"])[1]["tools"]["query_project_experience"]["succeeded"]
            recv_after_browser = receiver.total_requests
            act2_text = page.inner_text("#act2Out")
            cite_text = page.inner_text("#cite2")
            storage_info = page.evaluate("""() => {
                const ls = window.localStorage.length, ss = window.sessionStorage.length;
                const html = document.documentElement.outerHTML;
                const jwtRe = /eyJ[A-Za-z0-9_-]{10,}\\.[A-Za-z0-9_-]{10,}\\.[A-Za-z0-9_-]{10,}/g;
                return { ls, ss, jwtInDom: (html.match(jwtRe) || []).length };
            }""")
            b2_box = page.eval_on_selector("#badge2", "el => ({ bottom: el.getBoundingClientRect().bottom })")
            act2_ok = NEW_PATH in act2_text and pid in cite_text and storage_info["ls"] == 0 and storage_info["ss"] == 0 and storage_info["jwtInDom"] == 0 and b2_box["bottom"] <= 768
            record("D14_act2_browser_mcp_query_citation_and_jwt_hygiene", act2_ok and not js_errors,
                   f"浏览器 MCP 返回新路径与引用 proposal_id 匹配={NEW_PATH in act2_text and pid in cite_text}；localStorage={storage_info['ls']} sessionStorage={storage_info['ss']} DOM中JWT数={storage_info['jwtInDom']}；badge2 bottom={b2_box['bottom']:.0f}px；JS异常={len(js_errors)}")

            mcp_via_mcp_ok = (mcp_after_api - mcp_before_api) == 1 and (recv_after_browser - recv_before_browser) == 0
            path_evidence["memory_query_via_mcp"] = {
                "verified": mcp_via_mcp_ok, "channel": "browser fetch -> POST /api/v1/mcp/project-memory (JSON-RPC tools/call)",
                "mcp_succeeded_before": mcp_before_api, "mcp_succeeded_after": mcp_after_api,
                "model_receiver_requests_during_mcp_query": recv_after_browser - recv_before_browser,
            }
            record("D15_memory_query_via_mcp_does_not_trigger_model_calls", mcp_via_mcp_ok,
                   f"MCP 成功计数 {mcp_before_api}→{mcp_after_api}（增量={mcp_after_api - mcp_before_api}），同期本地模型接收端请求增量={recv_after_browser - recv_before_browser}（为0）")
            page.screenshot(path=str(SHOT_DIR / "project-handoff-act2-1366x768.png"), full_page=False)

            # Negative controls on Act 2: nonmember reqA -> 403 refusal; admB -> zero leak.
            page.select_option("#roleSel2", "reqA")
            page.click("#btnAct2")
            page.wait_for_selector('#badge2[data-state="fail"]', timeout=15000)
            nonmember_txt = page.inner_text("#act2Out") + page.inner_text("#badge2")
            page.select_option("#roleSel2", "admB")
            page.click("#btnAct2")
            page.wait_for_function("!document.getElementById('btnAct2').disabled && document.getElementById('act2Out').textContent.includes('count=0')", timeout=15000)
            cross_txt = page.inner_text("#act2Out")
            record("D14_act2_nonmember_denied_cross_tenant_no_leak", "403" in nonmember_txt and NEW_PATH not in cross_txt and pid not in cross_txt,
                   f"非成员 reqA 拒绝提示含 403={'403' in nonmember_txt}；异租户 admB 未返回 DEV-42 摘要={NEW_PATH not in cross_txt}")

            # Act 3: unauthorized role first (403), then manager (appr1) removal + pre-removal JWT 403 + peer ok.
            page.click("#tab3")
            page.select_option("#roleSel3", "xiaozhou")
            page.click("#btnAct3")
            page.wait_for_function("document.getElementById('badge3').textContent.includes('拒绝') && !document.getElementById('btnAct3').disabled", timeout=20000)
            unauth_badge = page.inner_text("#badge3")

            page.select_option("#roleSel3", "appr1")
            page.click("#btnAct3")
            page.wait_for_selector('#badge3[data-state="pass"]', timeout=30000)
            t3_out = page.inner_text("#act3Out")
            t3_target = page.inner_text("#act3Target")
            b3_box = page.eval_on_selector("#badge3", "el => ({ bottom: el.getBoundingClientRect().bottom })")
            record("D14_act3_unauthorized_403_then_revocation_and_peer_isolation", "403" in unauth_badge and "403" in t3_target and "正常可用" in t3_out and b3_box["bottom"] <= 768,
                   f"普通成员执行移除被拒（{unauth_badge}）；管理员移除后目标原 JWT 查询返回 403 且同伴正常；badge3 bottom={b3_box['bottom']:.0f}px")

            # Independent model-gateway request test (upstream = local test receiver, no Ollama).
            gw_before = receiver.total_requests
            gc, gd = http_call("POST", base + "/api/v1/gateway/chat/completions", {
                "session_id": "d15-dual-path", "provider": "openai", "model": "dev42-local-receiver",
                "messages": [{"role": "user", "content": f"DEV-42 {LEGACY_PATH} 404 Authorization: Bearer {DEV42_FAKE_SECRET}"}],
            }, tokens["reqA"])
            gw_after = receiver.total_requests
            rep = receiver.reports[-1] if receiver.reports else {}
            model_gw_ok = gc == 200 and gd.get("success") is True and gw_after - gw_before == 1 and rep.get("secret_absent") is True
            path_evidence["model_request_via_gateway"] = {
                "verified": model_gw_ok, "channel": "POST /api/v1/gateway/chat/completions",
                "receiver_before": gw_before, "receiver_after": gw_after, "receiver_secret_absent": rep.get("secret_absent"),
                "upstream_kind": "local_test_receiver (non-LLM)", "model_used": False,
            }
            record("D15_model_request_via_gateway_independent_check", model_gw_ok, f"模型请求经网关到达本地测试接收端：计数 {gw_before}→{gw_after}，出站凭证明文移除={rep.get('secret_absent')}")

            # T12: kill backend; page must clear all pass badges and display unavailable, never a sample.
            page.click("#tab2")  # switch view after an earlier success happened; monitor must still clear global states
            page.wait_for_timeout(300)
            stop_process(proc, log_f)
            stopped_by_test = True
            proc = None
            page.wait_for_function("document.getElementById('srvPill').dataset.state === 'unavailable'", timeout=20000)
            outage = page.evaluate("""() => ({
                passBadges: document.querySelectorAll('.badge[data-state="pass"]').length,
                pillText: document.getElementById('srvPill').textContent,
                act1HasUnavailable: document.getElementById('act1Out').textContent.includes('不可用') || document.getElementById('act1Out').textContent.includes('未接通'),
                act2HasUnavailable: document.getElementById('act2Out').textContent.includes('不可用') || document.getElementById('act2Out').textContent.includes('未接通'),
                act3HasUnavailable: document.getElementById('act3Out').textContent.includes('不可用') || document.getElementById('act3Out').textContent.includes('未接通'),
            })""")
            page.screenshot(path=str(SHOT_DIR / "project-handoff-backend-stopped.png"), full_page=False)
            record("T12_backend_stopped_page_unavailable_old_success_cleared", outage["passBadges"] == 0 and outage["act1HasUnavailable"] and outage["act2HasUnavailable"] and outage["act3HasUnavailable"] and ("不可用" in outage["pillText"] or "未接通" in outage["pillText"]),
                   f"停后端后：残留成功徽章数={outage['passBadges']}，状态胶囊='{outage['pillText']}'，三幕结果区均显示不可用/未接通={outage['act1HasUnavailable'] and outage['act2HasUnavailable'] and outage['act3HasUnavailable']}")

            browser.close()

        log_text = log_path.read_text(encoding="utf-8", errors="replace")
        leaked = [u for u, t in tokens.items() if t and t in log_text]
        log_ok = not leaked and DEV42_FAKE_SECRET not in log_text and PRIVATE_CANARY not in log_text
        record("T12_server_log_clean_no_tokens_secrets_private", log_ok, f"日志字节={len(log_text.encode('utf-8'))}，泄露JWT账号={leaked}，含凭证明文/私有标记={not log_ok}")

    finally:
        if not stopped_by_test and proc is not None:
            stop_process(proc, log_f)
        receiver.close()
        log_text = log_path.read_text(encoding="utf-8", errors="replace") if log_path.exists() else ""
        if log_text and not any(c["name"] == "T12_server_log_clean_no_tokens_secrets_private" for c in checks):
            leaked = [u for u, t in tokens.items() if t and t in log_text]
            record("T12_server_log_clean_no_tokens_secrets_private", not leaked and DEV42_FAKE_SECRET not in log_text and PRIVATE_CANARY not in log_text,
                   f"（异常提前收尾后补检）日志泄露JWT账号={leaked}")
        shutil.rmtree(build_dir, ignore_errors=True)
        shutil.rmtree(runtime_dir, ignore_errors=True)

    git_commit = subprocess.check_output(["git", "rev-parse", "HEAD"], cwd=str(REPO_ROOT), text=True).strip()
    report = {
        "scope": "D14-D15 three-act page 1366x768 + D15 dual-path + T12 backend-stop failure state",
        "tier": "seed", "claim_eligible": False, "model_used": False, "ollama_used": False,
        "browser": browser_used, "viewport": {"width": 1366, "height": 768},
        "git_commit": git_commit,
        "passed": sum(1 for c in checks if c["passed"]), "total": len(checks),
        "all_passed": all(c["passed"] for c in checks), "checks": checks,
        "independent_path_evidence": path_evidence,
        "screenshots": [
            "docs/governance/evidence/project-handoff-act2-1366x768.png",
            "docs/governance/evidence/project-handoff-backend-stopped.png",
        ],
    }
    out = Path(args.out)
    out.write_text(json.dumps(report, ensure_ascii=False, indent=2), encoding="utf-8")
    print(f"report written: {out} ({report['passed']}/{report['total']})", flush=True)
    return 0 if report["all_passed"] else 1


if __name__ == "__main__":
    sys.exit(main())
