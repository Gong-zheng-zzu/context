# DEV-42 安全交接 D4–D10（第 10 日后端验收）交付报告

范围：开发计划中的 **D4（成员表与记忆契约）、D5（先写权限测试与四账号边界）、D6（共享申请与安全复核）、D7（独立审核与版本）、D8（独立项目记忆检索）、D9（撤回摘要 / 移除成员 / 来源删除联动与审计）、D10（跨账号、进程重启与原 JWT 撤权验收）**。

边界声明：
- **未放宽任何私有记忆边界**：`/api/v1/memory/retrieve` 与私有 ingest/四维 scope 逻辑完全未改；项目摘要存储在**独立 SQLite 文件**中，与 `memoryledger` 物理分离。
- **未引入必装 Ollama**：摘要复用现有确定性检测链 `analyzeMemory`（模型守卫 `MEMORY_GUARD_ENABLED=false` 时跳过）与 `Detector.DetectAndRedact`，首版不做模型自动总结，摘要由作者手工填写。
- **未引入向量库/图数据库依赖**：使用已有 `modernc.org/sqlite v1.36.3`；项目检索为服务端授权后的小规模关键词匹配。
- **未改研究发布门禁**（`release_gate.py` 未触碰），未删除或修改任何既有 HTML 页面，未覆盖研究数据快照；实演报告标记 `tier=seed`、`claim_eligible=false`，位于 `docs/governance/evidence/`，不进入研究发布批次。

## 1. 改动清单（分批提交，可逐批回退）

1. **`79cd454` — `feat: add independent project memory store and versioned workflow`**
   - 新增 `internal/memoryproject/store.go`：独立 SQLite 存储（`StoragePath/project-memory/project-memory.db`，目录 `0700`、文件 `0600`，`WAL` + `synchronous=FULL` + `busy_timeout=5000`，`MaxOpenConns(1)`）。四张表：
     - `project_members(tenant_id, workspace_id, user_id, project_role, status, created_at, updated_at, removed_at)`：项目内角色 `owner/manager/reviewer/member`，状态 `active/removed`。
     - `project_proposals`：提案主表（`proposal_id`、tenant/workspace/author、`source_doc_id`、`source_session_id`（仅内部关联，不对外返回）、`source_content_hash`、`source_version`、`visibility='workspace'`、`latest_version`、`status`、时间）。`status` 取 `pending_review / published / rejected / withdrawn`。
     - `project_proposal_versions`：不可变摘要版本（`title`、`summary`（仅存脱敏后文本）、`summary_sha256`、`redacted`、`state`、`reviewer_id`、`review_comment`、`reviewed_at`、`published_at`、撤回字段、`created_at`），主键 `(proposal_id, version)`。`state` 额外含 `superseded`。
     - `project_memory_events`：只追加审计事件（自增 `event_id`、actor、action、target、version、detail（经脱敏且限长）、时间），不存 JWT、执行票据、私有原文或摘要原文。
   - 所有审核与版本切换使用事务和条件 `UPDATE ... WHERE state='pending_review' AND version=?` 保证并发一致性。
   - 新增 `store_test.go`（成员一次性 bootstrap 与移除不复活、重开持久化、版本与重复审批幂等、按会话撤回）。
2. **`a472cad` — `feat: add project memory sharing, review, retrieval, and revocation APIs`**
   - 新增 `internal/api/project_memory_handlers.go`：`RegisterProjectMemoryRoutes(group)` 及全部 handler、`SetProjectMemoryStore` 注入接口、`initializeProjectMemory`。
   - 修改 `internal/api/handlers.go`：`Handler` 持有 `projectMemory` 字段，`NewHandler` 初始化，`StopCompetitionCapabilities` 关闭连接。
   - 修改 `cmd/server/main_http.go`：在 JWT + 限流保护的 `protected` 组挂载 `handler.RegisterProjectMemoryRoutes(protected)`。
   - 修改 `internal/api/session_deletion_handlers.go`：会话删除 `BeginDelete` 建立墓碑后**同步调用 `WithdrawBySession` 撤回该来源全部共享摘要**；即便后续副本删除报错，共享检索仍不可见。
   - 新增 `internal/api/project_memory_handlers_test.go`：挂载真实 `middleware.JWTAuth()` 与 `GenerateIdentityToken` 签发的真实 JWT，覆盖 T03–T10 权限矩阵与删除级联。
