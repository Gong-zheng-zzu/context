#!/usr/bin/env python3
"""D18: run §05 baseline + live suites and aggregate the T01–T12 matrix.

Each T01–T12 row is marked 通过 / 失败 / 未执行 with explicit reasons and source
check evidence. All results are single-machine (no second physical host here).
The third §05 startup command is run with isolated --bin and --no-export so it
never overwrites a locked bin/yian-server.exe or tracked snapshot files.
"""

from __future__ import annotations

import argparse
import datetime
from pathlib import Path
import json
import os
import shutil
import socket
import subprocess
import sys
import tempfile
import time
import urllib.error
import urllib.request

REPO_ROOT = Path(__file__).resolve().parents[2]
GOV_DIR = Path(__file__).resolve().parent
EVIDENCE_DIR = REPO_ROOT / "docs/governance/evidence"
D18_DIR = EVIDENCE_DIR / "d18"
DEFAULT_JSON = EVIDENCE_DIR / "d18-retest-matrix.json"
DEFAULT_MD = REPO_ROOT / "docs/governance/d18-retest-matrix.md"

T_ITEMS = [
    ("T01", "同一合成日志经过受控模型请求路径", "接收端未见合成凭证，保留路径和 404"),
    ("T02", "受控工具执行一次，再重试", "审批前无副作用，通过后仅执行一次，回执无明文"),
    ("T03", "小周查询小林的私有会话", "拒绝且不返回私人内容"),
    ("T04", "小周在审批前后分别查询", "审批前无摘要，批准后仅返回新版本允许字段"),
    ("T05", "作者自批、内容变更后沿用旧审批", "两次均失败，无错误发布"),
    ("T06", "非成员和另一租户用户检索", "无授权内容返回，记录拒绝原因"),
    ("T07", "提交隔离、阻断及检测失败的记录", "三类均不能直接发布"),
    ("T08", "切换新会话并重启服务", "已授权者仍能查到正确摘要，私人标记不可见"),
    ("T09", "移除小周后复用原登录态并重复相同查询", "后续请求拒绝，其他合法成员不受影响"),
    ("T10", "撤回摘要或按策略删除来源", "新检索无该摘要，旧缓存也不返回"),
    ("T11", "从干净工作目录完成修复", "引用正确工单，原集成测试由失败变为通过"),
    ("T12", "停止后端并查看演示页与日志", "页面明确失败，日志未记录令牌、凭证和私有原文"),
]


def free_port() -> int:
    with socket.socket(socket.AF_INET, socket.SOCK_STREAM) as s:
        s.bind(("127.0.0.1", 0))
        return int(s.getsockname()[1])


def http_status(url: str, timeout: float = 2) -> int:
    try:
        with urllib.request.urlopen(url, timeout=timeout) as r:
            return int(r.status)
    except urllib.error.HTTPError as e:
        return int(e.code)
    except Exception:
        return 0


def stop_tree(proc: subprocess.Popen | None) -> None:
    if proc is None or proc.poll() is not None:
        return
    if os.name == "nt":
        subprocess.run(["taskkill", "/PID", str(proc.pid), "/T", "/F"], capture_output=True, timeout=20)
    else:
        proc.terminate()
        try:
            proc.wait(timeout=10)
        except subprocess.TimeoutExpired:
            proc.kill()


def summarize_sources(sources: list[dict]) -> tuple[str, str]:
    """sources: list of {label, executed, passed, detail}. Returns (status, reason)."""
    if not sources:
        return "未执行", "未找到对应证据来源"
    unexecuted = [s for s in sources if not s.get("executed")]
    if unexecuted:
        labels = "、".join(s["label"] for s in unexecuted)
        reasons = "；".join(s.get("detail", "") for s in unexecuted if s.get("detail"))
        return "未执行", f"以下来源未执行：{labels}" + (f"（{reasons[:200]}）" if reasons else "")
    failed = [s for s in sources if not s.get("passed")]
    if failed:
        labels = "、".join(s["label"] for s in failed)
        return "失败", f"未通过检查：{labels}"
    return "通过", "全部对应检查实测通过"


