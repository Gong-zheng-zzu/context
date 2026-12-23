#!/usr/bin/env python3
"""提取PPT所需的完整实验数据"""
import json
from pathlib import Path
from datetime import datetime

results_dir = Path(r"D:\context\context-keeper-main\experiments\results\raw")

print("="*80)
print(" 忆安智护 - PPT实验数据汇总")
print("="*80)

# 1. 安全检测链数据
security_file = results_dir / "ablation_adversarial_security_20260922_120801Z.json"
with security_file.open('r', encoding='utf-8') as f:
    sec_data = json.load(f)

pm = sec_data.get('profile_metrics', {})

print("\n【技术1】全生命周期安全治理 (ASDF/CASIA/PCCM)")
print("-" * 80)

for prof in ['regex_only', 'asdf', 'asdf_casia', 'asdf_casia_pccm']:
    if prof not in pm:
        continue

    prof_data = pm[prof]
    detected = prof_data.get('attack_redact_count', 0)
    total = prof_data.get('attack_api_success_count', 0)
    rate = prof_data.get('detection_rate', 0)
    ci = prof_data.get('detection_wilson_95_ci', [0, 0])

    fp = prof_data.get('benign_false_positive_count', 0)
    benign_total = prof_data.get('benign_api_success_count', 0)
    fp_rate = prof_data.get('benign_false_positive_rate', 0)
    fp_ci = prof_data.get('benign_false_positive_wilson_95_ci', [0, 0])

    latency = prof_data.get('latency_stats_ms', {})
    mean_lat = latency.get('mean', 0)
    p95_lat = latency.get('p95', 0)

    print(f"\n{prof}:")
    print(f"  敏感数据检测率: {rate*100:.2f}% ({detected}/{total})")
    print(f"    Wilson 95% CI: [{ci[0]*100:.2f}%, {ci[1]*100:.2f}%]")
    if benign_total > 0:
        print(f"  误报率: {fp_rate*100:.2f}% ({fp}/{benign_total})")
        print(f"    Wilson 95% CI: [{fp_ci[0]*100:.2f}%, {fp_ci[1]*100:.2f}%]")
    print(f"  平均延迟: {mean_lat:.1f} ms")
    print(f"  P95延迟: {p95_lat:.1f} ms")

# 2. 检索数据 (三维协同记忆)
retrieval_file = results_dir / "retrieval_20260920_115358.json"
with retrieval_file.open('r', encoding='utf-8') as f:
    ret_data = json.load(f)

print("\n\n【技术2】三维协同记忆 (RRF融合)")
print("-" * 80)

stats = ret_data.get('statistical_analysis', {}).get('metrics', {})

for metric_name in ['mrr', 'precision_at_5', 'recall_at_10', 'ndcg_at_10']:
    if metric_name not in stats:
        continue
    m = stats[metric_name]
    val = m.get('point', 0)
    ci_low = m.get('ci_low', 0)
    ci_high = m.get('ci_high', 0)

    print(f"\n{metric_name.upper().replace('_', ' ')}:")
    print(f"  数值: {val:.4f}")
    print(f"  95% CI: [{ci_low:.4f}, {ci_high:.4f}]")

total_queries = ret_data.get('total_queries', 0)
print(f"\n测试查询数: {total_queries}")

# 3. 因果推理数据
causal_file = results_dir / "causal_20260726_081306Z.json"
if causal_file.exists():
    with causal_file.open('r', encoding='utf-8') as f:
        causal_data = json.load(f)

    print("\n\n【技术3】因果推理 (O-M-P-R四元组)")
    print("-" * 80)

    cm = causal_data.get('causal_metrics', {})

    print(f"\nTuple F1: {cm.get('strict_tuple_f1', 0):.4f}")
    print(f"Tuple Precision: {cm.get('strict_tuple_precision', 0):.4f}")
    print(f"Tuple Recall: {cm.get('strict_tuple_recall', 0):.4f}")

    field_f1 = cm.get('field_f1', {})
    print(f"\n各字段F1:")
    for field in ['object', 'mediator', 'property', 'result']:
        if field in field_f1:
            print(f"  {field}: {field_f1[field]:.4f}")

    print(f"\n平均置信度: {cm.get('avg_best_relation_confidence', 0):.4f}")
    print(f"测试案例数: {causal_data.get('total_samples', 0)}")

# 4. 机器遗忘数据
unlearning_file = results_dir / "unlearning_20260717_121746Z.json"
if unlearning_file.exists():
    with unlearning_file.open('r', encoding='utf-8') as f:
        unlearn_data = json.load(f)

    print("\n\n【技术4】物理级机器遗忘")
    print("-" * 80)

    total_samples = unlearn_data.get('total_samples', 0)
    print(f"\n测试案例数: {total_samples}")

    if 'detailed_results' in unlearn_data:
        details = unlearn_data['detailed_results']
        if details:
            success_count = sum(1 for d in details if d.get('physical_deletion_verified', False))
            print(f"物理删除验证成功: {success_count}/{len(details)}")
            print(f"成功率: {success_count/len(details)*100:.2f}%")

print("\n" + "="*80)
print(" PPT数据汇总完成")
print("="*80)
print(f"\n生成时间: {datetime.now().strftime('%Y-%m-%d %H:%M:%S')}")
print(f"数据来源: experiments/results/raw/")
print("\n提示: 将上述数据整理到PPT表格中，展示四大核心技术的实验验证结果")
