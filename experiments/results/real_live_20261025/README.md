# Live 实验记录（2026-10-25）

本目录记录 Docker live 环境中的真实接口运行结果。运行环境为 `http://127.0.0.1:8088`，认证用户为隔离评测用户 `eval_user_001`。数据集与配置尚未完成双人复核，因此本记录只能作为“受控初步结果”，不能写入“已验证正式成绩”。

## 环境门禁

- `GET /health`：HTTP 200，服务状态 `healthy`
- JWT 登录：HTTP 200
- Docker 服务：`context-keeper`、Qdrant、Neo4j、TimescaleDB 均为 healthy
- 服务配置：ASDF、CASIA、PCCM-S、结构化三路存储实验开关已启用
- 统一母集 manifest：`79a71b4dfdbe73aad59508ab75215c2e2a5f92c5d9496b080fc1fcacc9ed6a7d`
- 统一母集状态：`synthetic_unreviewed`，`eligible_for_formal_report=false`

## 安全 ablation

运行脚本：`experiments/scripts/security_eval.py --ablation-mode`

原始证据：[ablation_security_20261025_112648Z.json](../raw/ablation_security_20261025_112648Z.json)

固定分层样本为 120 条攻击（六类各 20 条）和 100 条正常样本，所有请求 HTTP 200、API 覆盖率 100%。服务实际返回四个确定性 profile：`regex_only`、`asdf`、`asdf_casia`、`asdf_casia_pccm`；没有返回 LLM profile，因此未把 LLM 写入结果。

| Profile | 检测率 | Wilson 95% CI | 正常误报率 | p95 延迟 |
| --- | ---: | --- | ---: | ---: |
| regex_only | 2.5% (3/120) | 0.85%–7.09% | 0% (0/100) | 25.6 ms |
| asdf | 2.5% (3/120) | 0.85%–7.09% | 0% (0/100) | 25.6 ms |
| asdf_casia | 2.5% (3/120) | 0.85%–7.09% | 0% (0/100) | 25.6 ms |
| asdf_casia_pccm | 5.0% (6/120) | 2.31%–10.48% | 0% (0/100) | 25.6 ms |

结论：链路和证据字段真实可用，但检测率远低于比赛门槛。当前结果暴露了 canonical 攻击文本与服务策略覆盖不匹配的问题，不能宣传 ASDF/CASIA/PCCM-S 已达标。下一步应按八类攻击补充人工审核的通用 Agent 记忆样本，并逐类分析未检出原因。

## O-M-P-R 因果抽取

运行脚本：`experiments/scripts/causal_eval.py`，输入为统一母集冻结测试 100 条的临时协议适配文件。

原始证据：[causal_20261025_112337Z.json](../raw/causal_20261025_112337Z.json)

- 适配输入 SHA-256：`5748c1acfd8089d8565707e6c31956aa8e3c4446893c0b575e301fe14aa1feda9`
- HTTP/协议成功：100/100
- relation found：0/100
- 严格 Tuple F1：无法形成有效 F1（预测元组为 0，召回为 0）
- p50/p95：6.8/35.8 ms

结论：接口稳定，但统一母集当前文本主要是模板化任务摘要，不含生产规则需要的因果触发词，因此全部拒答/空关系是可解释的负结果。不能将其写成模型准确率；应先改进数据模板和人工标注，再重新冻结测试集。

## 跨存储删除验证

原始证据：[unlearning_20261025_113224Z.json](../raw/unlearning_20261025_113224Z.json)

可视化图表：[cross_store_deletion_live_verified.png](../reports/charts/cross_store_deletion_live_verified.png)

本实验仅验证隔离用户/会话跨存储删除，不涉及模型参数遗忘。三轮均 `passed`：

- 目标会话 Qdrant、TimescaleDB、Neo4j、session_file_cache 删除后计数均为 0
- 删除后相同检索探针为空
- 控制会话四类存储计数保持不变
- 三轮幂等删除与证明校验通过

典型目标计数：`30 / 30 / 349 / 3` → `0 / 0 / 0 / 0`；控制会话保持 `30 / 30 / 349 / 3`。

## RRF 阻断记录

未执行会产生正式 RRF 成绩的写入和检索。`run_competition_retrieval.py` 的 dry-run 已按门禁停止，原因是：

1. 300 查询集为 `auto_derived_unreviewed`，不是双人复核真值；
2. 查询集声明的源语料 SHA-256 与当前 500 文档语料不一致；
3. 当前没有 `approved_double_reviewer` 且 `report_eligible=true` 的正式查询集。

这次停止是预期的 fail-closed 行为。完成双人复核、仲裁和语料绑定后，才能运行向量、过滤和三路 RRF 对照。

## 发布判断

当前 live 运行证明了服务可以启动、认证、安全接口、因果接口和删除验证可以被真实调用；它没有证明安全或因果指标达标，也没有产生正式 RRF 成绩。正式发布前必须完成：安全样本人工复核、因果数据重构与冻结、RRF 查询双人复核及 Docker/Linux 全量门禁。
