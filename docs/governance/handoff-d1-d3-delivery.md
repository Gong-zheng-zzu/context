# DEV-42 安全交接 D1–D3 交付报告

范围：仅执行开发计划的 **D1（基线与页面梳理）、D2（同段合成日志脱敏对照 + 本地测试接收端核验实际出站）、D3（无外部副作用只读工具的审批/执行/防重放/审计保底演示）**。
未实现共享记忆，未改动研究发布门禁（`release_gate.py` 等均未触碰），未删除或改名任何旧网页，未放宽私有会话权限，未引入必装模型（Ollama 可选且本链路不调用）。

## 1. 改动清单（按提交分批）

1. **D1 基线提交**（`05f4927`，`docs: record D1 baseline tests, DEV-42 synthetic ticket, and 26 HTML page inventory`）
   - 新增 `docs/governance/handoff-d1-baseline.md`：基线提交 `50f867e`、运行依赖版本、Docker/Ollama 状态、5 个演示账号与租户、启动命令、既有测试状态（含 4 个既有失败单列）、DEV-42 合成工单与虚构凭证定义、**实际 26 个顶层 HTML**（计划写 22 个）的入口/外部脚本/路由/一级链接清单。
2. **D2/D3 后端测试与本地测试接收端**（`01c0cbb`，`test: add DEV-42 gateway and tool intent tests with loopback test receiver`）
   - 新增 `internal/api/handoff_gateway_test.go`：通过 Gin 路由实测 `/api/v1/gateway/mask`、`/api/v1/gateway/chat/completions` 与 `/api/v1/tools/intents` 全链路。
   - 修改 `scripts/start_governance_showcase.py`：新增 `LocalTestReceiver`（仅监听 `127.0.0.1` 的 OpenAI 兼容本地测试接收端，明确不是 LLM）。网关 `openai` provider 指向该接收端；报告只含布尔核验项、字节数与 `body_sha256`，绝不存原始请求体、上游 Authorization 值或凭证明文；报告含单调递增 `seq` 供页面匹配本次请求。禁用 Windows 下 `allow_reuse_address` 防止端口被二次抢占，端口占用时自动回退到空闲端口。
   - 沙箱工作目录自动写入合成 `DEV-42-ticket.txt` 供只读工具 `read_project_file` 读取。
   - 新增 `scripts/test_handoff_local_receiver.py`：含反向对照（直接向接收端发明文密钥时 `ok=False`，证明核验不是永远报绿）。
3. **D3 保底演示页面**（`web/handoff.html`）
   - 零外部 CDN，风格与原驾驶舱一致；保留 `web/governance_showcase.html` 作为回退入口并加跳转链接，未把新页设为默认首页。
   - 左侧 D2：脱敏前后对照（保留旧路径、404、DEV-42，凭证替换为 `<SECRET_001>`）、“直接发送仅本地预览不发请求”、经网关受控发送到本地测试接收端并核对本次 `seq` 对应报告、三组失败/越权用例（401/400/403 且未放行模型不增加出站计数）。
   - 右侧 D3：只读工具 `read_project_file` 的申请 → 审批前伪票据执行拒绝（completed=0）→ 异租户 `admB` 与非审批角色 `reqA` 审批 403 → 审核员 `appr1` 独立审批 → `reqA` 执行一次（completed=1）→ 重放同一票据 403（completed 仍=1）及审计时间线。
   - 所有角色使用独立登录态 JWT；JWT 与一次性票据只存 JS 内存，DOM 中只显示 SHA-256 指纹；后端不可用或接收端不可达时页面明确显示失败，不展示旧的“成功”徽章冒充当前结果。
   - 静态契约测试 `scripts/test_handoff_page.py`。
4. **端到端实演脚本与本报告**（本提交）
   - `experiments/governance/handoff_d1_d3_e2e.py`：自动拉起独立临时服务实例（自动选空闲端口、`--no-export` 不触碰研究快照），真实 HTTP 跑完 11 项检查并输出脱敏 JSON 报告；退出时按进程树清理临时实例，不影响 18088 服务。
   - 本报告 `docs/governance/handoff-d1-d3-delivery.md`。

## 2. 运行与演示命令（仓库根目录执行）

### 一键启动演示服务（长期运行）

```bash
# 若 18088 已在运行，请先不要加 --build（Windows 会锁定正在运行的 bin/yian-server.exe）
# 直接启动新实例（新入口 18090，本地测试接收端 18091）：
python scripts/start_governance_showcase.py --port 18090 --receiver-port 18091 --no-browser

# 完全停掉旧实例后重新编译再启动（会同时自动拉起本地测试接收端，无需 Ollama）：
# python scripts/start_governance_showcase.py --build --port 18090 --receiver-port 18091 --no-browser
```

启动后脚本会打印两个入口：
- 原治理驾驶舱（回退入口）：`http://127.0.0.1:18090/web/governance_showcase.html`
- DEV-42 保底演示：`http://127.0.0.1:18090/web/handoff.html?receiver_port=18091`