3. **第三批（演示账号、实演证据、契约测试与本报告，提交号见 Git 历史）**
   - 修改 `scripts/start_governance_showcase.py`：保留原 5 个演示账号，新增 `xiaolin`（小林，evaluator）、`xiaozhou`（小周，evaluator）、`reviewer`（独立审核员，security_auditor）三个 `tenant-alpha/ws-alpha` 账号；账号定义提取为模块常量 `SHOWCASE_ACCOUNTS`；新增 `--bin` 指定二进制路径（避免 Windows 锁定正在运行的 `bin/yian-server.exe`）；默认显式关闭模型守卫与未使用的 Timescale/Neo4j 副本配置并指定本地删除证据目录。
   - 新增 `experiments/governance/project_memory_d10_e2e.py`：构建独立临时二进制，直接拉起并重启真实 Go 服务进程，跑 14 项跨账号验收。
   - 保存脱敏实演证据 `docs/governance/evidence/project-memory-d4-d10-e2e.json`（**14/14 通过**）。
   - 新增静态/证据契约测试 `scripts/test_project_memory_showcase.py`。

## 2. 接口契约与状态码

所有接口均需 `Authorization: Bearer <JWT>`，服务端 `tenant_id`/`workspace_id`/`user_id` 一律取自 JWT 上下文（缺省回退规则与私有 `memoryScope` 完全一致）。请求体若携带不匹配的 `tenant_id` / `workspace_id` / `user_id` 字段，返回 **403**，绝不采纳客户端 scope 参数。

| 接口 | 调用人与前置条件 | 请求要点 | 成功与失败语义 |
|---|---|---|---|
| `POST /api/v1/project-memory/proposals` | 当前有效项目成员（本人） | `source_session_id`、`source_doc_id`、手工 `title`(≤200字符)、`summary`(≤8192字符)，可选 `source_content_hash` | 成功 **201**（`state=pending_review`）。校验顺序：有效成员→scope 不可覆盖→来源会话归属本人（跨用户 403）→按**作者本人四维 scope** 调 `memoryLedger.Get`（他人私有记录查不到返回 404）→来源 `State=approved`、`Decision∈{allow,redact}`、`Visible` 无墓碑（否则 **422**）→来源哈希一致（不符 **409**）→摘要 `analyzeMemory` + 循环 `DetectAndRedact` 零残留检测 + 脱敏后威胁复查（`block`/`quarantine`/`insufficient_evidence` 分别 **422/422/503**，`securityService` 不可用 **503**）。存储的始终是脱敏后摘要，返回 `redacted` 标识。 |
| `POST /api/v1/project-memory/proposals/:id/versions` | 原提案作者本人（有效成员） | `title`、`summary`、可选 `base_version` | 成功 **201** 生成 `version+1`（`pending_review`），旧版本置为 `superseded` 且立即停止对外检索（提案指针切到最新版本）。非作者 **403**；`base_version` 过期或提案已撤回 **409**；来源已不可发布 **409**。 |
| `POST /api/v1/project-memory/proposals/:id/review` | 同项目独立审核员/管理者（`project_role∈{reviewer,manager,owner}` 或 JWT `security_auditor/admin`，且成员 active） | `action`(`approve`/`reject`)、`version`（必填正整数）、`comment` | **作者自批一律 403**（即使作者同时有审核角色）。请求携带 `title`/`summary` 修改意图返回 **400**（必须走新版本接口）。版本与当前 `latest_version` 不符 **409**。批准前复核来源私有记录仍 approved 可见（否则自动撤回提案并返回 **409**）并复核脱敏残留。`approve` 后版本与提案状态变为 `published`。同一版本重复 `approve` 返回 **200** 且 `duplicate=true`，不改写 `published_at`、不追加重复审批事件、不产生重复检索记录；冲突动作或已撤回提案返回 **409**。 |
| `POST /api/v1/project-memory/search` | 当前有效项目成员 | `query`（非空，≤512字符）、可选 `limit`(默认10，上限50) | 服务端每次直接查询当前 SQLite 状态（`status='published'` 且最新版本 `state='published'`，无缓存陈旧窗口），再做大小写无关关键词匹配，并**逐条复查私有来源仍 `Visible`**（来源被删/撤回则同步撤回并跳过）。仅返回严格 8 字段白名单：`id`、`title`、`summary`、`source_doc_id`、`source_ref`、`version`、`published_at`、`visibility`。**绝不返回 `source_session_id` 或私有原文。** |
| `POST /api/v1/project-memory/:id/withdraw` | 审核员/管理者（普通 `member` 作者不能撤回） | 可选 `reason` | 将提案及发布/待审版本全部置 `withdrawn`（终态，不能重审通过），所有成员**下一次检索立即为 0**。重复撤回幂等 `duplicate=true`。普通成员仅 `member` 角色调用返回 **403**。 |
| `GET /api/v1/project-memory/members` | 有效成员 | — | 返回 `members`（含 `user_id/project_role/status`）与 `self`。 |
| `POST /api/v1/project-memory/members` | 项目 `manager`/`owner` 或 JWT `admin` 且有效成员 | `user_id`、`project_role`（默认 `member`） | 添加成员或显式重新启用已移除成员（记录 `member_added` / `member_reactivated` 审计事件）。普通成员 **403**，跨 scope 覆盖 **403**。 |
| `POST /api/v1/project-memory/members/:user_id/remove` | 同上管理者权限 | 可选 `reason` | 将成员状态改为 `removed`（保留行，不物理删除），立即对下一次请求生效。 |
| `GET /api/v1/project-memory/events` | 审核员/管理者（有效成员） | — | 返回本工作区最近审计事件白名单（不含密钥、JWT、票据、私有内容）。 |

