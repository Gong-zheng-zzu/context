# 前端 API 依赖审计与前后端契约清单

> 审计对象：`web/**`（静态前端，36 个页面 + 8 个公共 JS）、`cursor-integration/**`（Cursor/VS Code 扩展与配置页）
> 对照后端：`cmd/server`（`-tags http`，默认 8088）、`cmd/feature-api`（8089）、MCP（stdio / Streamable HTTP）
> 审计方式：静态检索 + 逐文件人工核对，所有结论均附 `文件:行号` 证据；**本轮不修改任何源码**
> 生成时间：2026-10-24

---

## 0. 摘要

| 指标 | 数值 | 说明 |
|---|---|---|
| 前端真实调用点 | **95** | web 74 + cursor-integration 21（已剔除 `out/` 编译副本 8 处重复） |
| 归一化唯一接口 | **49** | web 37 + cursor 11 + 第三方 2（同一路径不同服务分开计） |
| 完全对齐 | **24** | 路径、方法、参数、返回、鉴权全部一致 |
| 参数/返回偏差 | **5** | 字段缺失或命名不一致，前端有降级逻辑，不阻断 |
| 鉴权不一致 | **6** | 前端未带 JWT 或浏览器无法带 JWT，后端会 401/403 |
| 后端缺失（前端为准） | **6** | `cursor-config-ui.html` 的 `/api/config*` 系列，仓库内无任何 Go 实现 |
| 非本仓库服务 | **8** | `feature-api` 6 条（8089）、可视化服务 2 条（5001） |
| 历史/备份页独有调用点 | **7** | 全部是主线接口的旧副本，无独有路径 |
| 后端未被前端调用的路由 | **49** | 详见 §7.2，仅作冗余候选，不判定为可删除 |

**结论**：主链路（登录 → 对话/护理 → 检索 → 因果 → 证据图谱 → 删除证明）前后端一致；风险集中在 **Cursor 扩展的本地通道（WS / register-session / users）** 与 **两个审计页面的鉴权**，另有一组配置页接口在后端完全缺失。

---

## 1. 审计方法与判定规则

### 1.1 提取方式

- 前端原语：`fetch`、`axios`、`XMLHttpRequest`、`WebSocket`、`EventSource`、`navigator.sendBeacon`、`<form action>`、MCP JSON-RPC。
  - 实测：`web/**` 只有 `fetch` 一种原语（`XMLHttpRequest`/`WebSocket`/`EventSource`/`sendBeacon`/`$.ajax` 命中数均为 0）；`cursor-integration/**` 另有 `WebSocket` 与 MCP `POST /mcp`。
- 动态路径归一化：模板字符串、`encodeURIComponent()`、字符串拼接统一还原为 `:param`；
  无法静态确定的（如依赖运行时配置目录）标注为“动态-需人工确认”。
- 后端路由：从入口函数 + 所有 `Register*Routes` + `group.GET/POST/...` 穷举，并区分是否真正被挂载。

### 1.2 判定规则

| 状态 | 含义 |
|---|---|
| ✅ 一致 | 路径、方法、请求参数、响应字段、鉴权方式全部匹配 |
| ⚠️ 偏差 | 请求/响应字段命名或存在性不一致，但有降级逻辑，功能不中断 |
| ⛔ 不一致 | 鉴权、方法或路径导致请求必然失败（401/403/404/405） |
| 🧩 后端缺失 | 前端已调用，但仓库内无对应路由（按“前端为准”列入待补清单） |
| 🚪 外部服务 | 由仓库外的独立服务提供（feature-api / 可视化服务） |
| 🗄 历史页 | 仅 `*_old`/`*_backup`/`.bak` 页面使用，只标注不清理 |

### 1.3 服务拓扑

| 服务 | 地址 | 启动方式 | 鉴权基线 |
|---|---|---|---|
| 主服务 | `:8088`（`HTTP_SERVER_PORT`/`PORT`） | `go run -tags http ./cmd/server` | `/health`、`/api/auth/login`、`/api/role/login`、`/mcp`、静态资源公开；其余 `/api/**`、`/mcp/tools/**`、`/ws*` 均需 JWT |
| 特性验证服务 | `:8089`（硬编码） | `go run ./cmd/feature-api` | 全部无鉴权、无 CORS 中间件 |
| 可视化服务 | `:5001`（第三方） | 不在本仓库 | 无鉴权 |
| MCP stdio | 无端口 | `go run -tags stdio ./cmd/server` | 进程级信任 |
| WebSocket 专用入口 | `:8081`（`WEBSOCKET_SERVER_PORT`） | `go run -tags websocket ./cmd/server` | 仅 WS + MCP，无业务 REST |

---

## 2. 鉴权与配置基线（逐项核对）

### 2.1 前端 API Base 解析链

`web/js/config.js:8-40`，优先级从高到低：

1. `?api=<url>` 查询参数（`config.js:11`）
2. `window.__CONTEXT_KEEPER_API_BASE__`（`config.js:15`）
3. `<meta name="context-keeper-api">`（`config.js:12-14`）
4. 端口映射：当前端口 ∈ `{3000,5173,5500,8000,8080,8090,8099,8889}` → `hostname:8088`（`config.js:35-36`）
5. 否则同源 `location.origin`（`config.js:37`）
6. 非 http(s) 环境兜底 `http://localhost:8088`（`config.js:9,39`）

**核对结论**：

- ✅ 与后端 CORS 白名单（`main_http.go:86-103`）中的开发端口一致。
- ⚠️ `8089` 不在端口映射集合内。`feature-playground.html` 若从 8088 打开（`main_http.go:568` 暴露 `/web`），同源指向 8088，6 条 `/api/security/filter` 等接口会 404。**正确入口是 8089**（`cmd/feature-api/main.go:103` 同样暴露 `/web`）。
- ⚠️ 多个调用方绕过 `CONFIG` 硬编码地址：
  - `cursor-integration/cursor-vscode-extension.js:1673,1682`（`http://localhost:8088/api/users`，`?api=` 无效）
  - `cursor-integration/cursor-vscode-extension.js:212,410,512,570,983`、`mcp-client.js:20`、`cursor_mcp_config.json:4,26-28,56,69`
  - `web/js/chat-common.js:1595`、`web/test_simple.html:20`（`http://localhost:5001`）
  - `web/tech_dashboard_old.html:855`（`location.origin`，历史页）

### 2.2 鉴权方式

