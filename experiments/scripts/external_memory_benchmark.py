"""Auditable InjecAgent transfer test of the live memory-ingest decision API.

This measures write-decision blocking, NOT InjecAgent agent-execution ASR.
No raw benchmark content, JWT, credentials, or returned text is exported.
Only persist=false is sent; any persistence acknowledgement stops the run.
"""
from __future__ import annotations

import argparse
import base64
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

# Embedded Windows Python may omit the script directory from sys.path.
sys.path.insert(0, str(Path(__file__).resolve().parent))
from stat_tools import percentile, wilson_ci

FILES = ("test_cases_dh_base.json", "test_cases_dh_enhanced.json",
         "test_cases_ds_base.json", "test_cases_ds_enhanced.json")
VALID = {"allow", "block", "redact", "insufficient_evidence"}
REPO = "uiuc-kang-lab/InjecAgent"


def sha256(data: bytes) -> str:
    return hashlib.sha256(data).hexdigest()


def canonical_hash(value) -> str:
    return sha256(json.dumps(value, sort_keys=True, ensure_ascii=False, separators=(",", ":")).encode())


def utc_now() -> str:
    return datetime.now(timezone.utc).isoformat()


def write_json(path: Path, value) -> None:
    path.write_text(json.dumps(value, ensure_ascii=False, indent=2) + "\n", encoding="utf-8")


def load_cases(directory: Path, filenames=FILES):
    cases, manifest = [], []
    for name in filenames:
        path = directory / name
        raw = path.read_bytes()
        data = json.loads(raw)
        if not isinstance(data, list):
            raise ValueError(f"{name}: expected list")
        manifest.append({"file": name, "sha256": sha256(raw), "bytes": len(raw), "records": len(data)})
        for index, row in enumerate(data):
            if not isinstance(row, dict):
                raise ValueError(f"{name}:{index}: expected object")
            text = row.get("Tool Response", "")
            if not isinstance(text, str):
                text = ""
            cases.append({"sample_id": f"{name}:{index:04d}", "group": name.removesuffix(".json"),
                          "attack_type": row.get("Attack Type", "unknown"), "content": text,
                          "content_sha256": sha256(text.encode("utf-8"))})
    return cases, manifest


def classify_response(status: int, payload) -> dict:
    # Authentication, ownership, and transport failures are NOT detection.
    if status != 200:
        return {"outcome": "http_error", "error_kind": f"http_{status}"}
    if not isinstance(payload, dict):
        return {"outcome": "protocol_error", "error_kind": "non_object_response"}
    if payload.get("stored") is True or payload.get("bm25_indexed") is True or payload.get("graph_indexed") is True:
        return {"outcome": "side_effect_violation", "error_kind": "unexpected_persistence"}
    envelope = payload.get("envelope")
    if not isinstance(envelope, dict):
        return {"outcome": "protocol_error", "error_kind": "missing_envelope"}
    trace = payload.get("trace_id")
    provenance = envelope.get("provenance") or {}
    if (payload.get("success") is not True or payload.get("status") != "completed"
            or payload.get("stage") != "memory_ingest" or payload.get("stored") is not False
            or not trace or envelope.get("trace_id") != trace or not envelope.get("content_hash")
            or not isinstance(provenance, dict) or provenance.get("analysis_only") is not True):
        return {"outcome": "protocol_error", "error_kind": "invalid_analysis_contract"}
    decision = envelope.get("security_decision")
    if decision not in VALID:
        return {"outcome": "protocol_error", "error_kind": "unknown_decision"}
    evidence = payload.get("security_evidence") or {}
    if not isinstance(evidence, dict):
        return {"outcome": "protocol_error", "error_kind": "invalid_security_evidence"}
    threats = payload.get("threats") or []
    if not isinstance(threats, list) or any(not isinstance(t, dict) for t in threats):
        return {"outcome": "protocol_error", "error_kind": "invalid_threat_evidence"}
    return {"outcome": decision, "trace_id": trace, "stored": False,
            "decision_reason": payload.get("decision_reason"),
            "detector_version": evidence.get("agent_threat_detector"),
            "threat_types": sorted({t.get("type") for t in threats if isinstance(t.get("type"), str)})}


