#!/usr/bin/env python3
"""Bounded synthetic deletion acceptance with independent database observations.

Uses a regular authenticated evaluation identity and random, reserved sessions.
Never changes existing evaluation sessions. Optional missing-replica seeding is
reported separately from generic ingestion; it does not certify ingest wiring.
Secrets are read in memory, never included in reports or command output.
"""

from __future__ import annotations

import argparse
import hashlib
import hmac
import json
import os
import re
import secrets
import subprocess
from datetime import datetime, timezone
from pathlib import Path

import requests

DIRECT_STORES = ("qdrant", "neo4j", "timescaledb")
REQUIRED_API_STORES = (*DIRECT_STORES, "bm25_index", "session_file_cache")
USER = "eval_user_001"


def digest(value):
    return hashlib.sha256(json.dumps(value, sort_keys=True, ensure_ascii=False,
                                     separators=(",", ":")).encode()).hexdigest()


def validate_session(session):
    if not re.fullmatch(r"acceptdel_(target|control)_[a-f0-9]{32}", session):
        raise ValueError("only fresh reserved synthetic deletion scopes are permitted")
    return session


def verify_independent_counts(target, control_before, control_after):
    return all(type(target.get(store)) is int and target[store] == 0
               and type(control_before.get(store)) is int and control_before[store] > 0
               and control_after.get(store) == control_before[store]
               for store in DIRECT_STORES)


def unwrap(value):
    for _ in range(4):
        if not isinstance(value, dict):
            return {}
        nested = value.get("result", value.get("data"))
        if not isinstance(nested, dict):
            return value
        value = nested
    return value


def safe_response(value):
    value = unwrap(value)
    keys = ("complete", "idempotent", "trace_id", "verification_id", "verified_at",
            "scope_sha256", "evidence_sha256", "control_scope_status")
    output = {key: value[key] for key in keys if key in value}
    output["stores"] = [{key: item[key] for key in ("store", "status", "before", "after", "deleted")
                         if key in item} for item in value.get("stores", []) if isinstance(item, dict)]
    return output


def verify_idempotent_response(value):
    stores = {item.get("store"): item for item in value.get("stores", [])}
    return value.get("complete") is True and value.get("idempotent") is True and all(
        store in stores and stores[store].get("status") == "deleted"
        and all(type(stores[store].get(field)) is int and stores[store][field] == 0
                for field in ("before", "after", "deleted"))
        for store in REQUIRED_API_STORES)


def verify_api_counts(before, deleted, control_before, control_after):
    def stores(value):
        return {item.get("store"): item for item in value.get("stores", [])}
    pre, post, control_pre, control_post = map(stores, (before, deleted, control_before, control_after))
    return deleted.get("complete") is True and all(
        name in pre and name in post and name in control_pre and name in control_post
        and type(pre[name].get("before")) is int and pre[name]["before"] > 0
        and post[name].get("status") == "deleted" and post[name].get("after") == 0
        and control_pre[name].get("before", 0) > 0
        and control_pre[name]["before"] == control_post[name].get("before")
        for name in REQUIRED_API_STORES)


def inspect_container(name):
    result = subprocess.run(["docker", "inspect", name], capture_output=True, text=True, check=True)
    info = json.loads(result.stdout)[0]
    env = dict(item.split("=", 1) for item in info["Config"]["Env"] if "=" in item)
    return info, env


