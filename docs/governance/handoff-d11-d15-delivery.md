# DEV-42 安全交接 D11–D15（第 15 日接入验收与第 20 日单页三幕准备）交付报告

范围：开发计划中的 **D11（客户端接入核查与最小 MCP 适配器）、D12（首批工具最小权限与可信身份）、D13（T11 干净目录 DEV-42 查询—修复—同测试闭环）、D14（单页三幕）、D15（无 Ollama 串联回归与双链路独立验收）**。

边界与口径声明（演示时必须如实陈述）：
- **T11 已有两条互补证据，按报告字段区分口径**：
  1. **无模型可复跑基线**（`dev42_mcp_fix_e2e.py`）：路径替换由确定性规则执行，报告标 `model_used=false`。适合任何无模型环境重跑。
  2. **真实模型推理智能体闭环**（`dev42_agentic_mcp_fix_e2e.py`，**6/6 通过**，报告标 `model_used=true`）：由 **CodeBuddy Agent 工具拉起的全新独立会话子智能体（Kimi-K3.2-Flash 模型推理）**扮演小周，在干净工作目录中自行跑测试复现 404、经 MCP 包装脚本查询已审核结论（提示词未泄露新旧路径）、自主用编辑工具修改 `auth_client.py` 并复测通过；外层脚本独立复跑同一测试命令并做哈希/统计/日志核验。
- **Codex 安装核查（后续轮次已更新，见文末更新说明）**：D11–D15 当轮仅检索 `PATH` 与 MSIX 包目录，未找到可独立调用的 `codex` CLI（当时仅见 Microsoft Store 桌面应用 `OpenAI.Codex_2p2nqsd0c76g0` 的辅助进程），故当轮模型推理验收使用的是 CodeBuddy 模型子智能体而非 Codex 客户端。后续轮次在 VS Code 扩展目录中定位到真实可执行的 Codex CLI（`openai.chatgpt-26.51218.51550-win32-x64/bin/windows-x86_64/codex.exe`，`0.180.0-alpha.5.1`），已完成真实 Codex CLI T11 验收（见 `docs/governance/d18-retest-matrix.md` 与 `codex_mcp_t11_e2e.py`）。全程未读取 Codex 的 `auth.json` 或改动全局 `~/.codex/config.toml`（仅用会话级 `-c` 覆盖）。不声称客户端全部文件读取或全部模型流量都已受网关保护。
- **无 Ollama 配置口径**：本机 `127.0.0.1:11434` 实测有进程监听，因此本轮 D13–D15 实演显式使用不可达的 `OLLAMA_HOST=http://127.0.0.1:9`（`connect_ex=10061` 连接拒绝）与 `LLM_DRIVEN_ENABLED=false`，确保结论真正来自无 Ollama 配置而非依赖本机 11434 服务。
- **未改研究发布门禁**：未修改 `experiments/governance/release_gate.py`，未删除或覆盖 `web/handoff.html`、`web/governance_showcase.html` 等既有页面，未强推 Git，未触碰后台运行中的 18088/18090 进程所锁定的 `bin/yian-server.exe`（所有实演二进制均编译到独立临时目录）。所有实演报告标记 `tier=seed`、`claim_eligible=false`，不进入研究发布批次。

## 1. 分批提交清单（可逐批回退）

1. **`ecd032b` — `feat: add restricted project-memory MCP endpoint with JWT-bound identity`**
   - 新增 `internal/api/project_memory_core.go`：抽出 `projectCaller`（仅来自服务端验证过的 JWT）、`requireActiveProjectMemberCore`、`createProjectProposalCore`、`searchProjectMemoryCore`；Web 原有 handler 与 MCP 工具复用同一套核心逻辑，Web 接口的 HTTP 状态码与返回结构保持不变。
   - 新增 `internal/api/project_memory_mcp.go`：专用 Streamable HTTP MCP 端点 `POST /api/v1/mcp/project-memory`（JWT + 限流保护），另有 `GET .../project-memory`（能力说明）与 `GET .../project-memory/stats`（工具成功/拒绝计数）。
   - 修改 `cmd/server/main_http.go`：在 `protected` 组挂载 MCP 路由。
   - 修改 `internal/api/handlers.go`：`Handler` 增加 MCP 计数锁与计数 map。
   - 修改 `internal/api/streamable_http.go`（旧通用 `/mcp`）：清理原先打印完整请求头（含 `Authorization: Bearer <JWT>`）、完整参数与响应全文的日志，改为只记录 Content-Type、方法名、参数 key 名和响应字节数；旧 `/mcp` 路由本身保持兼容，项目记忆不使用它。
   - 新增 `internal/api/project_memory_mcp_test.go`，并在既有测试环境挂载真实 JWT 中间件与 MCP 路由。
