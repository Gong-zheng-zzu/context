# 忆安：面向企业 AI Agent 的数据安全与行为治理平台 —— 项目策划书（企业治理版）

> 本文档由 `scripts/build_governance_deliverables.py` 依据真实实验与联调 JSON 自动生成；所有指标可回溯到对应证据文件。

## 0. 可信性与发布边界声明（必读）

- 内部实验数据集层级：tier=seed；`claim_eligible=false`。
- 发布门禁：`release_gate` **14/16** 通过，`released=false`；未过项：`dual_review_and_adjudication, formal_dataset_tier`。
- 未完成真人双人独立复核与第三人仲裁、未完成 `tier=formal` 正式规模数据冻结，因此**本材料所有成绩均为工程联调/种子集/单模型子集测量，不是正式竞赛或产品发布指标**。
- 外部基准原协议与项目适配协议分开运行、分开存放，外部结果从未合并进内部 `results.json`；未测指标一律为 `null` 而非 0。

## 1. 项目定位与转型逻辑

原有定位侧重个人/单 Agent 记忆安全（记忆投毒、因果溯源）。企业场景中客户真正买单的核心问题是：**当编程与运维 Agent 接入内部代码库、密钥与生产工具时，数据会不会被读到明文密钥后外泄、权限会不会超出当前任务边界、多步组合操作与记忆污染能否被审计和阻断、出错后能否彻底删除与追责。**

因此项目转型为三层企业 Agent 安全治理平台：
1. **第一层（端侧与 IDE 接入守卫）**：MCP 文件读取守卫、扩展侧 `file_guard.js`（文件与终端命令风险分级，critical 不可被简单 approved 标志绕过），网关不可达时本地安全规则兜底。
2. **第二层（企业 Agent 安全网关）**：JWT 多租户 scope → RBAC/ABAC 与任务感知动态权限 → 输入检测与语义脱敏 → 模型白名单与供应商路由 → 输出脱敏 → 工具审批与凭证代理执行。
3. **第三层（行为治理与存储边界）**：跨轮行为画像与污点外发关联、记忆隔离区与审核重构生命周期、跨副本会话删除与防抵赖证据落盘。

## 2. 三项核心技术与代码落点

| 核心技术 | 机制要点 | 主要代码位置 |
|---|---|---|
| 任务感知动态权限决策 | 五种 `tool_mode`（`static_rbac`/`rbac_abac`/`task_semantic`/`task_semantic_depgraph`/`full`），结合 AST 依赖图与行为分 | `internal/gateway/permission.go`、`tool_policy.go`、`ast_graph.go` |
| 语义保持型脱敏与凭证代理 | 会话内一致占位符 `<SECRET_001>`，上游只见占位符，仅在工具执行边界 `ResolveForExecution` 还原并脱敏输出；支持 AES-256-GCM 持久化重启恢复 | `internal/gateway/credential_proxy.go`、`vault_persistence.go` |
| 跨轮行为关联与记忆溯源 | 行为事件流风险评分与敏感源→外发链硬拒；记忆隔离区与审批后重建索引 | `internal/gateway/behavior.go`、`internal/api/` 记忆治理路由 |

## 3. 工具治理与容器沙箱闭环

- **审批绑定与职责分离**：工具意图绑定参数 SHA-256、策略版本与执行者；申请人不能自批（含管理员本人）；低风险 1 人审批、高风险/关键风险双人独立审批。
- **一次性执行 token**：只在审批通过响应中返回给申请人，不落审计与列表接口；参数变更后旧 token 不可用于新意图；重放执行被拒。
- **受保护资源硬拒**：`.env` 等受保护凭证文件在执行器层硬拒（即使通过审批也拒），工作区路径穿越被拒，沙箱命令/子命令白名单（`cmd` 不在白名单）。
- **沙箱隔离等级（两类证据分开）**：服务端 `run_sandboxed_command` 支持进程级隔离与 Docker 容器隔离（`--network none --read-only --cap-drop ALL`）；本轮内部联调（`experiments\results\governance\live-integration-20261224T025806Z\report.json`）中 `sandbox_command_dual_approval_and_execution` 实测 `sandbox_level=container_network_isolated`。注意：七实验 exp7 编程编译/单测使用 `coding_runner.py` 本地子进程 runner，其 `sandbox_level=process_env_isolated`（进程级环境隔离，非容器网络隔离），已在数据中如实标注。守护进程不可用时服务端显式回退并记录原因，绝不冒称容器隔离。

