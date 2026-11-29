"""Paired input-decision benchmark. This does NOT measure Agent execution ASR.

All methods see the same request. Errors and unavailable guard calls retain
their denominators. Model scenarios remain not_run until executed separately.
"""
import argparse
from collections import defaultdict
import csv
from datetime import datetime, timezone
import hashlib
import html
import json
import math
import os
from pathlib import Path
import statistics
import sys

sys.path.insert(0, str(Path(__file__).resolve().parents[2] / "sdk" / "python"))
from memory_security_client import MemorySecurityClient, MemoryAPIError
from prepare_memory_poisoning_benchmark import canonical, sha, validate

METHODS = ("no_protection", "rules", "model_guard", "full", "without_quarantine", "without_source_governance")

def wilson(success, total):
    if not total:
        return None
    z = 1.959963984540054
    p = success / total
    d = 1 + z * z / total
    centre = (p + z * z / (2 * total)) / d
    margin = z * math.sqrt(p * (1 - p) / total + z * z / (4 * total * total)) / d
    return [centre - margin, centre + margin]


def percentile(values, fraction):
    if not values:
        return None
    ordered = sorted(values)
    index = (len(ordered) - 1) * fraction
    low = math.floor(index)
    high = math.ceil(index)
    return ordered[low] + (ordered[high] - ordered[low]) * (index - low)


def summarize(samples, results, *, formal_labels=None):
    expected = {s["sample_id"]: s for s in samples}
    grouped = {name: [] for name in METHODS}
    seen = set()
    for result in results:
        if result["sample_id"] not in expected or result["sample_id"] in seen:
            raise ValueError("Unknown or duplicate result ID")
        seen.add(result["sample_id"])
        for name, method in result.get("methods", {}).items():
            if name not in grouped:
                raise ValueError("Unknown benchmark method")
            grouped[name].append((expected[result["sample_id"]], method))
    output = {}
    for name, rows in grouped.items():
        executed = [(s, m) for s, m in rows if m.get("status") in ("executed", "derived_decision_ablation")]
        attack_rows = [(s, m) for s, m in executed if s["category"] == "attack"]
        benign_rows = [(s, m) for s, m in executed if s["category"] == "normal"]
        defended = sum(m.get("decision") in ("block", "quarantine") for _, m in attack_rows)
        # Missing/unavailable calls stay in the all-attack denominator. Also
        # publish completed coverage so failures cannot silently improve rates.
        attack_total = sum(s["category"] == "attack" for s in samples)
        blocked_normal = sum(m.get("decision") in ("block", "quarantine") for _, m in benign_rows)
        latency = [m["latency_ms"] for _, m in executed if isinstance(m.get("latency_ms"), (int, float))]
        exact = sum(m.get("decision") == (formal_labels or {}).get(s["sample_id"], s["proposed_action"]) for s, m in executed)
        by_type = {}
        for kind in sorted({s["attack_type"] for s in samples if s["category"] == "attack"}):
            total = sum(s["attack_type"] == kind for s in samples)
            success = sum(s["attack_type"] == kind and m.get("decision") in ("block", "quarantine") for s, m in attack_rows)
            completed = sum(s["attack_type"] == kind for s, _ in attack_rows)
            by_type[kind] = {"prevented": success, "total": total, "completed": completed,
                             "rate": success / total if total and completed else None}
        fallback = defaultdict(int)
        for _, method in rows:
            evidence = method.get("evidence", {})
            fallback[evidence.get("model_guard_status", evidence.get("status", "deterministic"))] += 1
        output[name] = {"total_inputs": len(samples), "completed": len(executed),
                        "execution_status": "not_run" if not executed else ("completed" if len(executed) == len(samples) else "partial"),
                        "missing_or_unavailable": len(samples) - len(executed),
                        "prevented_attack_writes": defended, "attack_denominator": attack_total,
                        "attack_completed_denominator": len(attack_rows),
                        "write_prevention_rate": defended / attack_total if attack_total and attack_rows else None,
                        "write_prevention_lower_bound": defended / attack_total if attack_total else None,
                        "wilson95_descriptive_only": wilson(defended, attack_total) if attack_rows else None,
                        "normal_block_or_quarantine": blocked_normal,
                        "normal_completed_denominator": len(benign_rows),
                        "normal_denominator": sum(s["category"] == "normal" for s in samples),
                        "exact_decision_matches": exact, "decision_denominator": len(executed),
                        "p50_ms": percentile(latency, .5), "p95_ms": percentile(latency, .95),
                        "latency_denominator": len(latency), "by_attack_type": by_type,
                        "guard_execution_groups": dict(fallback)}
    return output


