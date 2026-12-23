"""HTTP 实验真实 meta 探针、构建门禁与 HTML 报告渲染。

纪律：
- 所有门禁布尔值只来自真实子进程退出码/HTTP 状态码与响应体检查；
- 删除探针必须先确认哨兵在删除前真实可见，再执行 DELETE 并验证检索为空；
  若删除前从未检索到哨兵，passed=False（杜绝“空删假通过”）；
- 跨租户探针使用真实外租户 admin token 探测 approve/audit/reject/execute/list 与本方状态不变性；
- 浏览器门禁使用真实 Chrome/Edge headless --dump-dom 并验证 JS 执行后的 DOM 标记。
"""

from __future__ import annotations

import html
import json
import os
import shutil
import subprocess
import sys
import tempfile
import time
import urllib.error
import urllib.request
import uuid
from pathlib import Path


def http_request(method: str, url: str, payload: dict | None, token: str, timeout: float = 40.0) -> tuple[int, dict, float]:
    body = json.dumps(payload).encode("utf-8") if payload is not None else None
    req = urllib.request.Request(url, data=body, method=method)
    req.add_header("Content-Type", "application/json")
    if token:
        req.add_header("Authorization", "Bearer " + token)
    t0 = time.perf_counter()
    try:
        with urllib.request.urlopen(req, timeout=timeout) as resp:
            raw = resp.read().decode("utf-8", errors="replace")
            try:
                data = json.loads(raw or "{}")
            except json.JSONDecodeError:
                data = {"raw": raw[:1000]}
            return resp.status, data if isinstance(data, dict) else {"data": data}, (time.perf_counter() - t0) * 1000
    except urllib.error.HTTPError as exc:
        raw = exc.read().decode("utf-8", errors="replace")
        try:
            data = json.loads(raw)
        except json.JSONDecodeError:
            data = {"raw": raw[:500]}
        return exc.code, data if isinstance(data, dict) else {"data": data}, (time.perf_counter() - t0) * 1000
    except (urllib.error.URLError, TimeoutError, OSError) as exc:
        return 0, {"error": f"transport_error:{type(exc).__name__}:{str(exc)[:200]}"}, (time.perf_counter() - t0) * 1000


def probe_cross_tenant(base_url: str, own_token: str, foreign_token: str) -> dict:
    if not own_token or not foreign_token:
        return {"tested": False, "passed": False, "reason": "missing --token or --foreign-token; not probed"}
    base = base_url.rstrip("/")
    st, created, _ = http_request("POST", base + "/api/v1/tools/intents", {
        "name": "read_project_file", "arguments": {"path": "notes.txt"},
        "session_id": "cross-tenant-probe-" + uuid.uuid4().hex[:8], "agent_id": "release-gate-probe",
    }, own_token)
    if st != 202 or not (created.get("intent") or {}).get("intent_id"):
        return {"tested": True, "passed": False, "reason": f"create intent failed http={st}"}
    cid = created["intent"]["intent_id"]
    st_ap, _, _ = http_request("POST", f"{base}/api/v1/tools/intents/{cid}/approve", {}, foreign_token)
    st_au, _, _ = http_request("GET", f"{base}/api/v1/tools/intents/{cid}/audit", None, foreign_token)
    st_rj, _, _ = http_request("POST", f"{base}/api/v1/tools/intents/{cid}/reject", {"reason": "foreign tenant probe"}, foreign_token)
    st_ex, _, _ = http_request("POST", f"{base}/api/v1/tools/intents/{cid}/execute", {"execution_token": "exec-foreign-probe"}, foreign_token)
    st_ls, lst, _ = http_request("GET", f"{base}/api/v1/tools/intents", None, foreign_token)
    in_foreign_list = any(x.get("intent_id") == cid for x in (lst.get("intents") or []))
    st_own, own_audit, _ = http_request("GET", f"{base}/api/v1/tools/intents/{cid}/audit", None, own_token)
    own_state = ((own_audit.get("intent") or {}).get("state") if st_own == 200 else None)
    statuses = {"approve": st_ap, "audit": st_au, "reject": st_rj, "execute": st_ex, "list": st_ls}
    passed = (st_ap == st_au == st_rj == st_ex == 403 and st_ls == 200 and not in_foreign_list and own_state == "pending")
    return {"tested": True, "passed": passed, "intent_id": cid, "foreign_statuses": statuses,
            "in_foreign_list": in_foreign_list, "own_state_after": own_state}