**成员资格权威来源与防复活**：
- 每次请求实时查询 `project_members` 当前状态。JWT 只提供已签名的身份和 scope，不代替项目成员关系。
- 一次性 bootstrap：仅当某 `(tenant_id, workspace_id)` 在表中**从未存在任何行（含 removed 行）**时，由首个访问者按 JWT 角色自动建立首条成员（admin→manager，security_auditor→reviewer，其他→member）。一旦工作区有成员记录，未入表用户访问返回 **403**，不会自动入表；被移除成员（`status=removed`）即使持有未过期 JWT 也不会被重新激活。
- 显式恢复被移除成员只能由管理者调用 `POST /members` 完成（有独立审计事件），不隐式发生。

**两类撤销与来源删除的区别**：
1. **撤回摘要**（`withdraw`）：针对该提案，所有成员后续检索均不可见；其他摘要不受影响；提案不可再被审批通过。
2. **移除成员**（`members/:user_id/remove`）：只剥夺该成员对项目记忆的访问/提交/管理资格，其他合法成员仍可检索已发布摘要；成员移除资格按请求实时查库，因此撤权前签发的 JWT 下一次查询即 **403**（即使该 JWT 跨进程重启仍密码学有效）。
3. **删除来源私有会话**：会话删除接口先写私有账本墓碑并同步 `WithdrawBySession` 撤回所有派生共享摘要（记 `proposal_withdrawn_source_deleted` 审计事件）；同时项目检索和审核每次都调 `memoryledger.Visible` 复核来源存活，双重防残留。已投递给接收者的历史内容无法收回（计划 §03 已知边界）。

## 3. 四账号与测试角色矩阵

| 账号 | 姓名/用途 | JWT 角色 | 租户 / 工作区 | 项目内初始角色 |
|---|---|---|---|---|
| `xiaolin`（密码 `Pass-xiaolin-1001`） | 小林，来源作者 A | `evaluator` | `tenant-alpha` / `ws-alpha` | `member`（由管理者显式入表） |
| `xiaozhou`（密码 `Pass-xiaozhou-1001`） | 小周，同项目成员 B | `evaluator` | `tenant-alpha` / `ws-alpha` | `member` |
| `reviewer`（密码 `Pass-reviewer-1001`） | 独立审核员 | `security_auditor` | `tenant-alpha` / `ws-alpha` | `reviewer` |
| `admB`（密码 `Pass-admB-1001`） | 异租户对照 | `admin` | `tenant-beta` / `ws-beta` | 非 alpha 项目成员 |