| 项目 | 事实 | 证据 |
|---|---|---|
| Token 传递 | 仅 `Authorization: Bearer <token>`，**不支持 query/cookie** | `internal/middleware/jwt_auth.go:120-141` |
| Token 存储（web） | `sessionStorage.jwt_token`（chat 系）与 `sessionStorage.auth_token`（控制台/审计/图谱系）两套键并存 | `chat-common.js:21`、`blackbox`：`web/黑匣子.html:39` |
| Token 存储（扩展） | 内存变量 `token` / 平台配置 `config.auth.token`，无持久化键 | `cursor-vscode-extension.js:790` 等 |
| Claims | `user_id`、`tenant_id`、`workspace_id`、`role`；`exp` 24h | `jwt_auth.go:28-34,53` |
| 角色校验 | `/api/sessions`、审计验证、模型遗忘、因果复核、用户管理另有角色限制 | 见各接口行 |
| 限流 | 令牌桶，按 `ClientIP`，默认 60/min、burst 100；`/ws*`、`/management/*`、`/api/users*`、`DELETE /api/sessions/:id`、`/mcp`、批处理接口**不限流** | `rate_limit.go:113-141`、`main_http.go:393-394` |
| 公共路由 | `/health`、`/api/auth/login`、`/api/role/login`、`/mcp`、`/mcp/capabilities`、静态 `/`、`/web/*` | `main_http.go:380-389,568-569`、`streamable_http.go:555-558` |
| CORS | 主服务白名单 + `AllowCredentials: true`；`/mcp` handler 逐请求写 `Access-Control-Allow-Origin: *`（与 credentials 冲突）；WS 入口 `AllowAllOrigins` 且升级不校验 Origin | `main_http.go:77-113`、`streamable_http.go:58-60`、`main_websocket.go:71-78`、`websocket_handler.go:16-21` |
| Trace | 读取 `X-Trace-ID`（正则 `^[A-Za-z0-9_-]{8,64}$`），否则生成 16 位 hex，回写响应头 | `internal/utils/traceid.go:154-177` |

### 2.3 统一响应包装

| 包装 | 结构 | 使用范围 |
|---|---|---|
| `APIResponse` | `{success, data, error}` | auth、chat、files、health、nursing、agent、security-evaluation、evidence-summary |
| competition | `{success, trace_id, stage, status, error}` 或 `{... , data}` | multimodal、memory、evidence 能力、audit、model-unlearning、security-ablation |
| 轻量 `gin.H` | `{status:"success"/"error", message, ...}` | MCP 工具、WS、management、tech_dashboard（`{success,data}`） |
| JSON-RPC | `{jsonrpc:"2.0", id, result?, error?}` | `/mcp`、`/api/mcp/tools/list`、`/api/mcp/tools/call` |

状态码：`400` 参数、`401` 未认证、`403` 角色/归属、`404` 不存在、`429` 限流、`500` 内部、`501` 删除证明 PDF、`503` 依赖未就绪（模型/安全服务/审计链）。

---

## 3. 接口主表

> 列说明：**参数** 仅列前端实际发送的字段；**响应** 仅列前端实际读取的字段；**鉴权/限流** 中 `JWT` 表示必须 `Authorization: Bearer`；**后端位置** 为 handler 与挂载点。

### 3.1 基础与健康

| # | 方法 | 路径 | 前端调用点 | 参数 | 响应（前端读取） | 鉴权/限流 | 后端位置 | 状态 |
|---|---|---|---|---|---|---|---|---|
| 1 | GET | `/health` | `web/index.html:807`；`web/index-cyber.html:531`；`web/governance_verification.html:49`；`web/competition_console.html:858`；`cursor-integration/mcp-client.js:856`；`vscode-extension/src/context-keeper-extension.ts:548` | 无（控制台带 `X-Trace-ID`，`cache:no-store`） | `response.ok` / `status` | public | `main_http.go:380` → `handlers.go:242` | ✅ 一致 |

### 3.2 认证 / 角色 / 用户

| # | 方法 | 路径 | 前端调用点 | 参数 | 响应（前端读取） | 鉴权/限流 | 后端位置 | 状态 |
|---|---|---|---|---|---|---|---|---|
| 2 | POST | `/api/auth/login` | `web/js/chat-common.js:224,1422,1492`；`competition_console.html:885`；`competition_portal.html:104`；`multimodal_demo.html:945`；`demo/安防演示.html:22`；`multimodal_demo_backup.html:591`（历史） | body `{user_id, password, workspace_id}` | `data.token`、`success`、`error` | public | `main_http.go:387` → `auth_handlers.go:24` | ✅ 一致（密码来自 `DEMO_PASSWORD`/页面输入） |
| 3 | POST | `/api/role/login` | `web/js/auth-security-override.js:104`；`competition_portal.html:104` | body `{user_id, password, role, workspace_id}` | `data.token`、`data.role`、`data.role_name` | public | `main_http.go:388` → `role_handlers.go:88` | ✅ 一致 |
| 4 | POST | `/api/users` | `cursor-integration/cursor-vscode-extension.js:1673` | body `{userId, firstUsed, lastActive, deviceInfo, metadata}` | `success`、`error`（409 视为已存在） | **JWT + doctor/admin**，不限流 | `handlers.go:2873` → `HandleCreateUser:2888` | ⛔ 不一致：扩展**未带 Authorization**，且地址硬编码 `localhost:8088` → 401 |
| 5 | PUT | `/api/users/:userId` | `cursor-integration/cursor-vscode-extension.js:1682` | path `userId`；body 同上 | `success`、`error` | **JWT + doctor/admin** | `handlers.go:2874` → `HandleUpdateUser:3006` | ⛔ 不一致：同上 → 401 |

### 3.3 会话 / 对话 / 文件 / 护理

| # | 方法 | 路径 | 前端调用点 | 参数 | 响应（前端读取） | 鉴权/限流 | 后端位置 | 状态 |
|---|---|---|---|---|---|---|---|---|
| 6 | POST | `/api/chat` | `web/js/chat-common.js:490` | body `{user_id, session_id, message, history[≤10], files[], agent_mode}`；头 `Authorization` | `data.data.session_id`、`message`、`user_message`、`sensitive_infos`、`security_warnings`、`memory_write_applied`、`agent_execution` | JWT+限流 | `main_http.go:404` → `chat_handlers.go:372` | ✅ 一致（`user_id` 被 JWT 覆盖） |
| 7 | POST | `/api/files/upload` | `web/js/chat-common.js:1102` | `multipart/form-data` 字段 `file`（≤10MB） | 上传回执（401 时清空登录态） | JWT+限流 | `main_http.go:408` → `file_handlers.go:84` → `secure_file_handlers.go:40` | ✅ 一致 |
| 8 | POST | `/api/v1/nursing/records` | `web/js/chat-common.js:630` | body `{session_id, content, category}` | `data.data.record_id`、`category`、`created_at`、`security_execution` | JWT+限流 | `main_http.go:415` → `health_handlers.go:159` | ✅ 一致 |
| 9 | DELETE | `/api/sessions/:sessionId` | `competition_console.html:895`；`competition_portal.html:108`；`web/deletion_proof.html:695` | path `sessionId`；query `dry_run`（必填，仅接受 true/false） | `complete`、`result{verification_id,stores[],scope_sha256,evidence_sha256,dry_run}` | JWT（不限流，owner 校验） | `session_deletion_handlers.go:104-123`；挂载 `handlers.go:2855,160-162` | ✅ 一致（页面需已有 token） |
| 10 | GET | `/api/dashboard` | `competition_portal.html:105` | 无（身份取自 JWT） | `role`、`role_name`、`user_id`、`elders`、`statistics` | JWT+限流 | `main_http.go:445` → `role_handlers.go` | ✅ 一致 |

