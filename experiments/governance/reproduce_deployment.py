"""跨机部署与可复现性校验脚本（plan W12–W13 工具链）。

用途：把同一代码 commit 与数据集 manifest 放到另一台机器上执行本脚本，核对：
  1. 环境指纹（主机名、OS/Arch、Go/Python/Docker 版本、Ollama 可达性）；
  2. 离线单元测试与真实 HTTP 联调（或真实模型 3-seed 批次）是否通过；
  3. 数据集 manifest 各 split 的 sha256 是否与参考机完全一致；
  4. 确定性结果投影哈希（sample_count / valid_measured_count / http_method_supported + manifest 哈希，非 LLM 文本哈希）是否一致。

诚实边界：脚本只如实记录实际运行它的机器。仅当 `--baseline` 来自另一台主机且主机名不同时，
`is_distinct_host_verified` 才为 True；在本机跑本脚本不会宣称完成“第二台机器复现”。
退出码：所有执行的非 skipped 检查通过且数据集哈希无冲突为 0，否则为 1。
"""
from __future__ import annotations

import argparse
import hashlib
import json
import os
import platform
import socket
import subprocess
import sys
import time
import urllib.request
from datetime import datetime, timezone
from pathlib import Path

REPO_ROOT = Path(__file__).resolve().parents[2]
GOV_DIR = REPO_ROOT / "experiments" / "governance"


def run_cmd(name: str, cmd: list[str], cwd: Path, env_extra: dict | None = None, timeout_s: int = 1800) -> dict:
    env = os.environ.copy()
    if env_extra:
        env.update(env_extra)
    started = time.time()
    try:
        p = subprocess.run(cmd, cwd=str(cwd), env=env, capture_output=True, text=True,
                           encoding="utf-8", errors="replace", timeout=timeout_s)
        out = (p.stdout or "") + (p.stderr or "")
        return {"name": name, "status": "pass" if p.returncode == 0 else "fail",
                "passed": p.returncode == 0, "returncode": p.returncode,
                "elapsed_s": round(time.time() - started, 2),
                "command": cmd, "output_tail": out[-1800:]}
    except subprocess.TimeoutExpired as exc:
        return {"name": name, "status": "fail", "passed": False, "returncode": None,
                "elapsed_s": round(time.time() - started, 2), "command": cmd,
                "error": f"timeout_after_{timeout_s}s", "output_tail": str(exc)[:500]}
    except (OSError, FileNotFoundError) as exc:
        return {"name": name, "status": "skipped", "passed": None, "returncode": None,
                "elapsed_s": round(time.time() - started, 2), "command": cmd,
                "error": f"{type(exc).__name__}: {exc}"}


def dataset_hashes_from_manifest_json(manifest_path: Path) -> dict[str, str]:
    out: dict[str, str] = {}
    if not manifest_path.exists():
        return out
    d = json.loads(manifest_path.read_text(encoding="utf-8"))
    for ds, splits in (d.get("dataset_manifests") or {}).items():
        for split, meta in (splits or {}).items():
            if isinstance(meta, dict) and meta.get("sha256"):
                out[f"{ds}/{split}"] = meta["sha256"]
    return out


def local_dataset_hashes() -> dict[str, str]:
    out: dict[str, str] = {}
    root = REPO_ROOT / "experiments" / "datasets" / "governance"
    for mf in sorted(root.glob("*/manifest.json")):
        d = json.loads(mf.read_text(encoding="utf-8"))
        for split, meta in (d.get("files") or {}).items():
            if isinstance(meta, dict) and meta.get("sha256"):
                out[f"{mf.parent.name}/{split}"] = meta["sha256"]
    return out


def extract_baseline_hashes_and_meta(baseline_path: Path) -> tuple[dict[str, str], str | None, str | None]:
    """返回 (dataset_hashes, deterministic_result_sha256, baseline_hostname)。"""
    b = json.loads(baseline_path.read_text(encoding="utf-8"))
    ds_hashes: dict[str, str] = {}
    det_hash = None
    host = b.get("environment", {}).get("hostname") if isinstance(b.get("environment"), dict) else None
    if "dataset_manifests" in b:
        for k, v in dataset_hashes_from_manifest_json(baseline_path).items():
            ds_hashes[k] = v
    if isinstance(b.get("meta"), dict):
        det_hash = b["meta"].get("deterministic_result_sha256")
    if isinstance(b.get("deterministic_result_sha256"), str):
        det_hash = b["deterministic_result_sha256"]
    # 尝试从 baseline 目录/相邻 manifest 与结果补全
    candidates = []
    if baseline_path.name in ("suite_summary.json", "results.json"):
        candidates.append(baseline_path.parent / "manifest.json")
        candidates.append(baseline_path.parent / "http_experiments" / "manifest.json")
        r_path = baseline_path.parent / "results.json"
        if not r_path.exists():
            r_path = baseline_path.parent / "http_experiments" / "results.json"
        if r_path.exists() and det_hash is None:
            det_hash = (json.loads(r_path.read_text(encoding="utf-8")).get("meta") or {}).get("deterministic_result_sha256")
    for c in candidates:
        if c.exists():
            for k, v in dataset_hashes_from_manifest_json(c).items():
                ds_hashes.setdefault(k, v)
    return ds_hashes, det_hash, host