辅助对照账号：`appr1`（`admin`，作为项目经理播种成员和管理移除）；`reqA`（`evaluator`，在 JWT 同 scope 但未加入 `project_members`，用于验证“JWT 同工作区≠项目成员”）。

## 4. 验证结果与证据

执行命令（仓库根目录）：

```bash
CGO_ENABLED=0 go test ./internal/memoryproject ./internal/memoryledger ./internal/security ./internal/gateway -count=1
CGO_ENABLED=0 go test ./internal/api -count=1
CGO_ENABLED=0 go test -tags http ./internal/api -run "TestProject|TestGovernance|TestDev42" -count=1
CGO_ENABLED=0 go build -tags http -o <临时路径>/yian-server.exe ./cmd/server

python -m unittest discover -s scripts -p "test_*handoff*.py"
python -m unittest discover -s scripts -p "test_project_memory_showcase.py"
python experiments/scripts/release_guard.py
python experiments/governance/project_memory_d10_e2e.py
```

实测结果：
- Go：`memoryproject`（3 测试函数）、`memoryledger`、`security`、`gateway` 与完整 `api` 包全量测试全部通过；`-tags http` 下相关测试与完整服务二进制编译通过。
- Python：`test_*handoff*.py` 8 项、`test_project_memory_showcase.py` 3 项全部通过；`release_guard.py` 通过。
- 全量 `experiments/scripts` unittest discover：**284 项，与基线完全相同的 2 failures + 2 errors**（缺 `web/competition_portal.html` 与既有手册文案漂移，详见 `handoff-d1-baseline.md`），本次 **0 新增失败**。
- 更新后 `start_governance_showcase.py --bin <独立二进制>` 实机冒烟：在独立空闲端口启动，`xiaolin`、`xiaozhou`、`reviewer`、`appr1` 4 个账号全部真实登录成功（未触碰 18088/18090）。

### 真实进程级 D10 验收（`docs/governance/evidence/project-memory-d4-d10-e2e.json`）：14/14 通过

| 验收项 | 实演观测结果 |
|---|---|
| 独立登录与成员表 | 6 账号独立 `/api/role/login` 成功；`appr1` 显式播种成员；未入表的 `reqA` 访问项目成员接口 **403** |
| 私有来源入库 | `xiaolin` ingest HTTP 200，`decision=allow`，`memory_state=approved` |
| T03 私有跨用户拒绝 | 小周检索小林私有会话 **403** 且无标记；用他人会话提交共享提案 **403** |
| T04 审批前后可见性 | 提交前 count=0；提交后（pending_review）count=0；批准后小周**重新登录获得新 JWT**（与旧 JWT 不同）在新会话检索 count=1，`version=1`，字段严格为 8 项白名单，无私有标记 |
| T05 审核边界与幂等 | 作者自批 **403**；版本不符 **409**；首次 approve **200**；同版本重复 approve **200** 且 `duplicate=true` |
| T06 跨租户与非成员 | 异租户传 alpha scope 参数 **403**；异租户本域检索 count=0；非成员检索 **403** |
| T07 危险来源拒绝 | 隔离来源（ingest `quarantine`）提案 **422**；阻断来源（ingest `block` 未入库）提案 **404** |
| T08 进程重启持久化与旧 JWT 密码学有效性 | 终止进程并重启：PID `27964→26844`（两次实演均不同），同一 `STORAGE_PATH` 与 `JWT_SECRET`；重启前签发的旧 JWT 在撤权前检索仍 **200 / count=1**，证明签名和有效期持续有效 |
| D9 摘要撤回 | 第二条 DEV-99 摘要发布后可查（count=1），撤回后小林与审核员查询均 count=0，DEV-42 仍 count=1 |
| T09 移除成员 + 原 JWT 复用 | 移除前查 billing 为 200；移除后复用**同一枚剩余有效期 86397s 的原 JWT** 连续两次查询 DEV-42 均 **403** 且无摘要；小林与审核员仍各查到 count=1 |
| T10 来源删除联动 | 删除小林源会话 `DELETE /api/sessions/...` HTTP 200；删除前 count=1 → 删除后所有成员 count=0；审计事件含 `proposal_withdrawn_source_deleted` |
| 审计可追溯与脱敏 | 项目审计表含完整 `proposal_approved`、`member_removed`、`proposal_withdrawn_source_deleted` 链路；审计响应与落盘 JSON 报告均不含 JWT、私有标记或虚构密钥 |