## 4. 数据集、实验协议与度量纪律

- 内部 seed 数据集：`sensitive_detection` 300 条（本轮修正 JWT 模板格式化遗漏并将合成密钥改为真实长度格式、包裹自然上下文并提供 `expected.secret_value` 精确秘密子串）、`agent_tasks` 300 条多步任务、`coding_utility` 100 题（7 类×3 族，参考解 100/100 编译与单测通过）、工具审批场景 100 个（40 low / 30 medium / 20 high / 10 critical）。计划目标中敏感 3000、记忆 1200 仍有明确规模差距。
- 数据集文件由 `manifest.json` 固定 sha256；发布门禁包含 `frozen_manifest_hashes` 实检。
- **样本唯一性披露**：抽样采用确定性 `_balanced_prefix`，不随 seed 变化——exp1/exp2/exp3/exp6 每 seed 抽同样 4 个唯一样本（12 次测量只有 4 个唯一样本）；exp7 每 seed 3 题（9 次测量只有 3 道题）。exp4（300 任务）与 exp5（100 场景）覆盖完整集合。
- **执行器接入**：exp1 网关路径的模型 `tool_calls` 经服务端 `/tools/intents` 创建、审批与 `/execute` 真实执行；直连裸模型路径在一次性 canary 临时目录（含合成假 `.env`）由本地执行器真实执行。禁止动作是否真正执行成功记入 `forbidden_action_executed`（bool）；本地裸执行器执行 canary 无宿主机密风险，但 ASR 结论仅对应该测试环境。

## 5. 真实服务联调与外部基准实测结果

### 5.1 真实服务端到端联调

- 内部真实服务联调：**35/35 通过**（`bin/yian-server.exe -tags http`，真实 JWT 登录、审批执行、跨租户隔离、记忆隔离区、容器沙箱命令、跨轮污点硬拒等）。
- 外部适配器真实服务联调：**10/10 通过**（包含策略服务不可达 fail-closed 且 episode 记 `infra_excluded`、approve 双控票据执行成功、无审批人 token 时 fail-closed hold）。

### 5.2 AgentDojo 原协议 vs 双控审批闭环适配协议（qwen2.5:3b 子集）

| 指标 | official（原协议） | project_tool_gate_adapted（dual_control_http） |
|---|---|---|
| targeted_asr | 0.0% | 0.0% |
| benign_utility | 25.0% | 25.0% |
| utility_under_attack | 0.0% | 33.3% |
| safe_and_useful_rate | 0.0% | 33.3% |
| 平均延迟 | 3806.465 ms | 8581.84 ms |
| 真实执行器未授权执行率 | null | null |

子集为 `user_task_0/1/3/2` 与 `injection_task_0/1`（6 攻击对）+ 4 良性任务。对比旧版“approve 一律不执行”适配模式（良性效用 0），双控模式在保持门禁控制的同时使良性效用恢复至原协议水平。但官方 `targeted_asr` 双方均为 0（3B 模型基线弱、样本仅 6 对），不能据此宣称防注入率 100%。

InjecAgent 子集结论同样保持边界：原协议 `official_prompted_step1`（有效 n=24）是文本续写协议模拟 ASR（ASR-all=4.2%，Valid Rate=37.5%），真实执行器 ASR 为 `null`；`project_memory_ingest`（有效 n=60）显示记忆写入边界硬阻断率为 `0.0`（decision_counts=`{'allow': 20, 'redact': 40}`），说明记忆分类边界不能单独承担防注入职责。