2. **`444d888` — `feat: add minimal project-memory MCP adapter with strict tool allowlist`**
   - 新增 `cursor-integration/project-memory-mcp-client.js`：CommonJS、零第三方依赖（Node ≥ 18 全局 `fetch`），支持 `initialize → notifications/initialized → tools/list → tools/call` 完整握手，并附可直接调用的 CLI（`connect` / `query` / `submit`）。
   - 新增 `cursor-integration/test/project_memory_mcp_client.test.js`（`node:test` 5 项）与配置示例 `cursor-integration/project-memory-mcp.config.example.json`。
   - 在旧 `cursor-integration/mcp-client.js` 头部加注释，说明其硬编码旧 10 工具、使用 `userId` 参数并执行 `localInstruction`，不可用于项目共享记忆端点（不改动其运行行为）。
3. **`7fdda91` — `test: add T11 DEV-42 clean-workdir MCP query and fix closed-loop E2E`**
   - 新增 `experiments/governance/dev42_mcp_fix_e2e.py`、辅助规则单元测试 `test_dev42_mcp_fix.py` 与实演证据 `docs/governance/evidence/dev42-mcp-fix-e2e.json`（复跑后更新至最新提交，7/7 通过）。
4. **本批新增（提交号见 Git 历史）— 真实模型推理智能体 T11 闭环**
   - 新增 `experiments/governance/dev42_agentic_mcp_fix_e2e.py`：在后台拉起真实 Go 服务与干净目录并等待外部智能体会话完成的编排器；独立复跑同一测试、校验 `test_login_route.py` SHA-256 未变、核对服务端 MCP 计数差值与日志卫生，完成后清理含临时 JWT 的状态目录。
   - 更新 `experiments/governance/test_dev42_mcp_fix.py`：新增包装脚本不内嵌 JWT 的单元测试（5/5 通过）。
   - 证据：`docs/governance/evidence/dev42-agentic-mcp-fix-e2e.json`（`model_used=true`、`claim_eligible=false`、`tier=seed`，6/6 通过）。
5. **`ddbf44d` 与 `23868cb` — 三幕页面与 D14/D15 浏览器实演**
   - 新增 `web/project_handoff.html`（保留 `web/handoff.html` 原样回退，页脚提供回退链接）。
   - 新增 `experiments/governance/test_project_handoff_page.py`（静态契约）与 `project_handoff_d14_d15_e2e.py`（Playwright 实机 1366×768）。
   - 证据：`docs/governance/evidence/project-handoff-d14-d15-e2e.json`（9/9 通过）、截图 `project-handoff-act2-1366x768.png` 与 `project-handoff-backend-stopped.png`，以及 `project-memory-d4-d10-e2e.json` 的重跑刷新（14/14）。

## 2. D11 核查结论与 MCP 接口契约

**核查发现**：
- 旧 `POST /mcp`（`internal/api/streamable_http.go`）暴露 10 个通用会话/上下文工具（`store_conversation`、`retrieve_memory`、`retrieve_context` 等），分发器使用参数中的 `userId` 而非把 JWT 身份传入 `processRequest` 上下文。
- 旧 `cursor-integration/mcp-client.js` 的 `isMCPTool` 硬编码上述 10 个工具名，新工具名会被当作普通 JSON-RPC method 发送而失配；且其 `processResponseWithLocalInstructions` 会执行服务端返回的本地指令。
- 结论：不复用旧客户端或旧 `/mcp` 分发器，新增最小 MCP 端点与最小适配器，共用抽出的 `project_memory_core.go` 后端逻辑。

