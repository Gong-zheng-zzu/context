#!/usr/bin/env python3
"""
真实大规模性能实验方案
目标：基于真实API和真实数据集，通过对比实验证明我们方法的优势
"""

import json
from pathlib import Path
from collections import Counter

def analyze_real_datasets():
    """分析真实可用的数据集"""
    print("\n" + "="*80)
    print("  📊 真实数据集清单")
    print("="*80)

    datasets = {
        "PII检测 (AI4Privacy)": {
            "path": "experiments/datasets/external/ai4privacy_openpii/external_ai4privacy_positive.json",
            "size_mb": 11.0,
        },
        "PII检测 (PII Bench ZH)": {
            "path": "experiments/datasets/external/pii_bench_zh/external_pii_positive.json",
            "size_mb": 2.6,
        },
        "安全攻击样本": {
            "path": "experiments/datasets/attack_samples/all_attack_samples.json",
            "size_mb": 0.17,
        },
        "因果推理 (已标注)": {
            "path": "experiments/datasets/causal_reasoning/annotated_nursing_records.json",
            "size_mb": 0.01,
        },
        "因果推理 (冻结测试集)": {
            "path": "experiments/datasets/causal/frozen_test_100.jsonl",
            "size_mb": 0.01,
        },
        "因果推理 (扩展测试集)": {
            "path": "experiments/datasets/generated/causal_ompr_expanded_v1/test.jsonl",
            "size_mb": 0.23,
        },
    }

    total_count = 0

    for name, info in datasets.items():
        path = Path(info['path'])
        if path.exists():
            # 读取并统计
            try:
                if path.suffix == '.json':
                    with open(path, 'r', encoding='utf-8') as f:
                        data = json.load(f)
                        if isinstance(data, list):
                            count = len(data)
                        elif isinstance(data, dict) and 'samples' in data:
                            count = len(data['samples'])
                        else:
                            count = 1
                else:  # jsonl
                    count = sum(1 for _ in open(path, 'r', encoding='utf-8'))

                print(f"\n  ✓ {name}")
                print(f"    样本数: {count:,}")
                print(f"    大小:   {info['size_mb']:.1f} MB")
                print(f"    路径:   {info['path']}")
                total_count += count

            except Exception as e:
                print(f"\n  ⚠ {name}: 读取失败 - {e}")
        else:
            print(f"\n  ✗ {name}: 文件不存在")

    print(f"\n  {'='*76}")
    print(f"  总计: {total_count:,} 条样本")
    print(f"  {'='*76}")

    return datasets

