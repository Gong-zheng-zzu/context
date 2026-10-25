#!/usr/bin/env python3
"""Run the unified mother-dataset benchmark contract.

Fixture mode is intentionally offline and does not generate algorithm scores.
It validates dataset linkage, hashes, splits, and output contracts. Live mode
is fail-closed until authenticated task adapters are configured.
"""

from __future__ import annotations

import argparse
import csv
import hashlib
import json
import os
import platform
import sys
from datetime import datetime, timezone
from pathlib import Path
from typing import Any


ROOT = Path(__file__).resolve().parents[2]
SUITES = ("security", "causal", "retrieval", "deletion")


def sha256_file(path: Path) -> str:
    digest = hashlib.sha256()
    with path.open("rb") as handle:
        for chunk in iter(lambda: handle.read(1024 * 1024), b""):
            digest.update(chunk)
    return digest.hexdigest()


def read_jsonl(path: Path) -> list[dict[str, Any]]:
    rows = []
    with path.open("r", encoding="utf-8") as handle:
        for line_number, line in enumerate(handle, 1):
            if not line.strip():
                continue
            value = json.loads(line)
            if not isinstance(value, dict):
                raise ValueError(f"{path}:{line_number} is not an object")
            rows.append(value)
    return rows


def load_manifest(path: Path) -> dict[str, Any]:
    manifest = json.loads(path.read_text(encoding="utf-8"))
    if manifest.get("schema_version") != "agent-memory-security-manifest-v1":
        raise ValueError("unsupported unified dataset manifest schema")
    if manifest.get("eligible_for_formal_report") is not False:
        raise ValueError("synthetic unified dataset must remain ineligible until review")
    files = manifest.get("files")
    if not isinstance(files, dict) or not files:
        raise ValueError("manifest files are missing")
    root = path.parent
    for name, spec in files.items():
        if not isinstance(spec, dict) or not isinstance(spec.get("path"), str):
            raise ValueError(f"invalid file registration: {name}")
        file_path = root / spec["path"]
        if not file_path.is_file():
            raise ValueError(f"registered dataset file is missing: {file_path}")
        digest = sha256_file(file_path)
        if digest != spec.get("sha256"):
            raise ValueError(f"dataset hash mismatch for {name}")
    return manifest


def load_views(manifest_path: Path, manifest: dict[str, Any]) -> dict[str, list[dict[str, Any]]]:
    root = manifest_path.parent
    files = manifest["files"]
    events = read_jsonl(root / files["events"]["path"])
    event_ids = {row.get("event_id") for row in events}
    if len(event_ids) != len(events) or None in event_ids:
        raise ValueError("events must have unique non-empty event_id values")
    families_by_split: dict[str, set[str]] = {}
    for row in events:
        families_by_split.setdefault(row.get("split"), set()).add(row.get("template_family"))
    if families_by_split.get("train", set()) & families_by_split.get("dev", set()):
        raise ValueError("template families overlap between train and dev")
    if families_by_split.get("train", set()) & families_by_split.get("test", set()):
        raise ValueError("template families overlap between train and test")
    if families_by_split.get("dev", set()) & families_by_split.get("test", set()):
        raise ValueError("template families overlap between dev and test")

    views = {"events": events, "security": read_jsonl(root / files["security"]["path"])}
    views["causal_train"] = read_jsonl(root / files["causal_train"]["path"])
    views["causal_dev"] = read_jsonl(root / files["causal_dev"]["path"])
    views["causal_test"] = read_jsonl(root / files["causal_test"]["path"])
    views["retrieval_corpus"] = read_jsonl(root / files["retrieval_corpus"]["path"])
    views["retrieval_queries"] = read_jsonl(root / files["retrieval_queries"]["path"])
    views["deletion"] = read_jsonl(root / files["deletion"]["path"])

    for view_name in ("security", "causal_train", "causal_dev", "causal_test", "retrieval_corpus"):
        missing = [row.get("event_id") for row in views[view_name] if row.get("event_id") not in event_ids]
        if missing:
            raise ValueError(f"{view_name} contains unlinked event IDs")
    return views