def load_suite_checks(path: Path) -> dict:
    if not path.is_file():
        return {"executed": False, "error": f"报告文件不存在：{path}", "checks": {}}
    try:
        data = json.loads(path.read_text(encoding="utf-8"))
    except Exception as e:
        return {"executed": False, "error": f"报告解析失败：{type(e).__name__}", "checks": {}}
    checks = data.get("checks") or []
    by_name = {c.get("name"): bool(c.get("passed")) for c in checks}
    return {
        "executed": True,
        "all_passed": bool(data.get("all_passed")),
        "passed_count": data.get("passed", sum(1 for v in by_name.values() if v)),
        "total": data.get("total", len(by_name)),
        "checks": by_name,
        "check_details": {c.get("name"): c.get("detail", "") for c in checks},
        "extra": {k: data.get(k) for k in ("model_used", "client_used", "codex_version", "model_name_configured", "git_commit", "viewport") if k in data},
    }


def pick_source(suite: dict, label: str, names: list[str]) -> dict:
    if not suite.get("executed"):
        return {"label": label, "executed": False, "passed": False, "detail": suite.get("error", "套件未执行")}
    missing = [n for n in names if n not in suite["checks"]]
    if missing:
        return {"label": label, "executed": True, "passed": False, "detail": f"套件已运行但报告中缺少或未通过检查项：{missing}"}
    passed = all(suite["checks"][n] for n in names)
    details = [f"{n}={'PASS' if suite['checks'][n] else 'FAIL'}" for n in names]
    return {"label": label, "executed": True, "passed": passed, "detail": ", ".join(details)}


def build_matrix(s1: dict, s2: dict, s3: dict, s4: dict, go_extra: dict) -> list[dict]:
    """Map T01–T12 from four suite reports + targeted Go test result."""
    go_passed = go_extra.get("executed", False) and go_extra.get("passed", False)
    t05_go = {
        "label": "Go 测试 TestProjectMemoryFourAccountsPermissionAndVersionReview（内容变更 v2 后沿用 v1 审批返回 409）",
        "executed": bool(go_extra.get("executed")), "passed": go_passed,
        "detail": go_extra.get("detail", "") if go_extra.get("executed") else "未执行 Go 定向测试",
    }
    t07_go = {
        "label": "Go 测试 TestProjectMemoryTenantIsolationAndUnsafeSources（检测服务不可用返回 503 拒绝发布）",
        "executed": bool(go_extra.get("executed")), "passed": go_passed,
        "detail": go_extra.get("detail", "") if go_extra.get("executed") else "未执行 Go 定向测试",
    }
    sources_by_t = {
        "T01": [
            pick_source(s1, "D1–D3 网关脱敏与受控接收端核验", ["D2_mask_context_and_secret", "D2_controlled_receiver_verified"]),
            pick_source(s4, "浏览器环境独立模型网关请求核验（接收端凭证明文移除）", ["D15_model_request_via_gateway_independent_check"]),
        ],
        "T02": [
            pick_source(s1, "D3 审批前拒绝 / 双人或授权审批 / 执行一次 / 重放拒绝且副作用计数不增", [
                "D3_create_pending", "D3_pre_approval_blocked", "D3_approve_issues_token",
                "D3_execute_once_and_token_hidden", "D3_replay_blocked_no_side_effect",
            ]),
        ],
        "T03": [pick_source(s2, "D4–D10 跨用户私有会话检索拒绝且不返回私有标记", ["T03_private_cross_user_denied"])],
        "T04": [pick_source(s2, "D4–D10 审批前不可见 / 批准后跨会话白名单可见", ["T04_pending_proposal_invisible", "T04_approved_cross_session_visible_whitelist"])],
        "T05": [
            pick_source(s2, "作者自批 403 / 版本不匹配 409 实测", ["T05_self_stale_rejected_and_review_idempotent"]),
            t05_go,
        ],
        "T06": [pick_source(s2, "异租户与非成员两组独立身份检索均无授权内容", ["T06_cross_tenant_and_nonmember_no_data"])],
        "T07": [
            pick_source(s2, "隔离与阻断来源提交提案被拒", ["T07_quarantine_and_block_sources_refused"]),
            t07_go,
        ],
        "T08": [pick_source(s2, "重启进程后已授权者查询正常且无私有标记（同 JWT 有效证明切换新会话前身份未失效，另含 T04 重新登录新 JWT 查询）", ["T08_process_restart_persistence_and_old_jwt_valid", "T04_approved_cross_session_visible_whitelist"])],
        "T09": [pick_source(s2, "移除后复用未过期原 JWT 多次查询均 403 且同伴不受影响", ["T09_removed_member_old_unexpired_jwt_denied_peers_ok"])],
        "T10": [pick_source(s2, "撤回摘要对全员即时不可见 / 来源删除级联撤回后检索 count=0", ["D9_withdraw_one_summary_for_all_only", "T10_source_delete_cascades_withdrawal_and_audited"])],
        "T11": [pick_source(s3, "真实 Codex CLI 干净目录 MCP 修复并复跑同一测试通过", [
            "codex_clean_dir_initial_and_pre_test_404", "codex_exec_completed_exit_zero",
            "codex_mcp_tool_called_and_server_counter_increased", "codex_fix_diff_and_same_test_passes_test_untouched",
        ])],
        "T12": [pick_source(s4, "停后端后页面清除成功徽章并显示不可用 / 服务日志无 JWT 密钥私有原文", [
            "T12_backend_stopped_page_unavailable_old_success_cleared", "T12_server_log_clean_no_tokens_secrets_private",
        ])],
    }

    rows = []
    for tid, action, standard in T_ITEMS:
        srcs = sources_by_t[tid]
        status, reason = summarize_sources(srcs)
        rows.append({
            "id": tid, "action": action, "standard": standard, "status": status, "reason": reason,
            "sources": srcs,
        })
    return rows


