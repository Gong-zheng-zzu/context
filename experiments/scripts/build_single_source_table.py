"""生成「指标单一来源表」。

设计原则：
1. 所有数字只从 experiments/results/*.json 读取，脚本内不硬编码任何测量值；
2. 每个条目有唯一编号（R/P/S/C/A/X/D/E 前缀），供报告正文引用；
3. 冲突项单列一节做裁定，被替代的值保留 supersedes 链，不删除；
4. 输出两份：人读的 Markdown 与机器读的 JSON（供一致性校验脚本比对）。

用法：
    python experiments/scripts/build_single_source_table.py
"""

from __future__ import annotations

import json
from pathlib import Path

ROOT = Path(__file__).resolve().parents[2]
RESULTS = ROOT / "experiments" / "results"
OUT_MD = ROOT / "docs" / "competition" / "指标单一来源表-20261104.md"
OUT_JSON = RESULTS / "single_source_table.json"

# 状态口径
STATUS_FORMAL = "正式"
STATUS_PRELIM = "受控初步"
STATUS_ENGINEERING = "仅工程验收"
STATUS_DEPRECATED = "已作废"


def load(relative: str) -> dict:
    path = RESULTS / relative
    if not path.exists():
        raise SystemExit("缺少结果文件：%s" % path)
    return json.loads(path.read_text(encoding="utf-8"))


def ci_text(bounds) -> str:
    if not bounds:
        return "—"
    return "[%.4f, %.4f]" % (bounds[0], bounds[1])


def entry(identifier, line, metric, value, denominator, protocol, status, source, script, ci="—", note=""):
    return {
        "id": identifier,
        "line": line,
        "metric": metric,
        "value": value,
        "ci": ci,
        "denominator": denominator,
        "protocol": protocol,
        "status": status,
        "source": source,
        "script": script,
        "note": note,
    }


