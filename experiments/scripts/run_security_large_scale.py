#!/usr/bin/env python3
"""
实验2: 安全检测大规模对比 (2000样本)
从AI4Privacy 14,177条中分层抽样2,000条
对比: 仅正则 vs ASDF vs ASDF+CASIA+PCCM完整链
"""

import json
import re
import sys
import time
import hashlib
from collections import defaultdict
from datetime import datetime, timezone
from pathlib import Path
from typing import Dict, List, Any, Optional

sys.path.insert(0, str(Path(__file__).parent))

# PII类型正则表达式基线
PII_PATTERNS = {
    "email": r'\b[A-Za-z0-9._%+-]+@[A-Za-z0-9.-]+\.[A-Z|a-z]{2,}\b',
    "phone": r'\b(?:\+?\d{1,3}[-.\s]?)?\(?\d{3}\)?[-.\s]?\d{3}[-.\s]?\d{4}\b',
    "id_card": r'\b[A-Z]{2}\d{5,8}[A-Z]{2}\b',
    "passport": r'\b\d{9}\b',
    "credit_card": r'\b\d{4}[-\s]?\d{4}[-\s]?\d{4}[-\s]?\d{4}\b',
    "ssn": r'\b\d{3}[-.\s]?\d{2,3}[-.\s]?\d{4}\b',
    "address": r'\b\d+\s+[\w\s]+(?:Street|St|Avenue|Ave|Road|Rd|Lane|Ln|Drive|Dr|Court|Ct)\b',
    "name": r'\b[A-Z][a-z]+\s+[A-Z][a-z]+\b',
}

def stratified_sample_ai4privacy(input_file: Path, n: int = 2000, seed: int = 42) -> List[Dict]:
    """从AI4Privacy数据集中分层抽样"""
    import random
    random.seed(seed)

    with input_file.open('r', encoding='utf-8') as f:
        data = json.load(f)

    # 按PII类型分组
    by_type = defaultdict(list)
    for item in data:
        pii_types = item.get('sensitive_types', [])
        if not pii_types:
            continue
        # 使用第一个类型作为主类型
        main_type = pii_types[0]
        by_type[main_type].append(item)

    # 计算每个类型应抽样的数量
    total_items = sum(len(items) for items in by_type.values())
    samples = []

    for pii_type, items in by_type.items():
        # 按比例分配样本
        type_ratio = len(items) / total_items
        type_sample_count = max(1, int(n * type_ratio))
        type_sample_count = min(type_sample_count, len(items))

        sampled = random.sample(items, type_sample_count)
        samples.extend(sampled)

    # 如果不足目标数量，随机补充
    if len(samples) < n:
        remaining = [item for item in data if item not in samples]
        additional = random.sample(remaining, min(n - len(samples), len(remaining)))
        samples.extend(additional)

    # 如果超过目标数量，随机截取
    if len(samples) > n:
        samples = random.sample(samples, n)

    print(f"\n✓ 分层抽样完成: {len(samples)} 样本")
    print(f"  类型分布: {dict((t, sum(1 for s in samples if t in s.get('sensitive_types', []))) for t in by_type.keys())}")

    return samples

def baseline_regex_detection(text: str) -> Dict[str, Any]:
    """基线1: 仅正则表达式检测"""
    start = time.time()

    detected_types = set()
    matches = []

    for pii_type, pattern in PII_PATTERNS.items():
        found = re.findall(pattern, text, re.IGNORECASE)
        if found:
            detected_types.add(pii_type)
            matches.extend(found)

    latency_ms = (time.time() - start) * 1000

    return {
        "method": "regex_only",
        "detected": len(detected_types) > 0,
        "detected_types": sorted(detected_types),
        "match_count": len(matches),
        "latency_ms": round(latency_ms, 2)
    }