class LiveAcceptance:
    def __init__(self, base_url):
        self.base_url = base_url.rstrip("/")
        self.info, self.env = inspect_container("context-keeper")
        self.workspace = "acceptance-" + secrets.token_hex(16)
        self.headers = {}
        self.http = requests.Session()

    def login(self):
        password = os.getenv("EVAL_PASSWORD", "")
        if not password:
            credentials = self.env.get("DEMO_AUTH_CREDENTIALS", "")
            pairs = dict(item.split(":", 1) for item in credentials.split(",") if ":" in item)
            password = pairs.get(USER, self.env.get("DEMO_AUTH_PASSWORD", ""))
        response = self.http.post(self.base_url + "/api/auth/login", json={
            "user_id": USER, "password": password, "workspace_id": self.workspace}, timeout=30)
        if response.status_code != 200:
            raise RuntimeError(f"regular evaluation login HTTP {response.status_code}")
        token = unwrap(response.json()).get("token")
        if not token:
            raise RuntimeError("login missing token")
        self.headers = {"Authorization": "Bearer " + token}

    def api(self, method, path, body=None):
        response = self.http.request(method, self.base_url + path, headers=self.headers,
                                     json=body, timeout=120)
        if response.status_code != 200:
            raise RuntimeError(f"{method} protected API HTTP {response.status_code}")
        return response.json()

    def neo4j(self, statement, parameters=None):
        response = self.http.post("http://127.0.0.1:7474/db/neo4j/tx/commit",
                                  auth=(self.env.get("NEO4J_USERNAME", "neo4j"), self.env.get("NEO4J_PASSWORD", "")),
                                  json={"statements": [{"statement": statement, "parameters": parameters or {}}]}, timeout=30)
        if response.status_code != 200 or response.json().get("errors"):
            raise RuntimeError("independent Neo4j observation failed")
        return response.json()["results"][0]["data"]

    def sql(self, statement):
        # SQL is passed on stdin; credentials remain inside the DB container.
        command = ['docker', 'exec', '-i', 'context-keeper-timescaledb', 'sh', '-c',
                   'PGPASSWORD="$POSTGRES_PASSWORD" psql -X -A -t -v ON_ERROR_STOP=1 -U "$POSTGRES_USER" -d context_keeper_timeline']
        result = subprocess.run(command, input=statement, capture_output=True, text=True)
        if result.returncode:
            raise RuntimeError("independent Timescale observation failed")
        return result.stdout.strip()

    def counts(self, session):
        validate_session(session)
        collection = self.env["VECTOR_DB_COLLECTION"]
        response = self.http.post(f"http://127.0.0.1:6333/collections/{collection}/points/count", json={
            "exact": True, "filter": {"must": [
                {"key": "user_id", "match": {"value": USER}},
                {"key": "session_id", "match": {"value": session}}]}}, timeout=30)
        response.raise_for_status()
        graph = self.neo4j("MATCH (n {user_id:$user,session_id:$session}) RETURN count(n)",
                           {"user": USER, "session": session})
        edges = self.neo4j("MATCH ()-[r {user_id:$user,session_id:$session}]->() RETURN count(r)",
                           {"user": USER, "session": session})
        timeline = self.sql(f"SELECT count(*) FROM timeline_events WHERE user_id='{USER}' AND session_id='{session}';")
        return {"qdrant": response.json()["result"]["count"], "neo4j": graph[0]["row"][0] + edges[0]["row"][0],
                "timescaledb": int(timeline)}

    def seed_missing(self, session, counts):
        validate_session(session)
        if counts["neo4j"] == 0:
            self.neo4j("CREATE (n:AcceptanceMemory {user_id:$user,session_id:$session,workspace:$workspace,"
                       "name:'synthetic acceptance memory',doc_ids:[$doc]}) RETURN count(n)",
                       {"user": USER, "session": session, "workspace": self.workspace, "doc": "synthetic-" + session})
        if counts["timescaledb"] == 0:
            self.sql("INSERT INTO timeline_events (source_doc_id,user_id,session_id,workspace_id,timestamp,event_type,title,content) "
                     f"VALUES ('synthetic-{session}','{USER}','{session}','{self.workspace}',now(),'acceptance','synthetic','synthetic acceptance memory');")

    def probe(self, session):
        response = self.api("POST", "/api/v1/memory/retrieve", {
            "session_id": validate_session(session), "query": "synthetic acceptance memory", "limit": 10})
        value = unwrap(response)
        ids = sorted({item.get("doc_id", item.get("id", "")) for item in value.get("contexts", [])})
        metadata = value.get("retrieval_metadata", {})
        return {"count": len(value.get("contexts", [])), "doc_ids_sha256": digest(ids),
                "trace_id": value.get("trace_id"), "fusion_mode": metadata.get("retrieval_fusion_mode"),
                "source_statuses": metadata.get("source_statuses")}

    def local_file_count(self, session):
        validate_session(session)
        storage_path = self.env.get("STORAGE_PATH", "/app/data")
        result = subprocess.run(["docker", "exec", "context-keeper", "find", storage_path, "-type", "f", "-name", session + ".json"],
                                capture_output=True, text=True)
        if result.returncode:
            raise RuntimeError("independent local-session-file observation failed")
        return len([line for line in result.stdout.splitlines() if line.strip()])


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--base-url", default="http://127.0.0.1:8088")
    parser.add_argument("--output", required=True, type=Path)
    parser.add_argument("--seed-missing-replicas", action="store_true")
    args = parser.parse_args()
    output = args.output
    output.mkdir(parents=True, exist_ok=True)
    started = datetime.now(timezone.utc).isoformat()
    live = LiveAcceptance(args.base_url)
    sessions = {kind: f"acceptdel_{kind}_{secrets.token_hex(16)}" for kind in ("target", "control")}
    report = {"schema_version": "deletion-independent-acceptance-v1", "started_at": started,
              "evidence_level": "controlled_live_independently_observed", "service_image": live.info["Image"],
              "scope_sha256": digest(sessions), "user_identity": "existing_evaluation_account_new_random_workspace_sessions",
              "seed_missing_replicas_enabled": args.seed_missing_replicas,
              "archive": {"enabled": live.env.get("TIERED_LIFECYCLE_ENABLED", "false").lower() == "true",
                          "verified": False, "reason": "not_observed"}, "passed": False}
    if not report["archive"]["enabled"]:
        report["archive"]["reason"] = "lifecycle_not_enabled_in_runtime_environment"
    cleanup = {}
    try:
        live.login()
        report["precondition_zero"] = {kind: live.counts(session) for kind, session in sessions.items()}
        if any(any(counts.values()) for counts in report["precondition_zero"].values()):
            raise RuntimeError("fresh scope unexpectedly contains data; refusing writes")
        report["ingest"] = {}
        for kind, session in sessions.items():
            value = live.api("POST", "/api/v1/memory/ingest", {
                "session_id": session, "doc_id": "synthetic-" + session,
                "content": "Synthetic acceptance memory: agent archive task completed successfully.",
                "source_type": "document", "persist": True})
            report["ingest"][kind] = {"response_sha256": digest(value), "trace_id": value.get("trace_id"),
                                       "stored": value.get("stored", value.get("memory_written"))}
        report["generic_ingest_pre"] = {kind: live.counts(session) for kind, session in sessions.items()}
        report["generic_ingest_three_store_complete"] = all(all(value > 0 for value in counts.values())
                                                            for counts in report["generic_ingest_pre"].values())
        if args.seed_missing_replicas:
            for kind, session in sessions.items():
                live.seed_missing(session, report["generic_ingest_pre"][kind])
        report["independent_pre"] = {kind: live.counts(session) for kind, session in sessions.items()}
        if not all(all(value > 0 for value in counts.values()) for counts in report["independent_pre"].values()):
            raise RuntimeError("required independent positive pre-count absent")
        report["api_pre"] = {kind: safe_response(live.api("DELETE", f"/api/sessions/{session}?dry_run=true"))
                             for kind, session in sessions.items()}
        report["local_files_pre"] = {kind: live.local_file_count(session) for kind, session in sessions.items()}
        report["probe_pre"] = {kind: live.probe(session) for kind, session in sessions.items()}
        report["first_delete"] = safe_response(live.api("DELETE", f"/api/sessions/{sessions['target']}?dry_run=false"))
        report["independent_post"] = {kind: live.counts(session) for kind, session in sessions.items()}
        report["local_files_post"] = {kind: live.local_file_count(session) for kind, session in sessions.items()}
        report["api_control_post"] = safe_response(live.api("DELETE", f"/api/sessions/{sessions['control']}?dry_run=true"))
        report["probe_post"] = {kind: live.probe(session) for kind, session in sessions.items()}
        report["second_delete_same_scope"] = safe_response(live.api("DELETE", f"/api/sessions/{sessions['target']}?dry_run=false"))
        report["idempotency_verified"] = verify_idempotent_response(report["second_delete_same_scope"])
        report["independent_counts_verified"] = verify_independent_counts(
            report["independent_post"]["target"], report["independent_pre"]["control"], report["independent_post"]["control"])
        report["retrieval_probes_verified"] = (report["probe_pre"]["target"]["count"] > 0
            and report["probe_post"]["target"]["count"] == 0
            and report["probe_pre"]["control"]["count"] == report["probe_post"]["control"]["count"] > 0)
        report["configured_api_stores_verified"] = verify_api_counts(report["api_pre"]["target"], report["first_delete"],
            report["api_pre"]["control"], report["api_control_post"])
        report["local_files_verified"] = (report["local_files_pre"]["target"] > 0 and report["local_files_post"]["target"] == 0
            and report["local_files_pre"]["control"] == report["local_files_post"]["control"] > 0)
        report["passed"] = (report["independent_counts_verified"] and report["retrieval_probes_verified"]
                            and report["idempotency_verified"] and report["configured_api_stores_verified"]
                            and report["local_files_verified"] and not report["archive"]["enabled"])
    except Exception as error:
        report["failure"] = {"type": type(error).__name__, "message": str(error)[:180]
                             if isinstance(error, RuntimeError) else "operation failed; sensitive details withheld"}
    finally:
        for kind, session in sessions.items():
            try:
                cleanup[kind] = safe_response(live.api("DELETE", f"/api/sessions/{session}?dry_run=false"))
                cleanup[kind]["independent_post"] = live.counts(session)
            except Exception as error:
                cleanup[kind] = {"failed": True, "error_type": type(error).__name__}
        report["cleanup"] = cleanup
        report["cleanup_verified"] = all("independent_post" in result and not any(result["independent_post"].values())
                                         for result in cleanup.values())
        report["ended_at"] = datetime.now(timezone.utc).isoformat()
        report["limitations"] = ["Three durable stores observed directly; BM25/cache counts remain service-reported.",
                                  "Existing evaluation user with fresh random scopes; no new account registration.",
                                  "Optional external replica seeds do not certify generic ingest replication.",
                                  "Ephemeral private HMAC authenticates this observer output, not independent third-party attestation."]
        # A private, single-use key is injected only into this process environment,
        # never persisted or printed. Verification occurs before it is discarded.
        prior_key = os.environ.get("EVIDENCE_HMAC_KEY")
        os.environ["EVIDENCE_HMAC_KEY"] = secrets.token_hex(32)
        try:
            key = os.environ["EVIDENCE_HMAC_KEY"].encode()
            payload = json.dumps(report, sort_keys=True, ensure_ascii=False, separators=(",", ":")).encode()
            signature = hmac.new(key, payload, hashlib.sha256).hexdigest()
            binding = {"algorithm": "HMAC-SHA256", "key_source": "ephemeral_private_environment",
                       "key_id": hashlib.sha256(key).hexdigest()[:12], "payload_sha256": hashlib.sha256(payload).hexdigest(),
                       "signature": signature, "verified_before_key_disposal": hmac.compare_digest(signature, hmac.new(key, payload, hashlib.sha256).hexdigest()),
                       "later_hmac_reverification_available": False}
            report["observer_binding"] = binding
        finally:
            if prior_key is None:
                os.environ.pop("EVIDENCE_HMAC_KEY", None)
            else:
                os.environ["EVIDENCE_HMAC_KEY"] = prior_key
        (output / "independent_deletion_acceptance.json").write_text(json.dumps(report, ensure_ascii=False, indent=2), encoding="utf-8")
        print(json.dumps({"passed": report["passed"], "cleanup_verified": report["cleanup_verified"],
                          "failure": report.get("failure"), "output": str(output)}, ensure_ascii=True))
    return 0 if report["passed"] and report["cleanup_verified"] else 1


if __name__ == "__main__":
    raise SystemExit(main())
