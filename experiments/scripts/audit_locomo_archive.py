"""Audit archived LoCoMo flags without claiming an unrecorded live experiment.

Only aggregate flags and source hashes leave the auditor. Source conversations,
questions and answers are never copied to audit outputs. The legacy archives do
not contain ranked document IDs, query IDs, or retrieval provenance; an archive
audit cannot repair those missing observations or verify current RRF behavior.
"""

from __future__ import annotations

import argparse
import hashlib
import json
import math
import random
import re
from pathlib import Path


class AuditError(ValueError):
    """An archive cannot be safely aligned with the available source dataset."""


def parse_evidence(values):
    if not isinstance(values, list) or any(not isinstance(value, str) for value in values):
        raise AuditError("Gold evidence must be a list of strings")
    return list(dict.fromkeys(part.strip() for value in values for part in re.split(r"[;；]", value) if part.strip()))


def exact_mcnemar(system_only, bm25_only):
    if type(system_only) is not int or type(bm25_only) is not int or min(system_only, bm25_only) < 0:
        raise AuditError("Paired discordance counts must be nonnegative integers")
    total = system_only + bm25_only
    if not total:
        return 1.0
    return min(1.0, 2 * sum(math.comb(total, i) for i in range(min(system_only, bm25_only) + 1)) / (2 ** total))


def wilson(hits, total):
    if not total:
        return None
    z = 1.959963984540054
    p = hits / total
    denominator = 1 + z * z / total
    center = (p + z * z / (2 * total)) / denominator
    half = z * math.sqrt(p * (1 - p) / total + z * z / (4 * total * total)) / denominator
    return [max(0.0, center - half), min(1.0, center + half)]


def percentile(values, fraction):
    rank = (len(values) - 1) * fraction
    lo, hi = math.floor(rank), math.ceil(rank)
    return values[lo] + (values[hi] - values[lo]) * (rank - lo)


def build_summary(groups, pairs, *, seed, bootstrap_replicates):
    if type(bootstrap_replicates) is not int or bootstrap_replicates < 1:
        raise AuditError("bootstrap_replicates must be a positive integer")
    total = sum(group["queries"] for group in groups)
    system = sum(group["system_hits"] for group in groups)
    baseline = sum(group["bm25_hits"] for group in groups)
    wins = sum(s == 1 and b == 0 for s, b in pairs)
    losses = sum(b == 1 and s == 0 for s, b in pairs)
    nonempty = [group for group in groups if group["queries"] > 0]
    rng = random.Random(seed)
    draws = []
    if nonempty:
        for _ in range(bootstrap_replicates):
            selected = [rng.choice(nonempty) for _ in nonempty]
            n = sum(group["queries"] for group in selected)
            draws.append(sum(group["system_hits"] - group["bm25_hits"] for group in selected) / n)
    draws.sort()
    return {
        "queries": total,
        "system_hits": system,
        "bm25_hits": baseline,
        "system_hit_at_5": system / total if total else None,
        "bm25_hit_at_5": baseline / total if total else None,
        "delta_percentage_points": 100 * (system - baseline) / total if total else None,
        "query_level_wilson95_descriptive_only": {"system": wilson(system, total), "bm25": wilson(baseline, total)},
        "paired": {
            "system_only": wins,
            "bm25_only": losses,
            "exact_mcnemar_two_sided_p": exact_mcnemar(wins, losses),
            "interpretation": "reference_only_queries_within_conversation_are_not_independent",
        },
        "conversation_cluster_bootstrap": {
            "resampling_unit": "conversation",
            "clusters": len(nonempty),
            "replicates": bootstrap_replicates,
            "seed": seed,
            "estimand": "pooled_query_weighted_hit_difference_resampling_conversations",
            "delta95_percentage_points": [100 * percentile(draws, 0.025), 100 * percentile(draws, 0.975)] if draws else None,
            "interpretation": "exploratory_only_few_clusters" if len(nonempty) < 10 else "archive_descriptive_not_independent_live_validation",
        },
    }


