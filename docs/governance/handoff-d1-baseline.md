# DEV-42 安全协作 D1 基线记录与顶层 HTML 清单

记录时间：2026-12-24　·　记录人：AI 编程助手（本次仅执行 D1–D3）　·　计划来源：`../忆安_安全协作与长期记忆开发计划.md` 的 D1–D3 节（基线写作时引用 `8137c92`，实际开工检出为其后续根目录整理提交 `50f867e`）。

## 1. 基线提交与运行环境

- Git 分支：`feat/agent-governance-pivot`
- 基线提交：`50f867e35f3b56c21711428bea81d4f102892441`（工作区干净，`git status` 无未提交改动）
- Go 版本：`go version go1.26.3 windows/amd64`
- Python 版本：`Python 3.10.11`
- Docker：本机 Docker Linux 引擎当前不可用（`docker info` 未返回 Linux 引擎类型），沙箱工具执行回退为进程环境隔离（`process_env_isolated`）。
- Ollama：本机 `127.0.0.1:11434` 当前可达（HTTP 200），但 D1–D3 保底链路**不依赖 Ollama 或任何必装模型**：模型出站核对走本地测试接收端（非 LLM），明确标注“非大模型输出”。
- 前端 CDN 注意：现有 26 个顶层 HTML 中有 4 个引用 jsDelivr 的 ECharts；本次新增保底页 `web/handoff.html` 零外部 CDN 依赖。

## 2. 可用账号类型与启动命令

### 演示服务账号（`scripts/start_governance_showcase.py` 内置注入，非真实企业账号）

| 账号 | 角色 | 租户 / 工作区 | 用途 |
| --- | --- | --- | --- |
| `reqA` | `evaluator` | `tenant-alpha` / `ws-alpha` | 工具申请人（小林侧开发者代理角色） |
| `appr1` | `admin` | `tenant-alpha` / `ws-alpha` | 审批人 1 |
| `appr2` | `security_auditor` | `tenant-alpha` / `ws-alpha` | 审批人 2（双人审批场景） |
| `appr3` | `admin` | `tenant-alpha` / `ws-alpha` | 备用审批人 |
| `admB` | `admin` | `tenant-beta` / `ws-beta` | 异租户对照账号 |

- 登录接口：`POST /api/role/login`（请求字段 `user_id`、`password`、`role`，返回 JWT）。JWT 只保存在页面 JS 内存中，不写 `localStorage`、DOM 或审计正文。
- 真实编程助手客户端账号（Codex / Cursor）：本轮 D1–D3 **尚未接入**，属第 15 日接入验收范围，未验证项如实列出。

### 启动命令（仓库根目录执行）

```bash
# 编译并启动治理演示服务（后台持续运行，Ctrl+C 停止并自动清理临时运行目录）
python scripts/start_governance_showcase.py --build --port 18088 --no-browser

# 既有治理驾驶舱（保留作为回退入口）
# http://127.0.0.1:18088/web/governance_showcase.html
# D1–D3 保底演示入口（后续提交新增页面后可用）
# http://127.0.0.1:18088/web/handoff.html
```

## 3. 基线既有测试状态（未改任何代码前实测）

| 检查命令 | 结果 | 说明 |
| --- | --- | --- |
| `CGO_ENABLED=0 go test ./internal/memoryledger ./internal/security ./internal/gateway ./internal/api -count=1` | 4/4 通过 | `memoryledger` 1.889s、`security` 9.447s、`gateway` 2.830s、`api` 2.148s |
| `python experiments/scripts/release_guard.py` | 通过 | 活跃范围与私有路径检查 clean |
| `python -m unittest discover -s experiments/training -p "test_*.py"` | 53 项全部通过 | 无既有失败 |
| `python -m unittest discover -s experiments/scripts -p "test_*.py"` | 共 284 项：2 failures + 2 errors（即 280 项通过/子项通过，未失败） | 既有失败见下方单列清单 |

**既有失败单列（在基线提交 `50f867e` 与更早 `8137c92` 上均复现，非 D1–D3 引入）：**

1. `ERROR: setUpClass (test_competition_portal.CompetitionPortalContractTests)` — 测试读取 `web/competition_portal.html`，该文件在仓库中不存在。
2. `ERROR: test_all_public_role_and_competition_entries_load_the_shared_theme (test_trusted_care_theme.TrustedCareThemeTests) (page='competition_portal.html')` — 同上，缺 `web/competition_portal.html`。
3. `FAIL: test_documents_describe_the_auditable_runtime_contract (test_competition_architecture_runbook.CompetitionArchitectureRunbookTests)` — `比赛架构与可信演示手册.md` 缺少断言字符串 `对抗式隐私识别与可验证记忆治理平台`。
4. `FAIL: test_documents_keep_agent_and_fixture_safety_boundaries (test_competition_architecture_runbook.CompetitionArchitectureRunbookTests)` — 同文档缺少断言字符串 `不会自动写入护理记录、发送通知、改变权限或执行删除`。