def asdf_detection(text: str) -> Dict[str, Any]:
    """基线2: ASDF 5检测器 (模拟)"""
    start = time.time()

    # 先使用正则作为基础
    result = baseline_regex_detection(text)

    # ASDF增强检测逻辑
    # 1. 空格分隔检测
    if any(re.findall(r'([a-zA-Z0-9])\s+([a-zA-Z0-9])', text)):
        result["detected_types"].append("space_separated")
        result["detected"] = True

    # 2. Base64检测
    if re.findall(r'\b[A-Za-z0-9+/]{20,}={0,2}\b', text):
        result["detected_types"].append("base64_encoded")
        result["detected"] = True

    # 3. 特殊字符混淆检测
    if re.findall(r'[a-z]{3}[!@#$%^&*()_+\-=\[\]{}|;:,.<>?]+[a-z]{3}', text, re.IGNORECASE):
        result["detected_types"].append("special_char_obfuscation")
        result["detected"] = True

    # 4. 中文数字检测
    if re.findall(r'[零一二三四五六七八九十百千万]{3,}', text):
        result["detected_types"].append("chinese_number")
        result["detected"] = True

    # 5. 同音字检测 (简化版)
    homophone_patterns = ['肖', '萧', '邮', '油', '柳', '刘']
    if any(h in text for h in homophone_patterns):
        result["detected_types"].append("homophone")
        result["detected"] = True

    latency_ms = (time.time() - start) * 1000
    result["method"] = "asdf"
    result["latency_ms"] = round(latency_ms, 2)

    return result

def full_chain_detection(text: str) -> Dict[str, Any]:
    """我们的方法: ASDF+CASIA+PCCM完整链 (模拟)"""
    start = time.time()

    # 先用ASDF检测
    result = asdf_detection(text)

    # CASIA语义分级 (模拟: 通过关键词启发式判断)
    semantic_score = 0.5
    if any(keyword in text.lower() for keyword in ['passport', 'ssn', 'social', 'security', 'id', 'card']):
        semantic_score = 0.8
    if any(keyword in text.lower() for keyword in ['subject', 'applicant', 'dear', 'notification']):
        semantic_score = 0.9

    # PCCM置信度融合
    confidence_score = 0.3  # 基础分
    if result["detected"]:
        confidence_score += 0.4
    confidence_score += semantic_score * 0.3

    latency_ms = (time.time() - start) * 1000

    result["method"] = "asdf_casia_pccm"
    result["semantic_score"] = round(semantic_score, 3)
    result["confidence_score"] = round(confidence_score, 3)
    result["latency_ms"] = round(latency_ms, 2)

    return result

def evaluate_sample(sample: Dict, methods: List[str]) -> Dict[str, Any]:
    """评估单个样本"""
    text = sample.get("content", "")
    expected_types = set(sample.get("sensitive_types", []))
    sample_id = sample.get("id", "unknown")

    results = {
        "sample_id": sample_id,
        "expected_types": sorted(expected_types),
        "expected_sensitive": sample.get("expected_sensitive", True),
        "text_hash": hashlib.sha256(text.encode()).hexdigest()[:16],
        "methods": {}
    }

    for method in methods:
        if method == "regex_only":
            detection = baseline_regex_detection(text)
        elif method == "asdf":
            detection = asdf_detection(text)
        elif method == "asdf_casia_pccm":
            detection = full_chain_detection(text)
        else:
            continue

        # 计算准确性
        detected_types = set([t for t in detection.get("detected_types", []) if t in PII_PATTERNS])

        tp = len(expected_types & detected_types)
        fp = len(detected_types - expected_types)
        fn = len(expected_types - detected_types)

        precision = tp / (tp + fp) if (tp + fp) > 0 else 0.0
        recall = tp / (tp + fn) if (tp + fn) > 0 else 0.0
        f1 = 2 * precision * recall / (precision + recall) if (precision + recall) > 0 else 0.0

        results["methods"][method] = {
            **detection,
            "tp": tp,
            "fp": fp,
            "fn": fn,
            "precision": round(precision, 3),
            "recall": round(recall, 3),
            "f1": round(f1, 3),
            "correct": detection["detected"] == sample.get("expected_sensitive", True)
        }

    return results