### 3.4 检索 / 记忆

| # | 方法 | 路径 | 前端调用点 | 参数 | 响应（前端读取） | 鉴权/限流 | 后端位置 | 状态 |
|---|---|---|---|---|---|---|---|---|
| 11 | POST | `/api/mcp/tools/retrieve_context` | `competition_console.html:874`；`web/js/caregiver-trusted-workflow.js:118` | body `{sessionId, query, maxResults, contextsOnly, evaluationRetrievalOnly}`；头 `Authorization`、`X-Trace-ID` | `contexts[]`、`retrieval_metadata` | JWT+限流 | `main_http.go:487` → `handlers.go:567` | ✅ 一致（`contextsOnly=true` 时仅返回两字段） |
| 12 | POST | `/api/v1/memory/ingest` | `competition_console.html:893` | body `{session_id, agent_id, doc_id, source_type, content, persist}` | `decision`（缺失时读 `envelope.security_decision`）、`stored`、`trace_id` | JWT+限流 | `main_http.go:454` → `memory_security_handlers.go:209` | ✅ 一致（有字段回退） |

### 3.5 安全评测

| # | 方法 | 路径 | 前端调用点 | 参数 | 响应（前端读取） | 鉴权/限流 | 后端位置 | 状态 |
|---|---|---|---|---|---|---|---|---|
| 13 | POST | `/api/v1/security/ablation` | `competition_console.html:886` | body `{message, sample_id:"synthetic_<ts>", synthetic:true}` | `data.profiles[]{profile,decision,confidence,layers,early_stop_reason,latency_ms}`、`pipeline_version`、`trace_id` | JWT+限流+**评测用户**（`EVAL_USER_ID`，默认 `eval_user_001`） | `main_http.go:434` → `security_evaluation_handlers.go:278` | ✅ 一致（`go-at` 结构 `security_profile_evaluation.go:32-45`） |
| 14 | POST | `/api/v1/security/evaluate-input` | `web/demo/安防演示.html:26` | body `{input, session_id, sample_id, attack_type, name}` | `data.decision`、`stage`、`generation_skipped`、`security_warning_count` | JWT+限流 | `main_http.go:433` → `security_evaluation_handlers.go:95` | ⚠️ 偏差：响应无 `security_warning_count`（实际为 `warnings[]`/`threats[]`），页面恒显示 0 |

### 3.6 因果推理

| # | 方法 | 路径 | 前端调用点 | 参数 | 响应（前端读取） | 鉴权/限流 | 后端位置 | 状态 |
|---|---|---|---|---|---|---|---|---|
| 15 | POST | `/api/v1/causal/extract` | `competition_console.html:888`；`competition_portal.html:106`；`caregiver-trusted-workflow.js:81`；`web/pccm.html:45` | body `{text, persist, use_rules, use_pmi, use_llm, min_confidence}` | `relations[]`、`quality`、`execution`、`graph_persisted`、`persistence`、`calibration_version`、`count`、`security_execution` | JWT+限流 | `causal_reasoning_handlers.go:592`（`registerAdvancedRoutes` → `main_http.go:625`） | ✅ 一致 |
| 16 | POST | `/api/v1/causal/reviews` | `competition_console.html:891` | body `{record_id, session_id, source_text, synthetic, dataset_version, rule_version, model_version, predicted, corrected, issues[]}` | `review.status`、`review.review_id`、`training_applied` | JWT+限流+**evaluator/admin/security_auditor/evaluation/doctor 或 `EVAL_USER_ID`**；会话必须是 `EVAL_SESSION_ID` | `causal_reasoning_handlers.go:598` → `causal_review_handlers.go:110` | ✅ 一致（控制台以 `eval_user_001` + `eval_retrieval_test` 通过） |

### 3.7 证据生命周期与图谱

| # | 方法 | 路径 | 前端调用点 | 参数 | 响应（前端读取） | 鉴权/限流 | 后端位置 | 状态 |
|---|---|---|---|---|---|---|---|---|
| 17 | GET | `/api/v1/evidence/summary` | `competition_console.html:864` | 无 | `data.report_eligible`、`evidence_level`、`manifest_status`、`trace_id` | JWT+限流 | `main_http.go:457` → `evidence_summary_handlers.go:116` | ✅ 一致（前端确实用 GET） |
| 18 | POST | `/api/v1/evidence/episodes` | `competition_console.html:905` | body `{id, source:"text", content, timestamp}` | `data.content_sha256`（缺失即报错） | JWT+限流 | `competition_capability_handlers.go:25,129`（挂载 `main_http.go:453`） | ✅ 一致（201 Created） |
| 19 | POST | `/api/v1/evidence/entities` | `competition_console.html:906` | body `{id, name, kind, episodes[], confidence}` | `data.owner_id`（仅在存在时校验） | JWT+限流 | `competition_capability_handlers.go:26,161` | ⚠️ 偏差：响应只有 `entity_id/kind/episode_count`，无 `owner_id`，前端归属校验不生效 |
| 20 | POST | `/api/v1/evidence/edges` | `competition_console.html:907` | body `{id, source, target, relation, weight, episodes[], confidence}` | `data.owner_id`（同上） | JWT+限流 | `competition_capability_handlers.go:27,186` | ⚠️ 偏差：同上，无 `owner_id` |
| 21 | GET | `/api/v1/evidence/communities` | `competition_console.html:908` | 无 | `data.communities[]`（必须为数组） | JWT+限流 | `competition_capability_handlers.go:28,212` | ✅ 一致（无数据时返回空数组） |
| 22 | GET | `/api/v1/evidence/graph` | `web/memory_graph.html:303`；`web/三维协同记忆图.html:89`；`web/js/ppt-runtime-status.js:176` | 无；头 `Authorization`、`X-Trace-ID` | `body.trace_id`、`data.graph{episodes,entities,edges,communities}`、`data.implementation/source_status/owner_scope/counts` | JWT+限流 | `competition_capability_handlers.go:29,48` | ✅ 一致（无 token 时前端走 FIXTURE） |
| 23 | GET | `/api/v1/lifecycle/status` | `competition_console.html:909`；`web/js/ppt-runtime-status.js:169` | 无 | `data.implementation === "in_process_evidence_lifecycle"`、`data.status` | JWT+限流 | `competition_capability_handlers.go:31,266` | ✅ 一致 |
| 24 | POST | `/api/v1/retrieval/risk-rerank` | `competition_console.html:911` | body `{evaluated_evidence:true, candidate_origin:"owner_scoped_evidence", candidates:[{id}]}` | `data.status`、`not_rrf_substitute`、`rrf_invoked` | JWT+限流 | `competition_capability_handlers.go:30,236` | ✅ 一致（排序结果字段名为 `ranked_candidates`，前端未消费） |

