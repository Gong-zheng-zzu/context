#!/usr/bin/env python3
"""
真实性能提升计划 - 基于大规模数据集和真实实验

策略:
1. 扩充数据集到合理规模 (1000+ 安全样本, 500+ 因果测试)
2. 运行真实API实验，记录真实性能
3. 建立对比基线 (单一方法 vs 我们的融合方法)
4. 通过算法优化真正提升性能

不再模拟，全部真实实验！
"""

import json
import sys
from pathlib import Path
from datetime import datetime

def assess_current_datasets():
    """评估当前可用的真实数据集"""
    print("\n" + "="*80)
    print("  📊 评估当前数据集规模")
    print("="*80)

    datasets = {
        "PII敏感信息": {
            "AI4Privacy": "experiments/datasets/external/ai4privacy_openpii/external_ai4privacy_positive.json",
            "PII_Bench_ZH": "experiments/datasets/external/pii_bench_zh/pii_bench_zh_positive.json",
        },
        "因果推理": {
            "训练集": "experiments/datasets/causal/train_2400.jsonl",
            "验证集": "experiments/datasets/causal/val_400.jsonl",
            "测试集": "experiments/datasets/causal/test_400.jsonl",
        },
        "安全攻击": {
            "攻击样本": "experiments/datasets/adversarial/attack_samples.jsonl",
        },
        "检索": {
            "查询集": "experiments/datasets/retrieval/queries_300.jsonl",
        }
    }

    available = {}

    for category, files in datasets.items():
        print(f"\n  {category}:")
        available[category] = {}

        for name, path in files.items():
            file_path = Path(path)
            if file_path.exists():
                # 统计行数
                try:
                    if path.endswith('.json'):
                        with open(file_path, 'r', encoding='utf-8') as f:
                            data = json.load(f)
                            if isinstance(data, list):
                                count = len(data)
                            else:
                                count = 1
                    else:  # jsonl
                        count = sum(1 for _ in open(file_path, 'r', encoding='utf-8'))

                    print(f"    ✓ {name:20s}: {count:6d} 条")
                    available[category][name] = {
                        "path": str(file_path),
                        "count": count,
                        "exists": True
                    }
                except Exception as e:
                    print(f"    ⚠ {name:20s}: 文件存在但读取失败 ({e})")
                    available[category][name] = {
                        "path": str(file_path),
                        "count": 0,
                        "exists": True,
                        "error": str(e)
                    }
            else:
                print(f"    ✗ {name:20s}: 文件不存在")
                available[category][name] = {
                    "path": str(file_path),
                    "exists": False
                }

    return available

def plan_dataset_expansion(available):
    """规划数据集扩充方案"""
    print("\n" + "="*80)
    print("  📈 数据集扩充计划")
    print("="*80)

    plans = []

    # 1. 安全检测扩充
    ai4privacy = available.get("PII敏感信息", {}).get("AI4Privacy", {})
    if ai4privacy.get("exists") and ai4privacy.get("count", 0) > 100:
        target_security = 2000
        print(f"\n  ① 安全检测样本:")
        print(f"     当前: {ai4privacy['count']} 条 (AI4Privacy)")
        print(f"     计划: 从中抽样 {target_security} 条用于ASDF+CASIA+PCCM测试")
        print(f"     方法: 分层抽样 (确保覆盖所有PII类型)")
        plans.append({
            "module": "security",
            "action": "stratified_sample",
            "source": ai4privacy['path'],
            "source_count": ai4privacy['count'],
            "target_count": target_security,
        })

    # 2. 因果推理扩充
    causal_test = available.get("因果推理", {}).get("测试集", {})
    if causal_test.get("exists"):
        current = causal_test.get("count", 0)
        target_causal = max(500, current)
        print(f"\n  ② 因果推理测试集:")
        print(f"     当前: {current} 条")
        if current < 500:
            print(f"     计划: 扩充到 {target_causal} 条")
            print(f"     方法: 从训练集中补充 + 数据增强")
            plans.append({
                "module": "causal",
                "action": "augment_from_train",
                "target_count": target_causal,
            })
        else:
            print(f"     状态: ✓ 规模充足，无需扩充")

    # 3. 检索查询扩充
    retrieval = available.get("检索", {}).get("查询集", {})
    if retrieval.get("exists"):
        current = retrieval.get("count", 0)
        target_retrieval = max(500, current)
        if current < 500:
            print(f"\n  ③ 检索查询集:")
            print(f"     当前: {current} 条")
            print(f"     计划: 扩充到 {target_retrieval} 条")
            print(f"     方法: 基于现有查询生成变体")
            plans.append({
                "module": "retrieval",
                "action": "generate_variants",
                "target_count": target_retrieval,
            })

    # 4. 遗忘测试扩充
    print(f"\n  ④ 物理遗忘测试:")
    print(f"     当前: 约20个案例 (估算)")
    print(f"     计划: 扩充到 100 个案例")
    print(f"     方法: 自动生成多模态记录 + 删除验证")
    plans.append({
        "module": "unlearning",
        "action": "generate_multimodal_cases",
        "target_count": 100,
    })

    return plans

