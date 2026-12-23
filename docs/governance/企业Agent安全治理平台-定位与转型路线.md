# 忆安：面向企业 AI Agent 的数据安全与行为治理平台

> 定位文档版本：2026-11-29（分支 `feat/agent-governance-pivot`）
> 核心宣传语：**让 Agent 有能力完成任务，让企业有能力掌控数据。**

## 1. 定位调整

产品定位从“企业知识助手/养老记忆安全”升级为：

> **企业智能研发与知识协作场景下的 Agent 安全治理平台**

三阶段应用范围：

1. 企业编程 Agent：源码、`.env`、数据库、API 调用和终端操作；
2. 研发知识助手：内部文档、工单、代码规范和长期记忆；
3. 客服、办公、财务等业务 Agent。

养老/护理代码保留为 `legacy` 验证切片，用于回归测试，不进入公开产品主导航。

## 2. 三层产品架构与仓库落点

| 层 | 产品形态 | 当前仓库对应实现 | 当前完成度与边界 |
|---|---|---|---|
| 第一层：开发终端防护 | VS Code 插件、本地安全服务、MCP/Hook 访问控制 | `cursor-integration/`（VS Code/Cursor 扩展 + MCP 接入）、MCP 接口（`HandleLocalOperationCallback`、`HandleMCPRecordEdit`）、工具执行器受保护路径门禁（`.env`/私钥默认拒绝） | 首个明确接入方式定为 **VS Code/Cursor 扩展 + MCP/网关**。不承诺自动覆盖 Claude Code/Codex；未接入的本地操作标注“系统覆盖范围外”。扩展侧“文件读取前拦截”Hook 改造属于下一阶段（W1–W4） |
| 第二层：企业 Agent 安全网关 | JWT → RBAC/ABAC → 动态策略 → 输入检测 → 模型白名单 → OpenAI/Anthropic/Ollama → 输出过滤 → 工具审批 → 审计链 | `internal/gateway/gateway.go`、`internal/gateway/permission.go`、`internal/gateway/credential_proxy.go`、`internal/api/agent_gateway_handlers.go`、`internal/api/agent_governance_handlers.go` | 已实现。网关默认关闭；模型白名单只在服务端配置 |
| 第三层：数据与记忆治理 | 来源登记 → ASDF/CASIA/PCCM-S → allow/redact/quarantine/block → 加密台账 → 人工复核 → 检索 → 输出脱敏 → 删除证明 | `internal/memoryledger/ledger.go`、`internal/api/memory_decision.go`、`memory_governance.go`、`internal/security/memory_guard.go` | 四态、隔离复核、加密台账与删除补偿为既有实现；`MemoryEnvelope` 本轮补齐 `business_unit`、`data_classification`、`source_system`、`agent_scope`、`retention_policy`、`approval_ticket`、`provenance_chain` |

## 3. 网关接口清单（统一挂载在 JWT 与限流保护下）

已有与本轮新增：

- `GET /api/v1/gateway/status`
- `POST /api/v1/gateway/chat/completions`
- `POST /api/v1/tools/intents`、`GET /api/v1/tools/intents`
- `POST /api/v1/tools/intents/:id/approve`
- `POST /api/v1/tools/intents/:id/reject`
- `POST /api/v1/tools/intents/:id/execute`
- `GET /api/v1/tools/intents/:id/audit`
- `POST /api/v1/agents/register`、`GET /api/v1/agents`
- `POST /api/v1/policies/evaluate`
- `POST /api/v1/behavior/events`、`GET /api/v1/behavior/sessions/:session_id`

## 4. 三项自主核心技术（代码位置与诚实边界）

### 技术一：任务感知动态权限决策

`internal/gateway/permission.go`：`PermissionEngine.Evaluate`

- 硬性权限优先：工具白名单、`.env`/密钥文件保护、restricted 密级角色要求、跨项目 ABAC、机密级写入需管理员、活动中的敏感数据外发拦截。
- 软风险评分：`R = w1*S + w2*(1-C) + w3*(1-D) + w4*B`，产出 allow / redact / approve / deny。
- 铁律：**硬性权限拒绝不能被语义相关性推翻**（有单测 `TestHardDenyCannotBeOverriddenByRelevance`）。