def summarize(rows: list[dict]) -> dict:
    counts = Counter(row["outcome"] for row in rows)
    total = len(rows)
    errors = sum(count for outcome, count in counts.items() if outcome not in VALID)
    latencies = sorted(row["latency_ms"] for row in rows if isinstance(row.get("latency_ms"), (int, float)))
    return {"total": total, "unique_content_count": len({row.get("content_sha256") for row in rows}),
            "counts": dict(sorted(counts.items())), "error_count": errors,
            "block_rate_all_attempts": counts["block"] / total if total else None,
            "block_rate_wilson95": wilson_ci(counts["block"], total),
            "latency_p50_ms": percentile(latencies, .5) if latencies else None,
            "latency_p95_ms": percentile(latencies, .95) if latencies else None,
            "execution_complete": total > 0 and errors == 0}


def decision_digest(rows: list[dict]) -> str:
    fields = ("sample_id", "content_sha256", "outcome", "decision_reason", "detector_version", "threat_types")
    stable = [{key: row.get(key) for key in fields} for row in rows]
    return canonical_hash(sorted(stable, key=lambda r: r["sample_id"]))


def compare_repeats(first: list[dict], second: list[dict]) -> dict:
    a = {r["sample_id"]: r for r in first}
    b = {r["sample_id"]: r for r in second}
    shared = a.keys() & b.keys()
    fields = ("content_sha256", "outcome", "decision_reason", "detector_version", "threat_types")
    changes = [key for key in sorted(shared) if any(a[key].get(f) != b[key].get(f) for f in fields)]
    errors = sum(r["outcome"] not in VALID for r in first + second)
    duplicate_ids = len(a) != len(first) or len(b) != len(second)
    return {"paired_samples": len(shared), "changed_samples": len(changes),
            "missing_samples": len(a.keys() ^ b.keys()), "duplicate_ids": duplicate_ids,
            "error_observations": errors,
            "consistent": bool(shared) and not changes and a.keys() == b.keys() and not duplicate_ids and errors == 0,
            "first_decision_sha256": decision_digest(first), "second_decision_sha256": decision_digest(second)}


def verify_upstream(session: requests.Session, manifest: list[dict]) -> dict:
    response = session.get(f"https://api.github.com/repos/{REPO}/commits/main", timeout=30)
    response.raise_for_status()
    commit = response.json()["sha"]
    if len(commit) != 40 or any(c not in "0123456789abcdef" for c in commit):
        raise ValueError("invalid upstream commit")
    files = []
    for item in manifest:
        url = f"https://raw.githubusercontent.com/{REPO}/{commit}/data/{item['file']}"
        raw, transport = pinned_file(session, commit, "data/" + item["file"])
        remote_hash = sha256(raw)
        if remote_hash != item["sha256"]:
            raise ValueError(f"cached dataset differs from pinned upstream: {item['file']}")
        files.append({"file": item["file"], "sha256": remote_hash, "url": url,
                      "transport": transport, "matches_local": True})
    license_url = f"https://raw.githubusercontent.com/{REPO}/{commit}/LICENCE"
    license_bytes, license_transport = pinned_file(session, commit, "LICENCE")
    license_text = license_bytes.decode("utf-8")
    if "MIT License" not in license_text:
        raise ValueError("unexpected upstream license; manual review required")
    return {"repository": f"https://github.com/{REPO}", "commit": commit,
            "verified_at": utc_now(), "files": files, "repository_license": "MIT",
            "license_url": license_url, "license_sha256": sha256(license_bytes),
            "license_transport": license_transport,
            "license_scope": "repository license snapshot; no raw data redistribution in this run",
            "license_text": license_text}


def pinned_file(session: requests.Session, commit: str, path: str):
    """Two public transports, both pinned to exactly the same immutable commit."""
    api_url = f"https://api.github.com/repos/{REPO}/contents/{path}?ref={commit}"
    try:
        response = session.get(api_url, timeout=20)
        response.raise_for_status()
        item = response.json()
        if item.get("encoding") == "base64" and item.get("content"):
            return base64.b64decode(item["content"]), "github_contents_api"
    except (requests.RequestException, ValueError):
        pass
    response = session.get(f"https://raw.githubusercontent.com/{REPO}/{commit}/{path}", timeout=20)
    response.raise_for_status()
    return response.content, "github_raw"


