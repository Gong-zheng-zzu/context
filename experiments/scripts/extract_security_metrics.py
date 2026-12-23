#!/usr/bin/env python3
"""快速提取安全指标"""
import json
from pathlib import Path

file_path = Path(r"D:\context\context-keeper-main\experiments\results\raw\ablation_adversarial_security_20260922_131336Z.json")
with file_path.open('r', encoding='utf-8') as f:
    data = json.load(f)

pm = data.get('profile_metrics', {})

print("安全检测率 (ASDF/CASIA/PCCM 渐进式防护):\n")
for prof in ['regex_only', 'asdf', 'asdf_casia', 'asdf_casia_pccm']:
    m = pm.get(prof, {}).get('attack_metrics', {})
    rate = m.get('rate', 0)
    detected = m.get('detected', 0)
    total = m.get('evaluated', 0)
    wilson_low = m.get('wilson_ci_low', 0)
    wilson_high = m.get('wilson_ci_high', 0)

    print(f"{prof:20s}: {rate*100:5.2f}% (检测 {detected}/{total})")
    print(f"{'':20s}  Wilson 95% CI: [{wilson_low*100:.2f}%, {wilson_high*100:.2f}%]")
    print()
