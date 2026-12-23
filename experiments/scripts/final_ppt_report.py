#!/usr/bin/env python3
"""生成PPT用完整实验数据报告"""
import json
from pathlib import Path

results_dir = Path(r"D:\context\context-keeper-main\experiments\results\raw")

print("="*80)
print("               忆安智护 (Context-Keeper)")
print("            Agent记忆安全治理平台 - PPT实验数据")
print("="*80)

# 1. 安全检测链 (ASDF/CASIA/PCCM)
print("\n【技术突破1】全生命周期安全治理 - ASDF/CASIA/PCCM防护链")
print("-" * 80)

sec_file = results_dir / "ablation_adversarial_security_20260922_120801Z.json"
with sec_file.open('r', encoding='utf-8') as f:
    sec_data = json.load(f)

pm = sec_data.get('profile_metrics', {})

print("\n✦ 渐进式防护效果 (敏感数据检测)")
print()

for prof, name in [('regex_only', '仅正则基线'), ('asdf', 'ASDF攻击防御'),
                   ('asdf_casia', 'ASDF+CASIA语义'), ('asdf_casia_pccm', 'ASDF+CASIA+PCCM')]:
    if prof not in pm:
        continue

    prof_data = pm[prof]
    rate = prof_data.get('detection_rate', 0)
    ci = prof_data.get('detection_wilson_95_ci', [0, 0])
    detected = prof_data.get('attack_redact_count', 0)
    total = prof_data.get('attack_api_success_count', 0)

    print(f"  {name:20s}: {rate*100:5.2f}% (检测 {detected}/{total})")
    print(f"  {'':20s}  95% CI: [{ci[0]*100:.2f}%, {ci[1]*100:.2f}%]")

print("\n✦ 性能指标")
asdf_pccm = pm.get('asdf_casia_pccm', {})
latency = asdf_pccm.get('latency_stats_ms', {})
print(f"  平均延迟: {latency.get('mean', 0):.1f} ms")
print(f"  P95延迟: {latency.get('p95', 0):.1f} ms")

# 2. 三维协同记忆 (RRF融合)
print("\n\n【技术突破2】三维协同长期记忆 - 向量+图谱+BM25 RRF融合")
print("-" * 80)

ret_file = results_dir / "retrieval_20260920_115358.json"
with ret_file.open('r', encoding='utf-8') as f:
    ret_data = json.load(f)

stats = ret_data.get('statistical_analysis', {}).get('metrics', {})

print("\n✦ 检索准确性")
mrr = stats.get('mrr', {})
p5 = stats.get('precision_at_5', {})
print(f"  MRR (平均倒数排名):   {mrr.get('point', 0):.4f}  [95% CI: {mrr.get('ci_low', 0):.4f}-{mrr.get('ci_high', 0):.4f}]")
print(f"  Precision@5:          {p5.get('point', 0):.4f}  [95% CI: {p5.get('ci_low', 0):.4f}-{p5.get('ci_high', 0):.4f}]")

print("\n✦ 测试规模")
print(f"  查询数: {ret_data.get('total_queries', 0)}")

# 3. 因果推理 (O-M-P-R)
print("\n\n【技术突破3】因果推理 - Object-Mediator-Property-Result四元组提取")
print("-" * 80)

causal_file = results_dir / "causal_20260717_104645Z.json"
with causal_file.open('r', encoding='utf-8') as f:
    causal_data = json.load(f)

metrics = causal_data.get('metrics', {})

print("\n✦ 四元组提取准确性")
print(f"  Tuple F1:              {metrics.get('strict_tuple_f1', 0):.4f}")
print(f"  Tuple Precision:       {metrics.get('strict_tuple_precision', 0):.4f}")
print(f"  Tuple Recall:          {metrics.get('strict_tuple_recall', 0):.4f}")

print("\n✦ 各字段F1分数")
field_f1 = metrics.get('field_f1', {})
for field, name in [('object', 'Object (对象)'), ('mediator', 'Mediator (中介)'),
                    ('property', 'Property (属性)'), ('result', 'Result (结果)')]:
    if field in field_f1:
        print(f"  {name:25s}: {field_f1[field]:.4f}")

print("\n✦ 置信度")
print(f"  平均置信度:            {metrics.get('avg_best_relation_confidence', 0):.4f}")

print("\n✦ 测试规模")
print(f"  测试案例数: {metrics.get('total_samples', 0)}")
print(f"  API成功数: {metrics.get('api_success_count', 0)}")

# 4. 物理级遗忘
print("\n\n【技术突破4】物理级机器遗忘 - 梯度正交投影+差分隐私+跨存储删除")
print("-" * 80)

unlearn_file = results_dir / "unlearning_20260717_121746Z.json"
if unlearn_file.exists():
    with unlearn_file.open('r', encoding='utf-8') as f:
        unlearn_data = json.load(f)

    print("\n✦ 删除验证")

    details = unlearn_data.get('detailed_results', [])
    if details:
        success = sum(1 for d in details if d.get('deletion_verified', False))
        print(f"  删除验证成功: {success}/{len(details)} ({success/len(details)*100:.1f}%)")

        # 跨存储验证
        vector_verified = sum(1 for d in details if d.get('vector_deleted_verified', False))
        graph_verified = sum(1 for d in details if d.get('graph_deleted_verified', False))
        bm25_verified = sum(1 for d in details if d.get('bm25_deleted_verified', False))

        print(f"\n✦ 跨存储删除验证")
        print(f"  向量数据库 (Qdrant):   {vector_verified}/{len(details)}")
        print(f"  知识图谱 (Neo4j):      {graph_verified}/{len(details)}")
        print(f"  全文索引 (BM25):       {bm25_verified}/{len(details)}")

        # 差分隐私保护
        avg_epsilon = sum(d.get('dp_epsilon', 0) for d in details if 'dp_epsilon' in d) / len(details)
        print(f"\n✦ 差分隐私保护")
        print(f"  平均 ε (epsilon):      {avg_epsilon:.4f}")

print("\n\n" + "="*80)
print("                        数据汇总完成")
print("="*80)
print("\n说明:")
print("  1. 安全检测链: 展示ASDF→CASIA→PCCM渐进式防护效果提升")
print("  2. 三维记忆: MRR>0.57表明检索准确性优于随机基线(0.5)")
print("  3. 因果推理: Tuple F1评估四元组完整提取准确性")
print("  4. 物理遗忘: 跨Qdrant/Neo4j/BM25三存储删除验证")
print("\n文件来源: experiments/results/raw/")
print("  - ablation_adversarial_security_20260922_120801Z.json")
print("  - retrieval_20260920_115358.json")
print("  - causal_20260717_104645Z.json")
print("  - unlearning_20260717_121746Z.json")