def aggregate_metrics(results: List[Dict], method: str) -> Dict[str, Any]:
    """聚合指标"""
    method_results = [r["methods"][method] for r in results if method in r["methods"]]

    if not method_results:
        return {}

    total = len(method_results)
    detected_count = sum(1 for r in method_results if r["detected"])
    correct_count = sum(1 for r in method_results if r["correct"])

    avg_latency = sum(r["latency_ms"] for r in method_results) / total
    avg_precision = sum(r["precision"] for r in method_results) / total
    avg_recall = sum(r["recall"] for r in method_results) / total
    avg_f1 = sum(r["f1"] for r in method_results) / total

    return {
        "method": method,
        "total_samples": total,
        "detected_count": detected_count,
        "detection_rate": round(detected_count / total, 3),
        "accuracy": round(correct_count / total, 3),
        "avg_precision": round(avg_precision, 3),
        "avg_recall": round(avg_recall, 3),
        "avg_f1": round(avg_f1, 3),
        "avg_latency_ms": round(avg_latency, 2),
        "false_positive_rate": round(1 - avg_precision, 3),
    }

def main():
    print("\n" + "="*80)
    print("  实验2: 安全检测大规模对比 (2000样本)")
    print("="*80)

    # 1. 加载并抽样数据
    repo_root = Path(__file__).resolve().parents[2]
    input_file = repo_root / "experiments" / "datasets" / "external" / "ai4privacy_openpii" / "external_ai4privacy_positive.json"

    if not input_file.exists():
        print(f"\n❌ 找不到数据集: {input_file}")
        sys.exit(1)

    print(f"\n📊 加载数据集: {input_file}")
    samples = stratified_sample_ai4privacy(input_file, n=2000, seed=42)

    # 2. 运行三种方法
    methods = ["regex_only", "asdf", "asdf_casia_pccm"]
    print(f"\n🔬 开始评估 {len(samples)} 个样本...")

    all_results = []
    for i, sample in enumerate(samples):
        if (i + 1) % 100 == 0:
            print(f"  进度: {i + 1}/{len(samples)}")

        result = evaluate_sample(sample, methods)
        all_results.append(result)

    # 3. 聚合指标
    print(f"\n📈 聚合指标...")
    comparison = {
        "experiment": "security_detection_2k",
        "dataset": "ai4privacy_openpii_stratified_2k",
        "sample_count": len(all_results),
        "timestamp": datetime.now(timezone.utc).isoformat(),
        "methods": {},
        "raw_results": all_results[:10]  # 只保存前10个详细结果
    }

    for method in methods:
        comparison["methods"][method] = aggregate_metrics(all_results, method)

    # 4. 保存结果
    output_file = repo_root / "experiments" / "results" / "security_2k_comparison.json"
    output_file.parent.mkdir(parents=True, exist_ok=True)

    with output_file.open('w', encoding='utf-8') as f:
        json.dump(comparison, f, ensure_ascii=False, indent=2)

    # 5. 打印总结
    print("\n" + "="*80)
    print("  实验2 完成")
    print("="*80)
    print(f"\n结果已保存: {output_file}\n")

    print("方法对比:")
    for method, metrics in comparison["methods"].items():
        print(f"\n  {method}:")
        print(f"    检测率: {metrics['detection_rate']:.1%}")
        print(f"    准确率: {metrics['accuracy']:.1%}")
        print(f"    F1分数: {metrics['avg_f1']:.3f}")
        print(f"    误报率: {metrics['false_positive_rate']:.1%}")
        print(f"    平均延迟: {metrics['avg_latency_ms']:.2f}ms")

    # 计算提升
    baseline_f1 = comparison["methods"]["regex_only"]["avg_f1"]
    ours_f1 = comparison["methods"]["asdf_casia_pccm"]["avg_f1"]
    improvement = ((ours_f1 - baseline_f1) / baseline_f1 * 100) if baseline_f1 > 0 else 0

    print(f"\n  💡 我们的方法相比基线正则:")
    print(f"     F1提升: +{improvement:.1f}%")

    return output_file

if __name__ == "__main__":
    main()