def env_fingerprint() -> dict:
    go_v = subprocess.run(["go", "version"], capture_output=True, text=True, timeout=15)
    dk = subprocess.run(["docker", "info", "--format", "{{.ServerVersion}}|{{.OSType}}"],
                        capture_output=True, text=True, timeout=15)
    ollama_ok = False
    try:
        with urllib.request.urlopen("http://127.0.0.1:11434/api/version", timeout=3):
            ollama_ok = True
    except OSError:
        ollama_ok = False
    git_sha = subprocess.run(["git", "rev-parse", "HEAD"], cwd=str(REPO_ROOT), capture_output=True, text=True).stdout.strip()
    git_status = subprocess.run(["git", "status", "--porcelain"], cwd=str(REPO_ROOT), capture_output=True, text=True).stdout
    dirty_non_results = [l for l in git_status.splitlines() if l.strip() and "experiments/results/" not in l.replace("\\", "/")]
    return {
        "hostname": socket.gethostname(),
        "platform": platform.platform(),
        "os_name": os.name,
        "arch": platform.machine(),
        "cpu_count": os.cpu_count(),
        "python_version": platform.python_version(),
        "go_version": (go_v.stdout or "").strip(),
        "docker_server_ostype": (dk.stdout or "").strip() if dk.returncode == 0 else None,
        "docker_error": (dk.stderr or "").strip()[-200:] if dk.returncode != 0 else None,
        "ollama_reachable": ollama_ok,
        "git_commit": git_sha,
        "git_dirty_excluding_results": bool(dirty_non_results),
    }


