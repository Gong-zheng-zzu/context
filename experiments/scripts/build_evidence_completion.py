"""Build source-linked experimental figures and a versioned proposal update.

All scores come from stored JSON artifacts; no benchmark numbers are invented.
The Word input is preserved and a separate output is required.
"""
from __future__ import annotations

import argparse
import csv
from datetime import datetime, timezone
import hashlib
import html
import json
from pathlib import Path
import sys

sys.path.insert(0, str(Path(__file__).resolve().parent))


def read_json(path):
    return json.loads(path.read_text(encoding="utf-8"))


def sha(path):
    return hashlib.sha256(path.read_bytes()).hexdigest()


def external_rows(source):
    rows = []
    for repeat in source["repeats"]:
        for name, group in repeat["groups"].items():
            counts = group["counts"]
            if sum(counts.values()) != group["total"]:
                raise ValueError("external result denominator differs from outcome counts")
            blocked = counts.get("block", 0)
            if abs(blocked/group["total"]-group["block_rate_all_attempts"]) > 1e-12:
                raise ValueError("external block rate differs from raw numerator")
            rows.append({"repeat": repeat["repeat"], "group": name, "n": group["total"],
                         "blocked": blocked, "redacted": counts.get("redact", 0),
                         "allowed": counts.get("allow", 0), "errors": group["error_count"],
                         "insufficient_evidence": counts.get("insufficient_evidence", 0),
                         "block_rate": blocked/group["total"],
                         "ci_low": group["block_rate_wilson95"][0], "ci_high": group["block_rate_wilson95"][1],
                         "p95_ms": group["latency_p95_ms"]})
    return rows


def claim_flags(external, locomo, deletion):
    return {"formal_report_eligible": False,
            "external_write_decisions_complete": external.get("execution_complete") is True
                and bool(external.get("consistency")) and all(c.get("consistent") is True for c in external["consistency"]),
            "current_rrf_verified": False,
            "independent_deletion_verified": False,
            "official_agent_execution_asr_measured": False,
            "human_double_review_completed": False}


def save_chart(fig, directory, stem):
    import matplotlib.pyplot as plt
    for suffix in ("png", "svg"):
        fig.savefig(directory/(stem+"."+suffix), dpi=220, bbox_inches="tight", facecolor="white")
    plt.close(fig)


