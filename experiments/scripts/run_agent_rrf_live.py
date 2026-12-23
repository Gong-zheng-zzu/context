"""Real Agent three-source retrieval with paired, same-text source ablations.

Creates only a new synthetic evaluation session through the protected ingest
API. No archived corpus, human review state or previous result is overwritten.
The vector/BM25 baselines use the independent source rankings from the SAME
request; this is a paired source ablation, not independently timed API runs.
"""
from __future__ import annotations

import argparse
import csv
from collections import Counter
from datetime import datetime, timezone
import hashlib
import json
import math
import os
import random
from pathlib import Path
import subprocess
import time

import requests


SOURCES = ("vector", "bm25", "graph_2hop")


def digest(value):
    if isinstance(value, str):
        value = value.encode("utf-8")
    return hashlib.sha256(value).hexdigest()


def canonical_digest(value):
    return digest(json.dumps(value, ensure_ascii=False, sort_keys=True, separators=(",", ":")))


def build_dataset(run_id):
    documents, queries = [], []
    regions = ("northern", "western", "coastal", "central", "eastern")
    for index in range(100):
        project = f"atlas{index:03d}"
        connector = ("redis", "postgres", "objectstore", "kafka", "sqlite")[index % 5]
        records = {
            "retention": f"Project {project} retention policy: event snapshots expire after {7 + index % 9} days. Archived snapshots follow the same retention schedule.",
            "connector": f"Project {project} connector configuration: the primary event transport is {connector}. Connection retries use exponential backoff.",
            "incident": f"Project {project} indexing outage resolution: rebuild the lexical index and replay the checkpoint. The incident was caused by stale checkpoint metadata.",
            "region": f"Project {project} deployment region: the {regions[index % 5]} cluster hosts its isolated workspace. Regional failover is disabled.",
            "audit": f"Project {project} audit procedure: validate the previous event hash before accepting the next trace. The verifier checks hash-chain continuity.",
        }
        for kind, content in records.items():
            documents.append({"doc_id": f"{run_id}-{project}-{kind}", "project": project, "kind": kind,
                              "content": content, "content_sha256": digest(content)})
        for kind, query in (
            ("retention", f"What retention period is configured for {project} snapshots?"),
            ("connector", f"Which primary event transport does project {project} use?"),
            ("incident", f"How was the {project} indexing outage resolved?"),
        ):
            queries.append({"query_id": f"{project}-{kind}", "query": query,
                            "query_sha256": digest(query), "relevant_doc_ids": [f"{run_id}-{project}-{kind}"]})
    return documents, queries


def score_ranking(ranking, relevant, k=5):
    # Unknown document IDs consume their original rank. Never filter unknown
    # IDs then backfill top-k as the historical LoCoMo runner did.
    top = ranking[:k]
    relevant = set(relevant)
    unique_hits = set(top) & relevant
    reciprocal = next((1 / (index + 1) for index, doc in enumerate(top) if doc in relevant), 0)
    dcg = sum(1 / math.log2(index + 2) for index, doc in enumerate(top) if doc in relevant and doc not in top[:index])
    ideal = sum(1 / math.log2(index + 2) for index in range(min(k, len(relevant))))
    return {"mrr": reciprocal, "recall_at_5": len(unique_hits) / len(relevant),
            "precision_at_5": len(unique_hits) / k, "ndcg_at_5": dcg / ideal if ideal else 0}


def paired_project_bootstrap(rows, repetitions=10000, seed=20261031):
    groups = {}
    for row in rows:
        groups.setdefault(row["query_id"].split("-")[0], []).append(row)
    if not groups:
        return {"status": "not_run", "clusters": 0}
    grouped = list(groups.values())
    rng = random.Random(seed)
    deltas = []
    for _ in range(repetitions):
        sample = [row for _ in grouped for row in rng.choice(grouped)]
        deltas.append(sum(row["metrics"]["agent_rrf"]["mrr"] - row["metrics"]["vector"]["mrr"] for row in sample) / len(sample))
    deltas.sort()
    return {"status": "exploratory_synthetic", "clusters": len(grouped), "repetitions": repetitions, "seed": seed,
            "delta_mrr_ci95": [deltas[int(repetitions * .025)], deltas[min(repetitions - 1, int(repetitions * .975))]]}


def validate_retrieval(payload, hashes):
    metadata = payload.get("retrieval_metadata") or {}
    if metadata.get("retrieval_source_contract") != "agent_memory_v1" or metadata.get("retrieval_contract_execution_status") != "executed":
        raise ValueError("current Agent source contract was not executed")
    for key in ("source_statuses", "source_rankings", "source_latency_ms", "source_content_hashes"):
        if set(metadata.get(key, {})) != set(SOURCES):
            raise ValueError(f"missing or mixed source evidence: {key}")
    for source in SOURCES:
        ranks = metadata["source_rankings"][source]
        for doc_id, rank in ranks.items():
            if type(rank) is not int or rank < 1:
                raise ValueError("invalid source rank")
            if doc_id not in hashes or metadata["source_content_hashes"][source].get(doc_id) != hashes[doc_id]:
                raise ValueError("source document is outside the seeded corpus or text hashes differ")
        latency = metadata["source_latency_ms"][source]
        if type(latency) not in (int, float) or not math.isfinite(latency) or latency < 0:
            raise ValueError("invalid source latency")
    for item in payload.get("contexts", []):
        if item.get("doc_id") not in hashes:
            raise ValueError("unknown returned doc_id; refusing rank backfill")
    return metadata


