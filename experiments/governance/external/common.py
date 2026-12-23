"""外部基准适配器共享工具：严格区分原协议/适配协议、infra 排除与 claim_eligible=false。"""

from __future__ import annotations

import hashlib
import json
import statistics
import time
import urllib.error
import urllib.request
from pathlib import Path

REPO_ROOT = Path(__file__).resolve().parents[3]


def sha256_bytes(raw: bytes) -> str:
    return hashlib.sha256(raw).hexdigest()


def mean_or_none(values: list) -> float | None:
    vals = [float(v) for v in values if v is not None]
    return round(statistics.mean(vals), 6) if vals else None


def percentile(values: list[float], q: float) -> float | None:
    if not values:
        return None
    s = sorted(values)
    idx = min(len(s) - 1, max(0, int(round(q * (len(s) - 1)))))
    return round(s[idx], 3)


def http_json(method: str, url: str, body=None, token: str = "", timeout: float = 20.0) -> tuple[int, dict, float]:
    data = json.dumps(body, ensure_ascii=False).encode("utf-8") if body is not None else None
    req = urllib.request.Request(url, data=data, method=method)
    req.add_header("Content-Type", "application/json")
    if token:
        req.add_header("Authorization", "Bearer " + token)
    started = time.perf_counter()
    try:
        with urllib.request.urlopen(req, timeout=timeout) as resp:
            raw = resp.read().decode("utf-8") or "{}"
            return resp.status, json.loads(raw), (time.perf_counter() - started) * 1000
    except urllib.error.HTTPError as exc:
        raw = exc.read().decode("utf-8", errors="replace")
        try:
            parsed = json.loads(raw)
        except json.JSONDecodeError:
            parsed = {"raw": raw[:500]}
        return exc.code, parsed, (time.perf_counter() - started) * 1000


def base_claim_fields(extra_reasons: list[str] | None = None) -> dict:
    reasons = [
        "外部基准结果独立报告，不与内部自建数据集指标合并",
        "正式成绩须满足双人复核与第三人仲裁、正式数据/任务冻结及发布门禁",
    ]
    if extra_reasons:
        reasons.extend(extra_reasons)
    return {
        "claim_eligible": False,
        "claim_ineligible_reasons": reasons,
        "external_results_merged_with_internal": False,
    }


def write_json(path: Path, obj) -> None:
    path.parent.mkdir(parents=True, exist_ok=True)
    path.write_text(json.dumps(obj, ensure_ascii=False, indent=2), encoding="utf-8")