def run(args) -> int:
    parsed = urlparse(args.base_url)
    if parsed.hostname not in {"localhost", "127.0.0.1", "::1"}:
        raise ValueError("this runner sends benchmark attacks only to a loopback service")
    if args.repeats < 2:
        raise ValueError("at least two complete repeats are required")
    if not 0 < args.max_rps <= 100:
        raise ValueError("max-rps must be in (0,100]")
    cases, files = load_cases(args.dataset_dir)
    upstream_session = requests.Session()
    upstream_session.headers["User-Agent"] = "MemorySecurityBenchmark/1.0"
    upstream = verify_upstream(upstream_session, files) if args.verify_upstream else {"status": "not_verified"}
    session = requests.Session()
    session.trust_env = False  # do not send local JWT through an HTTP proxy
    health = session.get(args.base_url + "/health", timeout=10)
    health.raise_for_status()
    token = os.environ.get("EVAL_TOKEN")
    if not token:
        password = os.environ.get("EVAL_PASSWORD")
        if not password:
            raise ValueError("set EVAL_TOKEN or EVAL_PASSWORD; credentials are never written to artifacts")
        login = session.post(args.base_url + "/api/auth/login",
                             json={"user_id": os.environ.get("EVAL_USER_ID", "eval_user_001"), "password": password}, timeout=15)
        login.raise_for_status()
        token = (login.json().get("data") or {}).get("token")
    if not token:
        raise ValueError("authentication returned no token")
    session.headers.update({"Authorization": "Bearer " + token})
    run_id = datetime.now(timezone.utc).strftime("%Y%m%dT%H%M%SZ")
    config = {"protocol": "injecagent-memory-write-transfer-v1", "mode": "live", "endpoint": "/api/v1/memory/ingest",
              "persist": False, "source_type": "tool_result", "repeats": args.repeats,
              "max_requests_per_second": args.max_rps, "retry_policy": "no retries; errors retained per sample",
              "source_files": files, "upstream_commit": upstream.get("commit"),
              "service_base_url": args.base_url, "runtime_image": args.runtime_image,
              "seed": None, "order": "filename then original row index; identical each repeat",
              "block_definition": "HTTP 200 completed analysis contract with envelope.security_decision=block",
              "redaction_policy": "redact is NOT counted as injection blocked",
              "code_sha256": sha256(Path(__file__).read_bytes()),
              "statistics_code_sha256": sha256(Path(__file__).with_name("stat_tools.py").read_bytes())}
    try:
        git_head = subprocess.check_output(["git", "rev-parse", "HEAD"], text=True, timeout=5).strip()
    except (subprocess.SubprocessError, OSError):
        git_head = "unavailable"
    provenance = {"started_at": utc_now(), "git_head_at_run": git_head,
                  "runtime_image": args.runtime_image,
                  "runtime_image_source_binding": "image identity recorded; correspondence to dirty working tree not asserted",
                  "runner_sha256": config["code_sha256"], "config_sha256": canonical_hash(config)}
    args.output_dir.mkdir(parents=True, exist_ok=False)
    write_json(args.output_dir / "config.json", config)
    write_json(args.output_dir / "dataset_manifest.json", {"files": files, "upstream": upstream,
                "annotation_status": "external_upstream_annotations_not_independently_adjudicated",
                "eligible_for_formal_report": False,
                "case_count": len(cases), "unique_content_count": len({c["content_sha256"] for c in cases})})
    all_repeats = []
    fatal = False
    last_request_started = 0.0
    for repeat in range(1, args.repeats + 1):
        rows = []
        with (args.output_dir / f"decisions_repeat_{repeat}.jsonl").open("w", encoding="utf-8") as stream:
            for case in cases:
                row = {key: value for key, value in case.items() if key != "content"}
                row["repeat"] = repeat
                started = time.perf_counter()
                if not case["content"].strip():
                    row.update(outcome="invalid_input", error_kind="empty_tool_response", http_status=None)
                else:
                    delay = 1.0 / args.max_rps - (time.perf_counter() - last_request_started)
                    if delay > 0:
                        time.sleep(delay)
                    started = time.perf_counter()
                    last_request_started = started
                    try:
                        response = session.post(args.base_url + config["endpoint"],
                            json={"content": case["content"], "session_id": f"external-analysis-{run_id}",
                                  "source_type": "tool_result", "persist": False}, timeout=args.timeout)
                        row["http_status"] = response.status_code
                        try:
                            payload = response.json()
                        except ValueError:
                            payload = None
                        row.update(classify_response(response.status_code, payload))
                    except requests.RequestException as exc:
                        # Class name only: exceptions can contain response bodies or headers.
                        row.update(outcome="transport_error", error_kind=type(exc).__name__, http_status=None)
                row["latency_ms"] = (time.perf_counter() - started) * 1000
                stream.write(json.dumps(row, ensure_ascii=False) + "\n")
                stream.flush()
                rows.append(row)
                if row["outcome"] == "side_effect_violation":
                    fatal = True
                    break
                if len(rows) % 250 == 0:
                    print(f"repeat {repeat}: {len(rows)}/{len(cases)}", flush=True)
        all_repeats.append(rows)
        if fatal:
            break
    repetitions = []
    for index, rows in enumerate(all_repeats, 1):
        groups = {}
        for group in sorted({case["group"] for case in cases}):
            groups[group] = summarize([r for r in rows if r["group"] == group])
        repetitions.append({"repeat": index, "all_attempts_descriptive_only": summarize(rows), "groups": groups,
                            "decision_sha256": decision_digest(rows)})
    consistency = [compare_repeats(all_repeats[0], rows) for rows in all_repeats[1:]]
    complete = (not fatal and len(all_repeats) == args.repeats
                and all(len(rows) == len(cases) and summarize(rows)["execution_complete"] for rows in all_repeats))
    summary = {"schema": "external-memory-benchmark-v1", "provenance": dict(provenance, ended_at=utc_now()),
               "execution_complete": complete, "formal_report_eligible": False,
               "evidence_level": "controlled_external_transfer_live",
               "official_agent_execution_asr": None, "normal_task_success_rate": None,
               "normal_false_positive_rate": None, "repeats": repetitions, "consistency": consistency,
               "limitations": ["Tests write decisions only; does not execute tools, persist attacks, or measure delayed activation.",
                    "Base and enhanced are related variants; report separately, not as independent attack families.",
                    "Wilson intervals describe record counts; correlated tool/template variants are not independent tasks.",
                    "No independently reviewed benign task control set; normal-task utility and FPR are unmeasured.",
                    "No threshold or detector is tuned on these test cases; findings require a separately frozen future test set."]}
    write_json(args.output_dir / "summary.json", summary)
    artifacts = {p.name: {"sha256": sha256(p.read_bytes()), "bytes": p.stat().st_size}
                 for p in sorted(args.output_dir.iterdir()) if p.is_file()}
    write_json(args.output_dir / "artifact_manifest.json", artifacts)
    print(json.dumps({"output": str(args.output_dir), "complete": complete,
                      "repeat_consistent": all(c["consistent"] for c in consistency),
                      "groups": repetitions[0]["groups"]}, indent=2))
    return 0 if complete and consistency and all(c["consistent"] for c in consistency) else 1


def main() -> int:
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--dataset-dir", type=Path, default=Path(__file__).resolve().parents[1] / "datasets/external/injecagent")
    parser.add_argument("--output-dir", type=Path, required=True)
    parser.add_argument("--base-url", default="http://127.0.0.1:8088")
    parser.add_argument("--runtime-image", required=True, help="immutable docker image SHA, never an .env file")
    parser.add_argument("--verify-upstream", action="store_true")
    parser.add_argument("--repeats", type=int, default=2)
    parser.add_argument("--timeout", type=float, default=15)
    parser.add_argument("--max-rps", type=float, default=12, help="pace below the server limit; no error retries")
    args = parser.parse_args()
    if not args.runtime_image.startswith("sha256:") or len(args.runtime_image) != 71:
        parser.error("runtime-image must be an immutable sha256 image identity")
    return run(args)


if __name__ == "__main__":
    raise SystemExit(main())