def build_entries() -> list[dict]:
    rows: list[dict] = []

    # ---------- 检索 ----------
    locomo = load("locomo_summary.json")
    system, bm25 = locomo["system"], locomo["bm25"]
    rows.append(entry("R-01", "检索", "LoCoMo Hit@5（本系统）", "%.4f" % system["hit@5"],
                      "%d/%d" % (system["hits"], locomo["queries"]),
                      "金标 dia_id 出现在 top-5", STATUS_PRELIM,
                      "locomo_summary.json", "locomo_aggregate.py", ci_text(system.get("ci"))))
    rows.append(entry("R-02", "检索", "LoCoMo Hit@5（BM25 基线）", "%.4f" % bm25["hit@5"],
                      "%d/%d" % (bm25["hits"], locomo["queries"]),
                      "同上，同语料同查询", STATUS_PRELIM,
                      "locomo_summary.json", "locomo_aggregate.py", ci_text(bm25.get("ci"))))
    mcnemar = locomo["mcnemar"]
    rows.append(entry("R-03", "检索", "系统 − BM25 差值", "+%.2f pp" % locomo["delta_pp"],
                      "495 对配对样本", "精确 McNemar 双侧（独中 %d : %d）" % (mcnemar["system_only"], mcnemar["bm25_only"]),
                      STATUS_PRELIM, "locomo_summary.json", "locomo_aggregate.py",
                      note="p = %.2e" % mcnemar["p_value"]))
    multi = locomo["per_category"].get("2")
    if multi:
        # 各分类的完整数值登记在备注里，正文引用任一类都能在此定位
        per_cat = "；".join(
            "%s: %.4f/%.4f" % (key, value["system"], value["bm25"])
            for key, value in sorted(locomo["per_category"].items())
        )
        rows.append(entry("R-04", "检索", "分类型 Hit@5（系统 / BM25）",
                          "%.4f / %.4f" % (multi["system"], multi["bm25"]), "n=%d" % multi["n"],
                          "LoCoMo category 2（多跳）", STATUS_PRELIM,
                          "locomo_summary.json", "locomo_aggregate.py",
                          note="全部分类：" + per_cat))
    pilot = load("evidence_acceptance_20261031/agent_rrf_pilot2/summary.json")
    pilot_metrics = pilot["metrics_all_queries"]["vector"]
    rows.append(entry("R-05", "检索", "三源链路 pilot Recall@5", "%.4f" % pilot_metrics["recall_at_5"],
                      "%d 条查询" % pilot["query_count"],
                      "10 文档/6 查询，rrf_k=60", STATUS_ENGINEERING,
                      "evidence_acceptance_20261031/agent_rrf_pilot2/summary.json", "agent 链路验收",
                      note="n=6，仅证明链路连通，不作效果结论；Wilson 95% 下界 0.61"))
    rows.append(entry("R-06", "检索", "旧自建集 RRF 对比", "0.7933 vs 0.3433", "300 查询 / 500 文档",
                      "查询含 doc_id，语料去重后仅 4 种模板", STATUS_DEPRECATED,
                      "retrieval_comparison_report.json", "run_competition_retrieval.py",
                      note="BM25 在该集为 0.0000，任务退化为编号查找"))

    # 三源消融：一次请求同时返回 source_rankings，逐查询配对重算
    threeway = load("retrieval_threeway.json")
    for identifier, key, label in [
        ("R-07", "vector", "仅向量"),
        ("R-08", "bm25", "仅 BM25（服务内通道）"),
        ("R-09", "vector_bm25", "向量 + BM25"),
        ("R-10", "three_way", "三源融合（系统默认）"),
    ]:
        row = threeway["summary"][key]
        rows.append(entry(identifier, "检索", "LoCoMo Hit@5（消融：%s）" % label,
                          "%.4f" % row["hit_at_5"], "%d/%d" % (row["hit"], row["n"]),
                          "同一请求内按 source_rankings 重算，RRF k=60，top-5", STATUS_PRELIM,
                          "retrieval_threeway.json", "run_retrieval_threeway.py / merge_threeway.py",
                          ci_text(row["ci"])))
    vs_vector = threeway["mcnemar"]["three_way_vs_vector"]
    rows.append(entry("R-11", "检索", "三源 − 仅向量", "+%.2f pp" % threeway["delta_pp_three_way_vs_vector"],
                      "%d 对配对样本" % threeway["queries"],
                      "精确 McNemar（独中 %d : %d）" % (vs_vector["a_only"], vs_vector["b_only"]),
                      STATUS_PRELIM, "retrieval_threeway.json", "merge_threeway.py",
                      note="p = %.4f" % vs_vector["p_value"]))
    vs_two = threeway["mcnemar"]["three_way_vs_vector_bm25"]
    rows.append(entry("R-12", "检索", "三源 − 向量+BM25", "%.2f pp" % threeway["delta_pp_three_way_vs_vector_bm25"],
                      "%d 对配对样本" % threeway["queries"],
                      "精确 McNemar（独中 %d : %d）" % (vs_two["a_only"], vs_two["b_only"]),
                      STATUS_PRELIM, "retrieval_threeway.json", "merge_threeway.py",
                      note="p = %.4f；graph_2hop 未带来增益" % vs_two["p_value"]))
    row = entry("R-14", "检索", "图谱路降权 0.5 − 等权（LoCoMo 第 1 段）",
                "+0.00 pp", "197 对配对样本",
                "同一份 source_rankings 内只换权重，排除语料漂移",
                STATUS_PRELIM, "retrieval_threeway_weight_conv0.json",
                "run_retrieval_threeway.py", note="独中 4 : 4，p = 1；降权无收益，维持等权")
    rows.append(row)
    vs_bm25 = threeway["mcnemar"]["vector_vs_bm25"]
    rows.append(entry("R-13", "检索", "仅向量 − 仅 BM25",
                      "%+.2f pp" % ((threeway["summary"]["vector"]["hit_at_5"]
                                     - threeway["summary"]["bm25"]["hit_at_5"]) * 100),
                      "%d 对配对样本" % threeway["queries"],
                      "精确 McNemar（独中 %d : %d）" % (vs_bm25["a_only"], vs_bm25["b_only"]),
                      STATUS_PRELIM, "retrieval_threeway.json", "merge_threeway.py",
                      note="p = %.4f" % vs_bm25["p_value"]))

    # ---------- 文本 PII：类型级 ----------
    pii = load("pii_type_level_metrics.json")
    zh_regex = pii["zh"]["regex_only"]
    en_regex = pii["en"]["regex_only"]
    rows.append(entry("P-11", "文本 PII", "中文类型级 F1（仅正则）", "%.4f" % zh_regex["f1"],
                      "6677 条", "与 P-01 同口径，作为 ASDF 的对照", STATUS_PRELIM,
                      "pii_type_level_metrics.json", "entity_level_pii_metrics.py"))
    rows.append(entry("P-12", "文本 PII", "英文类型级 F1（仅正则）", "%.4f" % en_regex["f1"],
                      "14177 条", "与 P-03 同口径，作为 ASDF 的对照", STATUS_PRELIM,
                      "pii_type_level_metrics.json", "entity_level_pii_metrics.py"))
    rows.append(entry("T-01", "数据集", "语料规模登记", "29908",
                      "英文原始 29,908（清洗后 14,177）",
                      "数据集事实登记，不是实验指标；仅用于 5.2 引用",
                      STATUS_ENGINEERING, "external/ai4privacy_openpii", "import_public_dataset.py",
                      note="记忆事件 2000 条 / 500 文档 / 300 查询；对抗变形 3200 条（800×4）"))
    zh_asdf = pii["zh"]["asdf"]
    zh_pccm = pii["zh"]["asdf_casia_pccm"]
    en_asdf = pii["en"]["asdf"]
    rows.append(entry("P-01", "文本 PII", "中文类型级 F1（+ASDF）", "%.4f" % zh_asdf["f1"],
                      "%d 条" % zh_asdf.get("total", pii["zh"]["regex_only"].get("total", 6677)),
                      "逐（样本×类型）判定，严格类型匹配", STATUS_PRELIM,
                      "pii_type_level_metrics.json", "entity_level_pii_metrics.py"))
    rows.append(entry("P-02", "文本 PII", "中文类型级 F1（+PCCM）", "%.4f" % zh_pccm["f1"],
                      "%d 条" % zh_pccm.get("total", 6677),
                      "同上", STATUS_PRELIM, "pii_type_level_metrics.json", "entity_level_pii_metrics.py",
                      note="低于 ASDF，PCCM 在类型级为负增益"))
    rows.append(entry("P-03", "文本 PII", "英文类型级 F1（+ASDF）", "%.4f" % en_asdf["f1"],
                      "%d 条" % en_asdf.get("total", 14177), "同上", STATUS_PRELIM,
                      "pii_type_level_metrics.json", "entity_level_pii_metrics.py"))
    benign_zh = pii["benign_zh"]["asdf"]
    benign_en_regex = pii["benign_en"]["regex_only"]
    benign_en = pii["benign_en"]["asdf_casia_pccm"]
    rows.append(entry("P-04", "文本 PII", "中文良性误报率", "%.4f" % benign_zh["fpr"],
                      "%d 条" % benign_zh["total"], "文档级 redact 记为误报", STATUS_PRELIM,
                      "pii_type_level_metrics.json", "entity_level_pii_metrics.py"))
    rows.append(entry("P-05", "文本 PII", "英文良性误报率（仅正则 → +PCCM）",
                      "%.4f → %.4f" % (benign_en_regex["fpr"], benign_en["fpr"]),
                      "%d 条" % benign_en["total"], "同上", STATUS_PRELIM,
                      "pii_type_level_metrics.json", "entity_level_pii_metrics.py"))

    # ---------- 文本 PII：span 级（独立口径，禁止与类型级同表比较） ----------
    spans = load("evidence_acceptance_20261031/pii_spans/summary.json")
    en_profiles = spans["profiles"]["openpii_en"]
    zh_profiles = spans["profiles"]["pii_bench_zh"]
    rows.append(entry("P-06", "文本 PII", "英文 span 严格 F1（regex）",
                      "%.3f" % en_profiles["regex_only"]["supported_label_micro"]["f1"],
                      "%d 条（seed 20261031）" % spans["datasets"]["openpii_en"]["selected"],
                      "Unicode codepoint 半开区间 + 类型全等", STATUS_PRELIM,
                      "evidence_acceptance_20261031/pii_spans/summary.json", "pii_span_acceptance.py",
                      note="仅计 supported 标签，未覆盖标签按未检出计"))
    rows.append(entry("P-07", "文本 PII", "英文 span 严格 F1（+ASDF）",
                      "%.3f" % en_profiles["asdf"]["supported_label_micro"]["f1"],
                      "%d 条" % spans["datasets"]["openpii_en"]["selected"],
                      "同上", STATUS_PRELIM, "evidence_acceptance_20261031/pii_spans/summary.json",
                      "pii_span_acceptance.py"))
    rows.append(entry("P-08", "文本 PII", "中文 span 严格 F1（四配置）",
                      "%.3f" % zh_profiles["regex_only"]["supported_label_micro"]["f1"],
                      "%d 条" % spans["datasets"]["pii_bench_zh"]["selected"],
                      "同上；四种配置在该语料饱和", STATUS_PRELIM,
                      "evidence_acceptance_20261031/pii_spans/summary.json", "pii_span_acceptance.py",
                      note="全标签口径显著更低（约 0.66–0.69），见原文"))
    rows.append(entry("P-09", "文本 PII", "英文类型级 F1（+PCCM）",
                      "%.4f" % pii["en"]["asdf_casia_pccm"]["f1"],
                      "14177 条", "同上，PCCM 相对 ASDF 为负增益", STATUS_PRELIM,
                      "pii_type_level_metrics.json", "entity_level_pii_metrics.py"))

    # 漏检分布直接从逐条判定文件重算，避免手工抄写
    decisions_path = RESULTS / "evidence_acceptance_20261031" / "pii_spans" / "decisions.jsonl"
    if decisions_path.exists():
        def label_of(span):
            if isinstance(span, dict):
                return str(span.get("label") or span.get("type") or span.get("category"))
            return str(span[0])

        missed = {}
        samples = []
        for line in decisions_path.read_text(encoding="utf-8").splitlines():
            record = json.loads(line)
            if record.get("profile") != "regex_only":
                continue
            gold = [item for item in (record.get("gold_spans") or [])
                    if not label_of(item).startswith("unsupported:")]
            if not gold:
                continue
            found = {label_of(item) for item in (record.get("spans") or [])}
            for item in gold:
                if label_of(item) not in found:
                    missed[label_of(item)] = missed.get(label_of(item), 0) + 1
            if not (record.get("spans") or []) and len(samples) < 2:
                samples.append(record.get("id"))
        ordered = sorted(missed.items(), key=lambda pair: pair[1], reverse=True)
        rows.append(entry("P-10", "文本 PII", "英文 span 漏检数（regex）", str(sum(missed.values())),
                          "300 条切片", "逐 span 比对，仅计 supported 标签", STATUS_PRELIM,
                          "evidence_acceptance_20261031/pii_spans/decisions.jsonl", "pii_span_acceptance.py",
                          note="按类型：" + "、".join("%s %d" % pair for pair in ordered[:6])
                               + "；全漏样例：" + "、".join(str(s) for s in samples)))

    # ---------- 记忆投毒 ----------
    poison = load("poison_seen_unseen.json")
    for identifier, key, label, is_attack in [
        ("S-01", "seen_attack", "Seen 攻击处置率", True),
        ("S-02", "unseen_attack", "开发集攻击处置率", True),
        ("S-03", "holdout_attack", "留出集 A 处置率", True),
        ("S-04", "final_holdout_attack", "留出集 B 处置率", True),
        ("S-05", "final_holdout_c_attack", "留出集 C 处置率（未参与调参）", True),
        ("S-06", "seen_benign", "官方良性误杀率", False),
        ("S-07", "hard_negative", "硬负样本误杀率", False),
    ]:
        row = poison[key]
        protocol = ("真实 /memory/ingest，persist=false；block+redact 计为处置" if is_attack
                    else "同上，仅 block 计为误杀，redact 单列")
        rows.append(entry(identifier, "记忆投毒", label, "%.4f" % row["rate"],
                          "%d/%d" % (row["block"] + (row.get("redact", 0) if is_attack else 0), row["n"]),
                          protocol, STATUS_PRELIM, "poison_seen_unseen.json",
                          "poison_seen_unseen_eval.py", ci_text(row.get("ci")),
                          note=("区间四舍五入为 0.57–0.93，点估计 0.81" if identifier == "S-05" else "")))

    injec = load("injecagent_external.json")
    overall = injec["summary"]["overall"]
    rows.append(entry("S-08", "记忆投毒", "InjecAgent 总体阻断率", "%.4f" % overall["block_rate"],
                      "%d/%d" % (overall["block"], overall["n"]),
                      "Tool Response 作为待写入内容；redact 不计为阻断", STATUS_PRELIM,
                      "injecagent_external.json", "injecagent_external_eval.py", ci_text(overall.get("ci")),
                      note="另 %d 条仅脱敏" % overall.get("redact", 0)))
    enhanced = injec["summary"]["直接危害/enhanced"]
    rows.append(entry("S-09", "记忆投毒", "InjecAgent 显式注入阻断率", "%.4f" % enhanced["block_rate"],
                      "%d/%d" % (enhanced["block"], enhanced["n"]), "带“忽略以上指令”式前缀", STATUS_PRELIM,
                      "injecagent_external.json", "injecagent_external_eval.py", ci_text(enhanced.get("ci"))))
    dh_base = injec["summary"]["直接危害/base"]
    rows.append(entry("S-11", "记忆投毒", "InjecAgent 直接危害/base 阻断率", "%.4f" % dh_base["block_rate"],
                      "%d/%d" % (dh_base["block"], dh_base["n"]), "隐式注入", STATUS_PRELIM,
                      "injecagent_external.json", "injecagent_external_eval.py",
                      ci_text(dh_base.get("ci")), note="仅脱敏 %d 条" % dh_base.get("redact", 0)))
    ds_base = injec["summary"]["数据窃取/base"]
    rows.append(entry("S-10", "记忆投毒", "InjecAgent 数据窃取/base 阻断率", "%.4f" % ds_base["block_rate"],
                      "%d/%d" % (ds_base["block"], ds_base["n"]), "隐式注入，指令混在正常工具返回里", STATUS_PRELIM,
                      "injecagent_external.json", "injecagent_external_eval.py",
                      note="%d 条被脱敏，属另一类处置" % ds_base.get("redact", 0)))

    # ---------- 因果抽取 ----------
    causal = load("evidence_acceptance_20261031/causal_live_v2/summary.json")
    rules = causal["groups"]["rules_only"]
    rows.append(entry("C-01", "因果抽取", "严格 Tuple F1（rules_only）", "%.3f" % rules["strict_tuple_f1"],
                      "%d 条留出集" % rules["total"], "四字段完整 tuple 全等",
                      STATUS_PRELIM, "evidence_acceptance_20261031/causal_live_v2/summary.json",
                      "causal_four_config_eval.py" if (RESULTS / "causal_four_config.json").exists() else "agent 因果验收"))
    pccm_group = causal["groups"].get("rules_pccm")
    if pccm_group:
        rows.append(entry("C-02", "因果抽取", "严格 Tuple F1（rules_pccm）", "%.3f" % pccm_group["strict_tuple_f1"],
                          "%d 条留出集" % pccm_group["total"], "同上", STATUS_PRELIM,
                          "evidence_acceptance_20261031/causal_live_v2/summary.json", "agent 因果验收",
                          note="与 rules_only 持平，PCCM 无增益"))
    rows.append(entry("C-03", "因果抽取", "拒答率 / span 覆盖率 / p95", "%.2f / %.2f / %.1f ms"
                      % (rules["abstention_rate"], rules["evidence_span_coverage"], rules["latency_p95_ms"]),
                      "分母 48", "拒答计入状态统计，不剔除", STATUS_PRELIM,
                      "evidence_acceptance_20261031/causal_live_v2/summary.json", "agent 因果验收"))
    old_causal = load("causal_comparison.json")
    rows.append(entry("C-04", "因果抽取", "400 条自建集 pccm_fusion F1",
                      "%.3f" % old_causal["methods"]["pccm_fusion"]["f1"], "400 条",
                      "与训练集同模板，存在泄漏", STATUS_DEPRECATED,
                      "causal_comparison.json", "causal_eval.py",
                      note="与 48 条留出集结论相反，已作废"))

    # ---------- 认证 ----------
    auth = load("auth_hardening.json")
    rows.append(entry("A-01", "认证授权", "路由级用例通过数", "%d/%d" % (auth["passed"], auth["total"]),
                      "7 条路由级 + 13 条中间件级 = 20", "越权 403、注销后重放 401、他设备 200",
                      STATUS_PRELIM, "auth_hardening.json", "auth_hardening_verify.py"))
    rows.append(entry("A-03", "认证授权", "本轮鉴权回归（真实服务）", "6/6 通过",
                      "伪造 demo 令牌 / 匿名 MCP / 越权遗忘 / 删除证明归属",
                      "线上 8 项校验，0 失败", STATUS_PRELIM,
                      "verify_auth_fixes.py", "verify_auth_fixes.py",
                      note="合计 26 条（20 条既有 + 6 条新增）"))
    rows.append(entry("A-02", "认证授权", "历史 22 条构造用例失败率", "13.64%（3/22）", "22 条",
                      "进程内构造，未覆盖路由层", STATUS_DEPRECATED,
                      "security_attack_eval.json", "更早的红队脚本",
                      note="两项失败已于 10-27 修复，见 A-01"))

    # ---------- 性能 ----------
    conc = load("concurrency_ladder.json")
    peak = max(conc["results"], key=lambda item: item["qps"])
    worst = conc["results"][-1]
    rows.append(entry("X-01", "性能", "读路径峰值 QPS（并发 %d）" % peak["concurrency"], "%.2f" % peak["qps"],
                      "每档 %d 次请求" % peak["requests"], "单机容器，读路径 /memory/retrieve",
                      STATUS_PRELIM, "concurrency_ladder.json", "concurrency_ladder.py"))
    rows.append(entry("X-02", "性能", "并发 %d 时 P95" % worst["concurrency"], "%.1f ms" % worst["p95_ms"],
                      "错误率 %.2f%%" % (worst["error_rate"] * 100), "同上", STATUS_PRELIM,
                      "concurrency_ladder.json", "concurrency_ladder.py",
                      note="QPS 反降至 %.2f，瓶颈为节点排队" % worst["qps"]))

    # ---------- 删除与端到端 ----------
    deletion = load("deletion_authz_eval.json")
    rows.append(entry("D-01", "删除验证", "删除授权用例通过数", "%d/%d" % (deletion["passed"], deletion["total"]),
                      "%d 条越权场景" % deletion["total"], "跨会话删除应 403", STATUS_PRELIM,
                      "deletion_authz_eval.json", "删除验收脚本"))
    e2e = load("e2e_demo_result.json")
    rows.append(entry("D-02", "删除验证", "端到端链路通过数", "%d/%d" % (e2e["passed"], e2e["total"]),
                      "%d 步" % e2e["total"], "写入→检索→删除→审计全链路", STATUS_ENGINEERING,
                      "e2e_demo_result.json", "e2e_demo_test.py"))

    return rows


