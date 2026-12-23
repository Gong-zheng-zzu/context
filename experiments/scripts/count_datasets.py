#!/usr/bin/env python3
"""统计所有数据集规模"""
import json
from pathlib import Path

datasets_dir = Path(r"D:\context\context-keeper-main\experiments\datasets")

print("\n" + "="*80)
print("              忆安智护 - Agent记忆安全治理平台")
print("                     数据集规模统计")
print("="*80 + "\n")

datasets = [
    ("外部PII数据集 (AI4Privacy)", "external/ai4privacy_openpii/external_ai4privacy_positive.json"),
    ("中文PII数据集 (PII Bench ZH)", "external/pii_bench_zh/external_pii_positive.json"),
    ("检索语料库 (Agent记忆文档)", "retrieval_corpus/retrieval_corpus_500_v2.json"),
    ("检索查询集 (测试查询)", "retrieval_groundtruth/competition_queries_300_auto.json"),
    ("攻击样本集 (注入/越权/遗忘绕过)", "attack_samples/all_attack_samples.json"),
    ("良性请求样本", "attack_samples/benign_requests.json"),
    ("因果推理训练集 (O-M-P-R)", "generated/causal_ompr_expanded_v1/train.jsonl"),
    ("因果推理验证集", "generated/causal_ompr_expanded_v1/validation.jsonl"),
    ("因果推理测试集", "generated/causal_ompr_expanded_v1/test.jsonl"),
]

total_samples = 0
total_size_mb = 0

print("【核心数据集】")
print("-" * 80)

for name, rel_path in datasets:
    file_path = datasets_dir / rel_path
    if not file_path.exists():
        print(f"✗ {name}")
        print(f"  文件不存在: {rel_path}\n")
        continue

    size_kb = file_path.stat().st_size / 1024
    total_size_mb += size_kb / 1024

    try:
        if file_path.suffix == '.jsonl':
            with file_path.open('r', encoding='utf-8') as f:
                count = sum(1 for _ in f)
        else:
            with file_path.open('r', encoding='utf-8') as f:
                data = json.load(f)

            # 尝试不同的计数方式
            if isinstance(data, list):
                count = len(data)
            elif isinstance(data, dict):
                count = (len(data.get('queries', [])) or
                        len(data.get('records', [])) or
                        len(data.get('samples', [])) or
                        len(data.get('data', [])))
            else:
                count = 0

        total_samples += count
        print(f"✓ {name}")
        print(f"  样本数: {count:,} 条")
        print(f"  大小: {size_kb:.1f} KB\n")

    except Exception as e:
        print(f"✗ {name}")
        print(f"  错误: {e}\n")

print("=" * 80)
print(f"总计: {total_samples:,} 条样本  |  总大小: {total_size_mb:.1f} MB")
print("=" * 80)

print("\n【数据集用途说明】\n")
print("1. 外部PII/攻击样本 → 安全检测链测试 (ASDF/CASIA/PCCM)")
print("2. 检索语料库+查询集 → 三维记忆检索测试 (RRF融合)")
print("3. 因果推理数据集 → O-M-P-R四元组提取测试")
print("4. 攻击+良性样本 → 对抗性攻防评估")
print("\n落地场景: Agent记忆安全治理 (通用场景，非仅养老)")
