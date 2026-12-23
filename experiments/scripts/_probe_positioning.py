# -*- coding: utf-8 -*-
"""收集“智能体安全 vs AI 安全”定位所需的代码证据。"""

import io
import re
import sys
from pathlib import Path

sys.stdout = io.TextIOWrapper(sys.stdout.buffer, encoding="utf-8")

print("== AgentThreat 类型定义 ==")
for path in Path("internal/security").glob("*.go"):
    text = path.read_text(encoding="utf-8", errors="ignore")
    for match in re.finditer(r'AgentThreatType\w*\s*=\s*"([a-z_]+)"', text):
        print("  ", match.group(1), "|", path.name)

print("\n== 威胁规则中的 type 字段 ==")
for path in Path("internal/security").glob("*agent*.go"):
    text = path.read_text(encoding="utf-8", errors="ignore")
    types = sorted(set(re.findall(r'Type:\s*"([a-z_]+)"', text)))
    if types:
        print("  ", path.name, "->", types)

print("\n== 受控智能体执行接口字段 ==")
path = Path("internal/api/controlled_agent_handlers.go")
if path.exists():
    text = path.read_text(encoding="utf-8", errors="ignore")
    for match in re.finditer(r'json:"([a-z_,]+)"', text):
        print("  ", match.group(1))
    for match in re.finditer(r"/api/v1/agent/[a-z/]+", text):
        print("  route:", match.group(0))

print("\n== MCP / 工具调用痕迹 ==")
hits = 0
for path in Path(".").rglob("*.go"):
    if "node_modules" in str(path):
        continue
    text = path.read_text(encoding="utf-8", errors="ignore")
    if re.search(r"\bMCP\b|ToolCall|tool_call", text):
        print("  ", path)
        hits += 1
        if hits >= 8:
            break
print("  命中文件数（截断）:", hits)