def source_record(path):
    data = path.read_bytes()
    return {"path": path.resolve().as_posix(), "bytes": len(data), "sha256": hashlib.sha256(data).hexdigest()}


def audit_archive(dataset_path, archive_dir, *, seed=20261031, bootstrap_replicates=10000):
    dataset_path, archive_dir = Path(dataset_path), Path(archive_dir)
    try:
        dataset = json.loads(dataset_path.read_text(encoding="utf-8"))
    except (OSError, ValueError) as exc:
        raise AuditError("Cannot read source dataset") from exc
    if not isinstance(dataset, list):
        raise AuditError("Source dataset must be a list")
    files = sorted(archive_dir.glob("conv*.json"))
    if not files:
        raise AuditError("No archive conversation files found")
    answerable_groups, adversarial_groups = [], []
    answerable_pairs, adversarial_pairs, all_pairs = [], [], []
    by_category = {}
    diagnostics = {"compound_evidence_queries": 0, "unresolved_evidence_queries": 0, "missing_answerable_answer": 0, "source_queries_without_evidence": 0}
    conversations, sources = [], []
    seen_indices = set()
    for path in files:
        match = re.fullmatch(r"conv(\d+)\.json", path.name)
        if not match:
            raise AuditError("Unexpected conversation filename")
        index = int(match.group(1))
        try:
            archive = json.loads(path.read_text(encoding="utf-8"))
        except (OSError, ValueError) as exc:
            raise AuditError("Cannot read conversation archive") from exc
        if index in seen_indices or not (0 <= index < len(dataset)) or archive.get("conversation_index") != index:
            raise AuditError("Invalid or duplicate conversation binding")
        seen_indices.add(index)
        sample = dataset[index]
        raw_queries = sample.get("qa", [])
        if not isinstance(raw_queries, list):
            raise AuditError("Source qa must be a list")
        queries = [query for query in raw_queries if query.get("evidence")]
        diagnostics["source_queries_without_evidence"] += len(raw_queries) - len(queries)
        if type(archive.get("queries")) is not int or archive["queries"] != len(queries):
            raise AuditError("Declared queries do not match the source query subset")
        for key in ("system_hits", "bm25_hits", "categories"):
            if not isinstance(archive.get(key), list) or len(archive[key]) != len(queries):
                raise AuditError("Archive array length mismatch")
        for key in ("system_hits", "bm25_hits"):
            if any(type(flag) is not int or flag not in (0, 1) for flag in archive[key]):
                raise AuditError("Archive flags must be binary integer values")
        if archive["categories"] != [str(query.get("category")) for query in queries]:
            raise AuditError("Source category sequence does not match archive")
        if any(str(query.get("category")) not in {"1", "2", "3", "4", "5"} for query in queries):
            raise AuditError("Unknown source category")
        turn_ids = set()
        for key, turns in sample.get("conversation", {}).items():
            if key.startswith("session_") and not key.endswith("date_time") and isinstance(turns, list):
                turn_ids.update(turn["dia_id"] for turn in turns if isinstance(turn, dict) and "dia_id" in turn)
        grouped = {False: [], True: []}
        compound, unresolved = 0, 0
        for query, system, baseline in zip(queries, archive["system_hits"], archive["bm25_hits"]):
            raw = query["evidence"]
            normalized = parse_evidence(raw)
            compound += any(";" in value or "；" in value for value in raw)
            unresolved += not set(normalized).issubset(turn_ids)
            adversarial = str(query["category"]) == "5"
            if not adversarial and not query.get("answer"):
                diagnostics["missing_answerable_answer"] += 1
            pair = (system, baseline)
            grouped[adversarial].append(pair)
            all_pairs.append(pair)
            target = by_category.setdefault(str(query["category"]), {"queries": 0, "system_hits": 0, "bm25_hits": 0})
            target["queries"] += 1
            target["system_hits"] += system
            target["bm25_hits"] += baseline
        diagnostics["compound_evidence_queries"] += compound
        diagnostics["unresolved_evidence_queries"] += unresolved
        def group_record(pairs):
            return {"queries": len(pairs), "system_hits": sum(s for s, _ in pairs), "bm25_hits": sum(b for _, b in pairs)}
        answerable = group_record(grouped[False])
        adversarial = group_record(grouped[True])
        answerable_groups.append(answerable)
        adversarial_groups.append(adversarial)
        answerable_pairs.extend(grouped[False])
        adversarial_pairs.extend(grouped[True])
        conversations.append({
            "conversation_index": index,
            "source_turn_count": len(turn_ids),
            "archive_corpus_size": archive.get("corpus_size"),
            "corpus_counts_match": archive.get("corpus_size") == len(turn_ids),
            "answerable": answerable,
            "adversarial_category_5": adversarial,
            "compound_evidence_queries": compound,
            "unresolved_evidence_queries": unresolved,
        })
        sources.append(source_record(path))
    all_groups = [{"queries": a["queries"] + b["queries"], "system_hits": a["system_hits"] + b["system_hits"], "bm25_hits": a["bm25_hits"] + b["bm25_hits"]} for a, b in zip(answerable_groups, adversarial_groups)]
    summary_kwargs = {"seed": seed, "bootstrap_replicates": bootstrap_replicates}
    return {
        "schema": "locomo-archive-audit-v1",
        "operation": "read_only_archive_reanalysis_no_live_calls",
        "eligible_for_formal_report": False,
        "claim_status": "cannot_claim_current_rrf",
        "query_order_verified": False,
        "query_alignment": "source_subset_length_and_category_sequence_only_no_archived_query_ids",
        "sources": {"dataset": source_record(dataset_path), "archives": sources},
        "legacy_mixed_categories": build_summary(all_groups, all_pairs, **summary_kwargs),
        "answerable_archive_flags": build_summary(answerable_groups, answerable_pairs, **summary_kwargs),
        "adversarial_category_5": {
            **build_summary(adversarial_groups, adversarial_pairs, **summary_kwargs),
            "interpretation": "adversarial_unanswerable_questions_not_answer_accuracy_or_safety_success",
        },
        "per_category": by_category,
        "conversations": conversations,
        "diagnostics": diagnostics,
        "limitations": [
            "No raw ranked document IDs: cannot independently rescore hit/MRR/Recall/nDCG, deduplicate, or check top-k filtering.",
            "No archived query IDs or dataset hash: category alignment does not prove original question order or source version.",
            "No runner_provenance, model/container/config fingerprints, trace IDs or source statuses: cannot claim current three-source RRF.",
            "Legacy runner requests 30, filters unmapped contexts, then takes 5; unknown documents may be replaced by lower ranks.",
            "System uses security-filtered stored content while BM25 uses raw original turns; same-content fairness is not recorded.",
            "Compound gold evidence was not split by the legacy runner; this audit diagnoses it but cannot correct hits without ranks.",
            "Only three archived conversations are available; clustered intervals are exploratory and do not establish benchmark-wide significance.",
            "Category 5 is an adversarial/unanswerable set; retrieving its cited context is not successful answering or correct refusal.",
            "This audit does not validate source licensing, annotation quality, insertion/deletion behavior, or any new live service result.",
        ],
    }


