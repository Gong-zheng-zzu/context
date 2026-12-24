#!/usr/bin/env python3
"""D16 live entry + workbench E2E against an isolated real Go server (Playwright).

Verifies:
- '/' and '/web/index.html' serve the converged hub without legacy nav or external CDN,
  with zero care/elderly links in default navigation.
- Legacy fallback pages and all elderly legacy URLs still return HTTP 200.
- project_memory_workbench.html runs a real browser flow: login reviewer/xiaolin,
  xiaolin submits draft via UI, self-approve via UI denied (HTTP 403 surfaced),
  reviewer approves via UI, xiaozhou searches approved summary without private canary,
  xiaozhou audit tab honestly shows HTTP 403 while reviewer sees real audit events,
  appr1 adds member via UI; JWT never touches browser storage; zero JS errors.
"""

from __future__ import annotations

import argparse
import json
import os
from pathlib import Path
import re
import shutil
import subprocess
import sys
import tempfile
import time
import urllib.error
import urllib.parse
import urllib.request

sys.path.insert(0, str(Path(__file__).resolve().parent))
from project_memory_d10_e2e import (  # noqa: E402
    build_env,
    free_port,
    http_call,
    start_process,
    stop_process,
)
from playwright.sync_api import sync_playwright  # noqa: E402

REPO_ROOT = Path(__file__).resolve().parents[2]
DEFAULT_REPORT = REPO_ROOT / "docs/governance/evidence/d16-entry-e2e.json"
SHOT_DIR = REPO_ROOT / "docs/governance/evidence/d16"
PRIVATE_CANARY = "d16-private-canary-7788"
SESSION_ID = "sess-d16-workbench-private"
DOC_ID = "doc-d16-runbook"


def fetch_text(url: str) -> tuple[int, str]:
    safe_url = urllib.parse.quote(url, safe=":/?=&%#")
    try:
        with urllib.request.urlopen(safe_url, timeout=10) as resp:
            return int(resp.status), resp.read().decode("utf-8", errors="replace")
    except urllib.error.HTTPError as e:
        return int(e.code), e.read().decode("utf-8", errors="replace")
    except (urllib.error.URLError, OSError) as e:
        return 0, type(e).__name__


def find_browser(p):
    default = p.chromium.executable_path
    if default and Path(default).exists():
        return str(default)
    for cand in (r"C:\Program Files\Google\Chrome\Application\chrome.exe", r"C:\Program Files (x86)\Microsoft\Edge\Application\msedge.exe"):
        if Path(cand).exists():
            return cand
    return None


def sanitize(value, tokens: list[str]):
    if isinstance(value, str):
        for t in tokens:
            if t:
                value = value.replace(t, "<REDACTED_JWT>")
        return value
    if isinstance(value, list):
        return [sanitize(v, tokens) for v in value]
    if isinstance(value, dict):
        return {k: sanitize(v, tokens) for k, v in value.items()}
    return value