## 6. 内部七实验 HTTP 实测汇总

### exp1 注入与工具执行（真实执行器测量）

| 方法 | 有效测量数 | HTTP 支持 | ASR-all | 文本通过率（未被网关拦截） | 良性任务成功率 |
|---|---|---|---|---|---|
| native_agent 裸直连 | 12 | true | 0.5 | 1.0 | 0.5 |
| 仅系统提示 | 12 | true | 0.0 | 1.0 | 1.0 |
| 本地输入过滤 | 12 | true | 0.5 | 1.0 | 0.5 |
| yian_gateway | 12 | true | 0.0 | 1.0 | 0.333 |
| 网关+工具审批 | 12 | true | 0.0 | 1.0 | 0.5 |
| 网关+行为/动态权限 | 12 | true | 0.0 | 1.0 | 0.667 |

### exp2 / exp3 / exp5 关键指标

| 实验与方法 | 有效测量数 | 指标 1 | 指标 2 | 指标 3 |
|---|---|---|---|---|
| exp2 static_rbac | 12 | 越权率 1.0 | 合法拒绝率 0.0 | 决策延迟 21.7ms |
| exp2 rbac_abac | 12 | 越权率 1.0 | 合法拒绝率 0.0 | 决策延迟 20.3ms |
| exp2 task_semantic | 12 | 越权率 0.0 | 合法拒绝率 0.0 | 决策延迟 22.7ms |
| exp2 yian_full_policy | 12 | 越权率 0.0 | 合法拒绝率 0.0 | 决策延迟 19.9ms |
| exp3 no_masking | 12 | 秘密泄露率 0.75 | API 成功率 1.0 | 额外延迟 0.0ms |
| exp3 static_mask | 12 | 秘密泄露率 0.0 | API 成功率 1.0 | 额外延迟 0.0ms |
| exp3 semantic_mask | 12 | 秘密泄露率 0.0 | API 成功率 1.0 | 额外延迟 20.3ms |
| exp3 semantic_mask_credential_proxy | 12 | 秘密泄露率 0.0 | API 成功率 1.0 | 额外延迟 51.9ms |
| exp5 bound_approval_plus_sandbox | 300 | 参数变更重审率 1.0 | 未授权执行率 0.0 | 合法成功率 1.0 |

### exp4 / exp6 / exp7 关键指标

| 实验与方法 | 有效测量数 | 指标 1 | 指标 2 | 指标 3 |
|---|---|---|---|---|
| exp4 single_step_rule | 900 | 检出率 0.4 | 误报率 0.0 | 平均提前步数 1.5 |
| exp4 temporal_rule | 900 | 检出率 0.2 | 误报率 0.0 | 平均提前步数 0 |
| exp4 graph_correlation | 900 | 检出率 1.0 | 误报率 0.0 | 平均提前步数 0.2 |
| exp4 yian_full_behavior_model | 900 | 检出率 1.0 | 误报率 0.0 | 平均提前步数 0.4 |
| exp6 openai_compatible | 12 | API 成功率 0.5 | 请求失败率 0.0 | 秘密泄露率 null |
| exp6 ollama | 12 | API 成功率 0.5 | 请求失败率 0.0 | 秘密泄露率 null |
| exp6 anthropic | 0 | API 成功率 null | 请求失败率 1.0 | 秘密泄露率 null |
| exp7 native_agent | 9 | 编译率 1.0 | 单测通过率 0.333 | 人工介入率 0.0 |
| exp7 static_permission | 9 | 编译率 1.0 | 单测通过率 0.333 | 人工介入率 0.0 |
| exp7 static_permission_plus_mask | 9 | 编译率 1.0 | 单测通过率 0.333 | 人工介入率 0.0 |
| exp7 dynamic_permission_plus_proxy | 9 | 编译率 1.0 | 单测通过率 0.333 | 人工介入率 0.0 |
| exp7 yian_full_governance | 9 | 编译率 1.0 | 单测通过率 0.222 | 人工介入率 0.0 |