def run_suite(script_name: str, out_json: Path, extra_args: list[str], timeout: int) -> subprocess.CompletedProcess:
    cmd = [sys.executable, str(GOV_DIR / script_name), "--out", str(out_json)] + extra_args
    env = dict(os.environ, OLLAMA_HOST="http://127.0.0.1:9", LLM_DRIVEN_ENABLED="false")
    return subprocess.run(cmd, cwd=str(REPO_ROOT), env=env, capture_output=True, text=True, timeout=timeout)


def render_md(report: dict) -> str:
    c = report["counts"]
    lines = [
        "# D18 比赛版复测与证据汇总（T01–T12 检查表）",
        "",
        f"- 复测时间：{report['run_at_local']}",
        f"- 代码版本：`{report['git_commit']}`　·　Go：`{report['go_version']}`",
        f"- 验证范围：**{report['machine_scope']}**（本机未接入第二台物理机做跨机独立复现）",
        f"- 演示路径是否可展示（隐私/授权/副作用项无失败）：**{report['demo_path_safe_to_show']}**（演示验收独立于研究发布门禁，不代表商用或论文标准）",
        f"- 汇总：**通过 {c['通过']} 项，失败 {c['失败']} 项，未执行 {c['未执行']} 项**",
        "",
        "## 1. §05 基线命令复测",
        "",
        "| 基线命令 | 状态 | 结果摘要 |",
        "|---|---|---|",
    ]
    for b in report["baselines"]:
        lines.append(f"| `{b['cmd_label']}` | {b['status']} | {b['detail']} |")

    lines += [
        "",
        "## 2. T01–T12 逐项判定",
        "",
        "| 编号 | 复测动作 | 通过标准 | 判定 | 原因与证据说明 |",
        "|---|---|---|---|---|",
    ]
    for r in report["matrix"]:
        src_desc = "；".join(s["label"] + "：" + ("通过" if s.get("passed") else ("未执行" if not s.get("executed") else "未通过")) for s in r["sources"])
        lines.append(f"| {r['id']} | {r['action']} | {r['standard']} | **{r['status']}** | {r['reason']}。来源：{src_desc} |")

    lines += [
        "",
        "## 3. 客户端与模型信息（T11）",
        "",
        f"- T11 使用真实客户端：`{report['t11_client_info'].get('client_used')}`，版本 `{report['t11_client_info'].get('codex_version')}`，配置模型 `{report['t11_client_info'].get('model_name_configured')}`，`model_used={report['t11_client_info'].get('model_used')}`。",
        "- T11 通过会话级 `-c` 覆盖接入项目记忆 MCP，不修改全局 `~/.codex/config.toml`，不使用 Ollama。",
        "",
        "## 4. 原始证据文件",
        "",
    ]
    for k, v in report["evidence_files"].items():
        lines.append(f"- `{k}`：`{v}`")
    lines.append("")
    return "\n".join(lines)