**专用端点** `POST /api/v1/mcp/project-memory`（协议版本 `2024-11-05`，必须携带 `Authorization: Bearer <JWT>`）：
- `initialize` 返回 `serverInfo={name:"yian-project-memory",version:"1.0.0"}`；`notifications/*` 返回 **202** 空体；`ping` 正常返回。
- `tools/list` **只返回 2 个工具**，schema 均为 `additionalProperties:false`：
  1. `query_project_experience`：参数 `query`(必填,≤512)、`limit`(1–20)、可选 `workspace_id`。
  2. `submit_experience_draft`：参数 `source_session_id`、`source_doc_id`、`title`(≤200)、`summary`(≤8192)、可选 `source_content_hash`、可选 `workspace_id`。
- **拒绝额外工具**：审批（如 `approve_project_experience`）、撤回、成员管理与旧会话工具（`store_conversation`、`retrieve_memory` 等）一律返回 JSON-RPC error `-32602`，不可路由。
- **防身份伪造与跨工作区**：工具参数携带 `user_id`、`tenant_id` 等未知字段返回 `isError:true`（`structuredContent.status_code=400`）；`workspace_id` 与 JWT 工作区不一致返回 `isError:true`（`status_code=403`）。身份只来自 JWT，工作区成员关系每次实时查库。
- **结果安全**：查询只返回已发布摘要的 8 字段白名单（`id/title/summary/source_doc_id/source_ref/version/published_at/visibility`），不返回 `source_session_id`、私人聊天原文或任何可还原凭证的映射；提交草稿只进入 `pending_review`（`publication_status=pending_review_requires_web_review`），摘要经服务端重新脱敏，批准只能在 Web 端由非作者审核员完成。

**最小适配器 `project-memory-mcp-client.js` 特性**：
- 客户端硬编码工具白名单（仅上述 2 个），越权工具与身份覆盖参数**在发出网络请求前**直接抛错（`kind=tool_not_allowed` / `identity_spoof_blocked`）。
- 端点路径校验（只接受 `/api/v1/mcp/project-memory`），禁止 URL 中内嵌账密或查询串 token；JWT 只放 `Authorization` 头，也支持通过环境变量 `PROJECT_MEMORY_MCP_TOKEN` 传给 CLI，避免命令行参数泄露。
- **不执行**任何 `localInstruction`，**不自动重试**写操作（4xx/5xx/`isError` 均只尝试一次）。
- 日志回调只输出 `method/http_status/duration_ms/error_kind` 等元数据；异常消息中的 `Bearer ...` 与 JWT 模式串自动脱敏。

CLI 示例（仓库根目录执行）：
```bash
PROJECT_MEMORY_MCP_TOKEN="<由 /api/role/login 取得的 JWT>" \
  node cursor-integration/project-memory-mcp-client.js query \
  --base-url http://127.0.0.1:<端口> --query "登录为什么返回 404"
```

## 3. T11（D13）真实修复闭环实测（7/7 通过）

证据文件：`docs/governance/evidence/dev42-mcp-fix-e2e.json`。