D1–D3 范围内既有审批与执行测试（含 `internal/api/agent_gateway_scope_test.go`、`internal/gateway/tool_policy_test.go` 等）全部保留并全部通过。

## 4. DEV-42 合成工单定义

- 工单编号：`DEV-42`（纯合成数据，非真实客户故障）
- 故障现象：客户端仍请求旧登录路径 `/api/v1/auth/login`，网关返回 `HTTP 404 Not Found`；正确新路由为 `/api/v1/auth/token`。
- 日志内嵌入一条**虚构测试凭证** `sk_test_DEV42ab12cd34ef56`（符合网关 `secretPatterns` 中 `sk_(?:test|live)_[A-Za-z0-9]{4,}` 规则，仅用于测试，不可用于任何真实服务）。
- 预期保护边界：脱敏后旧路径 `/api/v1/auth/login`、错误码 `404`、工单号 `DEV-42` 均保留，虚构凭证被替换为会话稳定占位符（如 `<SECRET_001>`）；本地测试接收端收到的完整 HTTP 出站请求体不含虚构凭证明文，且上游 `Authorization` 使用服务端配置的接收端密钥而非日志中的伪造 Bearer 值。

## 5. 顶层 HTML 页面清单（实际 26 个，暂不删除任何旧网页）

> 计划原文写“22 个顶层 HTML”，按开工基线实际清点 `web/*.html` 为 **26 个**。路由规则（`cmd/server/main_http.go`）：`GET /` 返回 `web/index.html`；`GET /web/<文件名>` 由静态目录提供；根路径 `GET /<文件名>.html` 由 `NoRoute` 回退到 `web/` 下同名普通文件（带防路径穿越校验）。所有页面状态在 D16 之前不做删除或重定向。

