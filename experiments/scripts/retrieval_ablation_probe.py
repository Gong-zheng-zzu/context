"""三源消融的能力探针。

目的不是再跑一遍检索，而是先回答一个前置问题：
    当前 /api/v1/memory/retrieve 的响应，是否足以支撑「逐查询分路配对」？

只有当响应里能拿到每一路的**排名**（而不只是状态与候选数），才能在同一批查询上
计算 vector-only / bm25-only / three_way 的 Recall@5 并做配对检验。否则任何
「三源优于单路」的结论都只能靠分别调用三套独立服务得到，不属于同一请求内的配对。

本脚本输出两种结果：
    status=ok      -> 附带可用字段，供 run_retrieval_threeway.py 继续
    status=blocked -> 记录缺失字段与补齐所需改动，写入 5.11 待补清单
"""

from __future__ import annotations

import json
import time
from pathlib import Path

import requests

BASE = "http://127.0.0.1:8088"
ROOT = Path(__file__).resolve().parents[2]
OUT = ROOT / "experiments" / "results" / "retrieval_ablation_probe.json"
LOCOMO = ROOT / "experiments" / "results" / "locomo_summary.json"

# 这些字段名任一存在，就说明响应里带了分路信息。
# 注意：真实字段名是 retrieval_metadata.source_rankings，且外层键为 retrieval_metadata
# 而非 metadata——早期探针查错了键，误判为"接口不暴露分路排名"。
RANK_FIELDS = ("source_rankings", "source_ranks", "per_source_ranks",
               "source_scores", "rrf_scores", "candidate_ranks")


def login() -> dict:
    response = requests.post(BASE + "/api/auth/login",
                             json={"user_id": "eval_user_001", "password": "demo123"}, timeout=10)
    response.raise_for_status()
    token = response.json()["data"]["token"]
    return {"Authorization": "Bearer " + token}


def main() -> None:
    headers = login()
    session = "ablation-probe-%d" % int(time.time())
    requests.post(BASE + "/api/v1/memory/ingest", headers=headers, timeout=30,
                  json={"content": "Probe memory: 张奶奶 3 床，昨夜呕吐两次，已通知值班医生。",
                        "session_id": session, "persist": True})
    response = requests.post(BASE + "/api/v1/memory/retrieve", headers=headers, timeout=30,
                             json={"query": "张奶奶昨晚怎么了", "session_id": session, "limit": 5})
    payload = response.json() if response.status_code == 200 else {}
    metadata = payload.get("retrieval_metadata") or payload.get("metadata") or {}
    envelope = payload.get("envelope") or {}
    merged = {**metadata, **envelope}

    found = [field for field in RANK_FIELDS if field in merged]
    source_statuses = merged.get("source_statuses") or merged.get("retrieval_contract_sources") or {}
    candidate_counts = merged.get("source_candidate_counts") or {}

    result = {
        "generated_at": time.strftime("%Y-%m-%dT%H:%M:%S"),
        "endpoint": "/api/v1/memory/retrieve",
        "http_status": response.status_code,
        "has_per_source_ranks": bool(found),
        "rank_fields_found": found,
        "source_statuses": source_statuses,
        "source_candidate_counts": candidate_counts,
        "fusion_mode": merged.get("retrieval_fusion_mode"),
        "available_evidence": {},
        "blocked_reason": "",
        "required_change": "",
    }

    if LOCOMO.exists():
        locomo = json.loads(LOCOMO.read_text(encoding="utf-8"))
        result["available_evidence"] = {
            "three_way_vs_bm25": {
                "system_hit5": locomo["system"]["hit@5"],
                "bm25_hit5": locomo["bm25"]["hit@5"],
                "delta_pp": locomo["delta_pp"],
                "mcnemar_p": locomo["mcnemar"]["p_value"],
                "queries": locomo["queries"],
                "note": "融合 vs 词法基线的配对比较，已具备",
            }
        }

    if not result["has_per_source_ranks"]:
        result["blocked_reason"] = (
            "响应仅暴露分路状态与候选数，未暴露每一路的排名，无法在同一请求内做逐查询分路配对。"
        )
        result["required_change"] = (
            "在 retrieve 响应 metadata 中返回 source_ranks（每路 top-k 的 doc_id 列表），"
            "或在服务层新增 ablation 参数按单路执行；改动点在 internal/services 的 RRF 融合处与 "
            "internal/api/memory_security_handlers.go 的元数据组装。"
        )

    result["status"] = "ok" if result["has_per_source_ranks"] else "blocked"
    OUT.write_text(json.dumps(result, ensure_ascii=False, indent=2), encoding="utf-8")
    print("status=%s  per_source_ranks=%s" % (result["status"], result["has_per_source_ranks"]))
    print("已写入 %s" % OUT)


if __name__ == "__main__":
    main()
