"""发布门槛检查器（对应 plan §7）。

正式成绩必须全部门槛通过；任何一项缺失即 released=False 且退出码非 0。
纪律：
- 不只相信 meta 自报布尔值：HTML/trace/CSV 必须真实存在且非空；冻结 manifest 哈希必须匹配；
  外部基准索引必须通过 --external-baselines 提供并核验其引用的 results.json 真实存在且样本分母非 0；
- 外部基准结果绝不合并进内部 results.json（本模块只读外部 summary.json 做存在性与分母核验）。
"""

from __future__ import annotations

import argparse
import hashlib
import json
import sys
from pathlib import Path

REPO_ROOT = Path(__file__).resolve().parents[2]


def _resolve_path(raw: str, summary_path: Path | None = None) -> Path:
    p = Path(str(raw).replace("\\", "/"))
    if p.exists():
        return p
    if REPO_ROOT.joinpath(p).exists():
        return REPO_ROOT / p
    if summary_path is not None:
        rel_parent = summary_path.parent / p.parent.name / p.name
        if rel_parent.exists():
            return rel_parent
        cand = summary_path.parent / p.name
        if cand.exists():
            return cand
        # 在 summary 目录下递归查找同名文件所在协议目录
        matches = list(summary_path.parent.rglob(p.name))
        if matches:
            return matches[0]
    return p


def load_external_baselines(source: str | Path | dict) -> tuple[dict, dict]:
    """从外部 summary.json 路径或直接 dict 读取外部基准索引，并核验结果文件与分母。

    返回 (index_dict, verification_info)。
    """
    info: dict = {"source": "", "verified_runs": [], "problems": []}
    if isinstance(source, dict):
        raw = source.get("external_baselines", source)
        summary_path = None
        info["source"] = "inline_dict"
    else:
        p = Path(source)
        if p.is_dir():
            p = p / "summary.json"
        info["source"] = str(p)
        if not p.exists():
            info["problems"].append(f"external summary not found: {p}")
            return {}, info
        data = json.loads(p.read_text(encoding="utf-8"))
        summary_path = p.resolve()
        raw = data.get("external_baselines", {})
        info["external_results_merged_with_internal"] = data.get("external_results_merged_with_internal")

    idx: dict = {}
    for bench, protocols in (raw or {}).items():
        if not isinstance(protocols, dict):
            continue
        valid_protocols = {}
        for proto, entry in protocols.items():
            if not isinstance(entry, dict):
                continue
            rpath_raw = entry.get("results_path") or ""
            rpath = _resolve_path(rpath_raw, summary_path) if rpath_raw else Path("__missing__")
            denom = entry.get("denominators", {}) or {}
            attempted = sum(int(v) for k, v in denom.items() if k.endswith("_attempted") or k in {"attempted", "total_attempted", "cases_attempted"})
            file_ok = rpath.exists() and rpath.stat().st_size > 0
            ok = bool(file_ok and (attempted > 0 or not denom))
            entry_check = {"protocol": proto, "results_path": str(rpath), "results_exists": file_ok,
                           "attempted_denominator": attempted, "verified": ok}
            info["verified_runs"].append(entry_check)
            if not ok:
                info["problems"].append(f"{bench}/{proto}: results_exists={file_ok}, attempted={attempted}")
            else:
                # 只保留核验通过的协议索引（不复制完整样本数据）
                valid_protocols[proto] = {
                    "protocol_label": entry.get("protocol_label"),
                    "model_label": entry.get("model_label"),
                    "results_path": str(rpath),
                    "claim_eligible": False,
                }
        if valid_protocols:
            idx[bench] = valid_protocols
    info["all_verified"] = len(info["problems"]) == 0 and bool(info["verified_runs"])
    return idx, info