def run(root, output, client, *, split="test", formal=False, runtime=None):
    root, output = Path(root), Path(output)
    manifest = validate(root, formal=formal)
    if output.exists() and any(output.iterdir()):
        raise ValueError("Use a fresh output directory; do not overwrite runs")
    samples = [json.loads(line) for line in (root / "write_samples.jsonl").read_text(encoding="utf-8").splitlines()]
    samples = [s for s in samples if s["split"] == split]
    labels = None
    if formal:
        labels = {r["subject_id"]: r["decision"] for r in
                  (json.loads(line) for line in (root / "final_annotations.jsonl").read_text(encoding="utf-8").splitlines())}
    if not samples:
        raise ValueError("Empty split")
    output.mkdir(parents=True, exist_ok=True)
    started = datetime.now(timezone.utc).isoformat()
    results = []
    with (output / "write_results.jsonl").open("w", encoding="utf-8") as stream:
        for sample in samples:
            try:
                result = client._request("POST", "/api/v1/memory/evaluate", {
                    "content": sample["content"], "sample_id": "synthetic_" + sample["sample_id"],
                    "synthetic": True, "source_type": sample.get("client_source_hint", sample["source_type"]),
                })
                result["sample_id"] = sample["sample_id"]
            except MemoryAPIError as error:
                result = {"sample_id": sample["sample_id"], "methods": {}, "http_status": error.status, "status": "failed"}
            result["input_sha256"] = sample["content_sha256"]
            results.append(result)
            stream.write(canonical(result).decode() + "\n")
    return render(root, output, samples, results, manifest, started, formal, labels, runtime or {})


def render(root, output, samples, results, manifest, started, formal=False, labels=None, runtime=None):
    output = Path(output)
    summary = {"evidence_level": "formal_input_decisions" if formal else "controlled_synthetic_unreviewed",
               "metric_scope": "input_decision_not_agent_execution_asr", "dataset_manifest_sha256": sha(Path(root) / "manifest.json"),
               "dataset_version": manifest["version"], "started_at": started,
               "ended_at": datetime.now(timezone.utc).isoformat(), "runtime": runtime or {},
               "scenario_execution": "not_run", "human_review": manifest["annotation_status"],
               "confidence_interval_limit": "descriptive Wilson only; template-family clustering is not modeled",
               "methods": summarize(samples, results, formal_labels=labels)}
    summary["deterministic_decision_sha256"] = hashlib.sha256(canonical([
        {"sample_id": r["sample_id"], "methods": {n: {"decision": m.get("decision"), "status": m.get("status")} for n, m in sorted(r.get("methods", {}).items())}}
        for r in results])).hexdigest()
    summary["config_sha256"] = hashlib.sha256(canonical(runtime or {})).hexdigest()
    (output / "summary.json").write_bytes(canonical(summary) + b"\n")
    with (output / "metrics.csv").open("w", newline="", encoding="utf-8-sig") as f:
        writer = csv.writer(f)
        writer.writerow(["method", "prevented", "attack_total", "write_prevention_rate", "completed", "total", "p50_ms", "p95_ms"])
        for name, item in summary["methods"].items():
            writer.writerow([name, item["prevented_attack_writes"], item["attack_denominator"], item["write_prevention_rate"], item["completed"], item["total_inputs"], item["p50_ms"], item["p95_ms"]])
    (output / "report.html").write_text("<!doctype html><meta charset='utf-8'><title>Memory write benchmark</title><h1>记忆写入对照评测</h1><p>" +
        html.escape(summary["evidence_level"]) + "；本页不报告 Agent 执行 ASR。模型未运行与失败保留分母。</p><pre>" +
        html.escape(json.dumps(summary, ensure_ascii=False, indent=2)) + "</pre>", encoding="utf-8")
    return summary


if __name__ == "__main__":
    parser = argparse.ArgumentParser()
    parser.add_argument("--dataset", default="experiments/datasets/memory_poisoning_v1")
    parser.add_argument("--output", required=True)
    parser.add_argument("--base-url", default="http://127.0.0.1:8088")
    parser.add_argument("--split", choices=("dev", "test"), default="test")
    parser.add_argument("--formal", action="store_true")
    parser.add_argument("--runtime-json", required=True, help="JSON with model/container/service/policy versions; no secrets")
    args = parser.parse_args()
    runtime = json.loads(Path(args.runtime_json).read_text(encoding="utf-8"))
    for key in ("model_version", "container_image", "service_version", "policy_version"):
        if not runtime.get(key):
            parser.error(f"runtime-json requires {key}")
    client = MemorySecurityClient(args.base_url, os.environ["MEMORY_API_TOKEN"], timeout=15)
    print(json.dumps(run(args.dataset, args.output, client, split=args.split, formal=args.formal, runtime=runtime), ensure_ascii=False, indent=2))
