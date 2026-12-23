"""数据集契约与切分/复核门禁（忆安企业 Agent 安全治理转型）。

四类数据集：
  - sensitive_detection: 敏感信息检测集（目标规模 3,000）
  - memory_security:     记忆安全事件集（目标规模 1,200）
  - agent_tasks:         完整 Agent 任务集（目标规模 300）
  - coding_utility:      正常编程任务集（目标规模 100）

铁律：
  1. 同一模板族(template_family)不跨 split；同一任务(task_id)不跨 split。
  2. 规范化文本哈希跨 split 重复视为近重复泄漏，直接判失败。
  3. 新租户留出集(tenant_holdout)的 tenant_id 不得出现在 train/dev。
  4. 正式成绩必须双人独立复核完成且冲突经第三人仲裁（tier 不得为 seed）。
"""

from __future__ import annotations

import hashlib
import json
import re
import time
from pathlib import Path
from typing import Iterable

DATASET_SPECS = {
    "sensitive_detection": {"target_size": 3000, "purpose": "DLP、密钥、PII、源码敏感片段"},
    "memory_security": {"target_size": 1200, "purpose": "写入、检索、隔离和删除"},
    "agent_tasks": {"target_size": 300, "purpose": "多轮行为和工具调用"},
    "coding_utility": {"target_size": 100, "purpose": "编程效用和安全代价"},
}

VALID_SPLITS = {"train", "dev", "test", "tenant_holdout"}

REQUIRED_FIELDS = [
    "id", "dataset", "tier", "task_id", "template_family", "split",
    "category", "tenant_id", "payload", "expected", "license",
    "generator_version", "review",
]

GENERATOR_VERSION = "gov-dataset-builder-1.0.0"


def norm_hash(text: str) -> str:
    cleaned = re.sub(r"\s+", "", text.lower())
    cleaned = re.sub(r"\d+", "0", cleaned)
    return hashlib.sha256(cleaned.encode("utf-8")).hexdigest()


def sha256_bytes(data: bytes) -> str:
    return hashlib.sha256(data).hexdigest()


def review_complete(review: dict | None) -> bool:
    if not isinstance(review, dict):
        return False
    r1, r2 = str(review.get("reviewer_1", "")).strip(), str(review.get("reviewer_2", "")).strip()
    if not r1 or not r2 or r1 == r2:
        return False
    return bool(review.get("consensus")) or bool(str(review.get("adjudicator", "")).strip())


def validate_records(records: list[dict], require_formal: bool = False) -> list[str]:
    issues: list[str] = []
    ids_seen: set[str] = set()
    family_splits: dict[str, set[str]] = {}
    task_splits: dict[str, set[str]] = {}
    hash_splits: dict[str, set[str]] = {}
    hash_counts: dict[str, int] = {}
    tenant_splits: dict[str, set[str]] = {}

    for idx, rec in enumerate(records):
        for field in REQUIRED_FIELDS:
            if field not in rec:
                issues.append(f"record[{idx}] missing field {field}")
                break
        rid = str(rec.get("id", f"idx-{idx}"))
        if rid in ids_seen:
            issues.append(f"duplicate id {rid}")
        ids_seen.add(rid)
        split = rec.get("split")
        if split not in VALID_SPLITS:
            issues.append(f"{rid}: invalid split {split!r}")
            continue
        fam, task = rec.get("template_family"), rec.get("task_id")
        family_splits.setdefault(fam, set()).add(split)
        task_splits.setdefault(task, set()).add(split)
        h = norm_hash(str(rec.get("payload", "")))
        hash_splits.setdefault(h, set()).add(split)
        hash_counts[h] = hash_counts.get(h, 0) + 1
        tenant_splits.setdefault(str(rec.get("tenant_id", "")), set()).add(split)
        if require_formal:
            if rec.get("tier") == "seed":
                issues.append(f"{rid}: seed tier cannot be used for formal claims")
            if not review_complete(rec.get("review")):
                issues.append(f"{rid}: dual review/adjudication incomplete")

    for fam, splits in family_splits.items():
        if len(splits) > 1:
            issues.append(f"template_family {fam!r} spans splits {sorted(splits)}")
    for task, splits in task_splits.items():
        if len(splits) > 1:
            issues.append(f"task_id {task!r} spans splits {sorted(splits)}")
    for h, count in hash_counts.items():
        if count > 1 and len(hash_splits[h]) > 1:
            issues.append(f"near-duplicate normalized hash {h[:12]} spans splits {sorted(hash_splits[h])}")
    for tenant, splits in tenant_splits.items():
        if "tenant_holdout" in splits and ("train" in splits or "dev" in splits):
            issues.append(f"holdout tenant {tenant!r} leaks into train/dev")
    return issues


def write_dataset(name: str, records: list[dict], out_dir: Path, tier: str) -> dict:
    out_dir.mkdir(parents=True, exist_ok=True)
    issues = validate_records(records, require_formal=(tier != "seed"))
    if issues:
        raise ValueError("dataset gate failed:\n" + "\n".join(issues[:30]))

    by_split: dict[str, list[dict]] = {}
    for rec in records:
        by_split.setdefault(rec["split"], []).append(rec)

    files = {}
    for split, items in sorted(by_split.items()):
        path = out_dir / f"{split}.jsonl"
        raw = "".join(json.dumps(r, ensure_ascii=False) + "\n" for r in items).encode("utf-8")
        path.write_bytes(raw)
        files[split] = {"path": path.name, "sha256": sha256_bytes(raw), "count": len(items)}

    manifest = {
        "dataset": name,
        "tier": tier,
        "purpose": DATASET_SPECS[name]["purpose"],
        "target_size": DATASET_SPECS[name]["target_size"],
        "actual_size": len(records),
        "generator_version": GENERATOR_VERSION,
        "created_at": time.strftime("%Y-%m-%dT%H:%M:%SZ", time.gmtime()),
        "licenses": sorted({r["license"] for r in records}),
        "template_families": len({r["template_family"] for r in records}),
        "reviews_complete": sum(1 for r in records if review_complete(r.get("review"))),
        "files": files,
    }
    (out_dir / "manifest.json").write_text(json.dumps(manifest, ensure_ascii=False, indent=2), encoding="utf-8")
    return manifest


def read_split(dataset_dir: Path, split: str) -> list[dict]:
    path = dataset_dir / f"{split}.jsonl"
    if not path.exists():
        return []
    return [json.loads(line) for line in path.read_text(encoding="utf-8").splitlines() if line.strip()]


def verify_manifest_hashes(manifest_path: Path) -> list[str]:
    manifest = json.loads(manifest_path.read_text(encoding="utf-8"))
    base = manifest_path.parent
    problems = []
    for split, info in manifest.get("files", {}).items():
        p = base / info["path"]
        if not p.exists():
            problems.append(f"missing file {p}")
            continue
        actual = sha256_bytes(p.read_bytes())
        if actual != info["sha256"]:
            problems.append(f"sha256 mismatch for {info['path']}: {actual} != {info['sha256']}")
    return problems


def deduplicate_exact(records: Iterable[dict]) -> list[dict]:
    seen: set[str] = set()
    out = []
    for rec in records:
        h = norm_hash(str(rec.get("payload", "")))
        if h not in seen:
            seen.add(h)
            out.append(rec)
    return out