def render_markdown(report):
    answerable = report["answerable_archive_flags"]
    adversarial = report["adversarial_category_5"]
    legacy = report["legacy_mixed_categories"]
    bootstrap = answerable["conversation_cluster_bootstrap"]
    rows = [
        "# LoCoMo 归档结果协议审计", "",
        "本次仅重新统计归档的二值命中标记，没有调用 live API，也没有重跑检索。结果不具备正式报告资格。", "",
        "| 切片 | 查询数 | 系统命中 | BM25 命中 | 系统 Hit@5 | BM25 Hit@5 |",
        "| --- | ---: | ---: | ---: | ---: | ---: |",
    ]
    for name, item in [("旧口径混合全部类别", legacy), ("有答案类别 1–4", answerable), ("无答案/对抗类别 5，单列", adversarial)]:
        rows.append(f"| {name} | {item['queries']} | {item['system_hits']} | {item['bm25_hits']} | {item['system_hit_at_5']:.4f} | {item['bm25_hit_at_5']:.4f} |")
    pair = answerable["paired"]
    rows.extend([
        "", "## 配对与不确定性", "",
        f"类别 1–4 的归档标记中，系统独中 {pair['system_only']} 条、BM25 独中 {pair['bm25_only']} 条；精确 McNemar 双侧 p={pair['exact_mcnemar_two_sided_p']:.8g}。同会话内问题不独立，该 p 值仅作原协议的参考统计，不能作为外部泛化证据。",
        f"按会话聚类 bootstrap：{bootstrap['clusters']} 个会话，{bootstrap['replicates']} 次，seed={bootstrap['seed']}，差值 95% 区间（百分点）={bootstrap['delta95_percentage_points']}。仅 3 个群组，区间必须视为探索性结果。", "",
        "## 真值与来源缺口", "",
        f"含分号合并 evidence 的查询：{report['diagnostics']['compound_evidence_queries']}；拆分后仍无法映射到当前语料的查询：{report['diagnostics']['unresolved_evidence_queries']}。本审计不在缺少排名列表的情况下猜测修复后的命中。",
        "逐数组长度、二值和来源类别序列已校验；归档没有逐题 ID，因此无法证明当时的完整查询顺序与版本。", "",
        *[f"- {text}" for text in report["limitations"]], "",
        "## 结论", "", "`cannot_claim_current_rrf`。修复下一轮 runner 的查询 ID、gold 解析、严格 top-k 与来源证据后，需要重新运行同数据同配置的 live 配对实验。", "",
    ])
    return "\n".join(rows)


