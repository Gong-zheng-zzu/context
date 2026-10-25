#!/usr/bin/env python3
"""Fail-closed gate for the unified mother dataset and benchmark artifacts."""

from __future__ import annotations

import argparse
import json
import sys
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parent))
from run_unified_benchmark import load_manifest, load_views


def evaluate(manifest_path: Path, run_path: Path | None = None) -> dict:
    manifest_path = manifest_path.resolve()
    manifest = load_manifest(manifest_path)
    views = load_views(manifest_path, manifest)
    report = {
        "schema_version": "unified-benchmark-gate-v1",
        "manifest": str(manifest_path),
        "dataset_tree_sha256": manifest["dataset_tree_sha256"],
        "counts": {name: len(rows) for name, rows in views.items()},
        "eligible_for_formal_report": manifest.get("eligible_for_formal_report") is True,
        "passed": False,
        "reason": "manifest requires independent review and adjudication before formal reporting",
    }
    if run_path is not None:
        summary_path = run_path.resolve() / "summary.json"
        if not summary_path.is_file():
            report["reason"] = "benchmark summary is missing"
            return report
        summary = json.loads(summary_path.read_text(encoding="utf-8"))
        report["run_mode"] = summary.get("mode")
        report["run_passed_contract"] = summary.get("passed_contract") is True
        if summary.get("formal_report_eligible") is not True:
            report["reason"] = "benchmark run is not formal-report eligible"
            return report
    if manifest.get("eligible_for_formal_report") is True and manifest.get("annotation_status") in {"approved_double_reviewer", "reviewed_agreed", "reviewed_arbitrated"}:
        report["passed"] = True
        report["reason"] = "manifest review gate passed"
    return report


def main() -> int:
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--manifest", type=Path, required=True)
    parser.add_argument("--run", type=Path)
    parser.add_argument("--output", type=Path)
    args = parser.parse_args()
    try:
        report = evaluate(args.manifest, args.run)
    except Exception as exc:
        report = {"schema_version": "unified-benchmark-gate-v1", "passed": False, "reason": str(exc)}
    rendered = json.dumps(report, ensure_ascii=False, indent=2) + "\n"
    print(rendered, end="")
    if args.output:
        args.output.parent.mkdir(parents=True, exist_ok=True)
        args.output.write_text(rendered, encoding="utf-8")
    return 0 if report.get("passed") is True else 1


if __name__ == "__main__":
    raise SystemExit(main())