## 5. 如何启动带新接口的演示服务（避开正在运行的旧二进制锁）

当前机器上保留的 18088（原驾驶舱）和 18090（D1–D3 保底演示）进程仍在运行旧的 `bin/yian-server.exe`，**本次未停止它们，也未覆盖被锁定的 exe**。要体验带共享记忆接口的完整启动器：

```bash
# 输出到独立文件名，不覆盖运行中的 bin/yian-server.exe；端口示例用 18092 / 接收端 18093
python scripts/start_governance_showcase.py --port 18092 --receiver-port 18093 --no-browser --build --bin bin/yian-server-dev.exe
```

启动后按上表用 `appr1`（或先用管理者登录调 `GET /api/v1/project-memory/members` 自动 bootstrap 管理者角色）添加 `xiaolin`、`xiaozhou`、`reviewer` 即可。也可以直接用 Python 一键重跑 14 项真实进程验收（无需常驻服务）：

```bash
python experiments/governance/project_memory_d10_e2e.py --out docs/governance/evidence/project-memory-d4-d10-e2e.json
```

## 6. 未验证项与已知边界（如实声明）

1. **未接入真实编程助手 / MCP 工具检索（D11–D13）**：计划第三周才接入 Codex/Cursor，本里程碑只交付并验证后端 HTTP API，不能声称助手已通过受控工具自动修复 DEV-42。
2. **未做单页三幕 UI 联调（D14）**：现有 `web/handoff.html` 仍是 D1–D3 保底页，未改其逻辑；共享记忆接口已可通过 HTTP/脚本实演，页面集成留待后续里程碑。
3. **项目检索为关键词匹配**：按 D8 小规模要求实现（词项命中/子串打分），非向量语义检索；已审核摘要数量有限时足够。未使用缓存，每次检索实时查 SQLite 和来源账本，因此无陈旧缓存残留问题。
4. **跨租户本域空检索的行为**：异租户 `admB` 若不在请求体里伪造 `tenant-alpha` 参数，而是在自己 `tenant-beta/ws-beta` 域内首次访问并检索，会按其自身 JWT scope bootstrap 一个空的 beta 工作区成员并返回 count=0（不会返回 alpha 数据）；显式携带 alpha scope 参数则立即 **403**。两者均已在测试中固定验证。
5. **来源账本不可用时的策略**：私有账本不可用或私有来源不再 `Visible` 时，共享申请返回 503/422、检索拒绝服务或跳过并撤回相关提案（宁可拒绝也不泄露未复核来源）。
6. **已交付内容不可撤回**：撤回只阻止后续新查询，无法收回接收者此前已读到的内容。

## 7. 回退方式

三批改动互相独立，可按逆序 `git revert`（不 amend、不改写远端历史）：

```bash
# 先回退第三批（启动器账号、实演脚本、证据与文档），再回退接口层，最后回退存储层
git revert <第三批提交号>
git revert a472cad
git revert 79cd454
```

若只想临时关闭新路由而保留存储代码，回退 `cmd/server/main_http.go` 中新增的 `handler.RegisterProjectMemoryRoutes(protected)` 一行并提交即可；私有记忆接口与该新路由完全解耦，回退不会影响 `/api/v1/memory/*` 原有行为。旧的运行库目录 `<StoragePath>/project-memory/` 是独立文件，删除或保留均不影响私有 `memory-governance` 账本。
