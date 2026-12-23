# -*- coding: utf-8 -*-
"""验证写入后证据图是否真的长出了实体与关系。"""

import io
import json
import sys
import time

sys.stdout = io.TextIOWrapper(sys.stdout.buffer, encoding="utf-8")

import requests

BASE = "http://127.0.0.1:8088"
token = requests.post(BASE + "/api/auth/login", json={"user_id": "eval_user_001", "password": "demo123"}, timeout=10).json()["data"]["token"]
headers = {"Authorization": "Bearer " + token}
sid = "graph-check-%d" % int(time.time())

notes = [
    "张秀兰老人主诉头晕，血压 150/95，已通知值班护士并记录观察。",
    "李大勇老人服用降压药，既往高血压病史，今日复查血压偏高。",
    "王秀英老人主诉乏力，已安排随访，护理员记录饮食情况。",
]

for text in notes:
    response = requests.post(BASE + "/api/v1/memory/ingest", headers=headers, timeout=60,
                             json={"content": text, "session_id": sid, "persist": True})
    body = response.json() if response.status_code == 200 else {}
    print("写入 %s -> HTTP %s 实体 %s 关系 %s" % (
        text[:12], response.status_code, body.get("graph_entities"), body.get("graph_edges")))

response = requests.get(BASE + "/api/v1/evidence/graph", headers=headers, timeout=30)
graph = (response.json().get("data") or {})
counts = graph.get("counts") or {}
print("\n图统计:", counts)

nodes = graph.get("graph", {}).get("entities") or graph.get("entities") or []
edges = graph.get("graph", {}).get("edges") or graph.get("edges") or []
communities = graph.get("graph", {}).get("communities") or graph.get("communities") or []

print("\n实体（前 10）:")
for node in nodes[:10]:
    print("  %-10s %-12s 置信度 %.2f" % (node.get("name"), node.get("kind"), node.get("confidence", 0)))

print("\n关系（前 10）:")
by_id = {node.get("id"): node.get("name") for node in nodes}
for edge in edges[:10]:
    print("  %s --%s--> %s (权重 %.2f)" % (
        by_id.get(edge.get("source"), edge.get("source"))[:12],
        edge.get("relation"),
        by_id.get(edge.get("target"), edge.get("target"))[:12],
        edge.get("weight", 0)))

print("\n社区 %d 个" % len(communities))
for community in communities[:3]:
    print("  %s size=%s 摘要=%s" % (community.get("id", "")[:16], community.get("size"), str(community.get("summary"))[:60]))

Path = __import__("pathlib").Path
Path("experiments/results/graph_entity_check.json").write_text(
    json.dumps({"counts": counts, "nodes": len(nodes), "edges": len(edges), "communities": len(communities)},
               ensure_ascii=False, indent=2), encoding="utf-8")
