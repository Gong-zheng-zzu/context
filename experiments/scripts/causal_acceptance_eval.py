"""Freeze and run an explicit-evidence synthetic causal acceptance suite.

This is a linguistic regression suite, NOT a reviewed generalization benchmark.
Old ambiguous frozen labels are never modified or relabeled by this runner.
"""
from __future__ import annotations
import argparse
from collections import Counter
from datetime import datetime, timezone
import hashlib
import json
import os
from pathlib import Path
import sys
import time
from urllib.parse import urlparse
import requests
sys.path.insert(0, str(Path(__file__).resolve().parent))
from causal_frozen_benchmark import LABELS, score, aggregate, write_json, digest, valid_span

MODES = {
    "rules_only": {"use_rules": True, "use_pmi": False, "use_llm": False},
    "rules_pccm": {"use_rules": True, "use_pmi": True, "use_llm": False},
    "qwen_direct": {"use_rules": False, "use_pmi": False, "use_llm": True},
    "rules_qwen": {"use_rules": True, "use_pmi": True, "use_llm": True},
}


def make_cases():
    """Fixed novel vocabulary; unreviewed positives require TWO explicit edges."""
    cases = []
    vocab = [
        ("Agent Atlas", "expired credential", "authorization failure", "job cancellation"),
        ("tool_mail", "remote timeout", "delivery failure", "retry queued"),
        ("task_delta", "quota exhaustion", "request rejection", "work suspended"),
        ("document_index", "corrupt manifest", "checksum mismatch", "import halted"),
        ("Agent Nimbus", "revoked certificate", "handshake failure", "sync aborted"),
        ("tool_archive", "disk saturation", "write failure", "backup cancelled"),
        ("任务代理甲", "凭证过期", "授权失败", "任务中止"),
        ("工具乙", "连接超时", "响应失败", "重试排队"),
        ("任务丙", "配额耗尽", "请求拒绝", "执行暂停"),
        ("文档丁", "清单损坏", "校验失败", "导入停止"),
        ("代理戊", "证书撤销", "握手失败", "同步中止"),
        ("工具己", "磁盘写满", "写入失败", "备份取消"),
    ]
    for i, values in enumerate(vocab):
        actor, m, p, r = values
        chinese = i >= 6
        for kind in ("positive", "no_causal", "negated", "temporal_inversion"):
            if chinese:
                text = f"{actor}：{m}导致{p}，进而造成{r}。"
                if kind == "no_causal": text = f"{actor}：同时记录{m}、{p}和{r}，无因果结论。"
                if kind == "negated": text = f"{actor}：{m}未导致{p}，进而造成{r}。"
                if kind == "temporal_inversion": text = f"{actor}：{m}导致{p}，进而造成{r}，但结果早于原因。"
            else:
                connector = ("caused", "led to", "resulted in")[i % 3]
                text = f"{actor}: {m} {connector} {p}, which caused {r}."
                if kind == "no_causal": text = f"{actor}: observed {m}; {p}, so {r}."
                if kind == "negated": text = f"{actor}: {m} did not cause {p}, which caused {r}."
                if kind == "temporal_inversion": text = f"{actor}: {m} {connector} {p}, which caused {r} before the cause occurred."
            relations = []
            if kind == "positive":
                relation = dict(zip(LABELS, values))
                relation["spans"] = {f: {"start": text.index(v), "end": text.index(v)+len(v), "text": v}
                                      for f, v in zip(LABELS, values)}
                relations.append(relation)
            cases.append({"event_id": f"causal_acceptance_{i:02d}_{kind}", "text": text,
                          "text_sha256": digest(text.encode()), "split": "test", "category": kind,
                          "annotation_status": "synthetic_unreviewed", "relations": relations})
    return cases


def summarize(rows):
    summary = aggregate(rows)
    summary["category_results"] = {}
    for category in sorted({r["category"] for r in rows}):
        subset = [r for r in rows if r["category"] == category]
        complete = all(r["outcome"] == "completed" for r in subset)
        summary["category_results"][category] = {
            "n": len(subset), "completed": sum(r["outcome"] == "completed" for r in subset),
            "predicted_tuples": sum(r["predicted_count"] for r in subset),
            "correct_abstention_rate": sum(r["predicted_count"] == 0 for r in subset)/len(subset)
                if complete and category != "positive" else None,
        }
    summary["execution_modes"] = dict(Counter(r.get("execution_mode", "not_returned") for r in rows))
    return summary