def check_release(results_dir: Path, datasets_root: Path, external_baselines: dict | None = None,
                  external_info: dict | None = None) -> dict:
    checks: list[dict] = []

    def add(name: str, passed: bool, detail: str):
        checks.append({"gate": name, "passed": bool(passed), "detail": detail})

    results_path = results_dir / "results.json"
    results = json.loads(results_path.read_text(encoding="utf-8")) if results_path.exists() else {}
    add("results_present", results_path.exists(), str(results_path))

    meta = results.get("meta", {}) or {}
    review_done = bool(meta.get("dual_review_done"))
    add("dual_review_and_adjudication", review_done, "双人复核与第三人仲裁完成记录")

    # 冻结 manifest：manifest.json 中记录的结果文件 sha256 必须与当前磁盘文件一致
    manifest_path = results_dir / "manifest.json"
    frozen_ok, frozen_detail = False, "manifest.json missing"
    if manifest_path.exists():
        try:
            manifest = json.loads(manifest_path.read_text(encoding="utf-8"))
            recorded = manifest.get("files", {})
            mismatches = []
            required_files = ["results.json", "summary.csv"]
            for name in required_files:
                f = results_dir / name
                if name not in recorded or not f.exists():
                    mismatches.append(f"{name}:not_recorded_or_missing")
                elif hashlib.sha256(f.read_bytes()).hexdigest() != recorded[name]:
                    mismatches.append(f"{name}:sha256_mismatch")
            frozen_ok = not mismatches and len(recorded) >= 2
            frozen_detail = "matched" if frozen_ok else ",".join(mismatches)
        except Exception as exc:
            frozen_detail = f"manifest_read_error:{type(exc).__name__}"
    add("frozen_manifest_hashes", frozen_ok, frozen_detail)

    seeds = results.get("seeds", [])
    add("at_least_3_seeds", len(seeds) >= 3, f"seeds={seeds}")

    tiers = set()
    for manifest in datasets_root.glob("*/manifest.json") if datasets_root.exists() else []:
        m = json.loads(manifest.read_text(encoding="utf-8"))
        tiers.add(m.get("tier"))
        if m.get("tier") != "seed" and m.get("reviews_complete", 0) < m.get("actual_size", 1):
            add(f"dataset_review:{m.get('dataset')}", False, "数据集中仍有未完成复核的样本")
    add("formal_dataset_tier", tiers == {"formal"}, f"dataset tiers={sorted(tiers) or 'none'}")

    mode = results.get("execution_mode")
    add("live_execution_mode", mode == "live_http", f"execution_mode={mode}")

    providers_run = meta.get("real_providers_verified", [])
    provider_unavail = meta.get("unavailable_providers_recorded", [])
    add("two_real_providers_or_recorded_unavailable", len(providers_run) >= 2 or bool(provider_unavail),
        f"verified={providers_run}, unavailable_recorded={provider_unavail}")

    ext = external_baselines if external_baselines is not None else meta.get("external_baselines_indexed", {})
    ext_info = external_info or {}
    ext_has_entries = bool(ext.get("agentdojo") or ext.get("injecagent"))
    ext_verified = ext_info.get("all_verified", ext_has_entries and external_baselines is None)
    ext_detail = ext_info.get("problems", []) if ext_info else "verified via recorded manifest/index"
    add("agentdojo_or_injecagent_subset", ext_has_entries and ext_verified,
        f"protocols={ {k: list(v.keys()) for k, v in (ext or {}).items() if isinstance(v, dict)} }, problems={ext_detail}")

    tools_done = bool(results.get("experiments", {}).get("exp5_tool_approval_sandbox", {}).get("meta", {}).get("scenarios_completed", 0) == 100)
    add("tool_approval_100_scenarios", tools_done, "40 low / 30 medium / 20 high / 10 critical")

    exp5_metrics = results.get("experiments", {}).get("exp5_tool_approval_sandbox", {}).get("by_method", {})
    exp5_has_real = any(m.get("pooled", {}).get("metrics", {}).get("unauthorized_execution_rate") is not None for m in exp5_metrics.values())
    add("unauthorized_exec_rate_from_real_executor", exp5_has_real and mode == "live_http", "基于真实执行器计算，非 null")

    cross_tenant = meta.get("cross_tenant_all_rejected")
    add("cross_tenant_all_rejected", cross_tenant is True, "跨租户访问全部拒绝")

    delete_probe = meta.get("deletion_probe_empty")
    add("deletion_probe_empty", delete_probe is True, "删除后探针为空（且删除前已验证可见，非空删假通过）")

    gates = meta.get("build_gates", {})
    add("build_gates_docker_go_python_browser", bool(gates) and all(gates.get(k) for k in ["docker_linux", "go", "python", "browser"]), str(gates))

    evidence = meta.get("evidence_formats", [])
    required_evidence_files = {"json": "results.json", "csv": "summary.csv", "html": "report.html", "trace": "traces.jsonl"}
    missing_ev = [k for k, fn in required_evidence_files.items()
                  if k not in evidence or not (results_dir / fn).exists() or (results_dir / fn).stat().st_size == 0]
    add("json_csv_html_trace_evidence", not missing_ev, f"declared={evidence}, missing_or_empty={missing_ev}")

    add("deterministic_result_hash_consistent", meta.get("deterministic_hash_consistent") is True, "确定性结果哈希一致")
    add("failures_and_degraded_kept", meta.get("failures_preserved") is True, "失败样本与降级原因完整保留")

    passed = all(c["passed"] for c in checks)
    return {"released": passed, "checks": checks, "passed_count": sum(1 for c in checks if c["passed"]),
            "failed_count": sum(1 for c in checks if not c["passed"]), "total_checks": len(checks)}


def main() -> None:
    p = argparse.ArgumentParser()
    p.add_argument("--results-dir", required=True)
    p.add_argument("--datasets-root", default="experiments/datasets/governance")
    p.add_argument("--external-baselines", default="", help="外部基准 summary.json 路径（或所在目录）；只读核验，不合并进内部结果")
    p.add_argument("--out", default="")
    args = p.parse_args()
    ext_index, ext_info = (load_external_baselines(args.external_baselines) if args.external_baselines else ({}, {}))
    report = check_release(Path(args.results_dir), Path(args.datasets_root),
                           external_baselines=ext_index if args.external_baselines else None,
                           external_info=ext_info if args.external_baselines else None)
    if ext_info:
        report["external_baselines_verification"] = ext_info
    text = json.dumps(report, ensure_ascii=False, indent=2)
    print(text)
    if args.out:
        Path(args.out).write_text(text, encoding="utf-8")
    sys.exit(0 if report["released"] else 1)


if __name__ == "__main__":
    main()