### 3.8 审计

| # | 方法 | 路径 | 前端调用点 | 参数 | 响应（前端读取） | 鉴权/限流 | 后端位置 | 状态 |
|---|---|---|---|---|---|---|---|---|
| 25 | GET | `/api/v1/audit/traces/:traceId` | `web/黑匣子.html:45`；`web/competition-audit.html:555`；`web/js/ppt-runtime-status.js:197` | path `trace_id`（需匹配 `^[A-Za-z0-9_-]{1,64}$` 类正则） | `data.trace_id`、`stage`、`status`、`audit_event_hash/event_hash`、`evidence.stages[]` | JWT+限流+owner | `trace_evidence.go:100,127`（挂载 `main_http.go:456`） | ⛔ `competition-audit.html:555` **未带 Authorization** → 401；黑匣子/ppt 正常 |
| 26 | GET | `/api/v1/audit/verify` | `web/黑匣子.html:46`；`web/competition-audit.html:516` | 无 | 整体 JSON（`status:"verified"`、`implementation`） | JWT+限流+**evaluator/admin/security_auditor** | `trace_evidence.go:101,107` | ⛔ `competition-audit.html:516` 未带 token → 401；即使带 token，非上述角色 → 403 |

### 3.9 多模态

| # | 方法 | 路径 | 前端调用点 | 参数 | 响应（前端读取） | 鉴权/限流 | 后端位置 | 状态 |
|---|---|---|---|---|---|---|---|---|
| 27 | POST | `/api/v1/multimodal/image/deidentify` | `competition_console.html:913`；`caregiver-trusted-workflow.js:157`；`web/multimodal_demo.html:665`；`web/js/ppt-runtime-status.js:108`；`multimodal_demo_backup.html:668`（历史） | `multipart/form-data` 字段 `image`（JPEG/PNG，≤5MiB，≤4096×4096）；可选 `persist`、`session_id` | `original_returned`、`persisted`、`execution_mode`、`deidentified_image`（`data:image/png;base64,`）、`applied_regions`、`regions[]`、`trace_id` | JWT+限流 | `multimodal_handlers.go:70,80`（挂载 `main_http.go:455`） | ✅ 参数匹配（后端显式要求 multipart，`readMultimodalImageUpload:390`）；⚠️ `multimodal_demo.html` 使用占位 token → 401 |
| 28 | POST | `/api/v1/multimodal/audio/privacy-analysis` | 同上 | body `{encoding:"pcm_s16le", sample_rate:16000, pcm_base64}`（≤512KiB、≤5s、8k–48kHz） | `feature_summary`、`transform`、`persisted`、`raw_pcm_returned`、`trace_id` | JWT+限流 | `multimodal_handlers.go:72,217` | ✅ 一致 |

### 3.10 受控 Agent

| # | 方法 | 路径 | 前端调用点 | 参数 | 响应（前端读取） | 鉴权/限流 | 后端位置 | 状态 |
|---|---|---|---|---|---|---|---|---|
| 29 | POST | `/api/v1/agent/execute` | `competition_console.html:887`；`competition_portal.html:107`；`caregiver-trusted-workflow.js:208` | body `{session_id, query}` | `data.answer`、`execution.steps[].capability/status`、`execution.tool_calls`、`write_applied`、`execution_mode`、`source_evidence{url,content_sha256,retrieved_at,status}`、`trace_id` | JWT+限流 | `main_http.go:420` → `controlled_agent_handlers.go:42` | ✅ 一致（只读工具白名单） |

### 3.11 监控面板

| # | 方法 | 路径 | 前端调用点 | 参数 | 响应（前端读取） | 鉴权/限流 | 后端位置 | 状态 |
|---|---|---|---|---|---|---|---|---|
| 30 | GET | `/api/v1/tech_dashboard/metrics/pccm_realtime` | `web/tech_dashboard.html:709`；`tech_dashboard_old.html:889`（历史） | 无 | `result.success`、`result.data{time_dim,semantic_dim,relation_dim,rrf_fusion}` | JWT+限流 | `tech_dashboard_handlers.go:28,63`（挂载 `main_http.go:476`） | ⚠️ 一致但数据为**硬编码模拟值**；页面在无 token（空 `Bearer `）时 401 并静默降级为本地模拟值 → 掩盖故障 |
| 31 | GET | `/api/v1/tech_dashboard/metrics/threats/summary` | `web/tech_dashboard.html:780`；`tech_dashboard_old.html:939`（历史） | query `timeRange=1h`（页面硬编码） | `data.intercept_rate`、`trojan_hippo` 等 | JWT+限流 | `tech_dashboard_handlers.go:31,98` | ⚠️ 同上（模拟数据 + 静默降级） |

### 3.12 MCP 与 WebSocket（Cursor 扩展）

| # | 方法 | 路径 | 前端调用点 | 参数 | 响应（前端读取） | 鉴权/限流 | 后端位置 | 状态 |
|---|---|---|---|---|---|---|---|---|
| 32 | POST | `/mcp` | `cursor-vscode-extension.js:593`；`mcp-client.js:197`；`vscode-extension/src/extension.ts:223,261,286,308,330,351` | JSON-RPC `{jsonrpc:"2.0", id, method:"tools/call", params:{name, arguments}}`；工具名见 §3.12.1 | `result.content[0].text`（内含 `sessionId` 等）、`result.error` | **public**（无 JWT/限流） | `streamable_http.go:555,52`（挂载 `main_http.go:518`、`main_websocket.go:122`） | ✅ 一致（MCP 工具调用均走此端点） |
| 33 | GET | `/ws` | `cursor-vscode-extension.js:423`；`vscode-extension/src/context-keeper-extension.ts:146` | query `userId`、`workspace`（扩展未带 token） | WS 消息（心跳/会话） | **JWT（路由级）** | `handlers.go:2531` → `websocket_handler.go:24`；挂载 `main_http.go:481` | ⛔ 不一致：浏览器/扩展 WebSocket API 无法设置 `Authorization`，后端仅接受 Header → 升级被 401 拒绝；vscode 版还缺 `workspace` 参数 |
| 34 | POST | `/api/ws/register-session` | `cursor-vscode-extension.js:520` | body `{sessionId, connectionId}` | `result.connectionId` | **JWT（路由级）** | `handlers.go:2540` → `websocket_handler.go:157` | ⛔ 不一致：扩展未带 Authorization → 401 |

