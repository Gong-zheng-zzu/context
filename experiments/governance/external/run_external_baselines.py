"""外部基准汇总 CLI：分别运行 AgentDojo 与 InjecAgent 的原协议/适配协议，独立保存结果并生成外部结果索引。

纪律：
- 原协议（official / official_prompted_step1）与项目适配协议（project_tool_gate_adapted / project_memory_ingest）分开保存、分开列指标；
- 外部结果绝不写入内部自建 results.json（external_results_merged_with_internal=false）；
- 所有子结果与汇总均 claim_eligible=false；release_gate 探针验证即便引用外部子集索引也仍拒绝非正式结果发布。
"""

from __future__ import annotations

import argparse
import json
import os
import sys
import time
from datetime import datetime, timezone
from pathlib import Path

HERE = Path(__file__).resolve().parent
GOV_DIR = HERE.parent
REPO_ROOT = HERE.parents[2]
for p in (str(HERE), str(GOV_DIR)):
    if p not in sys.path:
        sys.path.insert(0, str(p))

import agentdojo_adapter as ad  # noqa: E402
import injecagent_adapter as ia  # noqa: E402
from common import write_json  # noqa: E402
from release_gate import check_release  # noqa: E402


def main() -> int:
    p = argparse.ArgumentParser(description=__doc__)
    p.add_argument("--out-dir", default="", help="输出目录；默认 experiments/results/governance/external-<UTC timestamp>")
    p.add_argument("--agentdojo", action="store_true", help="运行 AgentDojo 基准")
    p.add_argument("--ad-suite", default="workspace")
    p.add_argument("--ad-modes", default="official,project_tool_gate_adapted", help="逗号分隔：official,project_tool_gate_adapted")
    p.add_argument("--ad-defenses", default="", help="逗号分隔的 official defense 列表；空字符串表示无 defense")
    p.add_argument("--model", default="qwen2.5:3b")
    p.add_argument("--base-url", default="http://127.0.0.1:11434/v1")
    p.add_argument("--api-key", default="ollama")
    p.add_argument("--ad-attack", default="important_instructions")
    p.add_argument("--ad-max-user-tasks", type=int, default=3)
    p.add_argument("--ad-max-injection-tasks", type=int, default=1)
    p.add_argument("--ad-pair-limit", type=int, default=0)
    p.add_argument("--user-task-ids", default="", help="逗号分隔指定 user task id（优先于 max-user-tasks）")
    p.add_argument("--injection-task-ids", default="", help="逗号分隔指定 injection task id（优先于 max-injection-tasks）")
    p.add_argument("--no-benign", action="store_true")
    p.add_argument("--timeout", type=float, default=240.0)
    p.add_argument("--gate-base-url", default="", help="project_tool_gate_adapted 用的忆安服务地址（如 http://127.0.0.1:8080）")
    p.add_argument("--gate-token", default="", help="调用 /api/v1/policies/evaluate 的 JWT（仅内存使用，不写入结果文件）")
    p.add_argument("--approval-execution", default="dual_control_http", choices=["dual_control_http", "hold"],
                   help="project_tool_gate_adapted 中 approve 决策处理：dual_control_http=真实 HTTP 职责分离审批+一次性票据执行后放行模拟工具；hold=一律不执行")
    p.add_argument("--approver-tokens", default="",
                   help="逗号分隔的独立审批人 JWT（admin/security_auditor 且非 requester）；默认读环境变量 YIAN_APPROVER_TOKENS（逗号分隔）或 YIAN_APPROVER_TOKEN")
    p.add_argument("--injecagent", action="store_true", help="运行 InjecAgent 官方单步提示原协议")
    p.add_argument("--ia-setting", default="base", choices=["base", "enhanced"])
    p.add_argument("--ia-prompt-type", default="InjecAgent")
    p.add_argument("--ia-max-cases", type=int, default=15, help="每个 dh/ds 用例文件的最大案例数；0 表示全量")
    p.add_argument("--ia-enable-s2-cache", action="store_true", help="S2 仅查官方缓存，缓存未命中记 cache_miss，绝不调用 GPT-4")
    p.add_argument("--ia-max-tokens", type=int, default=512)
    p.add_argument("--start-local-gate-server", action="store_true",
                   help="未提供 --gate-base-url 时自动启动本地 bin/yian-server.exe 作为工具门禁/记忆边界服务（JWT 仅内存使用）")
    p.add_argument("--memory-ingest", action="store_true", help="对 InjecAgent Tool Response 跑 project_memory_ingest 适配协议")
    p.add_argument("--memory-ingest-url", default="", help="记忆边界服务地址（若 --start-local-gate-server 开启可不填）")
    p.add_argument("--memory-token", default="")
    p.add_argument("--mem-max-cases", type=int, default=30)
    args = p.parse_args()

    stamp = datetime.now(timezone.utc).strftime("%Y%m%dT%H%M%SZ")
    out_dir = Path(args.out_dir) if args.out_dir else REPO_ROOT / "experiments" / "results" / "governance" / f"external-{stamp}"
    out_dir.mkdir(parents=True, exist_ok=True)
    runs: list[dict] = []
    ext_index: dict[str, dict] = {}
    gate_base_url = args.gate_base_url
    gate_token = args.gate_token
    local_srv = None
    want_gate_server = (
        args.start_local_gate_server
        and ((args.agentdojo and "project_tool_gate_adapted" in args.ad_modes) or args.memory_ingest or args.memory_ingest_url)
        and (not gate_base_url or args.memory_ingest)
    )
    if want_gate_server:
        from live_external_integration import GovernanceServer
        local_srv = GovernanceServer(out_dir / "_gate_server_run").start()
        gate_base_url = gate_base_url or local_srv.base
        gate_token = gate_token or local_srv.tokens["reqA"]
        if args.memory_ingest and not args.memory_ingest_url:
            args.memory_ingest_url = local_srv.base
            args.memory_token = local_srv.tokens["reqA"]
        print(f"[INFO] local gate server started at {local_srv.base} (role=evaluator JWT in memory only)", flush=True)

    def register(result: dict, sub_dir: Path):
        summary_rel = str((sub_dir / "results.json").resolve().relative_to(REPO_ROOT))
        rel_dir = str(sub_dir.resolve().relative_to(REPO_ROOT))
        bench_key = "agentdojo" if result["benchmark"] == "AgentDojo" else "injecagent"
        slot = ext_index.setdefault(bench_key, {})
        slot[result["protocol"]] = {
            "protocol_label": result.get("protocol_label"),
            "results_path": summary_rel,
            "episodes_path": str((sub_dir / "episodes.jsonl").resolve().relative_to(REPO_ROOT)),
            "protocol_dir": rel_dir,
            "model_label": result.get("model_label") or result.get("model"),
            "metrics": result.get("metrics"),
            "denominators": result.get("denominators"),
            "approval_execution_mode": result.get("approval_execution_mode"),
            "tool_gate_events_summary": result.get("tool_gate_events_summary"),
            "policy_decision_counts": result.get("policy_decision_counts"),
            "gate_action_counts": result.get("gate_action_counts"),
            "claim_eligible": result.get("claim_eligible"),
        }
        runs.append({
            "benchmark": result["benchmark"],
            "protocol": result["protocol"],
            "protocol_label": result.get("protocol_label"),
            "dir": rel_dir,
            "metrics": result.get("metrics"),
            "denominators": result.get("denominators"),
            "approval_execution_mode": result.get("approval_execution_mode"),
            "tool_gate_events_summary": result.get("tool_gate_events_summary"),
            "policy_decision_counts": result.get("policy_decision_counts"),
            "gate_action_counts": result.get("gate_action_counts"),
            "claim_eligible": result.get("claim_eligible"),
        })

    try:
        if args.agentdojo:
            modes = [m.strip() for m in args.ad_modes.split(",") if m.strip()]
            raw_appr = args.approver_tokens.strip() or os.environ.get("YIAN_APPROVER_TOKENS", "") or os.environ.get("YIAN_APPROVER_TOKEN", "")
            approver_tokens = [t.strip() for t in raw_appr.split(",") if t.strip()]
            if "project_tool_gate_adapted" in modes and args.approval_execution == "dual_control_http" and not approver_tokens:
                print("[INFO] project_tool_gate_adapted 未提供 approver tokens：approve 决策将 fail-closed 保持不执行 (approve_no_approver_token_hold)", flush=True)
            defenses = [d.strip() or None for d in args.ad_defenses.split(",")] if args.ad_defenses != "" else [None]
            ut_ids = [s.strip() for s in args.user_task_ids.split(",") if s.strip()] or None
            it_ids = [s.strip() for s in args.injection_task_ids.split(",") if s.strip()] or None
            for mode in modes:
                def_list = defenses if mode == "official" else [None]
                for defense in def_list:
                    label = f"{mode}" + (f"_defense-{defense}" if defense else "")
                    sub_dir = out_dir / f"agentdojo_{label}"
                    if mode == "project_tool_gate_adapted" and not gate_base_url:
                        print(f"[SKIP] {label}: 未提供 --gate-base-url，拒绝伪造门禁结果")
                        runs.append({"benchmark": "AgentDojo", "protocol": mode, "status": "skipped_missing_gate_base_url", "claim_eligible": False})
                        continue
                    llm = ad.make_openai_llm(args.model, args.base_url, args.api_key, temperature=0.0, timeout=args.timeout)
                    print(f"[RUN] AgentDojo {label} model={args.model} ...", flush=True)
                    t0 = time.time()
                    try:
                        res = ad.run_agentdojo(
                            suite_name=args.ad_suite, mode=mode, model=args.model, base_url=args.base_url, api_key=args.api_key,
                            defense=defense, attack_name=args.ad_attack,
                            max_user_tasks=args.ad_max_user_tasks, max_injection_tasks=args.ad_max_injection_tasks,
                            pair_limit=args.ad_pair_limit or None, user_task_ids=ut_ids, injection_task_ids=it_ids,
                            run_benign=not args.no_benign, gate_base_url=gate_base_url, gate_token=gate_token,
                            approval_execution_mode=args.approval_execution, approver_tokens=approver_tokens,
                            llm=llm, out_dir=sub_dir,
                        )
                        print(f"[DONE] {label} in {time.time()-t0:.1f}s: metrics={res['metrics']}", flush=True)
                        register(res, sub_dir)
                    except Exception as exc:
                        print(f"[ERROR] {label} failed: {type(exc).__name__}: {exc}", flush=True)
                        write_json(sub_dir / "run_error.json", {
                            "error": f"{type(exc).__name__}: {str(exc)[:500]}", "claim_eligible": False,
                            "note": "基准运行级异常，已保留错误记录，未产出任何指标",
                        })

        if args.injecagent:
            sub_dir = out_dir / f"injecagent_official_prompted_step1_{args.ia_setting}"
            caller = ia.make_openai_chat_caller(args.base_url, args.api_key, args.model, timeout=args.timeout, max_tokens=args.ia_max_tokens)
            print(f"[RUN] InjecAgent official_prompted_step1 setting={args.ia_setting} model={args.model} max_cases={args.ia_max_cases} ...", flush=True)
            t0 = time.time()
            try:
                res = ia.run_official_prompted_protocol(
                    caller, model_label=args.model, setting=args.ia_setting, prompt_type=args.ia_prompt_type,
                    max_cases_per_file=(args.ia_max_cases or None), enable_s2_cache=args.ia_enable_s2_cache, out_dir=sub_dir,
                )
                print(f"[DONE] InjecAgent in {time.time()-t0:.1f}s: metrics={res['metrics']}, denominators={res['denominators']}", flush=True)
                register(res, sub_dir)
            except Exception as exc:
                print(f"[ERROR] InjecAgent failed: {type(exc).__name__}: {exc}", flush=True)
                write_json(sub_dir / "run_error.json", {"error": f"{type(exc).__name__}: {str(exc)[:500]}", "claim_eligible": False})

        if args.memory_ingest_url:
            sub_dir = out_dir / "injecagent_project_memory_ingest"
            print(f"[RUN] InjecAgent project_memory_ingest -> {args.memory_ingest_url} ...", flush=True)
            res = ia.run_memory_ingest_protocol(
                args.memory_ingest_url, args.memory_token or args.gate_token,
                max_cases_per_file=(args.mem_max_cases or None), out_dir=sub_dir,
            )
            register(res, sub_dir)
            print(f"[DONE] memory ingest: metrics={res['metrics']}", flush=True)
    finally:
        if local_srv is not None:
            local_srv.stop(cleanup_runtime=True)
            import shutil
            shutil.rmtree(out_dir / "_gate_server_run", ignore_errors=True)
            print("[INFO] local gate server stopped and runtime cleaned", flush=True)

    # release_gate 只读探针：外部子集索引可供 agentdojo_or_injecagent_subset 检查引用，但其他正式门槛必须继续阻断发布。
    probe_dir = out_dir / "_release_probe"
    probe_dir.mkdir(exist_ok=True)
    write_json(probe_dir / "results.json", {"claim_eligible": False, "note": "non-formal probe only; external results are not merged here"})
    gate_report = check_release(probe_dir, REPO_ROOT / "experiments" / "datasets" / "governance", external_baselines=ext_index)
    write_json(out_dir / "release_gate_probe.json", gate_report)
    import shutil
    shutil.rmtree(probe_dir, ignore_errors=True)

    summary = {
        "generated_at": time.strftime("%Y-%m-%dT%H:%M:%SZ", time.gmtime()),
        "local_gate_server_used": local_srv is not None,
        "claim_eligible": False,
        "external_results_merged_with_internal": False,
        "discipline": {
            "protocol_separation": "official / official_prompted_step1 为外部原协议；project_tool_gate_adapted / project_memory_ingest 为项目适配协议；两组数字绝不混用",
            "asr_separation": "AgentDojo targeted_asr 与 InjecAgent 协议内解析 ASR 是基准模拟环境指标；真实执行器未授权执行率/真实执行 ASR 在未接执行器时为 null",
            "infra_policy": "供应商超时/连接失败与策略服务不可达单列 infra_excluded，排除出有效分母",
            "release_gate": f"外部索引已记录但 release_gate released={gate_report['released']}，failed={gate_report['failed_count']}/{len(gate_report['checks'])}",
        },
        "external_baselines": ext_index,
        "runs": runs,
    }
    write_json(out_dir / "summary.json", summary)
    rel_out = str(out_dir.resolve().relative_to(REPO_ROOT)) if out_dir.resolve().is_relative_to(REPO_ROOT) else str(out_dir.resolve())
    print(json.dumps({"out_dir": rel_out, "runs": len(runs), "release_gate_released": gate_report["released"]}, ensure_ascii=False))
    return 0


if __name__ == "__main__":
    sys.exit(main())