> 本次会话已为你保留两个后台服务：
> - 原 18088 服务（未停止、未重启，保持原样供原驾驶舱测试）。
> - 新 18090 服务 + 18091 本地测试接收端（已用最新代码启动并实机验收）：**`http://127.0.0.1:18090/web/handoff.html?receiver_port=18091`**。
> - 若直接在不带参数的情况下访问 `18090` 的 `/web/handoff.html`，页面默认找 `receiver_port=18089`，此时在页面右上角把接收端端口改为 `18091` 并点“应用并重测连接”即可（带 `?receiver_port=18091` 的链接无需手改）。

### 测试与实演验证命令

```bash
# 计划 05 基线检查（另加 -tags http 也已验证通过）
CGO_ENABLED=0 go test ./internal/memoryledger ./internal/security ./internal/gateway ./internal/api -count=1

# 本次新增与既有相关测试
CGO_ENABLED=0 go test ./internal/api -run "TestDev42" -count=1 -v
python -m unittest discover -s scripts -p "test_*handoff*.py"
python experiments/scripts/release_guard.py

# 独立端到端实演（自动拉起并清理临时服务；报告不含密钥/票据）
python experiments/governance/handoff_d1_d3_e2e.py --out "%TEMP%\handoff_d1_d3_report.json"
```

## 3. 测试结果汇总

| 验证项 | 结果 |
| --- | --- |
| Go 基线 4 包测试（`memoryledger` / `security` / `gateway` / `api`） | 4/4 全部通过 |
| Go 新增 `TestDev42*`（脱敏、本地接收端出站核对、越权/威胁/未放行模型/上游500失败、只读工具审批/防重放/跨租户/审计与票据隐藏） | 3 个测试函数（含多个子断言）全部通过；`-tags http` 下 `api`、`gateway` 包亦全部通过 |
| `scripts` 下接收端与页面契约测试（8 项） | 全部通过 |
| 相关既有测试（`test_release_guard` / `test_gitignore` / `test_readme_navigation` / `test_governance_pipeline` / `test_agent_review_gate` / `test_http_mappings`，共 35 项） | 35/35 通过 |
| `release_guard.py` | 通过 |
| 独立 HTTP 端到端实演脚本（11 项） | **11/11 通过**（无 JWT=401、缺参数=400、未放行模型=403 且接收端计数 1→1 不变、威胁注入=403；审批前执行=403 且 completed=0；批准后执行=200 completed=1；重放=403 completed 仍=1；票据不在列表/审计/DOM 出现） |
| Chrome + Playwright 浏览器实机验收（1366×768，共 9 组检查） | **9/9 通过**：一键 6 步全过、手动分步按钮 6 步全过、仅本地预览 0 网络请求、接收端不可达时页面如实报“未通过”而非旧成功；DOM/localStorage/sessionStorage 中 JWT 与执行票据明文均为 0；未捕获 JS 异常 `pageerror` 为 0。截图存于系统临时目录 `%TEMP%\handoff_qa\`（不入库） |
| 全量 `experiments/scripts` unittest discover | 284 项，与基线完全相同的 **2 failures + 2 errors**（缺 `web/competition_portal.html` 与旧手册文案漂移，已在 D1 基线文档单列；**本次 0 新增失败**） |

## 4. 未验证项与边界（如实声明）

1. **未接入真实编程助手客户端**：Codex / Cursor 通过 MCP 调用与真实代码修复（计划 D11–D13、验收 T11）尚未执行。
2. **未实现项目共享记忆与成员撤权**：摘要申请/审核/独立检索/成员移除（D4–D10）不在本次范围，未写相关代码或声称支持。
3. **本地测试接收端不是大模型**：它证明的是“网关发往上游的 HTTP 请求体已脱敏、路径/错误码保留、上游鉴权头由服务端控制”；不证明大模型推理质量或真实外部模型供应商链路的端到端表现。
4. **沙箱级别为进程环境隔离**：本机 Docker Linux 引擎不可用，未复测断网容器沙箱；本次 D3 工具为只读 `read_project_file`，本身无外部写入副作用。
5. **未做跨机复现与第三方可理解性测试**：第二台物理机复现（D18）、3 名同学 90 秒理解测试（D19）和实拍视频（D20）均未执行。
6. **新页尚未设为默认首页**：`web/handoff.html` 作为新入口提供，原 `index.html` 与原驾驶舱保持不变（按计划待后续里程碑验收后再调整默认入口）。

## 5. 回退方式

按提交逆序使用 `git revert` 即可干净回退（不改写已推送历史）：

- 本次 4 个提交从先到后：
  1. `05f4927`（D1 基线文档）
  2. `01c0cbb`（后端测试与本地测试接收端）
  3. 第 3 批提交（`web/handoff.html` 与页面静态契约测试，提交说明 `feat: add DEV-42 handoff demo page and receiver sequence matching`）
  4. 第 4 批提交（本报告与 `handoff_d1_d3_e2e.py`，提交说明 `test: add DEV-42 handoff live E2E verification and delivery report`）
- 操作方式（Git Bash / PowerShell 均可，`git log --oneline -4` 获取第 3、4 个哈希）：

```bash
git revert --no-edit <第4提交哈希> <第3提交哈希> 01c0cbb 05f4927
```

- 只想停用新演示页而不回退代码：直接关闭 18090 启动终端即可；18088 原服务与 `web/governance_showcase.html` 始终未受影响。