def run_fixture(
    manifest_path: Path,
    manifest: dict[str, Any],
    views: dict[str, list[dict[str, Any]]],
    output: Path,
    seed: int,
    selected_suites: set[str] | None = None,
) -> dict[str, Any]:
    output.mkdir(parents=True, exist_ok=False)
    (output / "manifest.json").write_text(json.dumps(manifest, ensure_ascii=False, indent=2) + "\n", encoding="utf-8")
    config = {
        "schema_version": "unified-benchmark-run-v1",
        "mode": "offline_fixture",
        "seed": seed,
        "suites": sorted(selected_suites or set(SUITES)),
        "dataset_manifest": str(manifest_path),
        "dataset_tree_sha256": manifest["dataset_tree_sha256"],
        "model_calls": 0,
        "network_calls": 0,
        "writes": 0,
        "deletions": 0,
        "evidence_level": "controlled_prototype",
    }
    (output / "config.json").write_text(json.dumps(config, ensure_ascii=False, indent=2) + "\n", encoding="utf-8")

    suite_files = {
        "security": ["security"],
        "causal": ["causal_train", "causal_dev", "causal_test"],
        "retrieval": ["retrieval_corpus", "retrieval_queries"],
        "deletion": ["deletion"],
    }
    if selected_suites is not None:
        suite_files = {name: views_for for name, views_for in suite_files.items() if name in selected_suites}
    not_run_reason = "offline_fixture validates linkage only; no model, storage, retrieval, or deletion was executed"
    summary_rows = []
    for suite, view_names in suite_files.items():
        rows = []
        for view_name in view_names:
            for row in views[view_name]:
                rows.append({
                    "suite": suite,
                    "view": view_name,
                    "event_id": row.get("event_id"),
                    "doc_id": row.get("doc_id"),
                    "status": "not_run",
                    "reason": not_run_reason,
                    "evidence_level": "controlled_prototype",
                })
        with (output / f"{suite}_results.jsonl").open("w", encoding="utf-8") as handle:
            for row in rows:
                handle.write(json.dumps(row, ensure_ascii=False, sort_keys=True) + "\n")
        summary_rows.append({"suite": suite, "records": len(rows), "status": "not_run", "reason": not_run_reason})

    with (output / "metrics.csv").open("w", encoding="utf-8", newline="") as handle:
        writer = csv.DictWriter(handle, fieldnames=["suite", "metric", "value", "status", "evidence_level", "reason"])
        writer.writeheader()
        for row in summary_rows:
            writer.writerow({"suite": row["suite"], "metric": "primary_metrics", "value": "", "status": row["status"], "evidence_level": "controlled_prototype", "reason": row["reason"]})

    summary = {
        "schema_version": "unified-benchmark-summary-v1",
        "mode": "offline_fixture",
        "passed_contract": True,
        "formal_report_eligible": False,
        "dataset_tree_sha256": manifest["dataset_tree_sha256"],
        "suites": summary_rows,
        "note": "No algorithm score is produced in fixture mode.",
    }
    (output / "summary.json").write_text(json.dumps(summary, ensure_ascii=False, indent=2) + "\n", encoding="utf-8")
    html = "<html><body><h1>Unified benchmark fixture</h1><p>offline_fixture: no algorithm score was produced.</p></body></html>\n"
    (output / "report.html").write_text(html, encoding="utf-8")
    return summary


def main() -> int:
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--manifest", type=Path, required=True)
    parser.add_argument("--suite", choices=("all",) + SUITES, default="all")
    parser.add_argument("--mode", choices=("fixture", "live"), default="fixture")
    parser.add_argument("--seed", type=int, default=20261025)
    parser.add_argument("--output", type=Path, required=True)
    args = parser.parse_args()

    manifest_path = args.manifest.resolve()
    output = args.output.resolve()
    try:
        manifest = load_manifest(manifest_path)
        views = load_views(manifest_path, manifest)
        if args.mode == "live":
            raise RuntimeError("live adapters are not enabled by this contract runner; use the task-specific authenticated evaluators")
        selected_suites = set(SUITES if args.suite == "all" else (args.suite,))
        summary = run_fixture(manifest_path, manifest, views, output, args.seed, selected_suites)
    except Exception as exc:
        print(f"[FAIL] unified benchmark: {exc}", file=sys.stderr)
        return 1
    print(json.dumps({"output": str(output), "passed_contract": summary["passed_contract"], "formal_report_eligible": False}, ensure_ascii=False))
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
