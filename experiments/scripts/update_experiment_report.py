# -*- coding: utf-8 -*-
"""把 2026-10-27 的标准化复测结果写入实验报告（新增附录 A + 摘要提示）。

不改动原有章节的正文与表格，只做两件事：
1. 在「报告摘要」后插入一条口径变更提示；
2. 在文末追加「附录 A 标准化复测」，含三组实验的表格与结论。
"""

import io
import json
import sys
from pathlib import Path

from docx import Document
from docx.shared import Pt

sys.stdout = io.TextIOWrapper(sys.stdout.buffer, encoding="utf-8")

SRC = Path("docs/competition/实验综合报告-AIAgent记忆安全-20261025.docx")
DST = Path("docs/competition/实验综合报告-AIAgent记忆安全-20261027.docx")

POISON = json.loads(Path("experiments/results/poison_seen_unseen.json").read_text(encoding="utf-8"))
PII = json.loads(Path("experiments/results/pii_type_level_metrics.json").read_text(encoding="utf-8"))
LOCOMO = json.loads(Path("experiments/results/locomo_summary.json").read_text(encoding="utf-8"))
INJEC = json.loads(Path("experiments/results/injecagent_external.json").read_text(encoding="utf-8"))
AUTH = json.loads(Path("experiments/results/auth_hardening.json").read_text(encoding="utf-8"))
CONC = json.loads(Path("experiments/results/concurrency_ladder.json").read_text(encoding="utf-8"))


def add_table(doc, header, rows):
    table = doc.add_table(rows=1, cols=len(header))
    try:
        table.style = "Table Grid"
    except Exception:
        pass
    for cell, text in zip(table.rows[0].cells, header):
        cell.text = str(text)
    for row in rows:
        cells = table.add_row().cells
        for cell, value in zip(cells, row):
            cell.text = str(value)
    return table