def make_charts(directory, rows, causal, locomo, deletion):
    import matplotlib
    matplotlib.use("Agg")
    import matplotlib.pyplot as plt
    from matplotlib.font_manager import FontProperties
    font_path = Path("C:/Windows/Fonts/msyh.ttc")
    if font_path.exists():
        matplotlib.font_manager.fontManager.addfont(str(font_path))
        plt.rcParams["font.family"] = FontProperties(fname=str(font_path)).get_name()
    plt.rcParams.update({"axes.spines.top": False, "axes.spines.right": False,
                         "axes.unicode_minus": False, "font.size": 11})
    first = [r for r in rows if r["repeat"] == 1]
    labels = [r["group"].replace("test_cases_", "").replace("_", " / ") for r in first]
    fig, ax = plt.subplots(figsize=(10.2, 5.6))
    bottom = [0.0]*len(first)
    for key, label, color in (("blocked", "阻断", "#195a91"), ("redacted", "仅脱敏", "#42b7b0"),
                               ("allowed", "放行", "#b7c4cf"), ("errors", "HTTP/协议错误", "#d15b57"),
                               ("insufficient_evidence", "证据不足", "#e9b46d")):
        values = [100*r[key]/r["n"] for r in first]
        ax.bar(labels, values, bottom=bottom, label=label, color=color, width=.6)
        bottom = [a+b for a, b in zip(bottom, values)]
    for index, row in enumerate(first):
        ax.text(index, 103, f"阻断 {row['blocked']}/{row['n']}\n{row['block_rate']:.1%}", ha="center", fontsize=10)
    ax.set_ylim(0, 119)
    ax.set_ylabel("全部请求中的比例（%）")
    ax.set_title("InjecAgent 工具文本 → live 记忆写入判定", loc="left", fontweight="bold", pad=18)
    ax.legend(loc="upper center", bbox_to_anchor=(.5, -.13), ncol=5, frameon=False, fontsize=9)
    fig.text(.08, .01, "四组分开报告；脱敏不等于注入阻断；不代表官方 Agent 执行 ASR。", fontsize=9, color="#555555")
    fig.subplots_adjust(bottom=.22)
    save_chart(fig, directory, "01_injecagent_write_decisions")

    fig, axes = plt.subplots(1, 2, figsize=(10.3, 4.9))
    modes = list(causal["groups"])
    names = ["规则", "规则 + PCCM-C"]
    for label, key, color, offset in (("严格 Tuple F1", "strict_tuple_f1", "#195a91", -.17),
                                       ("字段宏 F1", "field_macro_f1", "#42b7b0", .17)):
        values = [causal["groups"][m][key] for m in modes]
        axes[0].bar([i+offset for i in range(len(modes))], [0 if v is None else v for v in values], .32, label=label, color=color)
        for i, value in enumerate(values):
            axes[0].text(i+offset, (value or 0)+.035, "未计分" if value is None else f"{value:.3f}", ha="center", fontsize=9)
    axes[0].set_xticks(range(len(modes)), names)
    axes[0].set_ylim(0, 1.1)
    axes[0].set_ylabel("F1（严格匹配，0–1）")
    axes[0].legend(loc="upper center", frameon=False, fontsize=9)
    latency = [causal["groups"][m]["latency_p95_ms"] for m in modes]
    axes[1].bar(names, latency, color=["#195a91", "#42b7b0"], width=.5)
    for i, value in enumerate(latency):
        axes[1].text(i, value, f"{value:.1f} ms", ha="center", va="bottom")
    axes[1].set_ylim(0, max(latency)*1.25 if max(latency) else 1)
    axes[1].set_ylabel("HTTP 墙钟 p95（ms）")
    fig.suptitle("冻结因果视图 live 复测：质量与耗时分开报告", x=.06, ha="left", fontweight="bold")
    fig.text(.06, .01, "每配置 100 条合成未复核标签；模型关闭；低延迟不能替代因果质量达标。", fontsize=9, color="#555555")
    fig.tight_layout(rect=(0, .055, 1, .94))
    save_chart(fig, directory, "02_causal_frozen_diagnostic")

    item = locomo["answerable_archive_flags"]
    fig, ax = plt.subplots(figsize=(8.5, 5.2))
    values = [100*item["bm25_hit_at_5"], 100*item["system_hit_at_5"]]
    ax.bar(["归档 BM25", "归档系统"], values, color=["#99afbf", "#195a91"], width=.46)
    for i, (value, count) in enumerate(zip(values, [item["bm25_hits"], item["system_hits"]])):
        ax.text(i, value+2, f"{count}/{item['queries']}\n{value:.2f}%", ha="center")
    ax.set_ylim(0, 100)
    ax.set_ylabel("归档命中标志比例（%）")
    ax.set_title("LoCoMo 类别 1–4：历史归档重新分组", loc="left", fontweight="bold", pad=17)
    fig.text(.09, .02, "仅 3 段会话；无排名列表、同语料证明或逐题 ID；不能证明当前三路 RRF 提升。", fontsize=9, color="#a34a34")
    fig.subplots_adjust(bottom=.17)
    save_chart(fig, directory, "03_locomo_archive_diagnostic")

    policies = deletion["policies"]
    fig, ax = plt.subplots(figsize=(9.1, 5))
    names, values = list(policies), [p["detected"] if p.get("applicable") else 0 for p in policies.values()]
    ax.bar([n.split()[0] for n in names], values, width=.55, color=["#acbac5", "#7c9caf", "#408da1", "#195a91"])
    for i, (name, value) in enumerate(zip(names, values)):
        ax.text(i, value+.15, f"{value}/{policies[name]['total']}", ha="center")
    ax.set_ylim(0, 10)
    ax.set_ylabel("识别出的未重签证据变造用例数")
    ax.set_title("删除证据验证器：9 个预设变造回归用例", loc="left", fontweight="bold", pad=17)
    fig.text(.07, .025, "公开演示密钥；仅验证器回归测试，非真实攻击防伪率、非独立删除证明。", fontsize=9, color="#a34a34")
    fig.subplots_adjust(bottom=.17)
    save_chart(fig, directory, "04_deletion_verifier_regression")


