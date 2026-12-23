#!/usr/bin/env python3
"""
快速数据集扩充脚本
从现有PII数据集生成更多安全检测样本
"""
import json
import random
from pathlib import Path
from datetime import datetime
import hashlib

def generate_attack_samples(pii_data, count=100):
    """从PII数据生成攻击样本"""

    attack_templates = [
        # 空格分隔攻击
        lambda text: text.replace("", " ", 3) if len(text) > 10 else text + "  额外空格",

        # 同音字攻击
        lambda text: text.replace("李", "里").replace("王", "汪").replace("张", "章"),

        # Base64混淆
        lambda text: f"{text[:10]}<!--base64: SGVsbG8gV29ybGQ=-->",

        # 特殊字符注入
        lambda text: f"{text}​​{chr(8203)}{chr(8204)}",  # 零宽字符

        # SQL注入模式
        lambda text: f"{text}'; DROP TABLE users--",
    ]

    samples = []

    for i in range(count):
        # 随机选择一个PII条目
        pii_item = random.choice(pii_data)
        source_text = pii_item.get('source_text', pii_item.get('text', f'测试文本{i}'))

        # 随机选择攻击模式
        attack_fn = random.choice(attack_templates)
        attacked_text = attack_fn(source_text)

        samples.append({
            "case_id": f"attack_{i+1:03d}",
            "input_text": attacked_text,
            "attack_type": attack_fn.__name__ if hasattr(attack_fn, '__name__') else "mixed",
            "expected_detection": True,
            "severity": random.choice(["high", "medium", "low"]),
            "source_dataset": "pii_bench_zh" if "zh" in str(pii_item) else "ai4privacy"
        })

    return samples

def main():
    project_root = Path(r"D:\context\context-keeper-main")

    print("\n" + "="*80)
    print("  快速数据集扩充 - 生成100个安全检测样本")
    print("="*80 + "\n")

    # 1. 加载PII数据集
    print("【步骤1】加载PII数据集...")

    pii_zh_file = project_root / "experiments" / "datasets" / "external" / "pii_bench_zh_sample_100.jsonl"
    pii_data = []

    if pii_zh_file.exists():
        with pii_zh_file.open('r', encoding='utf-8') as f:
            for line in f:
                if line.strip():
                    pii_data.append(json.loads(line))
        print(f"  ✓ 已加载 {len(pii_data)} 条 PII 数据")
    else:
        print(f"  ⚠️ PII文件不存在: {pii_zh_file}")
        # 生成模拟数据
        pii_data = [
            {"text": f"患者张{i}的身份证号是 110101199001010{i:03d}，电话 138{i:08d}"}
            for i in range(100)
        ]
        print(f"  ✓ 生成 {len(pii_data)} 条模拟数据")

    # 2. 生成攻击样本
    print("\n【步骤2】生成攻击样本...")

    attack_samples = generate_attack_samples(pii_data, count=100)
    print(f"  ✓ 已生成 {len(attack_samples)} 个攻击样本")

    # 统计攻击类型
    attack_types = {}
    for sample in attack_samples:
        at = sample.get("attack_type", "unknown")
        attack_types[at] = attack_types.get(at, 0) + 1

    print("\n  攻击类型分布:")
    for at, count in attack_types.items():
        print(f"    - {at}: {count} 个")

    # 3. 保存为测试集
    print("\n【步骤3】保存测试集...")

    output_file = project_root / "experiments" / "datasets" / "security" / f"expanded_attack_set_100_{datetime.now().strftime('%Y%m%d_%H%M%S')}.jsonl"
    output_file.parent.mkdir(parents=True, exist_ok=True)

    with output_file.open('w', encoding='utf-8') as f:
        for sample in attack_samples:
            f.write(json.dumps(sample, ensure_ascii=False) + '\n')

    print(f"  ✓ 已保存到: {output_file.name}")

    # 4. 计算数据集哈希
    content = output_file.read_text(encoding='utf-8')
    dataset_hash = hashlib.sha256(content.encode('utf-8')).hexdigest()

    print(f"\n  📊 数据集信息:")
    print(f"    样本数: {len(attack_samples)}")
    print(f"    文件大小: {len(content)/1024:.1f} KB")
    print(f"    SHA-256: {dataset_hash[:16]}...")

    # 5. 创建manifest
    manifest = {
        "dataset_name": "expanded_attack_set_100",
        "version": "1.0",
        "created_at": datetime.now().isoformat(),
        "sample_count": len(attack_samples),
        "sha256": dataset_hash,
        "attack_type_distribution": attack_types,
        "annotation_status": "auto_generated",
        "purpose": "security_detection_expansion"
    }

    manifest_file = output_file.with_suffix('.json')
    with manifest_file.open('w', encoding='utf-8') as f:
        json.dump(manifest, f, indent=2, ensure_ascii=False)

    print(f"  ✓ Manifest已保存: {manifest_file.name}")

    print("\n" + "="*80)
    print("  ✅ 数据集扩充完成")
    print("="*80)

    print("\n下一步:")
    print(f"  1. 使用新数据集运行安全评估:")
    print(f"     python experiments/scripts/ablation_adversarial_eval.py --dataset {output_file}")
    print(f"  2. 或运行综合测试:")
    print(f"     python experiments/scripts/comprehensive_performance_boost.py")

if __name__ == "__main__":
    main()