def run(args):
    if urlparse(args.base_url).hostname not in {"localhost", "127.0.0.1", "::1"}:
        raise ValueError("loopback API required")
    cases = make_cases()
    args.output_dir.mkdir(parents=True, exist_ok=False)
    raw = "".join(json.dumps(c, ensure_ascii=False)+"\n" for c in cases).encode()
    (args.output_dir/"controlled_cases.jsonl").write_bytes(raw)
    config = {"schema": "causal-acceptance-v1", "modes": {m: MODES[m] for m in args.modes},
              "dataset_sha256": digest(raw), "runner_sha256": digest(Path(__file__).read_bytes()),
              "runtime_image": args.runtime_image, "persist": False, "min_confidence": .5,
              "model_requested": "qwen2.5:3b", "server_model_deadline_ms": 2500,
              "prompt_version": "agent-explicit-two-edge-v1",
              "extractor_source_sha256": digest((Path(__file__).resolve().parents[2]/"internal/engines/causal_reasoning/entity_extractor.go").read_bytes()),
              "eligible_for_formal_report": False, "annotation_status": "synthetic_unreviewed",
              "claims": "controlled linguistic regression only; no reviewed holdout generalization claim"}
    write_json(args.output_dir/"config.json", config)
    session = requests.Session()
    session.trust_env = False
    token = os.environ.get("EVAL_TOKEN")
    if not token:
        password = os.environ.get("EVAL_PASSWORD")
        if not password: raise ValueError("set EVAL_PASSWORD or EVAL_TOKEN")
        response = session.post(args.base_url+"/api/auth/login", json={"user_id": os.environ.get("EVAL_USER_ID", "eval_user_001"), "password": password}, timeout=15)
        response.raise_for_status()
        token = response.json()["data"]["token"]
    session.headers["Authorization"] = "Bearer " + token
    started = datetime.now(timezone.utc).isoformat()
    summaries = {}
    for name in args.modes:
        rows = []
        with (args.output_dir/(name+".jsonl")).open("w", encoding="utf-8") as stream:
            for case in cases:
                t0 = time.perf_counter()
                try:
                    response = session.post(args.base_url+"/api/v1/causal/extract", json=dict(
                        MODES[name], text=case["text"], persist=False, min_confidence=.5), timeout=8)
                    try: payload = response.json()
                    except ValueError: payload = None
                    row = score(case, response.status_code, payload)
                    if isinstance(payload, dict):
                        execution = payload.get("execution") or {}
                        row["execution_mode"] = execution.get("mode")
                        row["model_name"] = execution.get("model")
                        row["model_status"] = execution.get("model_status")
                        row["fallback_reason"] = execution.get("fallback_reason")
                except requests.RequestException:
                    row = score(case, 0, {})
                    row["outcome"] = "transport_error"
                row.update(category=case["category"], latency_ms=(time.perf_counter()-t0)*1000)
                stream.write(json.dumps(row, ensure_ascii=False)+"\n")
                stream.flush()
                rows.append(row)
                if row["outcome"] == "side_effect_violation": raise RuntimeError("analysis request persisted data")
        summaries[name] = summarize(rows)
        print(name, json.dumps(summaries[name]), flush=True)
    summary = {"schema": "causal-acceptance-v1", "started_at": started,
               "ended_at": datetime.now(timezone.utc).isoformat(), "mode": "live",
               "evidence_level": "controlled_synthetic_unreviewed_live", "eligible_for_formal_report": False,
               "groups": summaries, "config_sha256": digest(json.dumps(config, sort_keys=True).encode()),
               "limitations": ["Hand-authored synthetic grammar suite, not independent human-reviewed validation.",
                   "Original frozen co-occurrence labels remain unchanged and need human adjudication.",
                   "Rules+PCCM currently shares candidate generation; equal extraction quality does not prove PMI gain.",
                   "Timeouts and HTTP errors disable F1 rather than being hidden or removed from denominator.",
                   "Correct abstention on negation/time subsets is not full causal relation classification accuracy."]}
    write_json(args.output_dir/"summary.json", summary)
    write_json(args.output_dir/"artifact_manifest.json", {p.name: digest(p.read_bytes()) for p in sorted(args.output_dir.iterdir()) if p.is_file()})
    return 0


if __name__ == "__main__":
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--base-url", default="http://127.0.0.1:8088")
    parser.add_argument("--output-dir", type=Path, required=True)
    parser.add_argument("--runtime-image", required=True)
    parser.add_argument("--modes", nargs="+", choices=MODES, default=list(MODES))
    raise SystemExit(run(parser.parse_args()))