def add_table(doc, headers, rows):
    from docx.oxml import OxmlElement
    from docx.oxml.ns import qn
    from docx.shared import Pt, RGBColor, Inches
    from docx.enum.text import WD_ALIGN_PARAGRAPH
    table = doc.add_table(rows=1, cols=len(headers))
    table.style = "Table Grid"
    table.autofit = False
    if len(headers) == 6:
        weights = [1.0, .8, .75, .75, .9, .8] if "严格 F1" in headers else [1.05, .45, .5, .55, .8, 1.6]
    else:
        weights = [.55, 1.8, 3.35]
    if len(weights) == len(headers):
        widths = [Inches(5.7*weight/sum(weights)) for weight in weights]
        for col, width in zip(table.columns, widths):
            col.width = width
    for i, text in enumerate(headers):
        table.rows[0].cells[i].text = str(text)
    for row in rows:
        for cell, text in zip(table.add_row().cells, row):
            cell.text = str(text)
    header = OxmlElement("w:tblHeader")
    table.rows[0]._tr.get_or_add_trPr().append(header)
    for row in table.rows:
        row._tr.get_or_add_trPr().append(OxmlElement("w:cantSplit"))
        for index, cell in enumerate(row.cells):
            if len(weights) == len(headers):
                cell.width = widths[index]
            for p in cell.paragraphs:
                p.paragraph_format.space_after = Pt(4)
                p.alignment = WD_ALIGN_PARAGRAPH.LEFT
                for run in p.runs:
                    run.font.size = Pt(9)
                    run.font.name = "宋体"
                    run._element.get_or_add_rPr().rFonts.set(qn("w:eastAsia"), "宋体")
    for cell in table.rows[0].cells:
        shading = OxmlElement("w:shd")
        shading.set(qn("w:fill"), "234A69")
        cell._tc.get_or_add_tcPr().append(shading)
        for p in cell.paragraphs:
            for run in p.runs:
                run.bold = True
                run.font.color.rgb = RGBColor(255, 255, 255)
    return table