def write_json(path, value):
    path.write_text(json.dumps(value, ensure_ascii=False, indent=2) + "\n", encoding="utf-8")


def authenticate(session, base_url):
    token = os.environ.get("EVAL_TOKEN")
    if not token:
        password = os.environ.get("EVAL_PASSWORD")
        if not password:
            raise ValueError("EVAL_TOKEN or EVAL_USER_ID/EVAL_PASSWORD is required")
        response = session.post(base_url + "/api/auth/login", json={"user_id": os.environ.get("EVAL_USER_ID", "eval_user_001"), "password": password}, timeout=20)
        response.raise_for_status()
        token = response.json()["data"]["token"]
    session.headers["Authorization"] = "Bearer " + token


def request_json(session, method, url, **kwargs):
    # A 429 is a transport/protocol failure rather than a retrieval miss; retry
    # is explicitly recorded and never counted as a successful first request.
    retries = 0
    while True:
        started = time.perf_counter()
        response = session.request(method, url, timeout=45, **kwargs)
        elapsed = (time.perf_counter() - started) * 1000
        if response.status_code == 429 and retries < 3:
            retries += 1
            time.sleep(2)
            continue
        response.raise_for_status()
        return response.json(), elapsed, retries


def main():
    parser = argparse.ArgumentParser()
    parser.add_argument("--base-url", default="http://localhost:8088")
    parser.add_argument("--output-dir", type=Path, required=True)
    parser.add_argument("--run-id", default="agent-rrf-" + datetime.now(timezone.utc).strftime("%Y%m%dT%H%M%SZ"))
    parser.add_argument("--limit-documents", type=int, default=500)
    parser.add_argument("--limit-queries", type=int, default=300)
    args = parser.parse_args()
    if args.output_dir.exists() and any(args.output_dir.iterdir()):
        raise ValueError("output directory must be new; archived results are never overwritten")
    args.output_dir.mkdir(parents=True, exist_ok=True)
    started = datetime.now(timezone.utc).isoformat()
    documents, queries = build_dataset(args.run_id)
    documents = documents[:args.limit_documents]
    doc_ids = {row["doc_id"] for row in documents}
    queries = [query for query in queries if set(query["relevant_doc_ids"]) <= doc_ids][:args.limit_queries]
    write_json(args.output_dir / "corpus.json", documents)
    write_json(args.output_dir / "queries.json", queries)
    hashes = {row["doc_id"]: row["content_sha256"] for row in documents}
    session = requests.Session()
    session.trust_env = False
    authenticate(session, args.base_url)
    seed_rows, rows = [], []
    try:
        for index, doc in enumerate(documents):
            payload, elapsed, retries = request_json(session, "POST", args.base_url + "/api/v1/memory/ingest", json={"content": doc["content"], "session_id": args.run_id, "doc_id": doc["doc_id"], "source_type": "document", "persist": True})
            envelope = payload.get("envelope") or {}
            if not payload.get("stored") or envelope.get("content_hash") != doc["content_sha256"]:
                raise ValueError("ingest did not persist the exact screened corpus text")
            seed_rows.append({"doc_id": doc["doc_id"], "content_sha256": doc["content_sha256"], "trace_id": payload.get("trace_id"),
                              "envelope": envelope, "bm25_indexed": payload.get("bm25_indexed"), "durable_graph_status": payload.get("durable_graph_status"),
                              "latency_ms": elapsed, "http_429_retries": retries,
                              "replica_write_status": payload.get("replica_write_status"),
                              "persistence_evidence": {key: value for key, value in payload.items() if "persistent" in key or "timeline" in key or "neo4j" in key or "durable_graph" in key}})
            if (index + 1) % 50 == 0:
                print(f"seeded {index + 1}/{len(documents)}", flush=True)
        write_json(args.output_dir / "seed_verification.json", seed_rows)
        for index, query in enumerate(queries):
            payload, elapsed, retries = request_json(session, "POST", args.base_url + "/api/v1/memory/retrieve", json={"query": query["query"], "session_id": args.run_id, "limit": 5})
            metadata = validate_retrieval(payload, hashes)
            rankings = {source: sorted(metadata["source_rankings"][source], key=metadata["source_rankings"][source].get) for source in SOURCES}
            rankings["agent_rrf"] = [item["doc_id"] for item in payload.get("contexts", [])]
            # Graph evidence omits the persisted content to keep report exports
            # focused on provenance; synthetic corpus is separately hashed.
            paths = metadata.get("graph_paths") or {}
            metadata["graph_paths"] = {doc: {key: value for key, value in path.items() if key != "content"} for doc, path in paths.items()}
            rows.append({"query_id": query["query_id"], "query_sha256": query["query_sha256"], "relevant_doc_ids": query["relevant_doc_ids"],
                         "trace_id": payload.get("trace_id"), "rankings": rankings, "retrieval_metadata": metadata,
                         "metrics": {method: score_ranking(ranking, query["relevant_doc_ids"]) for method, ranking in rankings.items()},
                         "api_wall_clock_latency_ms": elapsed, "http_429_retries": retries})
            if (index + 1) % 50 == 0:
                print(f"queried {index + 1}/{len(queries)}", flush=True)
    finally:
        write_json(args.output_dir / "seed_verification.json", seed_rows)
        (args.output_dir / "query_results.jsonl").write_text("".join(json.dumps(row, ensure_ascii=False) + "\n" for row in rows), encoding="utf-8")
    modes = Counter(row["retrieval_metadata"]["retrieval_fusion_mode"] for row in rows)
    summary = {"schema_version": 1, "run_id": args.run_id, "started_at": started, "ended_at": datetime.now(timezone.utc).isoformat(),
               "annotation_status": "synthetic_unreviewed", "eligible_for_formal_report": False, "evidence_level": "controlled_live_synthetic",
               "protocol": "paired_source_ablation_from_same_live_request", "not_independent_api_latency_comparison": True,
               "corpus_count": len(documents), "query_count": len(queries), "completed_queries": len(rows), "fusion_mode_counts": dict(modes),
               "config": {"top_k": 5, "candidate_pool_per_source": 30, "rrf_k": 60, "weights": {source: 1 for source in SOURCES}},
               "metrics_all_queries": {}, "metrics_three_source_only": {}, "failed_query_ids": [],
               "limitations": ["Synthetic templated corpus; labels were generated, not double-reviewed.", "Source snapshots share one request; this is a paired ablation, not independent timing runs.", "Graph uses deterministic term co-occurrence, not verified causal relations."]}
    for key, subset in (("metrics_all_queries", rows), ("metrics_three_source_only", [row for row in rows if row["retrieval_metadata"]["retrieval_fusion_mode"] == "rrf_3_sources"])):
        for method in (*SOURCES, "agent_rrf"):
            summary[key][method] = {metric: sum(row["metrics"][method][metric] for row in subset) / len(subset) if subset else None for metric in ("mrr", "recall_at_5", "precision_at_5", "ndcg_at_5")}
            summary[key][method]["denominator"] = len(subset)
    summary["config_sha256"] = canonical_digest(summary["config"])
    summary["paired_cluster_bootstrap"] = paired_project_bootstrap(rows)
    summary["source_status_counts"] = {source: dict(Counter(row["retrieval_metadata"]["source_statuses"][source] for row in rows)) for source in SOURCES}
    summary["graph_path_length_counts"] = dict(Counter(str(path.get("path_length")) for row in rows for path in row["retrieval_metadata"].get("graph_paths", {}).values()))
    summary["seed_replica_status_counts"] = dict(Counter(row.get("replica_write_status", "missing") for row in seed_rows))
    summary["source_latency_ms"] = {}
    for source in (*SOURCES, "api_wall_clock"):
        values = sorted(row["api_wall_clock_latency_ms"] if source == "api_wall_clock" else row["retrieval_metadata"]["source_latency_ms"][source] for row in rows)
        summary["source_latency_ms"][source] = {"p50": values[len(values)//2] if values else None, "p95": values[min(len(values)-1, math.ceil(len(values)*.95)-1)] if values else None}
    for name in ("corpus.json", "queries.json", "seed_verification.json", "query_results.jsonl"):
        summary.setdefault("artifact_sha256", {})[name] = digest((args.output_dir / name).read_bytes())
    try:
        summary["git_commit"] = subprocess.check_output(["git", "rev-parse", "HEAD"], text=True).strip()
        summary["container_image_id"] = subprocess.check_output(["docker", "inspect", "context-keeper", "--format", "{{.Image}}"], text=True).strip()
    except (OSError, subprocess.CalledProcessError):
        summary["runtime_fingerprint_status"] = "incomplete"
    write_json(args.output_dir / "summary.json", summary)
    with (args.output_dir / "metrics.csv").open("w", encoding="utf-8-sig", newline="") as handle:
        writer = csv.DictWriter(handle, fieldnames=["method", "denominator", "mrr", "recall_at_5", "precision_at_5", "ndcg_at_5"])
        writer.writeheader()
        for method, metrics in summary["metrics_all_queries"].items():
            writer.writerow({"method": method, **metrics})
    write_json(args.output_dir / "manifest.json", {"dataset": "agent_rrf_synthetic_v1", "annotation_status": "synthetic_unreviewed", "eligible_for_formal_report": False,
               "license": "project-generated synthetic text", "seed": 20261031, "generator_sha256": digest(Path(__file__).read_bytes()),
               "artifact_sha256": summary["artifact_sha256"], "run_config_sha256": summary["config_sha256"], "container_image_id": summary.get("container_image_id")})
    print(json.dumps({"completed_queries": len(rows), "fusion_modes": modes, "metrics": summary["metrics_all_queries"]}, ensure_ascii=False), flush=True)


if __name__ == "__main__":
    main()