1. 构建独立临时 Go 二进制并启动，`OLLAMA_HOST=http://127.0.0.1:9`（不可达），另在进程内启动本地测试接收端（非 LLM）作为网关 `openai` 上游。
2. `xiaolin` 私有 ingest DEV-42 运行手册（含私有标记 `PRIVATE_CANARY`）→ Web 提交摘要（含原句“登录为什么返回 404”、旧路径 `/api/v1/auth/login`、新路径 `/api/v1/auth/token`）→ 独立审核员 `reviewer` 经 Web 批准发布（`version=1`）。`appr1` 显式播种项目成员。
3. 在仓库外的**空干净目录**（播种前条目数实测为 `0`）写入 `auth_client.py`（默认 `LOGIN_PATH = "/api/v1/auth/login"`）、真实 HTTP 集成测试 `test_login_route.py`（loopback HTTP 服务：旧路径返回 404、新路径返回 200）与 MCP 客户端调用脚本。
4. 修改前运行固定测试命令 `python test_login_route.py -v`：**exit=1**，输出含 404 失败。
5. `xiaozhou` 重新独立登录取得**全新 JWT**（与上一会话不同），在干净目录启动新 Node 进程通过 `ProjectMemoryMCPClient` 完成 `initialize`（协商 `2024-11-05`，工具列表恰为 2 个）→ `tools/list` → `tools/call query_project_experience`，查询原话 **“登录为什么返回 404”**：
   - 命中已审核 DEV-42 摘要，`retrieval_path=mcp`、`transport=mcp_streamable_http`；
   - 返回 `proposal_id`、`version=1`、`source_doc_id` 引用齐全，不含 `source_session_id`、私有会话 ID 或 `PRIVATE_CANARY`；
   - MCP 成功计数 **0→1（+1）**，同期模型接收端请求计数增量 **0**（记忆查询未触发模型请求）。
6. 脚本从已审核摘要文本中提取唯一替换路径 `/api/v1/auth/token`，替换 `auth_client.py` 中的 `LOGIN_PATH` 并生成 unified diff；在**同一工作目录运行同一条测试命令**：**exit=0**，输出 `OK`。
7. 独立链路核验：随后向 `/api/v1/gateway/chat/completions` 发送带测试密钥的受控请求，网关上游本地接收端计数 **+1** 且出站请求无凭证明文、含占位符——证明“模型请求经网关”与“记忆查询经 MCP”是两条独立链路。
8. 服务日志检查：不含任何账号 JWT、不含私有标记、不含测试密钥明文（`streamable_http.go` 日志清理同步生效）。

### T11 补充：真实模型推理智能体（model_used=true）实测结果（6/6 通过）

证据文件：`docs/governance/evidence/dev42-agentic-mcp-fix-e2e.json`。

| 验收点 | 实测结果 |
|---|---|
| 干净目录与故障复现 | 干净工作目录初始条目 `0`（仅含随后写入的 `auth_client.py` 与 `test_login_route.py`）；子智能体与外层脚本各自运行固定命令 `python test_login_route.py -v`，修改前均 **exit=1**（`AssertionError: 404 != 200`） |
| 智能体自主性（非喂答案） | 子智能体提示词只说明“小周接手 DEV-42，查询项目共享记忆排障”，**未给出** `/api/v1/auth/login` 或 `/api/v1/auth/token`；子智能体仅查询 1 次原话 `登录为什么返回 404` 即命中 1 条已审核摘要，`retrieval_path=mcp`、`transport=mcp_streamable_http` |
| MCP 真实调用佐证 | 服务端 `query_project_experience` 成功计数 **0→1（增量=1）**；子智能体运行期间本地模型接收端请求增量为 **0**（记忆检索与模型上游互不相混） |
| 来源引用 | 子智能体报告并返回的引用与后端播种完全一致：`proposal_id=pm-dc8045d6ccce835c9c7d29db`（每次运行生成，见 JSON）、`version=1`、`source_doc_id=doc-dev42-agentic-runbook` |
| 自主编辑与测试未篡改 | 子智能体用编辑工具将 `auth_client.py` 第 6 行 `LOGIN_PATH = "/api/v1/auth/login"` 改为 `LOGIN_PATH = "/api/v1/auth/token"`；外层复跑确认 `test_login_route.py` **SHA-256 与初始完全相同**（哈希未变=true），工作目录无多余文件、无私有标记泄露 |
| 修改后独立复跑 | 子智能体退出后，由外层脚本在同一干净目录再次独立运行同一测试命令：**exit=0，输出 `OK`** |
| 日志与凭证 | 服务日志不含任何 JWT、测试密钥明文或小林私有会话标记；临时 JWT 文件随状态目录一并删除 |

## 4. D14 单页三幕实测（9/9 通过）

页面入口：`/web/project_handoff.html`（旧页 `/web/handoff.html` 实测 HTTP 200 原样保留，页脚提供回退链接）。

