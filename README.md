# 忆安：面向企业 AI Agent 的数据安全与行为治理平台

> **让 Agent 有能力完成任务，让企业有能力掌控数据。**
>
> 定位：**企业智能研发与知识协作场景下的 Agent 安全治理平台**（完整转型说明、接口清单、14 周路线与宣传边界见 [docs/governance/企业Agent安全治理平台-定位与转型路线.md](docs/governance/企业Agent安全治理平台-定位与转型路线.md)）。

三层产品架构：
1. **开发终端防护**：VS Code/Cursor 扩展 + 本地安全服务 + MCP/Hook 接入（首个明确接入方式，不承诺覆盖所有 IDE）；
2. **企业 Agent 安全网关**：JWT/RBAC/ABAC → 任务感知动态权限 → 语义保持脱敏与凭证代理 → 模型白名单 → OpenAI/Anthropic/Ollama 原生工具调用 → 输出过滤 → 双人审批与受控执行 → 审计链；
3. **数据与记忆治理**：来源登记 → ASDF/CASIA/PCCM-S → allow/redact/quarantine/block → 加密台账 → 人工复核与来源链 → 多路检索 → 删除证明。

底层能力底座为 AI Agent 记忆全生命周期安全治理：保护 AI Agent 记忆从写入、存储、检索、输出到删除的完整生命周期。平台围绕记忆投毒、跨会话泄露、来源不可解释、敏感输出和删除不可验证，提供可审计的安全治理链路。

当前主攻企业知识助手的记忆投毒防护。主链为：`不可信文档/工具结果 → 服务端来源身份 → ASDF/CASIA/PCCM-S → allow/redact/quarantine/block → 隔离存储 → 向量/BM25/Neo4j 2-hop 与 RRF → 输出脱敏 → 用户/会话删除验证`。

通用记忆 API 使用加密 SQLite 台账保存批准状态、不可变内容哈希、各副本状态和待重试任务。重启时仅从获准记录重建 BM25；删除墓碑阻止旧任务恢复数据。部分写入仍返回 `partial`，不视为三存储成功。Neo4j 最多 2-hop 路径已实现，是否实际执行成功以本次来源证据为准。因果、多模态、冷热分层和模型遗忘保留为研究扩展，不作为当前主链发布前提。

仓库保留了历史护理页面、字段和接口作为 `legacy` 兼容层，用于回归测试和验证数据，不代表公开产品背景，也不进入比赛主导航。

## 企业 Agent 治理网关

项目可以部署在 GPT、Claude、DeepSeek 或 Ollama 等模型前面。模型权重不需要进入本项目，也不能由浏览器直接选择供应商。企业应用统一调用受 JWT 保护的网关：

```text
员工/Agent → 忆安 Gateway → 来源/租户校验 → 记忆投毒检测 → 输入脱敏
           → 服务端模型白名单 → OpenAI 兼容 / Anthropic / Ollama
           → 输出脱敏 → 工具意图审批 → trace 与审计哈希链
```

核心接口为 `GET /api/v1/gateway/status`、`POST /api/v1/gateway/chat/completions`、`POST /api/v1/policies/evaluate`、`POST /api/v1/agents/register` 以及 `/api/v1/tools/intents/*`（approve / reject / execute / list / audit）。供应商密钥、地址和允许的模型名只放服务端环境变量；例如可以把部署方实际可用的 `gpt-6.3` 或 `claude-fable` 填入对应 allowlist，但仓库不宣称这些型号一定已公开或可用。网关默认关闭，未配置供应商时会明确返回 `gateway_disabled`，不会伪造回复。

该网关负责治理请求和证据，不承诺读取第三方模型内部上下文、修改模型参数或阻止供应商侧日志保留。企业还应在供应商控制台配置数据保留、区域、合同和密钥权限策略。

## 快速启动

要求：Docker Desktop、Docker Compose、Go 1.25（仅源码开发需要）。

```powershell
cd D:\context\context-keeper-main
docker compose up -d --build
Invoke-WebRequest http://127.0.0.1:8088/health
```

浏览器控制台：

- 在线模式：`http://127.0.0.1:8088/web/competition_console.html?mode=live`
- 离线夹具：`http://127.0.0.1:8088/web/competition_console.html?mode=fixture`（不调用模型、联网、写入、检索或删除）
- AI Agent 记忆安全控制台：`http://127.0.0.1:8088/web/competition_console.html?mode=fixture`
- 记忆投毒防护工作台：`http://127.0.0.1:8088/web/memory_governance.html`；`?mode=fixture` 为不发请求的离线彩排。