#### 3.12.1 MCP 工具与后端分派

| 工具名 | 调用方 | 后端分派 | 参数 |
|---|---|---|---|
| `session_management` | extension | `dispatchToolCallWithContext`（`handlers.go:1212`） | `{action, userId, workspaceRoot, metadata}` |
| `memorize_context` | extension | 同上 | `{sessionId, content, priority, metadata}` |
| `associate_file` | extension | 同上 | `{sessionId, filePath}` |
| `record_edit` | extension | 同上 | `{sessionId, filePath, diff}` |
| `programming_context` | extension | 同上 | `{sessionId, query}` |
| `retrieve_context` | extension | 同上 | `{sessionId, query}` |
| `store_conversation` / `retrieve_memory` / `retrieve_todos` / `user_init_dialog` | `cursor_mcp_config.json` 声明，MCP 客户端按需调用 | 同上（stdio/HTTP 共用分派表） | 见 `main.go:516-688` |

### 3.13 Cursor 扩展配置页（后端缺失）

> 这些接口由 `cursor-config-ui.html` 以**同源相对路径**调用，用于读写扩展本地配置。仓库内 Go 服务、Node 脚本均无实现（全仓检索 `config/schema`、`test-connection`、`data/clear` 仅命中该 HTML 与 `scripts/auto_verify.sh` 的无关字符串）。

| # | 方法 | 路径 | 前端调用点 | 参数 | 响应（前端读取） | 鉴权 | 后端位置 | 状态 |
|---|---|---|---|---|---|---|---|---|
| 35 | GET | `/api/config/schema` | `cursor-config-ui.html:623` | 无 | `configSchema{section.fields{default}}` | 无 | **无实现** | 🧩 后端缺失 |
| 36 | GET | `/api/config` | `cursor-config-ui.html:643` | 无 | `configData`（完整配置树） | 无 | **无实现** | 🧩 后端缺失 |
| 37 | POST | `/api/config` | `cursor-config-ui.html:903` | body 完整配置 JSON | `response.ok` | 无 | **无实现** | 🧩 后端缺失 |
| 38 | POST | `/api/config/reset` | `cursor-config-ui.html:929` | 无 | `response.ok` | 无 | **无实现** | 🧩 后端缺失 |
| 39 | POST | `/api/test-connection` | `cursor-config-ui.html:863` | body `collectFormData()`（配置树） | `result.success`、`result.message` | 无 | **无实现** | 🧩 后端缺失 |
| 40 | POST | `/api/data/clear` | `cursor-config-ui.html:953` | 无 | `response.ok` | 无 | **无实现** | 🧩 后端缺失 |

> 另：`cursor-config-ui.html:1063` 的 `fetch('file://' + configPath)` 为本地文件读取，**不是后端 API**，不计入契约。

### 3.14 特性验证服务（8089，独立进程）

| # | 方法 | 路径 | 前端调用点 | 参数 | 响应（前端读取） | 鉴权 | 后端位置 | 状态 |
|---|---|---|---|---|---|---|---|---|
| 41 | POST | `/api/security/filter` | `web/feature-playground.html:644` | body `{text}` | `original`、`filtered`、`totalMatches`、`blocked`、`layers[]` | 无 | `cmd/feature-api/main.go:110,129` | 🚪 外部服务（须从 8089 打开页面） |
| 42 | POST | `/api/vision/deidentify` | `feature-playground.html:682` | 无（服务端生成演示图） | `original`、`deidentified`、`regions[]`、`methods[]` | 无 | `main.go:111,214` | 🚪 外部服务 |
| 43 | POST | `/api/audio/anonymize` | `feature-playground.html:704` | 无 | `before`、`after`、`reductionPercent` | 无 | `main.go:112,288` | 🚪 外部服务 |
| 44 | POST | `/api/tiered/memory` | `feature-playground.html:730` | body `{content}` | `id`、`message` | 无 | `main.go:113,325` | 🚪 外部服务 |
| 45 | GET | `/api/tiered/state` | `feature-playground.html:735` | 无 | `items[]`、`archiveDir` | 无 | `main.go:114,386` | 🚪 外部服务 |
| 46 | POST | `/api/tiered/cycle` | `feature-playground.html:751` | 无 | `transitions[]`、`count` | 无 | `main.go:115,354` | 🚪 外部服务 |

### 3.15 第三方 / 独立服务

| # | 方法 | 路径 | 前端调用点 | 参数 | 响应（前端读取） | 鉴权 | 后端位置 | 状态 |
|---|---|---|---|---|---|---|---|---|
| 47 | POST | `http://localhost:5001/generate` | `web/js/chat-common.js:1595` | body `{chart_type:"line", title, data_context}` | `chart_url`、`chart_path` | 无 | 不在本仓库 | 🚪 外部服务（硬编码，失败有提示） |
| 48 | GET | `http://localhost:5001/health` | `web/test_simple.html:20` | 无 | `response.ok` | 无 | 不在本仓库 | 🚪 外部服务（自测页） |

> 第 49 条为 `POST /api/role/login` 通过 `auth-security-override.js` 注入的 `window.quickLogin` 变体，与 #3 同端点，不重复计数。

---

## 4. 调用方矩阵

### 4.1 页面 × 接口