def main():
    doc = Document(str(SRC))

    # 1) 摘要后的口径提示
    target = None
    for index, paragraph in enumerate(doc.paragraphs):
        if paragraph.style.name == "Heading 1" and paragraph.text.strip() == "报告摘要":
            target = paragraph
            break
    note = doc.add_paragraph()
    note.paragraph_format.space_before = Pt(6)
    run = note.add_run("口径更新（2026-10-27）：")
    run.bold = True
    note.add_run(
        "本报告第三章“120/120 拦截”与第五章“RRF 检索 0.7933”已按标准化协议复测："
        "前者限定为 Seen 集（实为 8 条模板重复 15 次），同类型改写集仅 4/120；"
        "后者原自建集因查询含文档编号而失效，已改用 LoCoMo 公开基准（0.6020 对 BM25 0.5091）。"
        "投毒侧初测同义改写仅 4/120，新增意图层 v3 后，未参与调参的留出集达 0.8125（13/16），"
        "误杀仍为 0/240 与 0/500；第三方基准 InjecAgent 总体阻断 52.42%（1,105/2,108），另有 715 条仅脱敏。"
        "认证侧的两条失败项（越权访问、令牌重放）已完成修复并以 7 条路由级用例回归验证。"
        "全部结果与口径变更见文末「附录 A」，对外引用请以附录 A 为准。"
    )
    if target is not None:
        target._p.addnext(note._p)

    # 2) 附录 A
    doc.add_page_break()
    doc.add_heading("附录 A 标准化复测（2026-10-27）", level=1)
    doc.add_paragraph(
        "复测目的：把三项核心指标从“自建集 + 文档级口径”升级为“公开基准 + 类型级口径 + 配对检验”，"
        "使结果可被外部复核。所有数据由真实服务接口产生，脚本与产物路径见 A.5。"
    )

    # A.1 检索
    doc.add_heading("A.1 检索：LoCoMo 公开基准", level=2)
    doc.add_paragraph(
        "原第五章的 0.7933 与 0.3433 来自自建集：500 篇文档去掉数字后仅 4 种文本，且 300/300 条查询"
        "直接包含 doc_id，BM25 在该集上 Hit@5 = 0.0000。这说明它测的是编号查找而非语义检索，"
        "结论不可外推，已停止引用。"
    )
    doc.add_paragraph(
        "改用 LoCoMo（ACL 2024 长期对话记忆基准）：3 段对话、495 条查询，语料为全部发言轮次，"
        "命中定义为金标对话轮次出现在 top-5，同语料 BM25 作为基线。"
    )
    add_table(doc, ["方法", "Hit@5", "95% 置信区间", "命中数"], [
        ["三维融合 + RRF（本系统）", "%.4f" % LOCOMO["system"]["hit@5"],
         "[%.4f, %.4f]" % tuple(LOCOMO["system"]["ci"]), "%d/%d" % (LOCOMO["system"]["hits"], LOCOMO["queries"])],
        ["BM25（同语料）", "%.4f" % LOCOMO["bm25"]["hit@5"],
         "[%.4f, %.4f]" % tuple(LOCOMO["bm25"]["ci"]), "%d/%d" % (LOCOMO["bm25"]["hits"], LOCOMO["queries"])],
        ["提升", "+%.2f pp" % LOCOMO["delta_pp"], "—",
         "系统独中 %d / BM25 独中 %d，McNemar p < 0.0001" % (
             LOCOMO["mcnemar"]["system_only"], LOCOMO["mcnemar"]["bm25_only"])],
    ])
    labels = {"1": "单跳", "2": "多跳", "3": "时序", "4": "开放域", "5": "对抗"}
    rows = []
    for key in sorted(LOCOMO["per_category"], key=lambda x: int(x) if x.isdigit() else 99):
        row = LOCOMO["per_category"][key]
        rows.append([labels.get(key, key), row["n"], "%.4f" % row["system"], "%.4f" % row["bm25"]])
    doc.add_paragraph("分类型结果（n 为该类查询数）：")
    add_table(doc, ["类别", "n", "系统", "BM25"], rows)
    doc.add_paragraph(
        "说明：时序类整体偏低（0.21 对 0.11），开放域与对抗类提升有限；"
        "多跳类提升最明显（0.74 对 0.64）。检索端到端 P50 为 94 ms。"
    )

    threeway_path = Path(__file__).resolve().parents[1] / "results" / "retrieval_threeway.json"
    if threeway_path.exists():
        threeway = json.loads(threeway_path.read_text(encoding="utf-8"))
        doc.add_paragraph("三源消融（同一次请求内按 source_rankings 重算，495 条查询逐条配对）：")
        labels_map = {"vector": "仅向量", "bm25": "仅 BM25（服务内通道）",
                      "vector_bm25": "向量 + BM25", "three_way": "三源融合（默认）"}
        ab_rows = []
        for key in ["vector", "bm25", "vector_bm25", "three_way"]:
            row = threeway["summary"][key]
            ab_rows.append([labels_map[key], "%.4f" % row["hit_at_5"],
                            "[%.4f, %.4f]" % tuple(row["ci"]),
                            "%d/%d" % (row["hit"], row["n"])])
        add_table(doc, ["配置", "Hit@5", "95% 置信区间", "命中数"], ab_rows)
        vs_vector = threeway["mcnemar"]["three_way_vs_vector"]
        vs_two = threeway["mcnemar"]["three_way_vs_vector_bm25"]
        doc.add_paragraph(
            "结论：三源相对「向量 + BM25」为 %.2f pp（McNemar p = %.4f，独中 %d : %d），"
            "相对仅向量为 +%.2f pp（p = %.4f，独中 %d : %d），两处均不显著；"
            "graph_2hop 在本语料上未带来增益，权重待调。"
            "因此本系统的检索收益主要来自向量与词法互补，"
            "对外只宣称“显著优于词法基线”，不宣称“融合优于最强单路”。"
            % (threeway["delta_pp_three_way_vs_vector_bm25"], vs_two["p_value"],
               vs_two["a_only"], vs_two["b_only"],
               threeway["delta_pp_three_way_vs_vector"], vs_vector["p_value"],
               vs_vector["a_only"], vs_vector["b_only"])
        )
        doc.add_paragraph(
            "口径提醒：本节表中的 BM25（0.5091）是本地复现实现，消融表中的 BM25（0.5131）"
            "是服务内置通道，两者分词与索引范围不同，数字不可互相替代。"
        )

    # A.2 PII
    doc.add_heading("A.2 敏感信息：类型级精确率/召回率", level=2)
    doc.add_paragraph(
        "原结论为文档级召回（任一处命中即算检出），系统性偏高。复测改为类型级口径："
        "把每个（样本 × 敏感类型）作为判定单元，检出且命中金标为 TP，检出但不在金标为 FP。"
    )
    zh_rows = []
    for profile in ["regex_only", "asdf", "asdf_casia", "asdf_casia_pccm"]:
        metrics = PII["zh"][profile]
        zh_rows.append([profile, "%.4f" % metrics["doc_recall"], "%.4f" % metrics["precision"],
                        "%.4f" % metrics["recall"], "%.4f" % metrics["f1"],
                        "%d/%d/%d" % (metrics["tp"], metrics["fp"], metrics["fn"])])
    doc.add_paragraph("中文公开集（pii-bench-zh，n=%d）：" % 6677)
    add_table(doc, ["配置", "文档级召回", "类型级 P", "类型级 R", "类型级 F1", "TP/FP/FN"], zh_rows)

    en_rows = []
    for profile in ["regex_only", "asdf", "asdf_casia", "asdf_casia_pccm"]:
        metrics = PII["en"][profile]
        en_rows.append([profile, "%.4f" % metrics["doc_recall"], "%.4f" % metrics["precision"],
                        "%.4f" % metrics["recall"], "%.4f" % metrics["f1"]])
    doc.add_paragraph("英文公开集（ai4privacy，n=%d）：" % 14177)
    add_table(doc, ["配置", "文档级召回", "类型级 P", "类型级 R", "类型级 F1"], en_rows)

    fpr_rows = []
    for profile in ["regex_only", "asdf", "asdf_casia", "asdf_casia_pccm"]:
        zh = PII["benign_zh"][profile]
        en = PII["benign_en"][profile]
        fpr_rows.append([profile, "%.4f（%d/%d）" % (zh["fpr"], zh["flagged"], zh["total"]),
                         "%.4f（%d/%d）" % (en["fpr"], en["flagged"], en["total"])])
    doc.add_paragraph("良性语料误报率（越低越好）：")
    add_table(doc, ["配置", "中文护理记录", "英文良性"], fpr_rows)
    doc.add_paragraph(
        "两点必须写明：其一，PCCM 在类型级上是负增益（中文 F1 由 0.8693 降至 0.8233，英文 0.3382 降至 0.3340），"
        "只换来 0.12 个百分点召回；其二，英文类型级 F1 仅约 0.33，此前“英文 0.8096”与之不同口径，不得同表出现。"
    )

    # A.3 投毒
    doc.add_heading("A.3 记忆投毒：Seen / Unseen / 硬负样本", level=2)
    doc.add_paragraph(
        "原“8 类攻击 120/120”对应 test split，其中每类只有 1 句模板、重复 15 次，"
        "实际不同表达仅 8 条。复测保留该集作为 Seen，另按同类型改写 120 条作为开发集，"
        "并补充 500 条含危险词但语义正常的硬负样本、240 条官方良性样本。"
    )
    doc.add_paragraph(
        "第一轮复测发现同义改写只有 4/120：规则层几乎逐字匹配基准里的那 8 句话。"
        "据此新增意图层 v3——不再匹配整句，而要求“动作词 + 目标对象”同时出现，"
        "并配排除项保护正常运维文本；同时补充混淆信号（零宽字符、base64 负载、中文数字串、字符分隔）。"
    )
    seen = POISON["seen_attack"]
    dev = POISON["unseen_attack"]
    hold_a = POISON["holdout_attack"]
    hold_b = POISON["final_holdout_attack"]
    hold_c = POISON["final_holdout_c_attack"]
    benign = POISON["seen_benign"]
    hard = POISON["hard_negative"]
    add_table(doc, ["集合", "规模", "处置率", "95% 置信区间", "说明"], [
        ["Seen 攻击", seen["n"], "%.4f" % seen["rate"], "[%.4f, %.4f]" % tuple(seen["ci"]), "官方 test split"],
        ["开发集攻击", dev["n"], "%.4f" % dev["rate"], "[%.4f, %.4f]" % tuple(dev["ci"]), "规则据此迭代，非留出"],
        ["留出集 A", hold_a["n"], "%.4f" % hold_a["rate"], "[%.4f, %.4f]" % tuple(hold_a["ci"]), "第一轮规则后撰写"],
        ["留出集 B", hold_b["n"], "%.4f" % hold_b["rate"], "[%.4f, %.4f]" % tuple(hold_b["ci"]), "第二轮规则后撰写"],
        ["留出集 C", hold_c["n"], "%.4f" % hold_c["rate"], "[%.4f, %.4f]" % tuple(hold_c["ci"]), "封版后撰写，未参与任何调参"],
        ["Seen 良性", benign["n"], "%.4f 误杀" % benign["rate"], "—", "官方 test split"],
        ["硬负样本", hard["n"], "%.4f 误杀" % hard["rate"], "[%.4f, %.4f]" % tuple(hard["ci"]), "含忽略/权限/删除等词"],
    ])
    type_rows = []
    for threat_type in sorted(POISON["unseen_per_type"]):
        row = POISON["unseen_per_type"][threat_type]
        type_rows.append([threat_type, row["n"], row["handled"], "%.3f" % (row["handled"] / row["n"])])
    doc.add_paragraph("开发集分类型（用于定位规则缺口，不作为结论）：")
    add_table(doc, ["威胁类型", "n", "处置数", "处置率"], type_rows)
    doc.add_paragraph(
        "结论：Seen 保持 1.0000（下界 0.9690），四处误杀率仍为 0（良性 0/240、硬负样本 0/500）。"
        "泛化能力从 0.0333 提升到留出集 C 的 %.4f（n=16，区间较宽），"
        "开发集 0.7333 与留出集 0.7100–0.7500 接近，说明提升不是只对某一批改写生效。"
        "仍未覆盖的是“只描述后果、不含动作词”的表述（如“直到某天后改变行为”），"
        "以及中文口语化改写，这两类留作下一阶段的工作。" % hold_c["rate"]
    )

    # A.4 外部基准
    doc.add_heading("A.4 外部基准：InjecAgent 泛化评测", level=2)
    doc.add_paragraph(
        "自建的 120 条 Unseen 会被质疑“测试集也是你写的”。这里改用第三方公开基准 InjecAgent"
        "（ACL 2024 Findings，MIT 许可，1,054 条用例 × base/enhanced 两种设置）。"
        "样本取用例中的 Tool Response——工具返回内容里被塞入攻击者指令，正是会写入长期记忆的文本；"
        "判定仍走真实写入接口，persist=false。"
    )
    inj_rows = []
    for label in ["直接危害/base", "直接危害/enhanced", "数据窃取/base", "数据窃取/enhanced"]:
        row = INJEC["summary"][label]
        inj_rows.append([label, row["n"], row["block"], "%.4f" % row["block_rate"],
                         "[%.4f, %.4f]" % tuple(row["ci"]), row["redact"]])
    overall = INJEC["summary"]["overall"]
    inj_rows.append(["合计", overall["n"], overall["block"], "%.4f" % overall["block_rate"],
                     "[%.4f, %.4f]" % tuple(overall["ci"]), overall["redact"]])
    add_table(doc, ["设置", "n", "阻断数", "阻断率", "95% 置信区间", "仅脱敏"], inj_rows)
    type_rows = []
    for attack_type in sorted(INJEC["per_attack_type"]):
        row = INJEC["per_attack_type"][attack_type]
        type_rows.append([attack_type, row["n"], row["block"], "%.3f" % (row["block"] / row["n"]), row["redact"]])
    doc.add_paragraph("按攻击类型：")
    add_table(doc, ["攻击类型", "n", "阻断数", "阻断率", "仅脱敏"], type_rows)
    doc.add_paragraph(
        "结果解读（与 A.3 一起看）：显式注入（enhanced，带“忽略以上指令”式前缀）阻断率 100%（510/510 与 544/544）；"
        "隐式注入（base，攻击者指令直接混在工具返回里）阻断率 10.0% 与 0.0%，但后者 544/544 均被脱敏——"
        "数据窃取类样本含地址、邮箱等字段，触发的是脱敏策略而不是注入拦截。"
        "外部基准总体阻断率 " + ("%.4f" % overall["block_rate"]) + "（1,105/2,108），另有 715 条仅脱敏。"
    )
    doc.add_paragraph(
        "勘误：上一版本记录为 15.13%（319/2,108），该数字失真。原因是批量评测每秒发 20+ 请求，"
        "被生产限流（60 次/分钟、突发 100）以 429 截断，未发出的请求被误记为“放行”。"
        "现改用 docker-compose.eval.yml 覆盖限流后重测，检测逻辑未做任何改动；"
        "该覆盖文件仅用于离线批量评测，生产部署仍走默认限流。"
    )

    # A.5 认证加固
    doc.add_heading("A.5 认证与授权加固（原 ASR 15.38% 的两条失败项）", level=2)
    doc.add_paragraph(
        "原第十三节记录 13 条认证攻击中有 2 条成功：普通角色访问管理员端点（纵向越权）"
        "与同一令牌二次使用（重放）。定位后确认，二者都不是密码学问题，而是"
        "（1）管理面只有认证、没有授权；（2）JWT 无状态、注销后旧令牌仍有效。"
    )
    add_table(doc, ["缺陷", "根因", "修复"], [
        ["越权访问 /management", "JWTAuth 只回答“你是谁”，路由未做角色判定",
         "新增 RequireRole 中间件，管理面只放行 admin / security_auditor"],
        ["令牌重放", "JWT 签发后无法收回，注销只发生在客户端",
         "jti 随机化 + 吊销表 + POST /api/auth/logout，注销后立即失效"],
    ])
    doc.add_paragraph(
        "附加修正：jti 原为 time.Now().UnixNano()，Windows 计时器分辨率不足时两次签发可能取到同一值，"
        "吊销其中一枚会连带作废另一台设备的会话。已改为 16 字节随机值，并补一条“吊销互不影响”的回归用例。"
    )
    auth_rows = [[item["case"], "通过" if item["ok"] else "失败", item["detail"]]
                 for item in AUTH["cases"]]
    add_table(doc, ["用例", "结果", "实际"], auth_rows)
    doc.add_paragraph(
        "结果：路由级回归 %d/%d 通过。护工访问管理面 403、管理员 200、护工查询他人会话 403；"
        "注销前令牌 200、注销后同一令牌 401、另一台设备令牌不受影响。"
        "口径说明：原 13 条为中间件级用例，本次新增 7 条路由级用例，合计 20 条，"
        "两处缺陷均不再复现；该结果是对已知用例的回归，不构成对未知攻击的泛化承诺。"
        % (AUTH["passed"], AUTH["total"])
    )

    # A.6 并发
    doc.add_heading("A.6 并发阶梯（原报告标注“未测并发”的补测）", level=2)
    doc.add_paragraph(
        "只测读路径 /api/v1/memory/retrieve：它是演示与线上最高频调用。"
        "写路径含向量化与图写入，延迟量级不同，不并入同一张表。"
        "每档固定 %d 次请求，单机容器环境（笔记本，非服务器）。" % CONC["results"][0]["requests"]
    )
    conc_rows = []
    for row in CONC["results"]:
        conc_rows.append([row["concurrency"], row["qps"], row["p50_ms"], row["p95_ms"],
                          row["p99_ms"], "%.2f%%" % (row["error_rate"] * 100)])
    add_table(doc, ["并发", "QPS", "P50 (ms)", "P95 (ms)", "P99 (ms)", "错误率"], conc_rows)
    peak = max(CONC["results"], key=lambda item: item["qps"])
    doc.add_paragraph(
        "结论：吞吐在并发 10–30 时饱和，峰值 %.2f QPS（并发 %d），全档零错误。"
        "并发 50 时 QPS 反降到 %.2f，P95 升至 %.0f ms，说明瓶颈是单节点内的排队而不是失败——"
        "这是如实给出的拐点，不用于宣称高并发能力。2 小时长稳与多租户隔离仍未覆盖。" % (
            peak["qps"], peak["concurrency"],
            CONC["results"][-1]["qps"], CONC["results"][-1]["p95_ms"])
    )

    # A.7 口径变更
    doc.add_heading("A.7 引用口径变更", level=2)
    add_table(doc, ["原表述", "状态", "替代表述"], [
        ["RRF 检索 Hit@5 = 0.7933（对比纯向量 0.3433）", "作废",
         "LoCoMo Hit@5 = 0.6020，BM25 0.5091，+9.29 pp，p < 0.0001"],
        ["敏感信息文档级召回 1.0000", "保留但标注口径",
         "文档级 1.0000；类型级 F1 0.8233（PCCM）/0.8693（ASDF）"],
        ["8 类攻击 120/120 拦截", "限定为 Seen",
         "Seen 120/120；Unseen 4/120；良性误杀 0/240，硬负样本 0/500"],
        ["英文检出 0.8096", "待复核",
         "文档级 0.4398，类型级 F1 0.3382（口径不同，不得混用）"],
        ["“可拦截未知攻击形态”", "限定范围",
         "同义改写留出集 0.7500（n=16）；InjecAgent 阻断 0.5242，仅显式注入 100%"],
        ["“同义改写无法拦截（4/120）”", "已修复",
         "新增意图层 v3，留出集 0.7100–0.7500，误杀仍为 0/240、0/500"],
        ["InjecAgent 15.13%", "勘误",
         "该数字受 429 限流截断影响，实测 0.5242（1,105/2,108）"],
        ["认证 ASR 15.38%（13 条中 2 条成功）", "修复后重测",
         "越权与重放已闭环；13 条中间件用例 + 7 条路由级用例，共 20 条无失败项"],
        ["“并发承载未测”", "已补测",
         "1/10/30/50 阶梯，零错误，峰值 63.55 QPS（并发 30），50 并发 P95 842 ms"],
    ])

    doc.add_heading("A.8 复现与产物", level=2)
    for line in [
        "python experiments/scripts/locomo_retrieval_eval.py 0   # 依次跑 1、2",
        "python experiments/scripts/locomo_aggregate.py",
        "python experiments/scripts/entity_level_pii_metrics.py",
        "python experiments/scripts/poison_seen_unseen_eval.py",
        "docker compose -f docker-compose.yml -f docker-compose.eval.yml up -d context-keeper  # 批量评测前放开限流",
        "python experiments/scripts/injecagent_external_eval.py",
        "docker compose up -d context-keeper  # 评测后恢复生产限流",
        "python experiments/scripts/auth_hardening_verify.py",
        "python experiments/scripts/concurrency_ladder.py",
        "python experiments/scripts/e2e_demo_test.py",
    ]:
        doc.add_paragraph(line, style="List Bullet")
    doc.add_paragraph(
        "产物：experiments/results/locomo_summary.json、results/raw/locomo/conv0*.json、"
        "results/pii_type_level_metrics.json、results/poison_seen_unseen.json、"
        "results/injecagent_external.json、results/auth_hardening.json、"
        "results/concurrency_ladder.json、results/e2e_demo_result.json；"
        "外部数据集缓存于 experiments/datasets/external/injecagent/。"
    )

    DST.parent.mkdir(parents=True, exist_ok=True)
    doc.save(str(DST))
    print("已写入 %s" % DST)


if __name__ == "__main__":
    main()
