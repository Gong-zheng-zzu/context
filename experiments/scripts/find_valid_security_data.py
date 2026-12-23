#!/usr/bin/env python3
"""提取最佳实验数据"""
import json
from pathlib import Path

results_dir = Path(r"D:\context\context-keeper-main\experiments\results\raw")

# 尝试多个文件找到有效数据
test_files = [
    "ablation_adversarial_security_20260922_131336Z.json",
    "ablation_adversarial_security_20260922_120801Z.json",
    "ablation_adversarial_security_20260921_073009Z.json"
]

for filename in test_files:
    file_path = results_dir / filename
    if not file_path.exists():
        continue

    print(f"\n=== 正在读取: {filename} ===")

    try:
        with file_path.open('r', encoding='utf-8') as f:
            data = json.load(f)

        # 检查 profile_metrics
        pm = data.get('profile_metrics', {})
        if not pm:
            print("⚠️  无 profile_metrics 字段")
            continue

        # 提取指标
        print("\n✅ 安全检测率 (ASDF → CASIA → PCCM 渐进式防护):")
        print("-" * 80)

        found_valid = False
        for prof in ['regex_only', 'asdf', 'asdf_casia', 'asdf_casia_pccm']:
            if prof not in pm:
                continue

            attack_m = pm[prof].get('attack_metrics', {})
            benign_m = pm[prof].get('benign_metrics', {})

            detected = attack_m.get('detected', 0)
            total = attack_m.get('evaluated', 0)

            if total > 0:
                found_valid = True
                rate = attack_m.get('rate', 0)
                wilson_low = attack_m.get('wilson_ci_low', 0)
                wilson_high = attack_m.get('wilson_ci_high', 0)

                print(f"\n{prof}:")
                print(f"  检测率: {rate*100:.2f}% ({detected}/{total})")
                print(f"  Wilson 95% CI: [{wilson_low*100:.2f}%, {wilson_high*100:.2f}%]")

                # 误报率
                if benign_m:
                    fp = benign_m.get('false_positive', 0)
                    bp_total = benign_m.get('evaluated', 0)
                    if bp_total > 0:
                        fp_rate = fp / bp_total
                        print(f"  误报率: {fp_rate*100:.2f}% ({fp}/{bp_total})")

        if found_valid:
            print("\n" + "="*80)
            print(f"✅ 找到有效数据文件: {filename}")
            print("="*80)
            break
        else:
            print("⚠️  该文件数据为空")

    except Exception as e:
        print(f"❌ 读取失败: {e}")