| 页面/模块 | 接口 | 备注 |
|---|---|---|
| `index.html` / `index-cyber.html` / `governance_verification.html` | `/health` | 首页探活；治理页另读 `web/data/experiment_evidence.json`（离线数据，非 API） |
| 4 个 chat 页 + `role_selection.html` | 经 `chat-common.js`：`/api/auth/login`、`/api/chat`、`/api/files/upload`、`/api/v1/nursing/records` | 页面自身 0 个 `fetch` |
| `competition_portal.html` | `/api/role/login`、`/api/dashboard`、`/api/v1/causal/extract`、`/api/v1/agent/execute`、`DELETE /api/sessions/:id` | 登录后通过 `postMessage` 把内存 token 交给控制台 |
| `competition_console.html` | 18 个调用点，见 §3.5–3.11 | token 仅存内存；`?mode=fixture` 完全阻断 |
| `competition-audit.html` | `/api/v1/audit/verify`、`/api/v1/audit/traces/:id` | **未带 Authorization** |
| `黑匣子.html` | `/api/v1/audit/traces/:id`、`/api/v1/audit/verify` | `sessionStorage.auth_token`，`offline_` 前缀视为空 |
| `deletion_proof.html` | `DELETE /api/sessions/:id?dry_run=` | 无登录入口，依赖已有 token |
| `memory_graph.html` / `三维协同记忆图.html` | `/api/v1/evidence/graph` | token 为空或占位符 → FIXTURE |
| `pccm.html` | `/api/v1/causal/extract` | token 来自 `sessionStorage.jwt_token` |
| `tech_dashboard.html` | `/api/v1/tech_dashboard/metrics/pccm_realtime`、`.../threats/summary` | 401 时静默降级到本地模拟值 |
| `feature-playground.html` | 8089 的 6 条特性接口 | 必须从 8089 打开 |
| `demo/安防演示.html` | `/api/auth/login`、`/api/v1/security/evaluate-input` | 内存 token |
| `multimodal_demo.html` | 登录 + 图像/音频多模态 | 伪造/占位 token，会 401 |
| `数据调度.html` / `隐私保护.html` | 经 `ppt-runtime-status.js`：`/api/v1/lifecycle/status`（+ 按需多模态） | fixture 模式不发请求 |
| `test_simple.html` | `http://localhost:5001/health` | 自测页 |
| `causal_reasoning_viz.html` / `causal_reasoning_viz_old.html` / `index_old_backup.html` | 无 API 调用 | 纯静态 |
| `cursor-config-ui.html` | 6 条 `/api/config*` | 后端缺失 |
| `cursor-vscode-extension.js` | `/api/users`、`/api/ws/register-session`、`/ws`、`/mcp` | 鉴权/硬编码问题集中地 |
| `mcp-client.js` | `/mcp`、`/health` | 无鉴权，符合公开端点设计 |
| `vscode-extension/src/*` | `/mcp`、`/ws`、`/health` | 与 cursor 版逻辑重复，`out/` 为编译副本 |

### 4.2 鉴权存储键分布

| 键 | 使用方 | 证据 |
|---|---|---|
| `sessionStorage.jwt_token` | `chat-common.js`、`pccm.html`、`role_selection` 系 | `chat-common.js:21`、`pccm.html:41` |
| `sessionStorage.auth_token` | 控制台页、审计页、图谱页、删除证明、`tech_dashboard.html` | `黑匣子.html:39`、`deletion_proof.html:598`、`tech_dashboard.html:676` |
| `window.JWT_TOKEN` | 图谱页、ppt 运行时、caregiver 工作流 | `memory_graph.html:303`、`ppt-runtime-status.js:23` |
| 内存变量 | `competition_console.html`、`competition_portal.html`、`multimodal_demo.html` | `competition_console.html:790` |
| 占位符 `eval_token_placeholder` | `multimodal_demo.html`、图谱页空态判断 | `multimodal_demo.html:658`、`memory_graph.html:303` |

---

## 5. 差异清单

### 5.1 ⛔ 必然失败（P0）

| ID | 接口 | 现象 | 证据 | 对齐建议 |
|---|---|---|---|---|
| P0-1 | `GET /ws` | 扩展发起 WS 升级未带 `Authorization`，后端路由级 JWT 拒绝（401，非 101） | 前端 `cursor-vscode-extension.js:423`、`context-keeper-extension.ts:146`；后端 `handlers.go:2531`、`jwt_auth.go:120-141` | 改后端：WS 升级支持 `?token=` 或子协议携带 token（浏览器无法设置 Header）；同时把 `CheckOrigin` 从恒 true 收紧 |
| P0-2 | `POST /api/ws/register-session` | 扩展未带 Authorization → 401 | 前端 `cursor-vscode-extension.js:520`；后端 `handlers.go:2540` | 改前端（补 token）或改为 optional JWT；不建议放开 |
| P0-3 | `POST /api/users`、`PUT /api/users/:userId` | 扩展无 token 且硬编码 `localhost:8088` → 401；即使有 token 也需 doctor/admin → 403 | 前端 `cursor-vscode-extension.js:1673,1682`；后端 `handlers.go:2873-2875`、`user_management_auth.go:14-33` | 改前端：改用 `CONFIG` 地址并登录后携带 token；或后端为扩展提供受限 service token |
| P0-4 | `GET /api/v1/audit/verify`、`GET /api/v1/audit/traces/:id` | `competition-audit.html` 未带 token → 401；且 verify 需 evaluator/admin/security_auditor → 非该角色 403 | 前端 `competition-audit.html:516,555`；后端 `trace_evidence.go:107-124` | 改前端：增加登录并带 Bearer（推荐）；后端最多放宽 trace 读取的 owner 校验，不应放开 verify |
| P0-5 | `/api/config/schema`、`GET/POST /api/config`、`/api/config/reset`、`/api/test-connection`、`/api/data/clear` | 仓库内无路由 → 404 | 前端 `cursor-config-ui.html:623,643,863,903,929,953`；全仓无 Go 实现 | 补实现（见 §6）：建议由扩展自带本地 HTTP 服务提供，而非主服务 |

### 5.2 ⚠️ 功能可用但存在风险（P1）

| ID | 问题 | 证据 | 建议 |
|---|---|---|---|
| P1-1 | `tech_dashboard.html` 无 token 时发送 `Authorization: Bearer `（空串），401 后静默用硬编码数值渲染，页面看起来“正常” | `tech_dashboard.html:676,709,748-767` | 前端：无 token 时显式显示“未认证”，不要静默 mock；后端指标目前本就是 mock（`tech_dashboard_handlers.go:64-77`），需在页面标注 |
| P1-2 | `multimodal_demo.html` 登录失败后写入伪造 JWT 与占位 token 并继续请求 | `multimodal_demo.html:589-601,658,954-968` | 演示页应在失败时阻断请求，明确标注“未认证演示” |
| P1-3 | `deletion_proof.html` 无登录/角色入口，仅读取 `sessionStorage.auth_token`，冷启动必然 401 | `deletion_proof.html:597-599,695` | 增加登录跳转或说明必须从门户进入 |
| P1-4 | `security/evaluate-input` 响应缺少 `security_warning_count`，页面恒显示 0 | 前端 `demo/安防演示.html:26`；后端 `security_evaluation_handlers.go:222-246` | 补字段或前端改读 `warnings.length` |
| P1-5 | `evidence/entities`、`evidence/edges` 响应不含 `owner_id`，前端归属校验为空操作 | 前端 `competition_console.html:906,907`；后端 `competition_capability_handlers.go:181-209` | 补 `owner_id`（服务端可信值），或前端改读 `counts.owner_scope` |
| P1-6 | `feature-playground.html` 从 8088 打开会 404（8089 不在 `staticPorts`） | `config.js:35-36`、`cmd/feature-api/main.go:103`、`main_http.go:568` | 文档化入口为 `http://<host>:8089/web/feature-playground.html`；或把 8089 加入 staticPorts 的反向映射说明 |