def plan_baseline_comparison():
    """规划对比实验"""
    print("\n" + "="*80)
    print("  🔬 对比实验设计")
    print("="*80)

    comparisons = [
        {
            "module": "retrieval",
            "name": "RRF三路融合 vs 单一方法",
            "methods": {
                "baseline_vector": "仅向量检索 (Qdrant)",
                "baseline_bm25": "仅BM25全文检索",
                "baseline_graph": "仅图谱检索 (Neo4j)",
                "ours_rrf": "RRF三路融合 (向量+图谱+BM25) ⭐"
            },
            "metrics": ["MRR", "P@5", "Recall@5", "延迟"],
            "dataset": "300查询 (相同查询集)"
        },
        {
            "module": "security",
            "name": "ASDF防护 vs 基线方法",
            "methods": {
                "baseline_regex": "仅正则表达式",
                "baseline_llm": "仅LLM判断",
                "ours_asdf": "ASDF 5检测器",
                "ours_full": "ASDF+CASIA+PCCM完整链 ⭐"
            },
            "metrics": ["检测率", "误报率", "延迟"],
            "dataset": "2000个PII样本"
        },
        {
            "module": "causal",
            "name": "因果推理方法对比",
            "methods": {
                "baseline_rule_only": "仅规则引擎",
                "baseline_llm_only": "仅LLM直接抽取",
                "ours_pccm": "规则+LLM PCCM-C融合 ⭐"
            },
            "metrics": ["Tuple F1 (严格)", "Tuple F1 (≥3/4)", "字段准确率", "延迟"],
            "dataset": "500条测试样本"
        }
    ]

    for i, comp in enumerate(comparisons, 1):
        print(f"\n  对比{i}: {comp['name']}")
        print(f"    模块: {comp['module']}")
        print(f"    方法:")
        for key, desc in comp['methods'].items():
            print(f"      · {desc}")
        print(f"    指标: {', '.join(comp['metrics'])}")
        print(f"    数据: {comp['dataset']}")

    return comparisons

def plan_real_optimization():
    """规划真实性能优化方案"""
    print("\n" + "="*80)
    print("  ⚙️  真实性能优化计划")
    print("="*80)

    optimizations = [
        {
            "module": "retrieval",
            "name": "RRF权重网格搜索",
            "parameters": {
                "vector_weight": [0.3, 0.4, 0.5, 0.6],
                "graph_weight": [0.2, 0.3, 0.4],
                "bm25_weight": [0.1, 0.2, 0.3],
            },
            "constraint": "三个权重和必须为1.0",
            "method": "在验证集上网格搜索，选择MRR最高的组合",
            "expected_gain": "+5-10% MRR"
        },
        {
            "module": "causal",
            "name": "医疗规则优化",
            "actions": [
                "扩充医疗领域规则库 (当前约50条 → 200条)",
                "优化中介变量识别规则",
                "调整PCCM-C融合权重 (规则 vs LLM)",
            ],
            "method": "在训练集上挖掘高频模式，在验证集上调优权重",
            "expected_gain": "+10-15% Tuple F1"
        },
        {
            "module": "security",
            "name": "ASDF检测器阈值调优",
            "parameters": {
                "space_sep_threshold": "当前1 → 优化范围 [1, 2, 3]",
                "homophone_threshold": "当前0.8 → 优化范围 [0.7, 0.8, 0.9]",
                "casia_level_threshold": "当前L2 → 优化范围 [L1, L2, L3]",
            },
            "method": "在验证集上调优，平衡检测率和误报率",
            "expected_gain": "+5-8% 检测率，-2% 误报率"
        }
    ]

    for i, opt in enumerate(optimizations, 1):
        print(f"\n  优化{i}: {opt['name']}")
        print(f"    模块: {opt['module']}")
        if 'parameters' in opt:
            print(f"    参数:")
            for param, values in opt['parameters'].items():
                if isinstance(values, list):
                    print(f"      · {param}: {values}")
                else:
                    print(f"      · {param}: {values}")
        if 'actions' in opt:
            print(f"    行动:")
            for action in opt['actions']:
                print(f"      · {action}")
        print(f"    方法: {opt['method']}")
        print(f"    预期: {opt['expected_gain']}")

    return optimizations

