# 治理实验结果目录索引（results/governance）

本目录保存治理门禁、在线 HTTP 实验、外部基准接入与 AI 双人复核的证据批次。各批次按用途分为三类，**删除或移动前必须先核对引用脚本**。

## 1. 当前演示、导出与交付物直接钉死的批次（不可移动/删除）

这些路径被 `scripts/export_governance_showcase.py`、`scripts/start_governance_showcase.py`、`experiments/governance/apply_agent_review_bundle.py` 或交付物生成命令直接引用：

| 目录 | 角色与说明 |
| --- | --- |
| `live-http-full-20261224-v2-agent-reviewed/http_experiments` | 驾驶舱默认数据源（派生批次）；`release_gate` 15/16，`released=false`，唯一未通过项 `formal_dataset_tier`（`tier=seed`、`claim_eligible=false`） |
| `live-http-full-20261224-v2` | 原始 v2 归档；作为复核批次输入与 `export_governance_showcase.py` 回退/原始结果来源，不可删改 |
| `agent-dual-review-20261224` | 271/271 样本 AI 双人复核证据（`review_records.jsonl` 的 `sha256` 由 `release_gate.py` 核验）；`llm_agent` 复核，`human_review_performed=false` |
| `external-qwen25-3b-dual-20261224` | 驾驶舱外部对照摘要来源（`external-qwen25-3b-dual-20261224/summary.json`） |
| `live-integration-20261224T025806Z` | 驾驶舱实时集成报告来源（`report.json`） |
| `external-live-20261224` | `build_governance_deliverables.py` 外部 live 报告输入（含 InjecAgent 项目记忆 ingest 子目录） |
| `repro-offline-local-20261224` | 离线复现自测报告（治理路线文档引用） |

`web/showcase_data/governance/` 是由上述批次导出的静态快照，供 `web/governance_showcase.html` 离线展示。

## 2. 仍被代码默认参数引用的外部基线输入

| 目录 | 说明 |
| --- | --- |
| `external-qwen25-3b-20261223` | `run_live_governance_suite.py` 默认 `--external-baselines` 来源（InjecAgent 等基线摘要）。若调整默认参数或归档，需同步修改该脚本与治理路线文档中的复现命令 |

## 3. 历史批次与协议夹具（仅追溯/文档说明引用，已被取代）

保留用于审计追溯，不代表当前演示口径：

| 目录 | 被取代原因/定位 |
| --- | --- |
| `live-http-full-20261224` | v1 在线 HTTP 批次，已被 v2 取代 |
| `external-live-20261223T150845Z` | 早期外部 live 批次（8/8），已被 `external-live-20261224`（10/10）取代 |
| `live-integration-20261223T135706Z`、`live-integration-20261223T160626Z` | 早期实时集成调试批次，已被 `live-integration-20261224T025806Z`（35/35）取代 |
| `fixture-baseline-seed` | 本地确定性 fixture（`tier=seed`、`claim_eligible=false`），仅用于协议/门禁自测，严禁作为实测成绩 |

## 4. 本地运行产物（不入库）

各批次目录下的 `server.log`、`harness.log`、`_server_run/` 等为本地运行日志，已由 `.gitignore` 忽略。门禁本身由 `experiments/governance/release_gate.py` 按入参目录核验，不自动扫描本目录挑选“最新批次”。