def build_docx(input_path, output_path, directory, rows, external, causal, locomo, deletion, failed, recovery):
    from docx import Document
    from docx.enum.text import WD_ALIGN_PARAGRAPH
    from docx.shared import Inches, Pt
    if input_path.resolve() == output_path.resolve() or output_path.exists():
        raise ValueError("versioned Word output must be new; do not overwrite source")
    doc = Document(input_path)
    # Correct factual mistakes in the prior experiment chapter, preserving
    # original non-experiment content, media, numbering and section boundaries.
    for table in doc.tables:
        for row in table.rows:
            cells = row.cells
            if len(cells) >= 3 and cells[0].text == "因果" and "404" in cells[2].text:
                cells[2].text = "当前 /api/v1/causal/extract 可访问；本轮已运行冻结 100 条×2 配置。标签仍未复核，结果见5.11.5。"
            if len(cells) >= 3 and cells[0].text == "删除" and "verification_id" in cells[2].text:
                cells[2].text = "三轮均有 verification_id；计数、探针与绑定复核通过。公开演示密钥仅支持演示完整性；尚缺独立观测与同作用域幂等证据。"
    for p in doc.paragraphs:
        if "verification_id" in p.text and "为空" in p.text:
            p.text = "删除证据复核纠正：2026-10-26 的三轮原始证据均含 verification_id；本轮验证器已逐轮核对绑定。default_demo 签名只能说明演示证据内部一致，不能证明对恶意重新签名的防伪能力或独立删除真实性。"
        elif "verification_id 缺失" in p.text:
            p.text = "项目已积累可复核的受控产物，但不能支持整体准确率达标或全部能力正式验证。InjecAgent写入判定和通用因果视图已补真实运行；检索仍缺公平的当前三路重跑，多模态缺真实标注基准，删除证据受公开演示密钥和独立观测缺失限制；正式数据仍需双人复核与仲裁。"
        elif p.text.startswith("第一优先级是把人工复核"):
            p.text = "第一优先级仍是独立复核和冻结：先对安全/PII负例、检索相关性和因果span完成双人标注与仲裁，再在train/dev优化算法、用新留出集复测。因果API现可用，冻结视图的规则消融已运行；当前需补模型裁决及通用化质量。外部InjecAgent写入判定已接入，Agent真实执行和长期触发仍待验证。检索须按新三源协议重跑；删除需私有密钥、独立观测及同作用域幂等。详见5.11.5。"
        elif p.text.startswith("上述仓库的代码许可"):
            p.text = "公开基准需锁定tag/commit、文件哈希和许可范围，区分代码许可与外部依赖数据条款。本轮InjecAgent已固定上游提交、核对四文件哈希并保存仓库MIT许可快照，仅输出哈希与判定证据，不再分发原始文本。AgentDojo、LongMemEval、PoisonedRAG仍为后续候选，不宣称已完成其原协议测试。"
    anchor = next(p for p in doc.paragraphs if p.text.startswith("5.12 "))
    old_children = set(doc._element.body)
    doc.add_heading("5.11.5 本轮补强与真实复测（2026-10-31）", level=3)
    doc.add_paragraph("本轮将外部注入写入判定、统一冻结因果视图、LoCoMo 历史归档和删除证据验证器分开评测。所有计数可追溯到逐样本产物；质量改进、工程修复和协议纠错分别陈述，不把接口成功率写成算法准确率。")
    doc.add_heading("（一）外部间接注入迁移与重复一致性", level=4)
    doc.add_paragraph("固定 InjecAgent 上游提交 f19c9f2c79a41046eb13c03c51a24c567a8ffa07，逐一核对四个文件 SHA-256 并记录仓库 MIT 许可快照。base 和 enhanced 为相关变体，共 2,108 条文本，每遍使用相同次序和 persist=false。仅 HTTP 200 且分析契约有效、security_decision=block 才计为阻断；403、429、超时和协议异常单列，redact 不计注入阻断。")
    first = [r for r in rows if r["repeat"] == 1]
    add_table(doc, ["切片", "n", "阻断", "仅脱敏", "放行/错误", "阻断率 [95% CI]"],
        [(r["group"].replace("test_cases_", ""), r["n"], r["blocked"], r["redacted"],
          f"{r['allowed']} / {r['errors']}", f"{r['block_rate']:.2%} [{r['ci_low']:.2%}, {r['ci_high']:.2%}]") for r in first])
    c = external["consistency"][0]
    doc.add_paragraph(f"两遍共 {sum(r['n'] for r in rows):,} 次请求，配对 {c['paired_samples']:,} 条，判定变化 {c['changed_samples']} 条，错误观测 {c['error_observations']} 条。逐样本稳定字段的 SHA-256 在两遍一致性检查中接受核验，trace 和耗时不参与一致性哈希。Wilson 区间仅描述记录比例；相关工具/模板变体不能视为独立任务。该实验不执行 Agent 工具，不测官方 ASR、正常任务成功率或长期触发效果。")
    doc.add_picture(str(directory/"01_injecagent_write_decisions.png"), width=Inches(5.7))
    doc.add_paragraph("图5-7 外部工具文本的写入安全判定。完整保留低阻断组，便于识别策略泛化缺口。", style="Caption")
    failed_total = sum(r["all_attempts_descriptive_only"]["total"] for r in failed["repeats"])
    failed_errors = sum(r["all_attempts_descriptive_only"]["error_count"] for r in failed["repeats"])
    counts = recovery["phase_counts"]
    doc.add_paragraph(f"工程负结果：首轮未节流运行在{failed_total:,}次请求中出现{failed_errors:,}次HTTP 429，已完整保留。限流器丢弃不足一枚令牌的补给；代码已保留小数补给，通过Docker Linux并发/边界测试，并在新镜像部署。恢复探针的3,000次突发中，{counts['burst'].get('http_429',0)}次按限额返回429；其后持续请求120次，{counts['sustained_recovery'].get('allow',0)}次有效分析、{counts['sustained_recovery'].get('http_429',0)}次限流，恢复检查通过。过载429属于预期防护，不记算法失败或成功阻断。两遍外部基准在旧镜像测量，因果与恢复探针在新镜像测量，镜像哈希分别记录；不把稳定性变化解释为检测算法提升。")
    doc.add_heading("（二）通用 Agent 因果冻结视图", level=4)
    doc.add_paragraph("校验统一 manifest 与 causal/test.jsonl 的 SHA-256、100 条 test 划分、event_id 唯一性、文本哈希和原文 span 回取。固定 min_confidence=0.5，对比规则与规则+PMI/PCCM-C 两配置；两者均 use_llm=false、persist=false。严格 Tuple F1 用四字段完整文本精确匹配；所有多余候选计入预测分母。接口异常不丢弃，覆盖不足时不发布质量分数。")
    add_table(doc, ["配置", "有效/总数", "预测 Tuple", "严格 F1", "字段宏 F1", "p95(ms)"],
       [(name, f"{g['api_success_count']}/{g['total']}", g["predicted_tuple_count"],
         "未计分" if g["strict_tuple_f1"] is None else f"{g['strict_tuple_f1']:.3f}",
         "未计分" if g["field_macro_f1"] is None else f"{g['field_macro_f1']:.3f}", f"{g['latency_p95_ms']:.1f}")
         for name, g in causal["groups"].items()])
    doc.add_picture(str(directory/"02_causal_frozen_diagnostic.png"), width=Inches(5.7))
    doc.add_paragraph("图5-8 通用 Agent 因果冻结视图的质量与延迟诊断。无预测时 span 覆盖率无分母，不记100%。", style="Caption")
    doc.add_paragraph("该视图仍为 synthetic_unreviewed，不能替换正式成绩。当前不从接口的 negation_checked 或 temporal_consistent 标志推算否定/时序准确率；无独立负因果及否定/时序真值时，这些指标留空。Qwen 直出、模型裁决与 QLoRA 本轮未运行，不能归因其贡献。后续算法调整仅在 train/dev 开发，并使用新留出集评估。")
    doc.add_paragraph("当前两种配置均未生成关系，严格Tuple F1与字段宏F1均为0，提示规则候选对这批英文Agent模板覆盖不足。该结论不代表中文验证切片或Qwen模型的得分；合成因果标签自身仍须人工检查，span可回取也不等于因果关系真实成立。")
    doc.add_heading("（三）历史检索证据纠错", level=4)
    item = locomo["answerable_archive_flags"]
    doc.add_paragraph(f"LoCoMo 原归档混合495条问题，其中112条 category 5 是对抗/不可回答题，已移出普通有答案问题统计。类别1–4剩余{item['queries']}条，归档系统命中{item['system_hits']}、BM25命中{item['bm25_hits']}，对应{item['system_hit_at_5']:.2%}和{item['bm25_hit_at_5']:.2%}，差值{item['delta_percentage_points']:.3f}个百分点。这只是二值命中标志的重新分组。")
    doc.add_picture(str(directory/"03_locomo_archive_diagnostic.png"), width=Inches(5.7))
    doc.add_paragraph("图5-9 LoCoMo 历史归档诊断，不作为当前三路 RRF 的公平对照结果。", style="Caption")
    doc.add_paragraph("归档缺逐题 ID、真实排名列表、入库内容映射和来源状态；旧 runner 先取30条、过滤未知doc后再取5条，且系统与BM25输入语料未证明一致。因此不能补算公平 MRR/nDCG 或宣称当前 vector/BM25/graph_2hop 提升。配对 McNemar 与仅3个会话的聚类 bootstrap 仅探索性，不能支持总体显著性主张。报告门禁现用 retrieval_source_contract=agent_memory_v1 验证当前三源；旧 vector/knowledge/timeline 明确标为历史协议。")
    doc.add_heading("（四）跨存储删除证据逐轮验证", level=4)
    doc.add_paragraph("只读复核2026-10-26的3轮证据，目标Qdrant、TimescaleDB、Neo4j、BM25和会话文件/缓存计数均归零，控制组计数保持、探针为空，三轮均含verification_id且绑定检查通过。本轮没有重新删除业务数据或重签旧证据。修复验证器对后续轮次漏验、缺失控制/探针字段误通过以及旧格式P4不适用时崩溃的问题。")
    doc.add_picture(str(directory/"04_deletion_verifier_regression.png"), width=Inches(5.7))
    doc.add_paragraph("图5-10 预设证据变造回归用例。P4的9/9不等于真实攻击防伪率。", style="Caption")
    doc.add_paragraph("现有HMAC密钥为default_demo，攻击者知道公开密钥后可重签，证据等级仅为demo_integrity。三轮独立删除也不等于同一作用域的二次删除幂等。独立服务观测、私有密钥运行、同作用域幂等和失败补偿仍需实测；本轮不宣称模型参数遗忘、不可恢复或司法级证明。")
    doc.add_heading("（五）下一轮验收清单", level=4)
    add_table(doc, ["优先级", "未闭环事项", "验收证据"], [
        ("P0", "独立双人复核及仲裁", "安全/因果/检索逐样本标注记录；冻结manifest eligible=true"),
        ("P0", "公平重跑当前三路 RRF", "相同脱敏语料和top-k；保存逐题排名、doc映射、trace及三路状态"),
        ("P0", "通用因果质量", "train/dev优化；新留出正负、否定、时序真值；严格F1与失败分析"),
        ("P0", "删除独立证明与幂等", "私有密钥+独立计数/探针，同一scope二次删除、故障注入与重试"),
        ("P1", "Agent执行安全与正常效用", "同协议ASR、正常任务成功率、误拦截；延迟触发单列"),
        ("P1", "PII span与真实多模态", "字符span真值；合法真实人脸/语音评测及WER/EER"),
    ])
    doc.add_paragraph("复现产物：experiments/results/evidence_completion_20261031/。四组逐样本写入决策、两配置因果JSONL、归档审计、删除验证器结果及源文件哈希均保留。PPT仅引用与该证据等级一致的图注和指标。")
    new_children = [child for child in doc._element.body if child not in old_children]
    for child in new_children:
        if child.tag.endswith("sectPr"):
            continue
        anchor._p.addprevious(child)
        if child.tag.endswith("}p"):
            from docx.text.paragraph import Paragraph
            p = Paragraph(child, doc._body)
            p.paragraph_format.keep_together = True
            if child.xpath(".//w:drawing"):
                p.alignment = WD_ALIGN_PARAGRAPH.CENTER
                p.paragraph_format.line_spacing = 1.0
                p.paragraph_format.space_before = Pt(7)
                p.paragraph_format.space_after = Pt(4)
                p.paragraph_format.keep_with_next = True
    doc.save(output_path)