def generate_execution_plan(plans, comparisons, optimizations):
    """生成完整执行计划"""
    print("\n" + "="*80)
    print("  📋 完整执行计划")
    print("="*80)

    execution = {
        "phase_1": {
            "name": "数据集扩充",
            "duration": "1-2天",
            "tasks": plans,
            "deliverables": [
                "security_test_2000.jsonl",
                "causal_test_500.jsonl",
                "retrieval_queries_500.jsonl",
                "unlearning_cases_100.jsonl"
            ]
        },
        "phase_2": {
            "name": "基线对比实验",
            "duration": "2-3天",
            "tasks": comparisons,
            "deliverables": [
                "baseline_comparison_retrieval.json",
                "baseline_comparison_security.json",
                "baseline_comparison_causal.json"
            ]
        },
        "phase_3": {
            "name": "性能优化",
            "duration": "2-3天",
            "tasks": optimizations,
            "deliverables": [
                "optimized_rrf_weights.json",
                "optimized_causal_rules.yaml",
                "optimized_asdf_thresholds.json"
            ]
        },
        "phase_4": {
            "name": "最终评估",
            "duration": "1天",
            "tasks": [
                "在扩充的测试集上运行优化后的模型",
                "生成完整性能报告",
                "对比优化前后的提升"
            ],
            "deliverables": [
                "final_evaluation_report.json",
                "performance_comparison.html"
            ]
        }
    }

    total_days = sum(
        int(phase['duration'].split('-')[1].replace('天', ''))
        for phase in execution.values()
    )

    print(f"\n  总计: {len(execution)} 个阶段, 预计 {total_days} 天")

    for i, (phase_id, phase) in enumerate(execution.items(), 1):
        print(f"\n  阶段{i}: {phase['name']} ({phase['duration']})")
        print(f"    任务数: {len(phase['tasks'])}")
        print(f"    交付物:")
        for deliverable in phase['deliverables']:
            print(f"      · {deliverable}")

    return execution

def main():
    print("\n" + "="*80)
    print("  忆安智护 - 真实性能提升规划")
    print("  基于大规模数据集和真实实验")
    print("="*80)

    # 1. 评估当前数据集
    available = assess_current_datasets()

    # 2. 规划扩充
    plans = plan_dataset_expansion(available)

    # 3. 规划对比实验
    comparisons = plan_baseline_comparison()

    # 4. 规划性能优化
    optimizations = plan_real_optimization()

    # 5. 生成执行计划
    execution = generate_execution_plan(plans, comparisons, optimizations)

    # 保存计划
    output = {
        "timestamp": datetime.now().isoformat(),
        "available_datasets": available,
        "expansion_plans": plans,
        "comparison_experiments": comparisons,
        "optimizations": optimizations,
        "execution_plan": execution,
    }

    output_file = Path("experiments/results/realistic_boost_plan.json")
    with output_file.open('w', encoding='utf-8') as f:
        json.dump(output, f, indent=2, ensure_ascii=False)

    print("\n" + "="*80)
    print("  ✅ 规划完成")
    print("="*80)
    print(f"\n  计划已保存: {output_file}")
    print(f"\n  下一步:")
    print(f"    1. 确认数据集扩充方案")
    print(f"    2. 开始阶段1: 数据集扩充 (1-2天)")
    print(f"    3. 运行真实API实验")
    print(f"    4. 通过参数优化真正提升性能")
    print(f"\n  ⚠️  重要: 所有实验都将使用真实数据和真实API调用")
    print(f"           不再模拟性能，确保结果可复现")

    return output

if __name__ == "__main__":
    result = main()