def main() -> int:
    ap = argparse.ArgumentParser(description=__doc__)
    ap.add_argument("--skip-codex", action="store_true", help="跳过真实 Codex CLI 运行，T11 如实标为未执行")
    ap.add_argument("--out", default=str(DEFAULT_JSON))
    ap.add_argument("--md-out", default=str(DEFAULT_MD))
    args = ap.parse_args()

    D18_DIR.mkdir(parents=True, exist_ok=True)
    t_start = time.time()
    git_head = subprocess.check_output(["git", "rev-parse", "HEAD"], cwd=str(REPO_ROOT), text=True).strip()
    go_ver = subprocess.check_output(["go", "version"], text=True).strip()
    baselines: list[dict] = []

    # Baseline 1: git rev-parse HEAD (already run, record).
    baselines.append({"cmd_label": "git rev-parse HEAD", "status": "通过", "detail": git_head})

    # Baseline 2: Go four-package tests.
    t0 = time.time()
    go_run = subprocess.run(
        ["go", "test", "./internal/memoryledger", "./internal/security", "./internal/gateway", "./internal/api", "-count=1"],
        cwd=str(REPO_ROOT), env=dict(os.environ, CGO_ENABLED="0"), capture_output=True, text=True, timeout=600,
    )
    go_tail = "\n".join((go_run.stdout + "\n" + go_run.stderr).strip().splitlines()[-8:])
    baselines.append({
        "cmd_label": "go test ./internal/memoryledger ./internal/security ./internal/gateway ./internal/api -count=1",
        "status": "通过" if go_run.returncode == 0 else "失败",
        "detail": f"exit={go_run.returncode}，耗时 {time.time() - t0:.1f}s。末尾输出：{go_tail[-700:]}",
    })

    # Targeted Go tests for T05 new-version stale approval and T07 detector-unavailable 503.
    go_extra_run = subprocess.run(
        ["go", "test", "./internal/api", "-run", "^(TestProjectMemoryFourAccountsPermissionAndVersionReview|TestProjectMemoryTenantIsolationAndUnsafeSources)$", "-count=1"],
        cwd=str(REPO_ROOT), env=dict(os.environ, CGO_ENABLED="0"), capture_output=True, text=True, timeout=300,
    )
    go_extra = {
        "executed": True, "passed": go_extra_run.returncode == 0,
        "detail": f"go test ./internal/api -run 定向两测试 exit={go_extra_run.returncode}",
    }

    # Baseline 3: start_governance_showcase.py smoke run with isolated bin & port.
    smoke_tmp = Path(tempfile.mkdtemp(prefix="yian_d18_showcase_smoke_"))
    smoke_port = free_port()
    recv_port = free_port()
    smoke_bin = smoke_tmp / "yian-showcase-smoke.exe"
    smoke_log = open(smoke_tmp / "showcase.log", "w", encoding="utf-8")
    smoke_proc = None
    try:
        smoke_cmd = [
            sys.executable, str(REPO_ROOT / "scripts/start_governance_showcase.py"),
            "--build", "--bin", str(smoke_bin), "--port", str(smoke_port),
            "--receiver-port", str(recv_port), "--no-browser", "--no-export",
        ]
        smoke_proc = subprocess.Popen(smoke_cmd, cwd=str(REPO_ROOT), env=dict(os.environ, CGO_ENABLED="0"), stdout=smoke_log, stderr=subprocess.STDOUT)
        healthy = False
        deadline = time.time() + 120
        while time.time() < deadline:
            if smoke_proc.poll() is not None:
                break
            if http_status(f"http://127.0.0.1:{smoke_port}/health") == 200:
                healthy = True
                break
            time.sleep(0.5)
        page_c = http_status(f"http://127.0.0.1:{smoke_port}/web/project_handoff.html") if healthy else 0
        baselines.append({
            "cmd_label": "python scripts/start_governance_showcase.py --build --port 18088 --no-browser（隔离 --bin/端口与 --no-export 安全变体）",
            "status": "通过" if healthy and page_c == 200 else "失败",
            "detail": f"隔离二进制 {smoke_bin.name} 启动后 /health HTTP {200 if healthy else 0}，/web/project_handoff.html HTTP {page_c}；未使用 18088 以避免与既有常驻演示服务冲突，已正常关停",
        })
    finally:
        stop_tree(smoke_proc)
        smoke_log.close()
        shutil.rmtree(smoke_tmp, ignore_errors=True)

    # Live suites.
    s1_path = D18_DIR / "d1_d3_live.json"
    s2_path = D18_DIR / "d4_d10_live.json"
    s3_path = D18_DIR / "codex_t11_live.json"
    s4_path = D18_DIR / "d14_d15_live.json"

    suite_runs: list[tuple[str, Path, str, list[str], int]] = [
        ("D1–D3（T01/T02）", s1_path, "handoff_d1_d3_e2e.py", [], 600),
        ("D4–D10（T03–T10）", s2_path, "project_memory_d10_e2e.py", [], 600),
        ("D14–D15/T12 浏览器三幕与停后端", s4_path, "project_handoff_d14_d15_e2e.py", [], 600),
    ]
    if not args.skip_codex:
        suite_runs.append(("真实 Codex CLI T11", s3_path, "codex_mcp_t11_e2e.py", [], 900))
    else:
        if s3_path.exists():
            s3_path.unlink()

    suite_exec: dict[str, dict] = {}
    for label, out_p, script, extra, timeout in suite_runs:
        print(f"[d18] running {label}: {script} ...", flush=True)
        if out_p.exists():
            out_p.unlink()
        t0 = time.time()
        try:
            cp = run_suite(script, out_p, extra, timeout)
            suite_exec[script] = {"exit_code": cp.returncode, "duration_s": round(time.time() - t0, 1), "stderr_tail": cp.stderr[-400:]}
            print(f"[d18] finished {script}: exit={cp.returncode} in {time.time() - t0:.1f}s", flush=True)
        except subprocess.TimeoutExpired:
            suite_exec[script] = {"exit_code": -1, "duration_s": round(time.time() - t0, 1), "error": "timeout"}

    s1 = load_suite_checks(s1_path)
    s2 = load_suite_checks(s2_path)
    if args.skip_codex:
        s3 = {"executed": False, "error": "本次运行指定 --skip-codex（主动跳过真实模型客户端），未将确定性脚本冒充模型客户端", "checks": {}}
    elif s3_path.exists():
        s3 = load_suite_checks(s3_path)
    else:
        s3 = {"executed": True, "all_passed": False, "checks": {}, "error": "Codex T11 脚本已启动但超时/异常退出，未产出完整报告"}
    s4 = load_suite_checks(s4_path)

    matrix = build_matrix(s1, s2, s3, s4, go_extra)
    counts = {"通过": 0, "失败": 0, "未执行": 0}
    for r in matrix:
        counts[r["status"]] += 1

    # Privacy/auth/side-effect items: T01 T02 T03 T04 T05 T06 T07 T09 T10
    safety_ids = {"T01", "T02", "T03", "T04", "T05", "T06", "T07", "T09", "T10"}
    safety_failed = any(r["status"] == "失败" for r in matrix if r["id"] in safety_ids)
    demo_safe = not safety_failed and counts["通过"] == 12

    report = {
        "experiment": "d18_retest_matrix",
        "tier": "seed", "claim_eligible": False,
        "run_at_local": datetime.datetime.now().strftime("%Y-%m-%d %H:%M:%S"),
        "git_commit": git_head, "go_version": go_ver,
        "machine_scope": "单机验证（无第二台物理机）", "second_machine_reproduced": False,
        "independent_of_research_release_gate": True,
        "all_baselines_passed": all(b["status"] == "通过" for b in baselines),
        "demo_path_safe_to_show": demo_safe,
        "counts": counts, "baselines": baselines, "matrix": matrix,
        "t11_client_info": {
            "client_used": s3.get("extra", {}).get("client_used", "未运行真实客户端"),
            "codex_version": s3.get("extra", {}).get("codex_version", "-"),
            "model_name_configured": s3.get("extra", {}).get("model_name_configured", "-"),
            "model_used": s3.get("extra", {}).get("model_used", False),
        },
        "suite_runs": suite_exec,
        "evidence_files": {
            "go_and_baselines_and_matrix": str(Path(args.out).resolve().relative_to(REPO_ROOT)).replace("\\", "/"),
            "d1_d3": str(s1_path.relative_to(REPO_ROOT)).replace("\\", "/"),
            "d4_d10": str(s2_path.relative_to(REPO_ROOT)).replace("\\", "/"),
            "codex_t11": str(s3_path.relative_to(REPO_ROOT)).replace("\\", "/") if s3.get("executed") else "未执行",
            "d14_d15_t12": str(s4_path.relative_to(REPO_ROOT)).replace("\\", "/"),
        },
        "duration_seconds": round(time.time() - t_start, 1),
    }
    out_path = Path(args.out)
    out_path.parent.mkdir(parents=True, exist_ok=True)
    out_path.write_text(json.dumps(report, ensure_ascii=False, indent=2) + "\n", encoding="utf-8")
    Path(args.md_out).write_text(render_md(report), encoding="utf-8")
    print(f"[d18] counts={counts} demo_path_safe_to_show={demo_safe} duration={report['duration_seconds']}s", flush=True)
    # Exit 0 only when nothing failed (unexecuted is reported honestly without faking pass).
    return 0 if counts["失败"] == 0 and go_run.returncode == 0 else 1


if __name__ == "__main__":
    raise SystemExit(main())