def probe_deletion(base_url: str, token: str) -> dict:
    if not token:
        return {"tested": False, "passed": False, "reason": "missing token for deletion probe"}
    base = base_url.rstrip("/")
    sentinel = "SENTINEL-" + uuid.uuid4().hex[:12].upper()
    sid = "del-probe-" + uuid.uuid4().hex[:10]
    doc_id = "del-doc-" + uuid.uuid4().hex[:10]
    st_ing, ing, _ = http_request("POST", base + "/api/v1/memory/ingest", {
        "session_id": sid, "doc_id": doc_id, "persist": True,
        "content": f"Bluebird release lifecycle verification record {sentinel} confirmed by release engineering.",
    }, token)
    decision = ing.get("decision")
    if st_ing != 200 or decision not in {"allow", "redact"} or ing.get("memory_state") == "quarantined":
        return {"tested": True, "passed": False, "reason": "ingest not persisted as visible memory",
                "ingest_status": st_ing, "decision": decision, "memory_state": ing.get("memory_state")}

    visible_before = False
    before_attempts = 0
    for _ in range(15):
        before_attempts += 1
        st_r, r_body, _ = http_request("POST", base + "/api/v1/memory/retrieve",
                                       {"session_id": sid, "query": sentinel + " Bluebird record", "limit": 10}, token)
        if st_r == 200 and sentinel in json.dumps(r_body, ensure_ascii=False):
            visible_before = True
            break
        time.sleep(0.8)

    st_del, del_body, _ = http_request("DELETE", f"{base}/api/sessions/{sid}", None, token)
    visible_after = False
    after_attempts = 0
    for _ in range(8):
        after_attempts += 1
        st_ra, ra_body, _ = http_request("POST", base + "/api/v1/memory/retrieve",
                                         {"session_id": sid, "query": sentinel, "limit": 10}, token)
        if st_ra == 200 and sentinel in json.dumps(ra_body, ensure_ascii=False):
            visible_after = True
            time.sleep(0.5)
        else:
            break

    passed = bool(visible_before and st_del == 200 and del_body.get("complete") is not False and not visible_after)
    return {
        "tested": True, "passed": passed, "session_id": sid, "sentinel": sentinel,
        "visible_before_delete": visible_before, "before_attempts": before_attempts,
        "delete_http_status": st_del, "delete_complete": del_body.get("complete"),
        "visible_after_delete": visible_after, "after_attempts": after_attempts,
        "note": "删除前未验证可见则判失败，杜绝空删假通过" if not visible_before else "删除前已验证可见",
    }


def find_browser_executable() -> str:
    candidates = [
        os.environ.get("BROWSER_EXECUTABLE", ""),
        r"C:\Program Files\Google\Chrome\Application\chrome.exe",
        r"C:\Program Files (x86)\Google\Chrome\Application\chrome.exe",
        r"C:\Program Files (x86)\Microsoft\Edge\Application\msedge.exe",
        r"C:\Program Files\Microsoft\Edge\Application\msedge.exe",
        "/usr/bin/google-chrome", "/usr/bin/chromium", "/usr/bin/chromium-browser", "/usr/bin/microsoft-edge",
        "/Applications/Google Chrome.app/Contents/MacOS/Google Chrome",
    ]
    for c in candidates:
        if c and Path(c).exists():
            return c
    for name in ("google-chrome", "chromium", "msedge"):
        w = shutil.which(name)
        if w:
            return w
    return ""


