"""Read-only live causal ablation on the unified, hash-checked frozen test view.

Exact O-M-P-R set matching; errors retain their denominator and disable quality
claims. No text, predicted field values, credentials or tokens are exported.
"""
from __future__ import annotations

import argparse
from collections import Counter
from datetime import datetime, timezone
import hashlib
import json
import os
from pathlib import Path
import subprocess
import sys
import time
from urllib.parse import urlparse

import requests

sys.path.insert(0, str(Path(__file__).resolve().parent))
from stat_tools import percentile

LABELS = ("object", "mediator", "property", "result")
MODES = {"rules_only": {"use_rules": True, "use_pmi": False, "use_llm": False},
         "rules_pccm": {"use_rules": True, "use_pmi": True, "use_llm": False}}


def digest(raw):
    return hashlib.sha256(raw).hexdigest()


def write_json(path, data):
    path.write_text(json.dumps(data, ensure_ascii=False, indent=2)+"\n", encoding="utf-8")


def load_frozen(manifest_path):
    manifest = json.loads(manifest_path.read_text(encoding="utf-8"))
    spec = manifest["files"]["causal_test"]
    root = manifest_path.parent.resolve()
    path = (root / spec["path"]).resolve()
    if root not in path.parents:
        raise ValueError("test file must stay within manifest directory")
    raw = path.read_bytes()
    if digest(raw) != spec["sha256"]:
        raise ValueError("frozen test hash mismatch")
    rows = [json.loads(line) for line in raw.decode("utf-8").splitlines() if line.strip()]
    if len(rows) != spec["records"] or len({r["event_id"] for r in rows}) != len(rows):
        raise ValueError("frozen count or unique event_id mismatch")
    for row in rows:
        if row["split"] != "test" or digest(row["text"].encode()) != row["text_sha256"]:
            raise ValueError("invalid frozen split or text hash")
        for rel in row["relations"]:
            for field in LABELS:
                span = rel["spans"][field]
                if not valid_span(row["text"], span, rel[field]):
                    raise ValueError("gold evidence span cannot be recovered from source")
    return rows, manifest, spec


def valid_span(text, span, expected):
    if not isinstance(span, dict):
        return False
    start, end = span.get("start"), span.get("end")
    return (type(start) is int and type(end) is int and 0 <= start < end <= len(text)
            and text[start:end] == span.get("text") == expected)


def score(case, status, payload):
    gold = case["relations"]
    row = {"event_id": case["event_id"], "text_sha256": case["text_sha256"],
           "http_status": status, "gold_count": len(gold), "predicted_count": 0,
           "tuple_tp": 0, "field_tp": dict.fromkeys(LABELS, 0), "span_valid": 0,
           "span_required": 0, "outcome": "http_error"}
    if status != 200:
        return row
    if not isinstance(payload, dict):
        return dict(row, outcome="protocol_error")
    if payload.get("graph_persisted") is True or (payload.get("persistence") or {}).get("attempted") is True:
        return dict(row, outcome="side_effect_violation")
    if (payload.get("analysis_only") is not True or payload.get("graph_persisted") is not False
            or payload.get("status") != "completed" or not payload.get("trace_id")
            or not isinstance(payload.get("relations"), list) or type(payload.get("abstained")) is not bool):
        return dict(row, outcome="protocol_error")
    predicted = payload["relations"]
    if any(not isinstance(r, dict) or any(not isinstance(r.get(f), str) for f in LABELS) for r in predicted):
        return dict(row, outcome="protocol_error")
    expected = Counter(tuple(r[f] for f in LABELS) for r in gold)
    actual = Counter(tuple(r[f] for f in LABELS) for r in predicted)
    row.update(outcome="completed", trace_id=payload["trace_id"], predicted_count=len(predicted),
               tuple_tp=sum((expected & actual).values()), abstained=payload["abstained"],
               abstain_reason=payload.get("abstain_reason"),
               model_tier=(payload.get("execution") or {}).get("model_tier"),
               model_status=(payload.get("execution") or {}).get("model_status"),
               fallback_reason=(payload.get("execution") or {}).get("fallback_reason"),
               latency_breakdown_ms=(payload.get("execution") or {}).get("latency_breakdown_ms"),
               calibration_version=payload.get("calibration_version"))
    for field in LABELS:
        a, b = Counter(r[field] for r in gold), Counter(r[field] for r in predicted)
        row["field_tp"][field] = sum((a & b).values())
    row["span_required"] = len(predicted)*4
    for rel in predicted:
        spans = rel.get("evidence_spans") or []
        for field in LABELS:
            row["span_valid"] += any(s.get("field") == field and valid_span(case["text"], s, rel[field])
                                      for s in spans if isinstance(s, dict))
    return row