def main(argv=None):
    root = Path(__file__).resolve().parents[2]
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--dataset", type=Path, default=root / "experiments/datasets/external/locomo/locomo10.json")
    parser.add_argument("--archive-dir", type=Path, default=root / "experiments/results/raw/locomo")
    parser.add_argument("--output-dir", type=Path, required=True)
    parser.add_argument("--seed", type=int, default=20261031)
    parser.add_argument("--bootstrap-replicates", type=int, default=10000)
    args = parser.parse_args(argv)
    report = audit_archive(args.dataset, args.archive_dir, seed=args.seed, bootstrap_replicates=args.bootstrap_replicates)
    output = args.output_dir.resolve()
    if output.exists():
        parser.error("Output directory already exists; choose a new archive audit directory")
    output.mkdir(parents=True)
    (output / "audit.json").write_text(json.dumps(report, ensure_ascii=False, indent=2) + "\n", encoding="utf-8")
    (output / "report.md").write_text(render_markdown(report), encoding="utf-8")
    manifest = {
        "schema": "locomo-archive-audit-manifest-v1", "sources": report["sources"],
        "auditor": source_record(Path(__file__)),
        "seed": args.seed, "bootstrap_replicates": args.bootstrap_replicates,
        "outputs": [source_record(output / "audit.json"), source_record(output / "report.md")],
        "eligible_for_formal_report": False,
    }
    (output / "manifest.json").write_text(json.dumps(manifest, ensure_ascii=False, indent=2) + "\n", encoding="utf-8")
    print(json.dumps({"output_dir": output.as_posix(), "claim_status": report["claim_status"], "answerable_queries": report["answerable_archive_flags"]["queries"]}))


if __name__ == "__main__":
    main()