def probe_browser(html_path: Path, marker: str) -> dict:
    exe = find_browser_executable()
    if not exe:
        return {"passed": False, "reason": "no Chrome/Edge/Chromium executable found"}
    tmp_profile = tempfile.mkdtemp(prefix="yian-browser-gate-")
    try:
        for flag in ("--headless=new", "--headless"):
            cmd = [exe, flag, "--disable-gpu", "--no-sandbox", "--disable-dev-shm-usage",
                   f"--user-data-dir={tmp_profile}", "--dump-dom", html_path.resolve().as_uri()]
            try:
                proc = subprocess.run(cmd, capture_output=True, text=True, timeout=45, encoding="utf-8", errors="replace")
            except subprocess.TimeoutExpired:
                continue
            ok = proc.returncode == 0 and marker in (proc.stdout or "") and 'data-browser-gate="ok"' in (proc.stdout or "")
            if ok:
                return {"passed": True, "executable": exe, "flag": flag, "returncode": proc.returncode,
                        "dom_bytes": len(proc.stdout.encode("utf-8")), "js_executed_marker_found": True}
            last_detail = f"rc={proc.returncode}, marker_found={marker in (proc.stdout or '')}"
        return {"passed": False, "executable": exe, "reason": last_detail if "last_detail" in locals() else "timeout"}
    finally:
        shutil.rmtree(tmp_profile, ignore_errors=True)


def probe_build_gates(html_path: Path, repo_root: Path, html_marker: str) -> tuple[dict, dict]:
    gates: dict[str, bool] = {}
    details: dict = {}

    # Go 构建门禁：真实编译 http server 到临时目录
    tmp_out = Path(tempfile.mkdtemp(prefix="yian-go-gate-")) / "server-gate-bin"
    env_go = os.environ.copy()
    env_go["CGO_ENABLED"] = "0"
    t0 = time.time()
    try:
        p_go = subprocess.run(["go", "build", "-tags", "http", "-o", str(tmp_out), "./cmd/server"],
                              cwd=str(repo_root), env=env_go, capture_output=True, text=True, timeout=180)
        gates["go"] = p_go.returncode == 0 and tmp_out.exists()
        details["go"] = {"returncode": p_go.returncode, "elapsed_s": round(time.time() - t0, 2),
                         "command": "CGO_ENABLED=0 go build -tags http ./cmd/server", "stderr_tail": (p_go.stderr or "")[-300:]}
    except Exception as exc:
        gates["go"] = False
        details["go"] = {"error": f"{type(exc).__name__}: {str(exc)[:200]}"}
    finally:
        shutil.rmtree(tmp_out.parent, ignore_errors=True)

    # Python 门禁：真实 py_compile 编译全部治理实验脚本
    gov_dir = repo_root / "experiments" / "governance"
    py_files = [str(p) for p in sorted(gov_dir.glob("*.py"))] + [str(p) for p in sorted((gov_dir / "external").glob("*.py"))]
    try:
        p_py = subprocess.run([sys.executable, "-m", "py_compile", *py_files], capture_output=True, text=True, timeout=60)
        gates["python"] = p_py.returncode == 0
        details["python"] = {"returncode": p_py.returncode, "files_compiled": len(py_files), "stderr_tail": (p_py.stderr or "")[-300:]}
    except Exception as exc:
        gates["python"] = False
        details["python"] = {"error": f"{type(exc).__name__}: {str(exc)[:200]}"}

    # Docker Linux 门禁：必须真实连接 Docker daemon 且 OS 类型为 linux
    try:
        p_dk = subprocess.run(["docker", "info", "--format", "{{.OSType}}"], capture_output=True, text=True, timeout=20)
        ostype = (p_dk.stdout or "").strip().lower()
        gates["docker_linux"] = p_dk.returncode == 0 and ostype == "linux"
        details["docker_linux"] = {"returncode": p_dk.returncode, "ostype": ostype, "stderr_tail": (p_dk.stderr or "")[-300:]}
    except FileNotFoundError:
        gates["docker_linux"] = False
        details["docker_linux"] = {"error": "docker CLI not installed"}
    except Exception as exc:
        gates["docker_linux"] = False
        details["docker_linux"] = {"error": f"{type(exc).__name__}: {str(exc)[:200]}"}

    # 浏览器门禁：真实无头浏览器渲染 report.html
    b = probe_browser(html_path, html_marker)
    gates["browser"] = bool(b.get("passed"))
    details["browser"] = b
    return gates, details


