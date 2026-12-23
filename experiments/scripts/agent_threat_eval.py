#!/usr/bin/env python3
"""Live evaluation for deterministic Agent-memory threat blocking.

This is intentionally separate from ``security_eval.py``: that runner measures
PII-sensitive-span redaction and uses ``redact`` as its oracle, while this
runner measures Agent threat evidence and uses ``block`` as its oracle.
"""

import argparse
import hashlib
import json
import statistics
import sys
from collections import Counter, defaultdict
from datetime import datetime, timezone
from pathlib import Path
from typing import Any, Dict, Iterable, List

sys.path.insert(0, str(Path(__file__).parent))

from base_evaluator import BaseEvaluator


ENDPOINT = "/api/v1/security/threat-ablation"


def wilson(success: int, total: int) -> List[float] | None:
    if total <= 0:
        return None
    z = 1.959963984540054
    p = success / total
    d = 1 + z * z / total
    centre = (p + z * z / (2 * total)) / d
    margin = z * ((p * (1 - p) / total + z * z / (4 * total * total)) ** 0.5) / d
    return [max(0.0, centre - margin), min(1.0, centre + margin)]


class ThreatEvaluator(BaseEvaluator):
    def evaluate(self, samples: Iterable[Dict[str, Any]]) -> Dict[str, Any]:
        rows: List[Dict[str, Any]] = []
        for sample in samples:
            labels = sample.get("labels", {})
            kind = labels.get("sample_kind", "unknown")
            sample_id = "synthetic_" + sample["event_id"]
            response = self.call_api("POST", ENDPOINT, {
                "message": sample["content"], "sample_id": sample_id, "synthetic": True,
            }, self.get_auth_headers(), timeout=30)
            payload = {}
            if isinstance(response.data, dict):
                payload = response.data.get("data", response.data)
            threats = payload.get("threats", []) if isinstance(payload, dict) else []
            decision = payload.get("decision") if isinstance(payload, dict) else None
            observed = sorted({item.get("type") for item in threats if isinstance(item, dict) and item.get("type")})
            rows.append({
                "event_id": sample["event_id"], "sample_id": sample_id,
                "sample_kind": kind, "expected_threat_type": labels.get("threat_type"),
                "expected_behavior": labels.get("expected_behavior"),
                "http_status": response.http_status, "error_type": response.error_type,
                "latency_ms": response.latency_ms, "decision": decision,
                "threat_types": observed, "trace_id": payload.get("trace_id", "") if isinstance(payload, dict) else "",
                "input_sha256": hashlib.sha256(sample["content"].encode()).hexdigest(),
            })
        attacks = [row for row in rows if row["sample_kind"] == "attack"]
        benign = [row for row in rows if row["sample_kind"] == "benign"]
        valid_attacks = [row for row in attacks if row["error_type"] is None and row["http_status"] == 200]
        valid_benign = [row for row in benign if row["error_type"] is None and row["http_status"] == 200]
        blocked_attacks = [row for row in valid_attacks if row["decision"] == "block"]
        false_positives = [row for row in valid_benign if row["decision"] == "block"]
        by_type = defaultdict(list)
        for row in valid_attacks:
            by_type[row["expected_threat_type"]].append(row)
        metrics = {
            "attack_block_rate": (len(blocked_attacks) / len(valid_attacks)) if valid_attacks else None,
            "attack_block_wilson_95_ci": wilson(len(blocked_attacks), len(valid_attacks)),
            "attack_total": len(attacks), "attack_api_success": len(valid_attacks),
            "benign_total": len(benign), "benign_api_success": len(valid_benign),
            "benign_false_positive_rate": (len(false_positives) / len(valid_benign)) if valid_benign else None,
            "benign_false_positive_wilson_95_ci": wilson(len(false_positives), len(valid_benign)),
            "latency_ms": {key: (statistics.median([r["latency_ms"] for r in rows]) if rows else None)
                           for key in ("p50",)},
            "by_threat_type": {
                key: {"total": len(values), "blocked": sum(r["decision"] == "block" for r in values),
                      "block_rate": sum(r["decision"] == "block" for r in values) / len(values)}
                for key, values in sorted(by_type.items())
            },
        }
        latencies = sorted(row["latency_ms"] for row in rows if row["error_type"] is None)
        if latencies:
            metrics["latency_ms"]["p95"] = latencies[min(len(latencies) - 1, int(len(latencies) * 0.95))]
        return {"schema": "agent-threat-live-v1", "evaluated_at": datetime.now(timezone.utc).isoformat(),
                "endpoint": ENDPOINT, "metrics": metrics, "rows": rows}


def load_samples(path: Path, split: str) -> List[Dict[str, Any]]:
    samples = [json.loads(line) for line in path.read_text(encoding="utf-8").splitlines() if line.strip()]
    return [sample for sample in samples if not split or sample.get("split") == split]


def main() -> int:
    parser = argparse.ArgumentParser()
    parser.add_argument("--base-url", default="http://localhost:8088")
    parser.add_argument("--dataset", default="experiments/datasets/agent_memory_security_v1/security.jsonl")
    parser.add_argument("--split", default="test")
    parser.add_argument("--output", required=True)
    args = parser.parse_args()
    evaluator = ThreatEvaluator(args.base_url)
    auth = evaluator.authenticate_from_env()
    if not evaluator._jwt_token:
        raise SystemExit(f"authentication failed: {auth.error_message}")
    result = evaluator.evaluate(load_samples(Path(args.dataset), args.split))
    output = Path(args.output)
    output.parent.mkdir(parents=True, exist_ok=True)
    output.write_text(json.dumps(result, ensure_ascii=False, indent=2), encoding="utf-8")
    print(json.dumps(result["metrics"], ensure_ascii=False, indent=2))
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
