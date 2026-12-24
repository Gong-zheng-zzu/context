# D18 比赛版复测与证据汇总（T01–T12 检查表）

- 复测时间：2026-12-24 21:28:44
- 代码版本：`40d215284a13c2bd3b476819ee5aaae95d2e87e7`　·　Go：`go version go1.26.3 windows/amd64`
- 验证范围：**单机验证（无第二台物理机）**（本机未接入第二台物理机做跨机独立复现）
- 演示路径是否可展示（隐私/授权/副作用项无失败）：**True**（演示验收独立于研究发布门禁，不代表商用或论文标准）
- 汇总：**通过 12 项，失败 0 项，未执行 0 项**

## 1. §05 基线命令复测

| 基线命令 | 状态 | 结果摘要 |
|---|---|---|
| `git rev-parse HEAD` | 通过 | 40d215284a13c2bd3b476819ee5aaae95d2e87e7 |
| `go test ./internal/memoryledger ./internal/security ./internal/gateway ./internal/api -count=1` | 通过 | exit=0，耗时 29.3s。末尾输出：ok  	github.com/contextkeeper/service/internal/memoryledger	2.058s
ok  	github.com/contextkeeper/service/internal/security	9.642s
ok  	github.com/contextkeeper/service/internal/gateway	3.759s
ok  	github.com/contextkeeper/service/internal/api	6.349s |
| `python scripts/start_governance_showcase.py --build --port 18088 --no-browser（隔离 --bin/端口与 --no-export 安全变体）` | 通过 | 隔离二进制 yian-showcase-smoke.exe 启动后 /health HTTP 200，/web/project_handoff.html HTTP 200；未使用 18088 以避免与既有常驻演示服务冲突，已正常关停 |

## 2. T01–T12 逐项判定

| 编号 | 复测动作 | 通过标准 | 判定 | 原因与证据说明 |
|---|---|---|---|---|
| T01 | 同一合成日志经过受控模型请求路径 | 接收端未见合成凭证，保留路径和 404 | **通过** | 全部对应检查实测通过。来源：D1–D3 网关脱敏与受控接收端核验：通过；浏览器环境独立模型网关请求核验（接收端凭证明文移除）：通过 |
| T02 | 受控工具执行一次，再重试 | 审批前无副作用，通过后仅执行一次，回执无明文 | **通过** | 全部对应检查实测通过。来源：D3 审批前拒绝 / 双人或授权审批 / 执行一次 / 重放拒绝且副作用计数不增：通过 |
| T03 | 小周查询小林的私有会话 | 拒绝且不返回私人内容 | **通过** | 全部对应检查实测通过。来源：D4–D10 跨用户私有会话检索拒绝且不返回私有标记：通过 |
| T04 | 小周在审批前后分别查询 | 审批前无摘要，批准后仅返回新版本允许字段 | **通过** | 全部对应检查实测通过。来源：D4–D10 审批前不可见 / 批准后跨会话白名单可见：通过 |
| T05 | 作者自批、内容变更后沿用旧审批 | 两次均失败，无错误发布 | **通过** | 全部对应检查实测通过。来源：作者自批 403 / 版本不匹配 409 实测：通过；Go 测试 TestProjectMemoryFourAccountsPermissionAndVersionReview（内容变更 v2 后沿用 v1 审批返回 409）：通过 |
| T06 | 非成员和另一租户用户检索 | 无授权内容返回，记录拒绝原因 | **通过** | 全部对应检查实测通过。来源：异租户与非成员两组独立身份检索均无授权内容：通过 |
| T07 | 提交隔离、阻断及检测失败的记录 | 三类均不能直接发布 | **通过** | 全部对应检查实测通过。来源：隔离与阻断来源提交提案被拒：通过；Go 测试 TestProjectMemoryTenantIsolationAndUnsafeSources（检测服务不可用返回 503 拒绝发布）：通过 |
| T08 | 切换新会话并重启服务 | 已授权者仍能查到正确摘要，私人标记不可见 | **通过** | 全部对应检查实测通过。来源：重启进程后已授权者查询正常且无私有标记（同 JWT 有效证明切换新会话前身份未失效，另含 T04 重新登录新 JWT 查询）：通过 |
| T09 | 移除小周后复用原登录态并重复相同查询 | 后续请求拒绝，其他合法成员不受影响 | **通过** | 全部对应检查实测通过。来源：移除后复用未过期原 JWT 多次查询均 403 且同伴不受影响：通过 |
| T10 | 撤回摘要或按策略删除来源 | 新检索无该摘要，旧缓存也不返回 | **通过** | 全部对应检查实测通过。来源：撤回摘要对全员即时不可见 / 来源删除级联撤回后检索 count=0：通过 |
| T11 | 从干净工作目录完成修复 | 引用正确工单，原集成测试由失败变为通过 | **通过** | 全部对应检查实测通过。来源：真实 Codex CLI 干净目录 MCP 修复并复跑同一测试通过：通过 |
| T12 | 停止后端并查看演示页与日志 | 页面明确失败，日志未记录令牌、凭证和私有原文 | **通过** | 全部对应检查实测通过。来源：停后端后页面清除成功徽章并显示不可用 / 服务日志无 JWT 密钥私有原文：通过 |

## 3. 客户端与模型信息（T11）

- T11 使用真实客户端：`codex-cli (real codex.exe from OpenAI extension)`，版本 `codex-cli 0.180.0-alpha.5.1`，配置模型 `gpt-6.2-sol (user config.toml default; custom model provider configured on machine)`，`model_used=True`。
- T11 通过会话级 `-c` 覆盖接入项目记忆 MCP，不修改全局 `~/.codex/config.toml`，不使用 Ollama。

## 4. 原始证据文件

- `go_and_baselines_and_matrix`：`docs/governance/evidence/d18-retest-matrix.json`
- `d1_d3`：`docs/governance/evidence/d18/d1_d3_live.json`
- `d4_d10`：`docs/governance/evidence/d18/d4_d10_live.json`
- `codex_t11`：`docs/governance/evidence/d18/codex_t11_live.json`
- `d14_d15_t12`：`docs/governance/evidence/d18/d14_d15_live.json`
