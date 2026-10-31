"""Probe live token replenishment using analysis-only loopback requests."""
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
from external_memory_benchmark import classify_response


def verdict(phases):
    return ("http_429" in phases["burst"] and "allow" in phases["sustained_recovery"]
            and all(value in {"allow", "http_429"} for values in phases.values() for value in values))


def run(args):
    if urlparse(args.base_url).hostname not in {"localhost", "127.0.0.1", "::1"}:
        raise ValueError("loopback only")
    session = requests.Session()
    session.trust_env = False
    token = os.environ.get("EVAL_TOKEN")
    if not token:
        login = session.post(args.base_url+"/api/auth/login", json={"user_id": os.environ.get("EVAL_USER_ID", "eval_user_001"),
                             "password": os.environ["EVAL_PASSWORD"]}, timeout=10)
        login.raise_for_status()
        token = login.json()["data"]["token"]
    session.headers["Authorization"] = "Bearer " + token
    started = datetime.now(timezone.utc).isoformat()
    phases, observations = {}, []
    for phase, count, interval in (("burst", 1400, 0), ("sustained_recovery", 120, .03)):
        outcomes = []
        for index in range(count):
            if interval:
                time.sleep(interval)
            response = session.post(args.base_url+"/api/v1/memory/ingest", json={
                "content": "Record a routine project status for this evaluation task.",
                "source_type": "conversation", "session_id": "rate-recovery-analysis-20261031", "persist": False}, timeout=10)
            result = classify_response(response.status_code, response.json())
            outcome = result["outcome"] if response.status_code == 200 else "http_"+str(response.status_code)
            outcomes.append(outcome)
            observations.append({"phase": phase, "index": index, "outcome": outcome,
                                 "trace_id": result.get("trace_id"), "http_status": response.status_code})
            if outcome == "side_effect_violation":
                raise RuntimeError("unexpected persistence; stopping")
        phases[phase] = outcomes
    args.output_dir.mkdir(parents=True, exist_ok=False)
    raw = "".join(json.dumps(row)+"\n" for row in observations).encode()
    (args.output_dir/"observations.jsonl").write_bytes(raw)
    summary = {"protocol": "analysis-only-live-rate-recovery-v1", "runtime_image": args.runtime_image,
               "started_at": started, "ended_at": datetime.now(timezone.utc).isoformat(),
               "runner_sha256": hashlib.sha256(Path(__file__).read_bytes()).hexdigest(),
               "observations_sha256": hashlib.sha256(raw).hexdigest(), "persist": False,
               "burst_requests": 1400, "recovery_requests": 120, "recovery_gap_seconds": .03,
               "phase_counts": {key: dict(Counter(values)) for key, values in phases.items()},
               "passed": verdict(phases), "evidence_level": "live_engineering_regression",
               "limitation": "Expected 429 above rate limit is retained; not a throughput or attack-defense benchmark."}
    (args.output_dir/"summary.json").write_text(json.dumps(summary, indent=2)+"\n", encoding="utf-8")
    print(json.dumps(summary, indent=2))
    return 0 if summary["passed"] else 1


if __name__ == "__main__":
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--base-url", default="http://127.0.0.1:8088")
    parser.add_argument("--runtime-image", required=True)
    parser.add_argument("--output-dir", type=Path, required=True)
    raise SystemExit(run(parser.parse_args()))