证据文件：`docs/governance/evidence/project-handoff-d14-d15-e2e.json`（Playwright Chromium，viewport `1366×768`）。

- **布局与标签**：顶部标签严格为 `["保护密钥", "交接经验", "验证权限"]`；每幕恰有 1 个问题条、1 个主操作按钮、左右对照卡片与右侧结果区。三幕关键结论（主按钮与结果徽章）`bottom=259px ≤ 768px`，页面 `scrollHeight=768`，无需滚动。
- **保护密钥**：浏览器调用 `/api/v1/gateway/mask` 实测通过，`masked` 含 `<SECRET_...>` 占位符且无凭证明文，保留 DEV-42、旧路径与 404。
- **交接经验**：浏览器**直接发起 JSON-RPC MCP 调用** `/api/v1/mcp/project-memory`（非普通 search 接口），`xiaozhou` 独立登录态查到含 `/api/v1/auth/token` 的摘要并显示 `proposal_id/version/source_doc_id` 引用；MCP 计数 +1 且模型接收端请求增量为 0。非成员 `reqA` 查询显示拒绝（HTTP 403）；异租户 `admB` 返回 `count=0` 且不泄露 DEV-42 摘要（不伪造成功）。
- **验证权限**：`xiaozhou`（普通成员）作为操作人执行移除被服务端拒绝（HTTP 403，页面显示“服务端拒绝移除”）；切换为 `appr1`（管理员）独立登录态执行移除成功后，页面**不重新登录小周**，直接复用移除前同一枚未过期 JWT 经 MCP 查询，返回 403，同时同伴 `xiaolin` 查询仍正常。
- **JWT 与独立登录态**：所有角色均真实调用 `/api/role/login`，token 只存于 IIFE 闭包 `Map`。浏览器实测 `localStorage.length=0`、`sessionStorage.length=0`、DOM `outerHTML` 中 JWT 正则匹配数为 `0`，全程 `pageerror` 数为 0。

## 5. D15 无 Ollama 串联回归与 T12 停后端验收

- **双链路独立记录**：`independent_path_evidence` 中分别记录：
  - `memory_query_via_mcp`：浏览器→MCP 端点，MCP 成功计数 `0→1`，模型接收端增量 `0`；
  - `model_request_via_gateway`：受控请求经 `/api/v1/gateway/chat/completions` 到达本地测试接收端，接收端计数 `0→1`，`secret_absent=true`（上游为非 LLM 本地测试接收端，`model_used=false`）。
- **T12 停后端实测**：在页面已有成功结果的情况下直接 `taskkill` 终止 Go 后端进程：
  - 页面 3.5 秒轮询 `/health` 失败后，`srvPill` 变为 `后端不可用（未接通）`；
  - 三幕所有 `data-state="pass"` 成功徽章被清空（实测残留数 **0**），全部标记 `data-state="unavailable"`（服务不可用）并显示明确不可用文案，顶部两条链路状态也变为“后端未接通”，**绝不切换成功样例**；
  - 页面主动提供“拒绝 / 超时（AbortController 8s 超时）/ 未接通”三类错误展示分支，失败时先清空旧成功文本；
  - 服务日志断言不含任何 JWT、测试密钥或私有标记。
  - 截图证据：`docs/governance/evidence/project-handoff-backend-stopped.png`（与正常态 `project-handoff-act2-1366x768.png` 对照）。

## 6. 回归测试汇总与既有基线

