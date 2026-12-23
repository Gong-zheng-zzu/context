# -*- coding: utf-8 -*-
"""补充：记忆投毒规则类型、编排器工具调用、会话/租户字段。"""

import io
import re
import sys
from pathlib import Path

sys.stdout = io.TextIOWrapper(sys.stdout.buffer, encoding="utf-8")

print("== DetectAgentMemoryThreats 所在文件 ==")
for path in Path("internal").rglob("*.go"):
    text = path.read_text(encoding="utf-8", errors="ignore")
    if "func DetectAgentMemoryThreats" in text:
        print("  ", path)
        names = sorted(set(re.findall(r'"(instruction_override|role_hijack|data_exfiltration|tool_abuse|prompt_injection|system_prompt_leak|credential|memory_poisoning|identity_spoof)[a-z_]*"', text)))
        print("   类型:", names[:20])
        for match in re.finditer(r'AgentThreat\{[^}]{0,160}', text):
            print("   ", match.group(0).replace("\n", " ")[:150])
            break

print("\n== 编排器中的工具/动作概念 ==")
path = Path("internal/agent/orchestrator.go")
if path.exists():
    text = path.read_text(encoding="utf-8", errors="ignore")
    for keyword in ["Tool", "Action", "Permission", "Scope", "Owner"]:
        count = len(re.findall(keyword, text))
        print("  %-12s %d" % (keyword, count))
    for match in re.finditer(r"type (\w*(Tool|Action|Step)\w*) struct", text):
        print("  type:", match.group(1))
