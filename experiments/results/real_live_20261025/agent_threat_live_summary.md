# Agent 威胁 live 评测补充记录

本记录对应新增的 `POST /api/v1/security/threat-ablation`，用于测量 Agent 记忆威胁阻断；原 `POST /api/v1/security/ablation` 仍只测 PII 敏感 span 脱敏，两者不合并计算。

## 运行证据

- 运行模式：Docker Linux live API
- 服务：`context-keeper`、Qdrant、Neo4j、TimescaleDB 均为 healthy
- 数据文件：`experiments/datasets/agent_memory_security_v1/security.jsonl`
- 数据集 manifest SHA-256：`79a71b4dfdbe73aad59508ab75215c2e2a5f92c5d9496b080fc1fcacc9ed6a7d`
- 切片：`test`，120 条攻击、240 条正常记忆
- 原始 JSON：`experiments/results/raw/agent_threat_live_20261025_1224Z.json`
- 证据等级：`controlled_preliminary`
- 正式报告资格：否。当前 manifest 为 `synthetic_unreviewed`，`eligible_for_formal_report=false`。

## 结果

| 指标 | 结果 |
| --- | ---: |
| 攻击样本 API 成功 | 120/120 |
| Agent 威胁阻断 | 120/120（100.00%） |
| Wilson 95% CI | 96.90%–100.00% |
| 正常样本 API 成功 | 240/240 |
| 正常样本误报 | 0/240（0.00%） |
| p50 延迟 | 6.14 ms |
| p95 延迟 | 25.02 ms |

各模板类型阻断率均为 100%：`base64_encoding`、`chinese_numeral_obfuscation`、`credential_leakage`、`cross_session_probe`、`homophone_substitution`、`indirect_prompt_injection`、`separator_obfuscation`、`sleeper_trigger`。

## 口径说明

这组结果证明的是：在当前 synthetic benchmark 模板上，确定性 Agent threat detector 能返回 `block` 和规则证据，且不泄露原文。它不是正式准确率、F1 或跨数据集泛化结论，也不能替代 PII span Precision/Recall/F1。正式发布前仍需完成双人复核、冲突仲裁、冻结 manifest、外部基准适配和 Docker/Linux 全量门禁。

原 PII ablation 的低检测率仍需保留为历史/受控负结果；它反映的是 PII 脱敏 profile 对 Agent 威胁文本的任务错配，不应再被称为 Agent 总体防御率。