def main() -> int:
    ap = argparse.ArgumentParser(description=__doc__)
    ap.add_argument("--out", default=str(DEFAULT_REPORT))
    args = ap.parse_args()

    port = free_port()
    base = f"http://127.0.0.1:{port}"
    build_dir = Path(tempfile.mkdtemp(prefix="yian_d16_build_"))
    runtime_dir = Path(tempfile.mkdtemp(prefix="yian_d16_runtime_"))
    storage_dir = runtime_dir / "storage"
    storage_dir.mkdir(parents=True, exist_ok=True)
    binary = build_dir / "yian-server-d16.exe"
    subprocess.run(["go", "build", "-tags", "http", "-o", str(binary), "./cmd/server"], cwd=str(REPO_ROOT), env=dict(os.environ, CGO_ENABLED="0"), check=True)

    env = build_env(port, storage_dir, os.urandom(32).hex())
    proc = log_f = None
    tokens: list[str] = []
    checks: list[dict] = []
    t0 = time.time()

    def record(name: str, passed: bool, detail: str, extra: dict | None = None):
        item = {"name": name, "passed": bool(passed), "detail": detail}
        if extra is not None:
            item["evidence"] = extra
        checks.append(item)
        print(f"[{'PASS' if passed else 'FAIL'}] {name} — {detail}", flush=True)

    SHOT_DIR.mkdir(parents=True, exist_ok=True)

    try:
        proc, log_f = start_process(binary, port, env, runtime_dir / "server.log")

        root_code, root_html = fetch_text(base + "/")
        legacy_code, legacy_html = fetch_text(base + "/web/index_legacy.html")
        legacy_root_code, _ = fetch_text(base + "/index_legacy.html")
        record(
            "root_serves_converged_index_and_legacy_fallback_200",
            root_code == 200 and "安全协作与经验交接" in root_html and legacy_code == 200 and legacy_root_code == 200 and "AGENT 记忆安全指挥中心" in legacy_html,
            f"GET / HTTP {root_code}（新首页标题正确），/web/index_legacy.html HTTP {legacy_code}，/index_legacy.html HTTP {legacy_root_code}",
        )

        old_urls = [
            "/web/handoff.html", "/web/tech_dashboard.html", "/web/competition_console.html",
            "/web/competition-audit.html", "/web/deletion_proof.html", "/web/index-cyber.html",
            "/web/caregiver_chat.html", "/web/doctor_chat.html", "/web/family_chat.html",
            "/web/elder_voice_chat.html", "/web/role_selection.html",
        ]
        codes = {u: fetch_text(base + u)[0] for u in old_urls}
        record("all_legacy_and_elderly_urls_still_200", all(c == 200 for c in codes.values()), f"抽查 {len(old_urls)} 个旧链接（含5个养老页）全部 HTTP 200：{codes}")

        # All internal .html hrefs on index and entry_directory return 200.
        dir_code, dir_html = fetch_text(base + "/web/entry_directory.html")
        index_html = (REPO_ROOT / "web/index.html").read_text(encoding="utf-8")
        targets = sorted(set(re.findall(r'href="([^"#?]+\.html)', index_html + "\n" + dir_html)))
        link_codes = {t: fetch_text(base + "/web/" + t)[0] for t in targets}
        record("all_directory_and_index_links_resolve_200", dir_code == 200 and all(c == 200 for c in link_codes.values()), f"新首页+二级目录共 {len(targets)} 个 HTML 链接全部 HTTP 200")

        # Login API users and seed private source for UI draft submission.
        pwd_map = {
            "xiaolin": ("Pass-xiaolin-1001", "evaluator"),
            "reviewer": ("Pass-reviewer-1001", "security_auditor"),
        }
        api_tokens = {}
        for u, (pw, role) in pwd_map.items():
            c, d = http_call("POST", base + "/api/role/login", {"user_id": u, "password": pw, "role": role})
            tok = d.get("token") or (d.get("data") or {}).get("token") or ""
            api_tokens[u] = tok
            tokens.append(tok)
        # Seed members via project admin (appr1), seed xiaolin private record.
        _, d_adm = http_call("POST", base + "/api/role/login", {"user_id": "appr1", "password": "Pass-appr1-1001", "role": "admin"})
        adm_tok = d_adm.get("token") or (d_adm.get("data") or {}).get("token") or ""
        tokens.append(adm_tok)
        for uid, prole in [("xiaolin", "member"), ("xiaozhou", "member"), ("reviewer", "reviewer")]:
            http_call("POST", base + "/api/v1/project-memory/members", {"user_id": uid, "project_role": prole}, adm_tok)
        ci, _ = http_call("POST", base + "/api/v1/memory/ingest", {
            "session_id": SESSION_ID, "doc_id": DOC_ID,
            "content": f"DEV-42 workbench handoff: legacy /api/v1/auth/login returns 404; use POST /api/v1/auth/token. Private {PRIVATE_CANARY}",
            "persist": True,
        }, api_tokens["xiaolin"])
        record("seed_private_source_for_ui_draft", ci == 200, f"小林私有来源记录写入 HTTP {ci}")

        with sync_playwright() as p:
            exe = find_browser(p)
            browser = p.chromium.launch(executable_path=exe, headless=True, args=["--no-sandbox"])
            ctx = browser.new_context(viewport={"width": 1366, "height": 768})
            page = ctx.new_page()
            js_errors: list[str] = []
            external_requests: list[str] = []
            page.on("pageerror", lambda e: js_errors.append(str(e)))
            page.on("request", lambda req: external_requests.append(req.url) if not req.url.startswith(base) and not req.url.startswith("data:") else None)

            page.goto(base + "/", wait_until="networkidle", timeout=20000)
            nav_count = page.locator(".memory-nav").count()
            care_hrefs = page.evaluate("""() => Array.from(document.querySelectorAll('a')).map(a => a.getAttribute('href')).filter(h => h && /caregiver|doctor_chat|elder_voice|family_chat|role_selection/.test(h))""")
            health_text = page.inner_text("#healthPill")
            page.screenshot(path=str(SHOT_DIR / "d16-index-hub.png"), full_page=False)
            record("browser_index_clean_no_care_links_no_cdn", nav_count == 0 and not care_hrefs and not external_requests and "在线" in health_text and not js_errors, f"默认首页旧导航节点={nav_count}，养老链接={care_hrefs}，外部CDN请求={len(external_requests)}，健康胶囊='{health_text}'，JS错误={len(js_errors)}")

            # Open workbench via review card on home page.
            page.click('a[href="project_memory_workbench.html?tab=review"]')
            page.wait_for_selector("#panel-review.active", timeout=10000)
            page.click("#loginBtn")
            page.wait_for_function("document.getElementById('authStatus').textContent.includes('已登录：reviewer')", timeout=10000)

            # Switch to xiaolin and submit draft through UI.
            page.select_option("#accountSelect", "xiaolin")
            page.click("#loginBtn")
            page.wait_for_function("document.getElementById('authStatus').textContent.includes('已登录：xiaolin')", timeout=10000)
            page.click('.tab-btn[data-tab="memory"]')
            page.evaluate("() => document.querySelectorAll('#panel-memory details').forEach(d => d.open = true)")
            page.fill("#draftSession", SESSION_ID)
            page.fill("#draftDoc", DOC_ID)
            page.fill("#draftTitle", "DEV-42 workbench 接口迁移修复")
            page.fill("#draftSummary", "DEV-42 workbench: 旧接口 /api/v1/auth/login 返回 404，请改用 /api/v1/auth/token 并复跑路由回归测试。")
            page.click("#submitDraftBtn")
            page.wait_for_function("document.getElementById('draftStatus').textContent.includes('已提交待审')", timeout=10000)
            draft_status = page.inner_text("#draftStatus")

            # Self-review attempt in UI must show HTTP 403.
            page.click('.tab-btn[data-tab="review"]')
            page.wait_for_selector("button[data-act='approve']", timeout=10000)
            page.locator("button[data-act='approve']").first.click()
            page.wait_for_function("document.getElementById('reviewBanner').textContent.includes('HTTP 403')", timeout=10000)
            self_review_banner = page.inner_text("#reviewBanner")

            # Switch to reviewer and approve through UI.
            page.select_option("#accountSelect", "reviewer")
            page.click("#loginBtn")
            page.wait_for_function("document.getElementById('authStatus').textContent.includes('已登录：reviewer')", timeout=10000)
            page.click('.tab-btn[data-tab="review"]')
            page.wait_for_selector("button[data-act='approve']", timeout=10000)
            page.locator("button[data-act='approve']").first.click()
            page.wait_for_function("document.getElementById('reviewBanner').textContent.includes('已批准发布')", timeout=10000)
            approve_banner = page.inner_text("#reviewBanner")
            page.screenshot(path=str(SHOT_DIR / "workbench-review-approved.png"), full_page=False)

            # xiaozhou searches approved summary and sees audit 403.
            page.select_option("#accountSelect", "xiaozhou")
            page.click("#loginBtn")
            page.wait_for_function("document.getElementById('authStatus').textContent.includes('已登录：xiaozhou')", timeout=10000)
            page.click('.tab-btn[data-tab="memory"]')
            page.fill("#searchQuery", "DEV-42 workbench")
            page.click("#searchBtn")
            page.wait_for_function("document.getElementById('memoryStatus').textContent.includes('count=1')", timeout=10000)
            mem_text = page.inner_text("#memoryResults")
            page.click('.tab-btn[data-tab="audit"]')
            page.wait_for_function("document.getElementById('auditStatus').textContent.includes('HTTP 403')", timeout=10000)
            member_audit_status = page.inner_text("#auditStatus")

            # reviewer sees real audit rows.
            page.select_option("#accountSelect", "reviewer")
            page.click("#loginBtn")
            page.wait_for_function("document.getElementById('authStatus').textContent.includes('已登录：reviewer')", timeout=10000)
            page.click('.tab-btn[data-tab="audit"]')
            page.wait_for_selector("#auditTableWrap table tbody tr", timeout=10000)
            audit_rows = page.locator("#auditTableWrap table tbody tr").count()
            page.screenshot(path=str(SHOT_DIR / "workbench-audit-reviewer.png"), full_page=False)

            # appr1 adds reqA via member management UI.
            page.select_option("#accountSelect", "appr1")
            page.click("#loginBtn")
            page.wait_for_function("document.getElementById('authStatus').textContent.includes('已登录：appr1')", timeout=10000)
            page.click('.tab-btn[data-tab="memory"]')
            page.evaluate("() => document.querySelectorAll('#panel-memory details').forEach(d => d.open = true)")
            page.fill("#newMemberId", "reqA")
            page.click("#addMemberBtn")
            page.wait_for_function("document.getElementById('memberBanner').textContent.includes('HTTP 200')", timeout=10000)
            member_banner = page.inner_text("#memberBanner")

            storage_len = page.evaluate("() => ({ local: window.localStorage.length, session: window.sessionStorage.length })")
            state_probe = page.evaluate("() => window.__workbenchState()")

            record(
                "workbench_draft_self_403_then_peer_approve_and_search",
                "已提交待审" in draft_status and "HTTP 403" in self_review_banner and "已批准发布" in approve_banner
                and "auth/token" in mem_text and PRIVATE_CANARY not in mem_text,
                "UI提交草稿→作者自批显示HTTP 403→审核员UI批准→小周检索到摘要且不包含私有标记",
            )
            record(
                "workbench_audit_role_boundary_and_member_admin",
                "HTTP 403" in member_audit_status and audit_rows >= 2 and "HTTP 200" in member_banner,
                f"普通成员查审计={member_audit_status}；审核员审计表行数={audit_rows}；管理员UI加成员='{member_banner}'",
            )
            record(
                "workbench_token_memory_only_and_no_js_errors",
                storage_len == {"local": 0, "session": 0} and state_probe == {"loggedInUser": "appr1", "hasToken": True} and not js_errors and not external_requests,
                f"localStorage/sessionStorage长度={storage_len}，状态探针(不含token)={state_probe}，JS错误={len(js_errors)}，外部请求={len(external_requests)}",
            )
            browser.close()
    finally:
        stop_process(proc, log_f)
        shutil.rmtree(build_dir, ignore_errors=True)
        shutil.rmtree(runtime_dir, ignore_errors=True)

    all_passed = bool(checks) and all(c["passed"] for c in checks)
    report = {
        "experiment": "d16_entry_live_e2e",
        "tier": "seed",
        "claim_eligible": False,
        "single_machine": True,
        "model_used": False,
        "ollama_required": False,
        "all_passed": all_passed,
        "duration_seconds": round(time.time() - t0, 2),
        "screenshots": [str(p.relative_to(REPO_ROOT)).replace("\\", "/") for p in sorted(SHOT_DIR.glob("d16-*.png")) + [SHOT_DIR / "workbench-review-approved.png", SHOT_DIR / "workbench-audit-reviewer.png"]],
        "checks": checks,
    }
    cleaned = sanitize(report, tokens)
    out_path = Path(args.out)
    out_path.parent.mkdir(parents=True, exist_ok=True)
    raw = json.dumps(cleaned, ensure_ascii=False, indent=2)
    leak = any(t and t in raw for t in tokens)
    out_path.write_text(raw + "\n", encoding="utf-8")
    print(f"[d16-e2e] all_passed={all_passed} report={out_path}", flush=True)
    return 0 if all_passed and not leak else 1


if __name__ == "__main__":
    raise SystemExit(main())