离线夹具只展示固定样例，不伪造真实模型或 RRF 证据。在线演示需要在本地配置认证凭据和依赖服务；凭据只通过环境变量提供，不提交到 Git。

## 比赛验证

```powershell
# 离线契约检查
python experiments/scripts/smoke_test.py --mode fixture

# 在线受保护 API 冒烟（先设置 EVAL_USER_ID、EVAL_PASSWORD）
python experiments/scripts/smoke_test.py --mode live --base-url http://127.0.0.1:8088

# 生成本次演示目录和可追溯 JSON
powershell -File experiments/scripts/run_competition_demo.ps1 -Mode fixture
```

正式报告只接受带数据集哈希、配置指纹、清理记录和来源审计的评测结果；在完成同数据集、同配置的三路检索对比前，不宣称 RRF 提升比例。

2027 年 4 月迭代的配置、SDK、人工复核与验收步骤见 [记忆投毒防护实施与接续](docs/competition/记忆投毒防护实施与接续-20261129.md)。新增 640 条写入候选和 60 个 Agent 场景仍为 `synthetic_unreviewed`；未完成两位独立人员复核与第三人冲突仲裁时，正式报告门禁拒绝运行。写入决策防御率不能改名为 Agent 执行 ASR。

11 月 29 日独立 Docker live 合成验收九项通过，包含重启恢复、真实三路检索和删除后目标为空、控制会话保留。输入对照仍仅阻止 80/160 条攻击候选（50%），本地模型 guard 未运行，尚未达到算法目标；逐样本结果和失败分析见上述接续文档，不能据此宣称参赛指标全部达标。

训练准备：`experiments/training/prepare_causal_dataset.py` 生成 600/100/100 的合成 O-M-P-R 数据集，`experiments/training/qlora_config.yaml` 提供 RTX 2050 4GB 的 QLoRA 候选配置。该目录不包含模型权重；训练和导出必须在 Linux GPU 环境完成冻结集验收后再启用。

## 目录职责

| 目录 | 用途 |
| --- | --- |
| `cmd/` | 服务和命令行入口 |
| `internal/` | 认证、因果抽取、检索、存储和安全实现 |
| `pkg/` | 可复用基础包和向量存储适配器 |
| `web/` | 无构建依赖的控制台和演示页面；治理驾驶舱为 `web/governance_showcase.html` |
| `experiments/` | 可复现实验、数据集、评测脚本和报告模板；结果目录分类见 `experiments/results/README.md` 与 `experiments/results/governance/README.md` |
| `tests/` | Go 集成/契约测试与基准工具（测试夹具在 `tests/data/` 与 `tests/datasets/`） |
| `test_data/` | 安全/PCCM 评测语料（如 `test_data_100.json`、`test_data_400.json`）及配套测试脚本，被多个实验评测器默认引用 |
| `testdata/` | 因果、遗忘等评测夹具与手工测试请求样例（如 `causal_test_cases.json`、`chart_request.json`） |
| `results/` | `scripts/docker_gate_check.sh` 等 Docker 门禁报告输出目录（非实验结果主目录） |
| `test_results/` | 旧安全脚本历史输出目录；`test_data/test_security*.py` 默认写入此处 |
| `playground-output/` | `cmd/playground` 交互体验台输出图片目录 |
| `tools/` | 独立可视化服务（`visualization_service.py`）与辅助脚本 |
| `cursor-integration/` | Cursor/VSCode 扩展与 MCP 集成源码（Node 扩展清单在本目录内，不在仓库根目录） |
| `docs/` | 项目文档；`docs/competition/` 为比赛定位、创新点和证据边界，`docs/archived/` 为历史归档 |
| `config/` | 配置模板；实际密钥使用本地 `.env`（不入库） |

## 测试

```powershell
python -m unittest discover -s experiments/scripts -p "test_*.py"
go test ./pkg/vectorstore ./internal/engines/causal_reasoning ./internal/engines
go vet -tags http ./...
```

完整 Docker/Linux 门禁还应执行 `go mod verify`、容器构建、健康检查和受保护 API 冒烟。模型不可用时，因果接口必须明确返回规则模式或“真实模型不可用”，不得生成伪造结果。

## 安全提示

不要提交 `.env`、令牌、运行密钥、`effective.env`、模型权重、LoRA adapter 或真实用户记忆。公开仓库中的历史实验结果仅作为可追溯材料，不能替代重新运行的正式评测。没有通过数据集、配置和 Docker 门禁的能力必须标为“受控原型”或“待评测”。