### 5.3 ℹ️ 提示（P2）

| ID | 问题 | 说明 |
|---|---|---|
| P2-1 | `/api/v1/retrieval/risk-rerank` 返回 `ranked_candidates`，前端只校验 `status/not_rrf_substitute/rrf_invoked` | 契约本身一致，仅提示字段命名统一 |
| P2-2 | `/api/v1/evidence/episodes` 返回 201，其余能力接口返回 200 | 前端 `request()` 只判断 `response.ok`，无影响 |
| P2-3 | `chat-common.js` 在 `Failed to fetch` 时自动切离线模式 | 后端宕机会静默降级，建议加可见提示（`chat-common.js:258`） |
| P2-4 | `JWT` 校验存在 `role == "demo"` 跳过签名验证的分支 | 安全问题，与前端契约无关，但影响全部鉴权结论（`jwt_auth.go:74-89`） |
| P2-5 | `/mcp` 逐请求写 `Access-Control-Allow-Origin: *` 且无鉴权 | 与主服务 `AllowCredentials=true` 冲突；浏览器端 MCP 调用需走主服务 CORS 或改为同源 |

---

## 6. 待补后端接口清单（按“前端为准”）

### 6.1 必须补齐（否则 `cursor-config-ui.html` 完全不可用）

| 方法 | 路径 | 请求 | 响应 | 建议实现位置 |
|---|---|---|---|---|
| GET | `/api/config/schema` | — | `{sections:[{name,fields:[{key,type,default,description}]}]}` | 推荐：`cursor-integration` 内置本地配置服务（Node/Go 单文件，仅监听 127.0.0.1）；不推荐挂在主服务 8088 |
| GET | `/api/config` | — | 当前配置 JSON（与扩展配置文件同构） | 同上 |
| POST | `/api/config` | 完整配置 JSON | `{success,message}` | 同上；落盘前校验 schema，避免写入非法字段 |
| POST | `/api/config/reset` | — | `{success,message}` | 同上；重置为默认值并备份原文件 |
| POST | `/api/test-connection` | 配置树 | `{success,message,latency_ms}` | 同上；实际探测 `serverURL/health` 与 MCP `initialize` |
| POST | `/api/data/clear` | — | `{success,message}` | 同上；仅清理扩展本地缓存，需二次确认 |

> 理由：这 6 个接口操作的是 **扩展本地配置文件**，与 Go 主服务的职责边界不符；当 `cursor-config-ui.html` 由扩展本地服务承载时，同源相对路径天然成立，也避免给主服务引入任意文件读写面。

### 6.2 建议后端放宽/改造（前端已按现有方式调用）

| 接口 | 现状 | 建议 |
|---|---|---|
| `GET /ws` | 仅 Header JWT | 支持 query `token`（校验后立即从日志/URL 中剔除）或 `Sec-WebSocket-Protocol` 携带 token；补齐 `workspace` 参数校验 |
| `POST /api/ws/register-session` | 强制 JWT | 改为 `OptionalJWTAuth` + 会话归属校验，或前端补 token |
| `POST/PUT /api/users` | doctor/admin | 为扩展引入独立 service token（scope 限定 `user:self`），避免给扩展发管理员 token |

---

## 7. 冗余与历史页标注

### 7.1 历史/备份页（仅标注，不删除）

| 文件 | 调用点 | 与主线关系 |
|---|---|---|
| `web/tech_dashboard_old.html` | `:889`、`:939` | 与 `tech_dashboard.html` 完全相同，且用 `location.origin` 忽略 `?api=` |
| `web/multimodal_demo_backup.html` | `:591`、`:668` | 与 `multimodal_demo.html` 相同，登录用相对路径 |
| `web/index-old-v1.html` / `index-latest-backup.html` / `index-backup-20261021-204557.html` | 各 `:529` | 仅 `fetch('/health')` |
| `web/index_v2.html` | `:543` | 仅 `<a href="/health">` 导航 |
| `web/index_old_backup.html`、`causal_reasoning_viz_old.html`、`causal_reasoning_viz.html` | 无 | 纯静态 |
| `web/index.html.bak` | 无 | 备份文件 |

**结论**：历史页独有接口 **0 条**，全部是主线接口副本，不影响契约面。

### 7.2 后端未被前端调用（冗余候选，**不等于可删除**）

| 模块 | 路由 | 判断依据 |
|---|---|---|
| 机器遗忘 | `DELETE /api/v1/unlearning/users/:user_id`、`GET /api/v1/unlearning/verify/:user_id`、`/config`、`/batch`、`/history/:user_id`、`DELETE /api/v1/users/:user_id/forget` | web/cursor 全仓无调用；删除流程改用 `DELETE /api/sessions/:id` |
| 模型遗忘 | `POST/GET /api/v1/model-unlearning/jobs*` | 无前端调用；且恒返回 503（设计如此） |
| 因果扩展 | `POST /api/v1/causal/infer`；`GET /api/v1/causal/chain`、`/stats`、`/causes/:entity`、`/effects/:entity`；`GET /api/v1/causal/reviews` | 仅用 `extract` 与 `reviews`（POST） |
| 技术面板扩展 | `/metrics/rrf_weights`、`/metrics/multimodal/stats`、`/deletion/:id/proof`、`/deletion/:id/proof/pdf` | 前端只用 2 个 metrics；`deletion_proof.html` 只调用 `DELETE /api/sessions` |
| 通用记忆 | `POST /api/v1/memory/retrieve` | 前端用 `/api/mcp/tools/retrieve_context` |
| 安全 | `POST /api/security/scan`、`/detect`、`/redact`；`GET /api/security/stats` | 前端用 `/api/v1/security/*` 与 8089 的 `/api/security/filter` |
| 健康档案 | `/api/health/record`、`/history`、`/summary`、`/report`；`/api/vital-signs*` | 无前端调用（仅护理记录接口在用） |
| 用户/会话管理 | `GET /api/sessions`、`GET /api/users/:userId/sessions`、`GET /management/*`、`GET /api/users/:userId` | 前端只用 `DELETE /api/sessions/:id` 与 `POST/PUT /api/users` |
| MCP REST 别名 | `/api/mcp/tools/{associate_file,record_edit,local_operation_callback,list,call,programming_context}`、`/mcp/tools/{create_context,read_context}` | web 只用 `retrieve_context`；扩展统一走 `/mcp` |
| 批处理 embedding | `/api/batch-embedding/*`（5 条） | 条件挂载，无前端调用 |
| 角色重复注册 | `RegisterRoleRoutes` 6 条未挂载；`CursorHandler.RegisterRoutes` 9 条未挂载 | **已定义但不可达**，属代码冗余（非接口冗余） |