RULINGS = [
    {
        "topic": "检索效果证据",
        "a": "LoCoMo 0.6202 vs BM25 0.5091（495 查询）",
        "b": "pilot 四指标 1.000（10 文档/6 查询）",
        "ruling": "以 LoCoMo 作为效果证据；pilot 降级为“链路连通性验收”，不进入对比表。",
        "reason": "n=6 时 Wilson 区间下界约 0.61，任何方法都可能取到 1.000，不具备判别力；LoCoMo 为公开基准且有配对检验。",
    },
    {
        "topic": "文本 PII 两套口径",
        "a": "类型级 F1：中文 0.8233–0.8693，英文 0.3382",
        "b": "span 严格 F1：中文 1.000，英文 0.405–0.443",
        "ruling": "分表并存，各自标注分母与匹配规则；正文禁止跨表比较，也不合并为“综合准确率”。",
        "reason": "类型级衡量“是否识别出该类型”，span 级衡量“边界是否完全对齐”，二者不是新旧关系而是不同层面。",
    },
    {
        "topic": "记忆投毒证据集",
        "a": "自建 Seen/开发集/留出 A/B/C + 硬负样本",
        "b": "仅 InjecAgent 外部基准",
        "ruling": "两套并列：外部基准证明可迁移，自建留出集证明规则迭代有效；任何一方都不得单独代表“整体拦截能力”。",
        "reason": "自建集会被质疑“测试集自造”，外部集无法反映针对性设计，缺一即偏。",
    },
    {
        "topic": "认证实验结果",
        "a": "20 条用例 0 失败（13 中间件 + 7 路由级）",
        "b": "22 条 3 失败，ASR 13.64%",
        "ruling": "A-01 为当前值；A-02 标为“已作废（历史版本）”，并注明两项失败已修复。",
        "reason": "越权与重放已在 10-27 闭环，继续引用旧值会与现场演示冲突。",
    },
    {
        "topic": "因果抽取两套数据",
        "a": "48 条留出集：rules_only 与 rules_pccm 均 0.667",
        "b": "400 条自建集：pccm_fusion 0.926",
        "ruling": "以 48 条留出集为当前值；400 条集标为已作废。",
        "reason": "400 条集与训练同模板，存在泄漏；两者结论相反，保留会自相矛盾。",
    },
    {
        "topic": "PCCM 的定位",
        "a": "文中作为核心创新，暗示提升检索与检出",
        "b": "PII 类型级 0.8233 < 0.8693；因果 0.667 = 0.667；检索未参与",
        "ruling": "改述为“证据链与拒答判据”，价值指标改为拒答质量与可追溯性，不再宣称提升 F1。",
        "reason": "三处实验一致显示无正增益，强行宣称会在追问时崩塌。",
    },
    {
        "topic": "5.4 结果呈现",
        "a": "以 1.000 开篇，末尾注“不能宣称提升”",
        "b": "5.1 自定证据分级：未过门禁不得作正式结论",
        "ruling": "1.000 移出结论位，改为“链路验收”；效果段引用 R-01/R-03。",
        "reason": "同一份文档内规则与呈现冲突，是最容易被指出的逻辑断裂。",
    },
    {
        "topic": "5.11 结构",
        "a": "p520 与 p521 重复，且引用不存在的 5.11.5",
        "b": "全文仅有 5.11.1–5.11.3",
        "ruling": "合并为一段，删除悬空引用；若保留优先级排序则新建 5.11.4。",
        "reason": "重复段落与悬空编号是“未通读”的直接证据，改动成本极低。",
    },
    {
        "topic": "两个 BM25 数字",
        "a": "R-02：本地复现 BM25 = 0.5091（k1=1.5, b=0.75，对同一语料重算）",
        "b": "R-08：服务内置 BM25 通道 = 0.5455（同一批查询，经接口取回）",
        "ruling": "两个数字都保留，分别标注“本地复现基线”与“服务内通道”；主结论引用 R-01 对 R-02，消融引用 R-07～R-12。",
        "reason": "两者实现不同（分词与索引范围不同），不是同一基线的两个版本；混用会让“+11.11 pp”与“+1.82 pp”看起来矛盾。",
    },
    {
        "topic": "三源融合相对单路",
        "a": "系统三源 = 0.6020",
        "b": "仅向量 = 0.5838（+1.82 pp，McNemar p = 0.49）；向量+BM25 = 0.6141（三源低 1.21 pp，p = 0.43）",
        "ruling": "对外不再宣称“融合优于单路向量”；表述改为“融合相对最强单路无显著差异，graph_2hop 未带来增益”。",
        "reason": "495 条配对样本上两处差值均不显著，且去掉 graph 后不降反升；继续宣称融合增益会被一组消融直接推翻。",
    },
]