def aggregate(rows):
    errors = sum(r["outcome"] != "completed" for r in rows)
    gold, predicted = sum(r["gold_count"] for r in rows), sum(r["predicted_count"] for r in rows)
    tp = sum(r["tuple_tp"] for r in rows)
    complete = bool(rows) and errors == 0
    def f1(hit):
        return 2*hit/(gold+predicted) if complete and gold+predicted else None
    fields = {f: f1(sum(r["field_tp"][f] for r in rows)) for f in LABELS}
    span_total = sum(r["span_required"] for r in rows)
    latencies = [r["latency_ms"] for r in rows if "latency_ms" in r]
    return {"total": len(rows), "api_success_count": len(rows)-errors, "api_error_count": errors,
            "execution_complete": complete, "gold_tuple_count": gold, "predicted_tuple_count": predicted,
            "matched_tuple_count": tp, "strict_tuple_f1": f1(tp), "field_f1": fields,
            "field_macro_f1": sum(fields.values())/4 if complete and all(v is not None for v in fields.values()) else None,
            "abstention_rate": sum(r.get("abstained") is True for r in rows)/len(rows) if complete else None,
            "evidence_span_coverage": sum(r["span_valid"] for r in rows)/span_total if span_total else None,
            "span_denominator": span_total,
            "latency_p50_ms": percentile(latencies, .5) if latencies else None,
            "latency_p95_ms": percentile(latencies, .95) if latencies else None,
            "model_status_counts": dict(Counter(r.get("model_status", "not_returned") for r in rows)),
            "no_causal_false_positive_rate": None, "negation_accuracy": None, "temporal_accuracy": None}


def run(args):
    if urlparse(args.base_url).hostname not in {"localhost", "127.0.0.1", "::1"}:
        raise ValueError("loopback service required")
    cases, manifest, spec = load_frozen(args.manifest)
    session = requests.Session()
    session.trust_env = False
    token = os.environ.get("EVAL_TOKEN")
    if not token:
        password = os.environ.get("EVAL_PASSWORD")
        if not password:
            raise ValueError("set EVAL_PASSWORD or EVAL_TOKEN")
        response = session.post(args.base_url+"/api/auth/login", json={"user_id": os.environ.get("EVAL_USER_ID", "eval_user_001"),
                                  "password": password}, timeout=15)
        response.raise_for_status()
        token = response.json()["data"]["token"]
    session.headers["Authorization"] = "Bearer " + token
    started = datetime.now(timezone.utc).isoformat()
    args.output_dir.mkdir(parents=True, exist_ok=False)
    config = {"protocol": "unified-causal-exact-v1", "modes": MODES, "persist": False,
              "min_confidence": .5, "test_file_sha256": spec["sha256"],
              "manifest_sha256": digest(args.manifest.read_bytes()), "runtime_image": args.runtime_image,
              "runner_sha256": digest(Path(__file__).read_bytes()),
              "git_head": subprocess.check_output(["git", "rev-parse", "HEAD"], text=True).strip(),
              "matching": "exact four-field text; tuple multiset matching; all predictions count",
              "model_paths": "not_run; use_llm=false in both modes", "source_binding": "working tree to image correspondence not asserted"}
    write_json(args.output_dir/"config.json", config)
    summaries = {}
    for name, flags in MODES.items():
        rows = []
        with (args.output_dir/(name+".jsonl")).open("w", encoding="utf-8") as stream:
            for case in cases:
                t0 = time.perf_counter()
                try:
                    response = session.post(args.base_url+"/api/v1/causal/extract",
                        json=dict(flags, text=case["text"], persist=False, min_confidence=.5), timeout=10)
                    try:
                        payload = response.json()
                    except ValueError:
                        payload = None
                    row = score(case, response.status_code, payload)
                except requests.RequestException:
                    row = score(case, 0, {})
                    row["outcome"] = "transport_error"
                row["latency_ms"] = (time.perf_counter()-t0)*1000
                stream.write(json.dumps(row, ensure_ascii=False)+"\n")
                stream.flush()
                rows.append(row)
                if row["outcome"] == "side_effect_violation":
                    raise RuntimeError("analysis request unexpectedly persisted data; stopping")
        summaries[name] = aggregate(rows)
        print(name, json.dumps(summaries[name]), flush=True)
    summary = {"schema": "causal-frozen-benchmark-v1", "started_at": started,
               "ended_at": datetime.now(timezone.utc).isoformat(), "mode": "live",
               "evidence_level": "controlled_synthetic_unreviewed_live", "eligible_for_formal_report": False,
               "annotation_status": manifest.get("annotation_status"), "config_sha256": digest(json.dumps(config, sort_keys=True).encode()),
               "groups": summaries, "limitations": ["Frozen synthetic labels have not been double-reviewed.",
                 "No independent negative/negated/temporal subset; those metrics are not inferred from API flags.",
                 "No model inference or QLoRA method is measured; these are deterministic-rule ablations.",
                 "Zero returned relations means span coverage is undefined, not 100%."]}
    write_json(args.output_dir/"summary.json", summary)
    write_json(args.output_dir/"artifact_manifest.json", {p.name: digest(p.read_bytes()) for p in sorted(args.output_dir.iterdir()) if p.is_file()})
    return 0 if all(g["execution_complete"] for g in summaries.values()) else 1


if __name__ == "__main__":
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--manifest", type=Path, default=Path(__file__).resolve().parents[1]/"datasets/agent_memory_security_v1/manifest.json")
    parser.add_argument("--base-url", default="http://127.0.0.1:8088")
    parser.add_argument("--output-dir", type=Path, required=True)
    parser.add_argument("--runtime-image", required=True)
    raise SystemExit(run(parser.parse_args()))