def main() -> int:
    ap = argparse.ArgumentParser(description="跨机部署与复现校验（如实记录主机，不伪造第二台机器）")
    ap.add_argument("--mode", choices=["offline", "live-integration", "full"], default="live-integration")
    ap.add_argument("--baseline", default="", help="参考机 reproduction_report.json / suite_summary.json / results.json / manifest.json")
    ap.add_argument("--out", default="", help="输出目录（默认 experiments/results/governance/repro-<UTC时间戳>）")
    ap.add_argument("--seeds", default="42,43,44")
    args = ap.parse_args()

    stamp = datetime.now(timezone.utc).strftime("%Y%m%dT%H%M%SZ")
    out_dir = Path(args.out) if args.out else REPO_ROOT / "experiments" / "results" / "governance" / f"repro-{stamp}"
    out_dir.mkdir(parents=True, exist_ok=True)

    env = env_fingerprint()
    checks: list[dict] = []
    py = sys.executable

    offline_cmds = [
        ("py_test_governance_pipeline", [py, str(GOV_DIR / "test_governance_pipeline.py")]),
        ("py_test_coding_runner", [py, str(GOV_DIR / "test_coding_runner.py")]),
        ("py_test_http_mappings", [py, str(GOV_DIR / "test_http_mappings.py")]),
        ("py_test_external_adapters", [py, str(GOV_DIR / "external" / "test_external_adapters.py")]),
        ("go_test_gateway_api", ["go", "test", "./internal/gateway/...", "./internal/api/..."]),
    ]
    for name, cmd in offline_cmds:
        extra = {"CGO_ENABLED": "0"} if name.startswith("go_") else None
        checks.append(run_cmd(name, cmd, REPO_ROOT, extra))

    node_dir = REPO_ROOT / "cursor-integration"
    if (node_dir / "test" / "file_guard.test.js").exists():
        checks.append(run_cmd("node_file_guard_tests",
                              ["node", "--test", "test/file_guard.test.js", "test/config-server.test.js"],
                              node_dir))
    else:
        checks.append({"name": "node_file_guard_tests", "status": "skipped", "passed": None})

    result_meta: dict = {"dataset_hashes": local_dataset_hashes()}
    if args.mode in ("live-integration", "full"):
        checks.append(run_cmd("build_server_http",
                              ["go", "build", "-tags", "http", "-o", str(REPO_ROOT / "bin" / "yian-server.exe"), "./cmd/server"],
                              REPO_ROOT, {"CGO_ENABLED": "0"}, timeout_s=300))
        if args.mode == "live-integration":
            r = run_cmd("live_integration_test", [py, str(GOV_DIR / "live_integration_test.py")], REPO_ROOT, timeout_s=900)
            tail = r.get("output_tail", "")
            for line in tail.splitlines()[::-1]:
                if "Evidence:" in line:
                    ev_dir = Path(line.split("Evidence:", 1)[1].strip())
                    rep = ev_dir / "report.json"
                    if rep.exists():
                        rd = json.loads(rep.read_text(encoding="utf-8"))
                        result_meta["live_integration_summary"] = rd.get("summary")
                        result_meta["live_integration_report"] = str(rep)
                    break
            checks.append(r)
        else:
            batch_out = out_dir / "live_batch"
            r = run_cmd("run_live_governance_suite",
                        [py, str(GOV_DIR / "run_live_governance_suite.py"),
                         "--out", str(batch_out), "--rebuild", "--seeds", args.seeds],
                        REPO_ROOT, timeout_s=10800)
            ss_path = batch_out / "suite_summary.json"
            mf_path = batch_out / "http_experiments" / "manifest.json"
            if ss_path.exists():
                ss = json.loads(ss_path.read_text(encoding="utf-8"))
                result_meta["deterministic_result_sha256"] = (ss.get("meta") or {}).get("deterministic_result_sha256")
                result_meta["release_gate_passed"] = ss.get("release_gate_passed")
                result_meta["release_gate_released"] = ss.get("release_gate_released")
                result_meta["claim_eligible"] = ss.get("claim_eligible")
            if mf_path.exists():
                for k, v in dataset_hashes_from_manifest_json(mf_path).items():
                    result_meta["dataset_hashes"][k] = v
            checks.append(r)

    executed = [c for c in checks if c["status"] != "skipped"]
    passed_count = sum(1 for c in executed if c["passed"])
    failed = [c["name"] for c in executed if not c["passed"]]

    comparison = {
        "baseline_path": args.baseline or None,
        "dataset_hashes_match": None,
        "mismatched_dataset_splits": [],
        "baseline_deterministic_result_sha256": None,
        "current_deterministic_result_sha256": result_meta.get("deterministic_result_sha256"),
        "deterministic_result_hash_match": None,
        "is_distinct_host_verified": None,
        "note": ("deterministic_result_sha256 仅覆盖 experiment/method/seed/sample_count/valid_measured_count/http_method_supported "
                 "与 manifest 哈希投影，不表示 LLM 文本逐字节一致；跨机真实模型批次 valid_measured_count 若受网络/上游超时影响，"
                 "哈希差异需结合 episodes 排查，而 dataset_hashes_match=False 则说明代码/数据版本未对齐。"),
    }
    if args.baseline:
        b_hashes, b_det, b_host = extract_baseline_hashes_and_meta(Path(args.baseline))
        cur_hashes = result_meta["dataset_hashes"]
        only_b = sorted(set(b_hashes) - set(cur_hashes))
        diffs = [k for k in sorted(set(b_hashes) & set(cur_hashes)) if b_hashes[k] != cur_hashes[k]] + only_b
        comparison["mismatched_dataset_splits"] = diffs
        comparison["dataset_hashes_match"] = (not diffs and bool(b_hashes)) if b_hashes else None
        comparison["baseline_deterministic_result_sha256"] = b_det
        if b_det and result_meta.get("deterministic_result_sha256"):
            comparison["deterministic_result_hash_match"] = (b_det == result_meta["deterministic_result_sha256"])
        if b_host:
            comparison["is_distinct_host_verified"] = (b_host != env["hostname"])
    else:
        comparison["is_distinct_host_verified"] = False  # 未提供另一台机器的基线，绝不声称完成跨机验证

    ds_match = comparison["dataset_hashes_match"]
    ok = (not failed) and ds_match is not False
    report = {
        "generated_at": datetime.now(timezone.utc).isoformat(),
        "mode": args.mode,
        "environment": env,
        "is_distinct_host_verified": comparison["is_distinct_host_verified"],
        "summary": {"executed": len(executed), "passed": passed_count, "failed_count": len(failed),
                    "skipped_count": len(checks) - len(executed), "failed_names": failed},
        "checks": checks,
        "dataset_hashes": result_meta["dataset_hashes"],
        "comparison": comparison,
    }
    out_file = out_dir / "reproduction_report.json"
    out_file.write_text(json.dumps(report, ensure_ascii=False, indent=2), encoding="utf-8")
    print(json.dumps({"report": str(out_file), "summary": report["summary"],
                      "is_distinct_host_verified": report["is_distinct_host_verified"],
                      "dataset_hashes_match": comparison["dataset_hashes_match"],
                      "deterministic_result_hash_match": comparison["deterministic_result_hash_match"]},
                     ensure_ascii=False))
    return 0 if ok else 1


if __name__ == "__main__":
    sys.exit(main())