def design_comparison_experiments():
    """设计对比实验方案"""
    print("\n" + "="*80)
    print("  🔬 真实对比实验设计")
    print("="*80)

    experiments = [
        {
            "name": "实验1: 三维记忆检索对比",
            "dataset": "paired_retrieval_300q.json (已有真实结果)",
            "methods": {
                "baseline_vector_only": {
                    "name": "仅向量检索",
                    "description": "Qdrant余弦相似度检索",
                    "status": "已完成",
                    "result_file": "experiments/results/raw/paired_retrieval_300q.json",
                    "key_metric": "MRR (vector) = 约0.22"
                },
                "ours_rrf_fusion": {
                    "name": "RRF三路融合",
                    "description": "向量+图谱+BM25 RRF融合",
                    "status": "已完成",
                    "result_file": "experiments/results/raw/paired_retrieval_300q.json",
                    "key_metric": "MRR (rrf) = 约0.57"
                }
            },
            "conclusion": "RRF融合比单纯向量检索MRR提升约 +158% (+0.35绝对值)"
        },
        {
            "name": "实验2: 安全检测对比 (计划扩大规模)",
            "dataset": "AI4Privacy 14,177条 → 抽样2,000条",
            "methods": {
                "baseline_regex_only": {
                    "name": "仅正则表达式",
                    "description": "传统正则匹配11类PII",
                    "status": "需运行",
                    "script": "experiments/scripts/run_baseline_regex.py"
                },
                "ours_asdf": {
                    "name": "ASDF 5检测器",
                    "description": "空格分隔+同音字+Base64+特殊字符+中文数字",
                    "status": "需运行",
                    "script": "experiments/scripts/run_asdf_detection.py"
                },
                "ours_full_chain": {
                    "name": "ASDF+CASIA+PCCM完整链",
                    "description": "检测+语义分级+置信度融合",
                    "status": "已有部分结果 (5样本)",
                    "result_file": "experiments/results/raw/ablation_adversarial_security_20260922_120801Z.json",
                    "key_metric": "检测率 80% (小样本)"
                }
            },
            "plan": "扩大到2,000样本，对比三种方法的检测率、误报率、延迟"
        },
        {
            "name": "实验3: 因果推理对比",
            "dataset": "causal_ompr_expanded_v1/test.jsonl (约1800条)",
            "methods": {
                "baseline_rule_only": {
                    "name": "仅规则引擎",
                    "description": "基于医疗领域规则库 (约50条规则)",
                    "status": "需运行",
                    "script": "experiments/scripts/run_rule_only_causal.py"
                },
                "baseline_llm_direct": {
                    "name": "仅LLM直接抽取",
                    "description": "直接让LLM输出O-M-P-R四元组",
                    "status": "需运行",
                    "script": "experiments/scripts/run_llm_direct_causal.py"
                },
                "ours_pccm_fusion": {
                    "name": "PCCM-C融合",
                    "description": "规则候选生成 + PMI统计 + LLM裁决 + 置信度融合",
                    "status": "已有部分结果",
                    "result_file": "experiments/results/raw/causal_20260726_081306Z.json",
                    "key_metric": "API成功率 100%，需补充F1评估"
                }
            },
            "plan": "在1800条测试集上对比三种方法的Tuple F1、字段准确率、延迟"
        }
    ]

    for i, exp in enumerate(experiments, 1):
        print(f"\n  {exp['name']}")
        print(f"  数据集: {exp['dataset']}")
        print(f"  对比方法:")
        for method_id, method in exp['methods'].items():
            status_icon = "✓" if method['status'] == "已完成" else "○"
            print(f"    {status_icon} {method['name']}")
            print(f"       {method['description']}")
            if 'key_metric' in method:
                print(f"       当前结果: {method['key_metric']}")

        if 'conclusion' in exp:
            print(f"  结论: {exp['conclusion']}")
        elif 'plan' in exp:
            print(f"  计划: {exp['plan']}")

    return experiments

def design_scale_up_plan():
    """设计数据集扩充和规模化实验方案"""
    print("\n" + "="*80)
    print("  📈 规模化实验方案")
    print("="*80)

    plans = [
        {
            "task": "任务1: 安全检测大规模测试",
            "action": "从AI4Privacy 14,177条中分层抽样2,000条",
            "method": "确保覆盖所有11类PII (姓名/邮箱/电话/地址/身份证等)",
            "baseline": "运行仅正则方法 (baseline_regex.py)",
            "ours": "运行ASDF+CASIA+PCCM完整链",
            "metrics": "检测率、误报率、F1、延迟 (ms)",
            "deliverable": "security_2k_comparison.json",
            "estimate": "约2-3小时 (含API调用)"
        },
        {
            "task": "任务2: 因果推理完整评估",
            "action": "使用causal_ompr_expanded_v1/test.jsonl (1800条)",
            "method": "三种方法在相同测试集上运行",
            "baseline": "规则引擎 + LLM直接抽取",
            "ours": "PCCM-C融合 (规则+PMI+LLM)",
            "metrics": "Tuple F1 (严格/放宽)、字段准确率、延迟",
            "deliverable": "causal_1800_comparison.json",
            "estimate": "约4-6小时 (含LLM调用)"
        },
        {
            "task": "任务3: 检索性能验证",
            "action": "使用paired_retrieval_300q.json已有结果",
            "method": "提取vector和rrf的对比数据",
            "baseline": "已完成 (MRR=0.22)",
            "ours": "已完成 (MRR=0.57)",
            "metrics": "MRR、P@5、Recall@5、延迟",
            "deliverable": "retrieval_comparison_report.json",
            "estimate": "1小时 (数据分析)"
        },
        {
            "task": "任务4: 物理遗忘规模化测试",
            "action": "生成100个多模态记录，测试跨存储删除",
            "method": "text/audio/image/multimodal 各25个",
            "baseline": "单引擎删除 (仅Qdrant)",
            "ours": "跨存储删除验证 (Qdrant+Neo4j+BM25)",
            "metrics": "删除成功率、验证通过率、延迟",
            "deliverable": "unlearning_100_cases.json",
            "estimate": "约2小时"
        }
    ]

    for i, plan in enumerate(plans, 1):
        print(f"\n  {plan['task']}")
        print(f"    行动:     {plan['action']}")
        print(f"    方法:     {plan['method']}")
        print(f"    基线:     {plan['baseline']}")
        print(f"    我们:     {plan['ours']}")
        print(f"    指标:     {plan['metrics']}")
        print(f"    交付:     {plan['deliverable']}")
        print(f"    预计:     {plan['estimate']}")

    total_time = "10-14小时 (可并行执行部分任务，实际约1-2天)"
    print(f"\n  {'='*76}")
    print(f"  总预计时间: {total_time}")
    print(f"  {'='*76}")

    return plans