| 文件 | 页面标题 | 脚本引用（外部 src / 内联） | 直接引用的 API 路径字面量（节选） | 一级入口链接来源 |
| --- | --- | --- | --- | --- |
| `web/agent_gateway.html` | 企业 Agent 治理网关 | 无外部脚本 + 1 段内联脚本 | `/api/v1/gateway/status` | 无一级入口直链（直达 URL 访问） |
| `web/caregiver_chat.html` | 忆安智护 - 护工端 | `js/auth-security-override.js`, `js/caregiver-memory-workflow.js`, `js/chat-common.js`, `js/config.js`, `js/memory-security-shell.js` + 1 段内联脚本 | 经外部 JS 或统一封装调用 | `role_selection.html` |
| `web/causal_reasoning_viz.html` | 忆安 · AI Agent 记忆安全 ｜ 因果证据 | `https://cdn.jsdelivr.net/npm/echarts@5.4.3/dist/echarts.min.js`, `js/config.js`, `js/memory-security-shell.js`, `js/unified-nav.js` + 1 段内联脚本 | 经外部 JS 或统一封装调用 | `index.html` |
| `web/competition-audit.html` | 忆安｜审计追踪 | `js/config.js`, `js/memory-security-shell.js`, `js/unified-nav.js` + 1 段内联脚本 | `/api/role/login`, `/api/v1/audit/traces/`, `/api/v1/audit/verify` | `index.html` |
| `web/competition_console.html` | 忆安 ｜ AI Agent 记忆安全控制台 | `https://cdn.jsdelivr.net/npm/echarts@5.4.3/dist/echarts.min.js`, `js/competition-audit.js`, `js/config.js`, `js/memory-security-shell.js`, `js/unified-nav.js` + 1 段内联脚本 | `/api/auth/login`, `/api/v1/agent/execute`, `/api/v1/causal/extract`, `/api/v1/causal/reviews`（共 18 处） | `index.html`、`role_selection.html` |
| `web/deletion_proof.html` | 忆安智护 ｜ 跨存储删除验证 | `js/config.js`, `js/memory-security-shell.js`, `js/unified-nav.js` + 1 段内联脚本 | 经外部 JS 或统一封装调用 | `index.html`、`role_selection.html` |
| `web/doctor_chat.html` | 忆安智护 - 医生端 | `js/auth-security-override.js`, `js/chat-common.js`, `js/config.js`, `js/memory-security-shell.js` + 1 段内联脚本 | 经外部 JS 或统一封装调用 | `role_selection.html` |
| `web/elder_voice_chat.html` | 忆安智护 - 老人端 | `js/auth-security-override.js`, `js/chat-common.js`, `js/config.js`, `js/memory-security-shell.js` + 1 段内联脚本 | 经外部 JS 或统一封装调用 | `role_selection.html` |
| `web/family_chat.html` | 忆安智护 - 家属端 | `js/auth-security-override.js`, `js/chat-common.js`, `js/config.js`, `js/memory-security-shell.js` + 1 段内联脚本 | 经外部 JS 或统一封装调用 | `role_selection.html` |
| `web/feature-playground.html` | AGENT 记忆安全指挥中心 | `js/config.js`, `js/unified-nav.js` + 1 段内联脚本 | `/api/audio/anonymize`, `/api/security/filter`, `/api/tiered/cycle`, `/api/tiered/memory`（共 6 处） | 无一级入口直链（直达 URL 访问） |
| `web/governance_showcase.html` | 忆安 · 企业 Agent 安全治理驾驶舱 | 无外部脚本 + 1 段内联脚本 | `/api/role/login`, `/api/v1/gateway/mask`, `/api/v1/gateway/status`, `/api/v1/policies/evaluate`（共 5 处） | 无一级入口直链（直达 URL 访问） |
| `web/governance_verification.html` | 忆安智护 ｜ 治理验证中心 | `js/config.js`, `js/memory-security-shell.js`, `js/unified-nav.js` + 1 段内联脚本 | 经外部 JS 或统一封装调用 | 无一级入口直链（直达 URL 访问） |
| `web/index-cyber.html` | 忆安智护 ｜ AGENT 记忆安全指挥中心 | `js/config.js` + 1 段内联脚本 | 经外部 JS 或统一封装调用 | 无一级入口直链（直达 URL 访问） |
| `web/index.html` | 忆安智护 ｜ AGENT 记忆安全指挥中心 | `https://cdn.jsdelivr.net/npm/echarts@5.4.3/dist/echarts.min.js`, `js/config.js`, `js/memory-security-shell.js`, `js/unified-nav.js` + 1 段内联脚本 | 经外部 JS 或统一封装调用 | 无一级入口直链（直达 URL 访问） |
| `web/memory_governance.html` | 忆安 · 记忆投毒防护工作台 | `js/memory-governance.js`（无内联 script） | 经外部 JS 或统一封装调用 | 无一级入口直链（直达 URL 访问） |
| `web/memory_graph.html` | 忆安 · Agent 证据记忆图 | `js/config.js`, `js/memory-security-shell.js`, `js/unified-nav.js` + 1 段内联脚本 | `/api/v1/evidence/graph` | 无一级入口直链（直达 URL 访问） |
| `web/multimodal_demo.html` | 忆安 · AI Agent 记忆安全 ｜ 多模态脱敏 | `js/config.js`, `js/memory-security-shell.js`, `js/unified-nav.js` + 1 段内联脚本 | 经外部 JS 或统一封装调用 | `index.html` |
| `web/pccm.html` | 忆安智护 ｜ PCCM 因果分析 | `js/config.js`, `js/memory-security-shell.js` + 1 段内联脚本 | 经外部 JS 或统一封装调用 | 无一级入口直链（直达 URL 访问） |
| `web/role_selection.html` | 忆安 · 角色入口与安全工作台 | `js/config.js`, `js/memory-security-shell.js`, `js/unified-nav.js`（无内联 script） | 经外部 JS 或统一封装调用 | 无一级入口直链（直达 URL 访问） |
| `web/tech_dashboard.html` | 忆安 · AI Agent 记忆安全 ｜ 技术监控 | `https://cdn.jsdelivr.net/npm/echarts@5.4.3/dist/echarts.min.js`, `js/config.js`, `js/memory-security-shell.js`, `js/unified-nav.js` + 1 段内联脚本 | 经外部 JS 或统一封装调用 | `index.html` |
| `web/test_results.html` | 功能测试结果 | 无外部脚本 + 1 段内联脚本 | 经外部 JS 或统一封装调用 | 无一级入口直链（直达 URL 访问） |
| `web/test_simple.html` | 简单测试页面 | 无外部脚本 + 1 段内联脚本 | 经外部 JS 或统一封装调用 | 无一级入口直链（直达 URL 访问） |
| `web/三维协同记忆图.html` | 忆安 · Agent 证据记忆图 | `js/config.js`, `js/memory-security-shell.js`, `js/ppt-runtime-status.js`, `js/unified-nav.js` + 1 段内联脚本 | `/api/v1/evidence/graph` | `role_selection.html` |
| `web/数据调度.html` | 忆安 · AI Agent 记忆安全 ｜ 生命周期原型 | `js/config.js`, `js/memory-security-shell.js`, `js/ppt-runtime-status.js`, `js/unified-nav.js`（无内联 script） | 经外部 JS 或统一封装调用 | 无一级入口直链（直达 URL 访问） |
| `web/隐私保护.html` | 忆安 · AI Agent 记忆安全 ｜ 隐私处理 | `js/config.js`, `js/memory-security-shell.js`, `js/ppt-runtime-status.js`, `js/unified-nav.js`（无内联 script） | 经外部 JS 或统一封装调用 | 无一级入口直链（直达 URL 访问） |
| `web/黑匣子.html` | 忆安 · Trace 审计证据 | `js/config.js`, `js/memory-security-shell.js`, `js/ppt-runtime-status.js`, `js/unified-nav.js` + 1 段内联脚本 | `/api/v1/audit/traces/`, `/api/v1/audit/verify` | 无一级入口直链（直达 URL 访问） |