> 冗余判断依据仅限 `web/**` 与 `cursor-integration/**`。脚本（`scripts/*.sh`）、外部集成与后续功能仍可能依赖这些路由，**不得据此直接删除**。

---

## 8. 配置核对清单（逐项）

| 配置项 | 当前值/行为 | 目标 | 状态 |
|---|---|---|---|
| 前端 API Base | `config.js` 六级解析链 | 与 CORS 白名单、8088 端口一致 | ✅ |
| `?api=` 覆盖 | 支持 `config.js:11` | 所有页面可通过 URL 切换后端 | ✅（硬编码文件除外，见下） |
| 绕过 CONFIG 的硬编码 | `cursor-vscode-extension.js:1673,1682`、`mcp-client.js:20`、`chat-common.js:1595` | 统一走配置/环境变量 | ⚠️ |
| JWT 传递 | 仅 `Authorization: Bearer` | WS 与扩展场景需额外通道 | ⛔ |
| JWT 存储键 | `jwt_token` 与 `auth_token` 两套 | 统一为单键或提供读取兼容层 | ⚠️（功能未受影响） |
| CORS origin | `ALLOWED_ORIGINS` 或开发白名单 | 覆盖 8089/预览端口 | ✅ |
| CORS credentials | 主服务 `true`；`/mcp` 覆盖为 `*` | 去掉 `/mcp` 的 `*` 或关闭 credentials | ⚠️ |
| 限流 | 60/min、burst 100（按 IP） | 控制台批量删除/评测调用较多，注意 429 | ✅（文档化） |
| Trace | `X-Trace-ID` 8-64 位，回写响应头 | 控制台/扩展携带 UUID，符合 | ✅ |
| 静态资源 | `/` → `index.html`，`/web/*` → `./web` | 生产环境建议由 Nginx 承载 | ✅ |
| Nginx 前缀 | 仓库 `docs/archived/nginx-proxy.conf`（归档自根目录旧配置）未改写 `/api` 前缀 | 与前端同源路径一致 | ✅（需按部署核对） |
| 服务拆分 | 8088 主服务 / 8089 特性服务 / 5001 可视化 | 页面入口需按服务区分 | ⚠️（见 P1-6） |
| 离线/夹具开关 | `CONFIG.OFFLINE_MODE=false`、`?mode=fixture` | 上线禁用 fixture | ✅（默认关闭） |

---

## 9. 覆盖度自检

| 检查项 | 结果 |
|---|---|
| web 页面总数 | 36（含 8 个历史/备份页） |
| 已扫描 web 文件 | 全部 `.html` + 全部 `web/js/*.js` + `web/data/*.json` + `web/templates/*` |
| web 调用点 | 74（另有 7 处 `/health` 纯链接，不计入） |
| cursor-integration 调用点 | 21（已剔除 `out/` 8 处编译副本） |
| 归一化唯一端点数 | 49（web 37 + cursor 11 + 第三方 2） |
| 已归类数 | 49 |
| 待人工确认 | 0（`file://` 读取与 iframe 截图工具已明确排除） |
| 后端路由总数（`-tags http`） | 96（public 12 / JWT 13 / JWT+限流 71） |
| 后端未被前端调用 | 49（§7.2） |
| 已定义但未挂载 | 15（`RegisterRoleRoutes` 6 + `CursorHandler.RegisterRoutes` 9） |

复现方式：

```bash
# 前端调用点
rg -n "fetch\(|axios|XMLHttpRequest|new WebSocket|EventSource|sendBeacon" web cursor-integration --glob '!**/out/**' --glob '!**/node_modules/**'

# 后端路由
rg -n "\.(GET|POST|PUT|PATCH|DELETE|Any|Handle)\(" cmd internal/api --glob '*.go'

# 缺失接口复核
rg -n "config/schema|test-connection|data/clear" --glob '!web/**'
```

---

## 9.1 与既有文档 / 契约测试的交叉验证

| 来源 | 结论 | 与本次审计的关系 |
|---|---|---|
| `docs/api/api-reference.md` | 路由同步日期 2026-09-17；“默认情况下，API没有启用认证”的表述**已过期**（当前除公开端点外均需 JWT，`main_http.go:398-400`） | 本清单以代码为准；建议更新该文档的认证章节 |
| `docs/api/api-reference.md` | “Cursor 专用 API 未启用”“Legacy MCP 已移除”“集合管理已移除” | 与本次结论一致（`RegisterRoleRoutes`/`CursorHandler.RegisterRoutes` 未挂载，`/api/cursor/*` 会 404） |
| `docs/security/API_AUTH.md` | 角色矩阵（admin/evaluator/security_auditor，doctor 兼容因果复核，模型遗忘需admin/evaluator/security_auditor） | 与 `trace_evidence.go:107-124`、`causal_review_handlers.go:169-186`、`model_unlearning_handlers.go` 实现一致 |
| `docs/api/API配置说明.md` | `?api=` / `window.__CONTEXT_KEEPER_API_BASE__` / 同源回退 | 与 `web/js/config.js:8-40` 一致 |
| `tests/contract/causal_extract_contract_test.go` | 依赖 `EVAL_AUTH_TOKEN`，未设置时 **Skip** | 说明受保护接口的自动化契约覆盖在 CI 中可能为空跑 |
| `tests/contract/config_switching_contract_test.go` / `vector_search_contract_test.go` | 覆盖存储类型切换与向量检索契约 | 与本次接口面部分交叉，但**不覆盖前端调用契约** |

**建议**：新增一个“前端契约测试”用例集，直接复用本文档 JSON 的 `method + pathTemplate`，对 `/health`、`/api/auth/login`、`/api/chat`、`/api/v1/causal/extract`、`/api/v1/evidence/graph`、`DELETE /api/sessions/:id` 做最小断言，防止路由改名后前端静默失效。

## 10. 结论与后续动作

1. **主链路已对齐**：登录、对话、护理记录、检索、因果、证据图谱、跨存储删除证明的参数与返回字段均与后端一致。
2. **最高优先级修复**：`GET /ws` 的鉴权通道（浏览器无法设置 Header）与 `POST /api/ws/register-session` 的 token 缺失，直接导致 Cursor 扩展实时会话不可用。
3. **配置页需独立服务**：`/api/config*` 6 条接口应在扩展本地服务中实现，避免把本地文件读写能力暴露到 8088 主服务。
4. **审计页需补登录**：`competition-audit.html` 两个审计接口必须携带 Bearer，并保证账号具备 evaluator/admin/security_auditor 角色。
5. **避免“假成功”**：`tech_dashboard.html` 的静默降级与 `multimodal_demo.html` 的伪 token 会掩盖 401，建议改为显式错误态。

> 本文档与 `docs/api/frontend-api-audit.json` 字段一一对应，JSON 可直接用于后续 CI 契约测试。