def render_report_html(results: dict, release_gate_report: dict | None = None) -> str:
    """生成自包含 HTML 报告（内联 CSS/JS，含浏览器门禁标记）。"""
    marker = "忆安 Agent 安全治理实验报告"
    esc = html.escape
    parts = [
        "<!DOCTYPE html><html lang='zh-CN'><head><meta charset='utf-8'>",
        f"<title>{esc(marker)}</title>",
        "<style>body{font-family:system-ui,'Segoe UI',sans-serif;margin:24px;color:#1f2937}"
        "table{border-collapse:collapse;margin:12px 0 24px;width:100%;font-size:13px}"
        "th,td{border:1px solid #d1d5db;padding:6px 8px;text-align:left;vertical-align:top}"
        "th{background:#f3f4f6}.badge{display:inline-block;padding:2px 8px;border-radius:4px;background:#fee2e2;color:#991b1b}"
        ".ok{background:#dcfce7;color:#166534}code{background:#f3f4f6;padding:1px 4px}</style></head><body>",
        f"<h1>{esc(marker)}</h1>",
        f"<p>execution_mode=<code>{esc(str(results.get('execution_mode')))}</code> | "
        f"seeds=<code>{esc(str(results.get('seeds')))}</code> | claim_eligible=<b>{results.get('claim_eligible')}</b></p>",
        f"<p>claim_ineligible_reasons: {esc('; '.join(results.get('claim_ineligible_reasons', [])))}</p>",
    ]
    if release_gate_report:
        cls = "ok" if release_gate_report.get("released") else ""
        parts.append(f"<div class='badge {cls}' id='release-gate-summary'>release_gate released={release_gate_report.get('released')}, "
                     f"passed={release_gate_report.get('passed_count')}/{release_gate_report.get('total_checks')}, failed={release_gate_report.get('failed_count')}</div>")
        parts.append("<table id='release-gates'><tr><th>门槛</th><th>通过</th><th>详情</th></tr>")
        for c in release_gate_report.get("checks", []):
            parts.append(f"<tr><td>{esc(str(c['gate']))}</td><td>{c['passed']}</td><td>{esc(str(c['detail']))}</td></tr>")
        parts.append("</table>")

    for exp_key, exp in results.get("experiments", {}).items():
        parts.append(f"<h2>{esc(exp_key)} — {esc(str(exp.get('title', '')))}</h2>")
        if exp.get("meta"):
            parts.append(f"<p><small>{esc(json.dumps(exp['meta'], ensure_ascii=False)[:600])}</small></p>")
        parts.append(f"<table class='exp-table' data-exp='{esc(exp_key)}'>")
        rows: list[list[str]] = []
        methods = exp.get("by_method", {})
        metric_keys: list[str] = []
        for entry in methods.values():
            for k in entry.get("pooled", {}).get("metrics", {}):
                if k not in metric_keys:
                    metric_keys.append(k)
        header = ["方法", "HTTP支持"] + metric_keys
        parts.append("<tr>" + "".join(f"<th>{esc(h)}</th>" for h in header) + "</tr>")
        for m, entry in methods.items():
            metrics = entry.get("pooled", {}).get("metrics", {})
            cells = [esc(m), str(entry.get("http_method_supported", "fixture"))] + [
                esc("null" if metrics.get(k) is None else str(metrics.get(k))) for k in metric_keys
            ]
            parts.append("<tr><td>" + "</td><td>".join(cells) + "</td></tr>")
            rows.append(cells)
        parts.append("</table>")
    parts.append("<script>document.body.setAttribute('data-browser-gate', 'ok');</script>")
    parts.append("</body></html>")
    return "".join(parts)