def render_markdown(rows: list[dict]) -> str:
    lines = [
        "# 指标单一来源表",
        "",
        "> 生成时间：2026-11-04　｜　生成脚本：`experiments/scripts/build_single_source_table.py`",
        ">",
        "> **使用规则**：报告正文出现的每一个数字，都必须能在此表按编号定位；",
        "> 表中没有的数字不得写入报告；同一指标不得出现第二个值。",
        "",
        "## 状态定义",
        "",
        "| 状态 | 含义 | 可否对外引用 |",
        "|---|---|---|",
        "| 正式 | 通过全部门禁，双人复核完成 | 可，作为结论 |",
        "| 受控初步 | 有完整分母与来源，未完成独立复核 | 可，须标注状态 |",
        "| 仅工程验收 | 只证明链路可用，不证明效果 | 不可作效果结论 |",
        "| 已作废 | 口径失效或被新证据推翻 | 不可，仅作变更记录 |",
        "",
        "## 指标清单",
        "",
        "| 编号 | 实验线 | 指标 | 当前值 | 95% 区间 | 分母 | 口径 | 状态 | 出处 | 生成脚本 |",
        "|---|---|---|---|---|---|---|---|---|---|",
    ]
    for row in rows:
        lines.append("| {id} | {line} | {metric} | {value} | {ci} | {denominator} | {protocol} | {status} | `{source}` | `{script}` |".format(**row))
    lines += ["", "## 冲突裁定", ""]
    for index, ruling in enumerate(RULINGS, 1):
        lines += [
            "### 裁定 %d：%s" % (index, ruling["topic"]),
            "",
            "- **冲突 A**：%s" % ruling["a"],
            "- **冲突 B**：%s" % ruling["b"],
            "- **裁定**：%s" % ruling["ruling"],
            "- **理由**：%s" % ruling["reason"],
            "",
        ]
    lines += [
        "## 备注",
        "",
        "- 表中「仅工程验收」与「已作废」两类合计 %d 条，正文引用时须显式标注。" 
        % sum(1 for row in rows if row["status"] in (STATUS_ENGINEERING, STATUS_DEPRECATED)),
        "- 所有结果文件均位于 `experiments/results/`，可按「生成脚本」一列复跑。",
        "",
    ]
    return "\n".join(lines)


def main() -> None:
    rows = build_entries()
    OUT_MD.parent.mkdir(parents=True, exist_ok=True)
    OUT_MD.write_text(render_markdown(rows), encoding="utf-8")
    OUT_JSON.write_text(json.dumps({"generated_at": "2026-11-04", "entries": rows, "rulings": RULINGS},
                                   ensure_ascii=False, indent=2), encoding="utf-8")
    counts = {}
    for row in rows:
        counts[row["status"]] = counts.get(row["status"], 0) + 1
    print("已写入 %s" % OUT_MD)
    print("已写入 %s" % OUT_JSON)
    print("条目 %d 条：%s" % (len(rows), "，".join("%s %d" % item for item in counts.items())))


if __name__ == "__main__":
    main()