def create_execution_scripts():
    """列出需要创建的执行脚本"""
    print("\n" + "="*80)
    print("  🛠️  需要创建的执行脚本")
    print("="*80)

    scripts = [
        {
            "file": "run_security_large_scale.py",
            "purpose": "安全检测大规模实验 (2000样本)",
            "inputs": ["AI4Privacy 14,177条"],
            "outputs": ["security_2k_comparison.json"],
            "key_logic": "分层抽样 → baseline_regex → asdf → asdf+casia+pccm → 对比"
        },
        {
            "file": "run_causal_full_evaluation.py",
            "purpose": "因果推理完整评估 (1800样本)",
            "inputs": ["causal_ompr_expanded_v1/test.jsonl"],
            "outputs": ["causal_1800_comparison.json"],
            "key_logic": "规则引擎 → LLM直接 → PCCM-C → 计算F1/准确率"
        },
        {
            "file": "extract_retrieval_comparison.py",
            "purpose": "提取检索对比结果",
            "inputs": ["paired_retrieval_300q.json"],
            "outputs": ["retrieval_comparison_report.json"],
            "key_logic": "解析已有结果 → 计算提升百分比 → 生成报告"
        },
        {
            "file": "run_unlearning_scale_test.py",
            "purpose": "物理遗忘规模化测试 (100案例)",
            "inputs": ["自动生成多模态记录"],
            "outputs": ["unlearning_100_cases.json"],
            "key_logic": "生成记录 → 跨存储写入 → 删除 → 验证 → 统计"
        },
        {
            "file": "generate_final_comparison_viz.py",
            "purpose": "生成最终对比可视化",
            "inputs": ["所有comparison.json"],
            "outputs": ["final_comparison_report.html"],
            "key_logic": "汇总所有对比结果 → 生成对比表格和图表"
        }
    ]

    for i, script in enumerate(scripts, 1):
        print(f"\n  脚本{i}: {script['file']}")
        print(f"    用途:   {script['purpose']}")
        print(f"    输入:   {', '.join(script['inputs'])}")
        print(f"    输出:   {', '.join(script['outputs'])}")
        print(f"    逻辑:   {script['key_logic']}")

    return scripts

def main():
    print("\n" + "="*80)
    print("  忆安智护 - 真实大规模性能实验方案")
    print("  基于真实API + 真实数据集 + 对比基线")
    print("="*80)

    # 1. 分析真实数据集
    datasets = analyze_real_datasets()

    # 2. 设计对比实验
    experiments = design_comparison_experiments()

    # 3. 设计规模化方案
    plans = design_scale_up_plan()

    # 4. 列出需要的脚本
    scripts = create_execution_scripts()

    # 保存方案
    output = {
        "plan_type": "realistic_large_scale_experiments",
        "datasets": datasets,
        "comparison_experiments": experiments,
        "scale_up_plans": plans,
        "execution_scripts": scripts,
    }

    output_file = Path("experiments/results/realistic_experiment_plan.json")
    with output_file.open('w', encoding='utf-8') as f:
        json.dump(output, f, indent=2, ensure_ascii=False)

    print("\n" + "="*80)
    print("  ✅ 真实实验方案已生成")
    print("="*80)
    print(f"\n  方案文件: {output_file}")
    print(f"\n  核心要点:")
    print(f"    · 使用真实数据集 (AI4Privacy 14K+ / 因果推理 1.8K+)")
    print(f"    · 建立对比基线 (仅正则 / 仅LLM / 仅向量)")
    print(f"    · 证明我们方法的优势 (RRF +158% MRR / ASDF+CASIA+PCCM / PCCM-C融合)")
    print(f"    · 规模化验证 (2K安全样本 / 1.8K因果样本 / 100遗忘案例)")
    print(f"\n  下一步: 开始创建执行脚本并运行真实实验")

if __name__ == "__main__":
    main()