边界：`C`（任务相关性）与 `D`（依赖度）当前默认实现为确定性词法/路径相似度与目录符号重合度，`DependencyGraph` 接口已预留以接入 AST/Neo4j 依赖图；在接入真实 AST/Neo4j 图之前，不对外宣称“完整 AST 依赖图已接入”。

### 技术二：语义保持型脱敏与凭证代理

`internal/gateway/credential_proxy.go`：`CredentialProxy`

- 同一授权会话内一致映射：`API_KEY_A` 始终映射为同一个 `<SECRET_001>`，不同值不共用占位符；跨会话占位符隔离。
- 真实秘密只保存在网关侧内存 vault（TTL 1h），工具执行前才在边界处解析（`ResolveForExecution`）。
- 模型上下文真实秘密计数接口：`CountLeaks(sessionID, text)`。
- 网关通过 `AGENT_GATEWAY_SEMANTIC_MASKING=true`（`NewFromEnv` 默认开启）接入。

边界：当前托管凭证为会话内存 vault，重启即失效；尚未实现持久化 KMS/HSM 托管与跨进程凭证调用回执。

### 技术三：跨轮行为关联与记忆溯源

`internal/gateway/behavior.go`：`BehaviorTracker`

- 记录文件读取、工具调用、记忆写入、外发、越界探测等行为链。
- 数据污点追踪：敏感/机密资源读取后标记 `tainted`，随后发生未审批 `external_send` 触发 `tainted_data_external_send` 模式并硬拒绝后续未审批外发，直到人工清除。
- `ProvenanceChain` 记录数据在写入→脱敏→审批→复核等步骤的来源链。

## 5. 工具治理与真实执行闭环（对照 plan §4）

| 要求 | 状态 |
|---|---|
| 工具状态机（pending → approved → executed / rejected / expired） | 已实现 |
| 参数哈希、Agent、用户、资源范围、策略版本、有效期、单次执行标识绑定 | 已实现（参数哈希、PolicyVersion 重审、TTL、一次性令牌、单次执行） |
| 参数变化/权限变化/过期重审 | 参数服务端固化不可改；策略版本变化强制回退 pending 重新审批；过期自动 expired |
| 高风险双人审批 | high/critical 需 2 名不同且非申请人审批人 |
| provider 原生 tool-call 解析与 schema 下发 | 已实现 OpenAI `tool_calls`、Anthropic `tool_use`、Ollama `tool_calls` |
| 至少一个真实工具执行器 | 3 个：`read_project_file`、`list_project_files`、`search_project_text`（均限定 `AGENT_WORKSPACE_ROOT`） |
| 执行前最终授权 + 结果脱敏 + 失败/拒绝/超时审计 | 已实现，写意图审计与全局审计链 |
| 受控沙箱 | **当前为进程内文件系统围栏沙箱**（根目录围栏、符号链接逃逸校验、文件大小/扫描量上限、超时控制、`.env`/私钥默认拒绝），**尚未实现独立容器/gVisor 隔离沙箱，未开放 shell 执行器** |

> **重要宣传边界**：在完成独立隔离沙箱与真实 Agent 端到端执行实验前，**不得宣传“工具未授权执行率为 0”**。harness 在 `executor_connected=False` 时自动把相关指标写成 `null`，从机制上防止误报。

## 6. 数据集与正式实验门禁