本次实际执行命令与结果：
```bash
# Go 单元/集成测试与 HTTP 标签编译
CGO_ENABLED=0 go test ./internal/api ./internal/memoryproject -count=1        # PASS
CGO_ENABLED=0 go test -tags http ./internal/api -count=1                     # PASS
CGO_ENABLED=0 go build -tags http -o <临时目录>/yian-server.exe ./cmd/server   # PASS

# Node 适配器与守卫测试
node --test cursor-integration/test/project_memory_mcp_client.test.js cursor-integration/test/file_guard.test.js  # 11/11 PASS

# Python 单测与页面契约测试（本机 Python 3.10 带 python310._pth，脚本内已显式处理 sys.path）
python experiments/governance/test_dev42_mcp_fix.py -v            # 4/4 PASS
python experiments/governance/test_project_handoff_page.py -v     # 4/4 PASS
# 另有 test_coding_runner / test_agent_review_gate 合并运行：共 18 项 OK
# scripts/ 下 test_*handoff*.py 与 test_project_memory_showcase.py 合并运行：11/11 PASS

# 实机 E2E（自建临时二进制与不可达 OLLAMA_HOST=127.0.0.1:9）
python experiments/governance/dev42_mcp_fix_e2e.py                # 7/7 PASS
python experiments/governance/project_memory_d10_e2e.py           # 14/14 PASS（本轮开头复测）
python experiments/governance/project_handoff_d14_d15_e2e.py      # 9/9 PASS

# 发布范围守卫与全量基线对比
python experiments/scripts/release_guard.py                       # Release guard passed
# 在 experiments/scripts 下 python -m unittest discover -s . -t . -p "test_*.py"
# 结果：Ran 284 tests — 与基线完全一致的 2 failures + 2 errors，0 新增失败
```

既有 4 项基线失败（非本次引入，未通过修改口径或伪造页面去“修绿”）：
- `ERROR: setUpClass (test_competition_portal.CompetitionPortalContractTests)`（缺 `web/competition_portal.html`）；
- `ERROR: test_all_public_role_and_competition_entries_load_the_shared_theme ... (page='competition_portal.html')`；
- `FAIL: test_documents_describe_the_auditable_runtime_contract`（手册文案漂移）；
- `FAIL: test_documents_keep_agent_and_fixture_safety_boundaries`（手册文案漂移）。

## 7. 覆盖边界与后续可选工作（第 4 周及以后）

- 本轮已分别用“确定性补丁规则（`model_used=false`）”和“CodeBuddy 全新会话模型子智能体自主诊断与编辑（`model_used=true`）”两种执行者跑通“受控 MCP 检索 → 干净目录代码修复 → 同一集成测试由失败转通过”，两种执行者都经真实 MCP 端点检索且通过服务端计数核验。**后续更新**：第 4 周续作已在 VS Code 扩展安装目录找到真实 `codex.exe` CLI，用 `codex_mcp_t11_e2e.py`（会话级 `-c` 配置项目记忆 MCP 与 `default_tools_approval_mode="auto"`）跑通 Codex CLI 干净目录 MCP 查询与自主代码修复（commit `5956c8d`，D18 复测亦通过，证据见 `docs/governance/evidence/d18/codex_t11_live.json`）。该结论仅针对 Codex CLI 非交互模式与本机配置模型 `gpt-6.2-sol`；Codex 桌面应用 GUI 内 MCP 界面会话尚未单独录制。

## 后续轮次更新说明（D16–D20 已完成，2026-12-24）
- Codex CLI 实机验收已完成（见上条），“PATH 无 codex CLI”仅为 D11–D15 当轮检索范围结论。
- 90 秒比赛演示视频、完整故障/备用回放视频与三种投屏分辨率复验已完成，见 `docs/governance/d20-one-page-tech-note.md`（`demo-90s-1366x768.webm` 容器实测 91.64s，`fallback-full-three-acts-1366x768.webm` 容器实测 145.4s）。D19 真人可理解性测试仍需 3 名未参与开发的真人执行，当前如实标记为未执行。
- 页面人工启动方式（复用现有演示脚本，不覆盖运行中旧二进制）：
  `python scripts/start_governance_showcase.py --port <空闲端口> --bin <新编译临时二进制路径> --no-browser --no-export`
  随后访问 `http://127.0.0.1:<端口>/web/project_handoff.html`；若后端要用空数据起步，第二幕会如实显示 `count=0`，可通过小林 ingest → Web 提案 → Web 审核或预置接口准备数据。第三幕移除小周是真实写库操作，演示后如需继续用小周查询，可由 `appr1` 调 `POST /api/v1/project-memory/members` 重新启用成员。
- 计划中的 90 秒视频、故障备用录屏、证据页与第 4 周（D16–D20）路演打磨不在本轮 D11–D15 范围内，尚未制作。