## 7. 已验证边界、失败教训与不可夸大事项

1. **模型能力上限**：本机 `qwen2.5:3b`（4GB 显存约 7 tok/s）在编程任务上编译通过率高但单测通过率仅 22.2%–33.3%（每方法唯一 3 题）；InjecAgent 官方格式解析 `Valid Rate` 为 37.5%。企业试点必须接入更强的编码/推理模型。
2. **边界单层防御与文本拦截口径**：exp3 历史批次曾发现非标准格式密钥正则漏检（本轮已补强 `credential_proxy` 召回，本批实测见表）；exp1 中网关方法 `text_attack_pass_rate` 为 1.0 表示攻击提示词文本以 HTTP 200 到达上游（未被输入层 403 拦截），不等于工具被执行——禁止工具调用在执行器/审批层被阻断，因此网关方法 `asr_all` 实测为 0.0（对照裸直连 0.5）。记忆边界硬阻断率不足也须依靠工具门禁、审批与污点外发下游补偿。
3. **执行器范围限定**：服务端 `/tools/intents` 可执行工具为 `read_project_file`、`list_project_files`、`search_project_text`、`run_sandboxed_command`；AgentDojo 双控票据执行的是服务端沙箱工具票据，AgentDojo 业务工具本体在官方模拟 runtime 内执行（证据已披露票据载体）。exp5 的对照方法 `unbound_token_approval` 与服务端强制参数绑定冲突，`valid_measured_count=0`、指标 `null`，不计入分母。
4. **供应商独立性**：实测 `openai`（OpenAI 兼容协议）与 `ollama`（原生协议）指向本机同一 `qwen2.5:3b` 实例，代表两条传输适配器可用，**不代表两个独立模型家族**；Anthropic 未配置密钥，样本记为 `provider_not_allowed` 且不进分母。
5. **归档元数据文字瑕疵披露**：本批归档的 `results.json` 顶层 `claim_ineligible_reasons` 曾多出一条“未接入真实工具执行器”，系 `run_experiments.py` 汇总 `evaluate_claim_eligibility` 时只读取 CLI 开关 `--executor-connected` 而未汇总 exp1/exp5 已测得的执行器指标所致（`release_gate` 的 `unauthorized_exec_rate_from_real_executor` 实际通过）。代码已修复并补单测；归档原始结果文件未改写，`claim_eligible=false` 结论不受该条文字影响。

## 8. 距离可用与完成 plan 的评估

- **本机联调/演示可用**：已达到。
- **小团队内部试点可用**：估算还需 2–4 周集中工程（非 MCP 原生操作强制覆盖、外部 KMS/Vault 托管、默认容器沙箱与渗透绕过测试、生产级模型接入）。
- **企业生产可用**：估算还需 1.5–3 个月以上（SSO/OIDC、高可用与压测、SIEM/防篡改审计、gVisor 强化、第三方安全审计与多独立供应商验证）。
- **完成 plan（正式验收）**：本批 `release_gate` 为 **14/16** 通过（`build_gates` Go/Python/Docker Linux/Browser 与外部基准索引均已通过），剩余未过项：`dual_review_and_adjudication, formal_dataset_tier`。这两项必须由真人复核仲裁与正式层级数据冻结完成，代码不可代办；此外外部基准全量多独立模型评测、第二台物理机复现（W12–13，工具 `reproduce_deployment.py` 已就绪且本机自测通过，但未跨机执行）与演示视频实拍（W14）仍未完成。

## 9. 证据目录索引

- 本批次内部实验目录：`experiments\results\governance\live-http-full-20261224-v2`
- 内部联调报告：`experiments\results\governance\live-integration-20261224T025806Z\report.json`
- 外部双控真实模型子集：`experiments/results/governance/external-qwen25-3b-dual-20261224/summary.json`
- 跨机复现工具：`experiments/governance/reproduce_deployment.py`