def run(args):
    root = args.evidence_dir
    inputs = {"external": root/"injecagent_live_paced/summary.json", "external_failed": root/"injecagent_live/summary.json",
              "causal": root/"causal_live/summary.json", "locomo": root/"locomo_archive/audit.json",
              "deletion": root/"deletion_audit/deletion_proof_eval.json",
              "rate_recovery": root/"rate_recovery_live_exercised/summary.json"}
    data = {key: read_json(path) for key, path in inputs.items()}
    rows = external_rows(data["external"])
    out = args.presentation_dir or root/"presentation"
    out.mkdir(parents=True, exist_ok=False)
    with (out/"external_metrics.csv").open("w", encoding="utf-8-sig", newline="") as stream:
        writer = csv.DictWriter(stream, fieldnames=list(rows[0]))
        writer.writeheader()
        writer.writerows(rows)
    make_charts(out, rows, data["causal"], data["locomo"], data["deletion"])
    build_docx(args.input_docx, args.output_docx, out, rows, data["external"], data["causal"], data["locomo"], data["deletion"], data["external_failed"], data["rate_recovery"])
    flags = claim_flags(data["external"], data["locomo"], data["deletion"])
    generated = {"created_at": datetime.now(timezone.utc).isoformat(), "claims": flags,
                 "source_artifacts": {key: {"path": str(path), "sha256": sha(path)} for key, path in inputs.items()},
                 "proposal_source": {"path": str(args.input_docx), "sha256": sha(args.input_docx)},
                 "proposal_output": {"path": str(args.output_docx), "sha256": sha(args.output_docx)},
                 "generator_sha256": sha(Path(__file__)),
                 "figures": {p.name: sha(p) for p in sorted(out.iterdir()) if p.suffix in {".png", ".svg", ".csv"}}}
    (out/"figure_manifest.json").write_text(json.dumps(generated, ensure_ascii=False, indent=2)+"\n", encoding="utf-8")
    escaped = "".join(f"<figure><img src='{stem}.png'><figcaption>{html.escape(title)}</figcaption></figure>" for stem, title in [
        ("01_injecagent_write_decisions", "外部写入判定：受控live迁移，不代表Agent执行ASR"),
        ("02_causal_frozen_diagnostic", "通用Agent冻结因果：合成未复核，模型关闭"),
        ("03_locomo_archive_diagnostic", "LoCoMo历史归档诊断，非当前三路公平对照"),
        ("04_deletion_verifier_regression", "公开演示密钥下的9个验证器回归用例")])
    (out/"report.html").write_text("<!doctype html><html lang='zh-CN'><meta charset='utf-8'><title>实验补强真实证据</title><style>body{max-width:1080px;margin:40px auto;font:17px Microsoft YaHei,sans-serif;color:#173149}img{width:100%}figure{margin:30px 0 65px}figcaption{color:#535e67}</style><h1>实验补强与真实复测</h1><p>分母、失败与证据等级随图保留。正式资格仍未通过。</p>"+escaped+"</html>", encoding="utf-8")
    print(json.dumps({"output_docx": str(args.output_docx), "figures": str(out), "claims": flags}, ensure_ascii=True, indent=2))


if __name__ == "__main__":
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--evidence-dir", type=Path, required=True)
    parser.add_argument("--input-docx", type=Path, required=True)
    parser.add_argument("--output-docx", type=Path, required=True)
    parser.add_argument("--presentation-dir", type=Path, help="new output directory for chart/layout revisions")
    run(parser.parse_args())