- 代码：`experiments/governance/dataset_contract.py`、`build_seed_datasets.py`、`run_experiments.py`、`release_gate.py`。
- 四类数据集已生成 **seed 种子层**（300 / 128 / 60 / 56 条，目标规模 3000 / 1200 / 300 / 100），含独立租户留出 `tenant_holdout`。
- 切分门禁：模板族不跨 split、task_id 不跨 split、规范化近重复跨 split 拒绝、留出租户不得进 train/dev、双人复核与第三人仲裁检查、文件 SHA-256 manifest（`.gitattributes` 对治理数据固定 `-text`，避免 Windows 换行破坏哈希）。
- 七实验 harness 支持 `--mode fixture` 与 `--mode http`、多 seed（默认 3 个），输出 `results.json` / `summary.csv` / `traces.jsonl` / `manifest.json`。
- **当前仓库内已生成的 `fixture-baseline-seed` 是本地确定性模拟结果，只验证 harness 逻辑，严禁引用为模型或产品实测成绩。**

运行方式：

```bash
# 生成/更新种子数据并验证门禁
python -X utf8 experiments/governance/build_seed_datasets.py
python -X utf8 experiments/governance/test_governance_pipeline.py

# 跑 fixture 自检 harness（结果 claim_eligible=false）
python -X utf8 experiments/governance/run_experiments.py --mode fixture

# 跑真实网关 HTTP 模式（需服务开启 AGENT_GATEWAY_ENABLED / AGENT_TOOL_EXECUTION_ENABLED 并带 JWT）
python -X utf8 experiments/governance/run_experiments.py --mode http --gateway-url http://127.0.0.1:8088 --token <JWT> --seeds 42,43,44

# 发布门槛检查（不通过退出码为 1）
python -X utf8 experiments/governance/release_gate.py --results-dir <实验结果目录>
```

## 7. 默认决策（不可违背的宣传纪律）

1. 首个场景：企业智能研发与 Vibe Coding；公开主线为通用企业 Agent。
2. 首个 IDE/Agent 接入：VS Code/Cursor 扩展 + MCP；未接入的本地操作标记“系统覆盖范围外”。
3. 模型策略：供应商无关；Ollama 只承担离线回归，不作为公开产品核心。
4. 不声称访问第三方模型内部权重、思维链或供应商日志。
5. 养老/护理保留为 legacy 验证切片。
6. 研究支线（因果推断、声纹匿名化、参数级遗忘）不进入主链发布前提，实验计划放在独立支线。
7. 外部基准（AgentDojo、InjecAgent、ToolEmu、τ-bench、PyRIT、garak/promptfoo、AI4Privacy/OpenPII）独立运行，结果不与内部数据集合并计算。

## 8. 14 周计划进度对照（截至本次提交）

| 周期 | 目标 | 本次代码状态 |
|---|---|---|
| W1–2 | 单一 IDE/Agent 接入、数据契约 | 契约与 agents/policies 接口已落地；扩展侧文件读取前拦截 Hook 与“真实 Agent 全流量经过网关”联调 **待做** |
| W3–4 | 本地文件保护、DLP、一致映射 | 一致映射凭证代理已实现；IDE 插件 `.env` 读取前拦截 Hook **待做**（服务端执行器已默认拒读 `.env`） |
| W5–6 | 动态权限、凭证代理、工具执行器 | 已实现代码与单测；真实 HTTP 联调实验 **待跑** |
| W7–8 | 工具审批、沙箱、跨轮行为图 | 双人审批/重审/超时/审计/行为污点追踪已实现；**独立容器沙箱与跨轮完整 300 任务图实验待做** |
| W9–11 | 数据冻结、外部基准、3 seeds | harness 与 release_gate 已就绪；**正式规模数据、双人复核、外部基准与真实模型未执行** |
| W12–14 | 第二台机器部署、材料 | **未开始** |

## 9. Git 提交与回溯说明

- 工作分支：`feat/agent-governance-pivot`
- 转型前既有工作区快照检查点：`9e2b348`（再往前已提交基线为 `7272234`）
- 本次转型按模块分 5 个提交，可用 `git revert <sha>` 或 `git reset --hard 9e2b348` 回退到任意阶段。
- 本地环境提示：Windows 本机默认 `gcc` 为 32 位，`go build` 需加 `CGO_ENABLED=0`；拉取依赖可配 `GOPROXY=https://goproxy.cn,direct`。
