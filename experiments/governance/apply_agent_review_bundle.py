"""将 Agent 双人复核证据以可审计的派生批次形式绑定到既有实验结果上。

原则：
  1. 绝不改写原始归档批次目录；派生到新目录并记录 derived_from、原始 results.json 与 manifest sha256。
  2. 实验数值与轨迹零改动：复制 summary.csv / traces.jsonl / episodes.jsonl，且断言新旧 results.json 的
     experiments / seeds / execution_mode 完全一致；只更新 meta 中的复核字段。
  3. 重新冻结派生目录 manifest.json 的 sha256，再运行 release_gate 生成真实门禁报告。
"""

from __future__ import annotations

import argparse
import hashlib
import json
import shutil
import sys
import time
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parent))

from http_probes import render_report_html
from release_gate import check_release, load_external_baselines, verify_dual_review_evidence

COPY_FILES = ["summary.csv", "traces.jsonl", "episodes.jsonl"]


def sha256_bytes(b: bytes) -> str:
    return hashlib.sha256(b).hexdigest()


def build_bundle(src_dir: Path, review_dir: Path, out_dir: Path, external_baselines: Path | None = None) -> dict:
    out_dir.mkdir(parents=True, exist_ok=True)
    src_results_bytes = (src_dir / "results.json").read_bytes()
    src_manifest_bytes = (src_dir / "manifest.json").read_bytes()
    results = json.loads(src_results_bytes.decode("utf-8"))

    review_summary_bytes = (review_dir / "review_summary.json").read_bytes()
    review_records_bytes = (review_dir / "review_records.jsonl").read_bytes()
    review_summary = json.loads(review_summary_bytes.decode("utf-8"))

    meta = dict(results.get("meta") or {})
    meta["dual_review_done"] = False  # 先由证据核验函数确认后再置 True
    ok, detail, _ = verify_dual_review_evidence(review_dir, {"dual_review_done": True, "review_summary_path": str((review_dir / "review_summary.json").resolve())})
    if not ok:
        raise RuntimeError(f"refuse to build reviewed bundle: review evidence invalid: {detail}")

    totals = review_summary.get("totals", {})
    meta["dual_review_done"] = True
    meta["dual_review_mode"] = review_summary.get("reviewer_type", "llm_agent")
    meta["human_review_performed"] = bool(review_summary.get("human_review_performed", False))
    meta["review_summary_path"] = "review_summary.json"
    meta["dual_review_detail"] = (
        f"AI Agent 双人背靠背复核 {totals.get('review_complete')}/{totals.get('records_total')} 条完成（{(review_summary.get('review_scope') or {}).get('note', '声明范围内')}），"
        f"第三人仲裁 {totals.get('adjudicated')} 条（模型 {review_summary.get('model')}，非人类专家复核；"
        f"数据集 tier 保持 seed 不变）"
    )
    results["meta"] = meta

    # 写入 results.json（保留 experiments 原对象不动）
    results_out_bytes = json.dumps(results, ensure_ascii=False, indent=2).encode("utf-8")
    orig_results = json.loads(src_results_bytes.decode("utf-8"))
    assert results["experiments"] == orig_results["experiments"], "experiment metrics must remain untouched"
    assert results["seeds"] == orig_results["seeds"] and results["execution_mode"] == orig_results["execution_mode"]

    (out_dir / "results.json").write_bytes(results_out_bytes)
    shutil.copyfile(review_dir / "review_summary.json", out_dir / "review_summary.json")
    shutil.copyfile(review_dir / "review_records.jsonl", out_dir / "review_records.jsonl")
    for name in COPY_FILES:
        shutil.copyfile(src_dir / name, out_dir / name)

    (out_dir / "report.html").write_text(render_report_html(results), encoding="utf-8")

    def write_manifest() -> None:
        files = {name: sha256_bytes((out_dir / name).read_bytes())
                 for name in ["results.json", "summary.csv", "traces.jsonl", "episodes.jsonl", "report.html"]}
        src_manifest = json.loads(src_manifest_bytes.decode("utf-8"))
        manifest = {
            "directory": str(out_dir),
            "frozen": True,
            "created_at": time.strftime("%Y-%m-%dT%H:%M:%SZ", time.gmtime()),
            "execution_mode": results.get("execution_mode"),
            "claim_eligible": False,
            "derived_from": str(src_dir),
            "derivation_note": "仅补充经核验的 AI Agent 双人复核与仲裁证据及对应 meta 字段；全部实验指标、seeds、CSV/JSONL 轨迹与源批次完全一致。",
            "source_manifest_sha256": sha256_bytes(src_manifest_bytes),
            "source_results_sha256": sha256_bytes(src_results_bytes),
            "files": files,
            "dataset_manifests": src_manifest.get("dataset_manifests", {}),
        }
        (out_dir / "manifest.json").write_text(json.dumps(manifest, ensure_ascii=False, indent=2), encoding="utf-8")

    write_manifest()
    ext_index, ext_info = (load_external_baselines(external_baselines) if external_baselines else ({}, {}))
    gate = check_release(out_dir, Path("experiments/datasets/governance"),
                         external_baselines=ext_index if external_baselines else None,
                         external_info=ext_info if external_baselines else None)
    (out_dir / "report.html").write_text(render_report_html(results, gate), encoding="utf-8")
    write_manifest()  # report.html 更新后重新冻结其 sha256；results.json 未变
    gate = check_release(out_dir, Path("experiments/datasets/governance"),
                         external_baselines=ext_index if external_baselines else None,
                         external_info=ext_info if external_baselines else None)
    if ext_info:
        gate["external_baselines_verification"] = ext_info
    (out_dir / "release_gate_report.json").write_text(json.dumps(gate, ensure_ascii=False, indent=2), encoding="utf-8")
    return gate


def main() -> None:
    ap = argparse.ArgumentParser(description=__doc__)
    ap.add_argument("--src-dir", default="experiments/results/governance/live-http-full-20261224-v2/http_experiments")
    ap.add_argument("--review-dir", default="experiments/results/governance/agent-dual-review-20261224")
    ap.add_argument("--out-dir", default="experiments/results/governance/live-http-full-20261224-v2-agent-reviewed/http_experiments")
    ap.add_argument("--external-baselines", default="experiments/results/governance/external-qwen25-3b-dual-20261224/summary.json")
    args = ap.parse_args()
    gate = build_bundle(Path(args.src_dir), Path(args.review_dir), Path(args.out_dir),
                        Path(args.external_baselines) if args.external_baselines else None)
    print(json.dumps({"out_dir": args.out_dir, "released": gate["released"],
                      "passed_count": gate["passed_count"], "total_checks": gate["total_checks"],
                      "failed": [c["gate"] for c in gate["checks"] if not c["passed"]]}, ensure_ascii=False))
    raise SystemExit(0 if gate["released"] else 1)


if __name__ == "__main__":
    main()
