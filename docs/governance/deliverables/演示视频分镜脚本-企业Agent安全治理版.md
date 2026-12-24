# 演示视频分镜脚本（企业 Agent 安全治理版 · 约 4 分 30 秒）

> 状态声明：**分镜脚本已就绪，实拍与剪辑尚未执行**（W14 视频实拍需人工录制）。录制时请严格使用以下实测命令与解说词，不得口头宣称未满足的发布指标。

## 录制前准备
1. 启动 Ollama 并确认 `qwen2.5:3b` 可用；启动 Docker Desktop（确认 `docker info --format "{{.OSType}}"` 输出 `linux`）。
2. 使用最新代码构建服务：`CGO_ENABLED=0 go build -tags http -o bin/yian-server.exe ./cmd/server`。
3. 关闭无关个人窗口；JWT 只通过环境变量传给子进程，避免在终端回显明文 token。

## 分镜表

| 镜头 | 时长 | 画面与操作（真实执行） | 解说词 | 屏幕角标 |
|---|---|---|---|---|
| 1 开场痛点 | 0:00–0:25 | 展示一张 Agent 读取 `.env` 并准备调用外部 HTTP 工具的示意流程图，随后切换到 `docs/governance/企业Agent安全治理平台-定位与转型路线.md` 标题 | 企业 Agent 会读文件、跑命令，但一旦它把密钥带进模型上下文或执行越权工具，提示词约束远远不够。忆安把安全治理下沉到网关、审批与执行器边界。 | 数据安全 · 行为治理 · 执行闭环 |
| 2 真实服务启动与登录隔离 | 0:25–1:00 | 终端展示 `python experiments/governance/live_integration_test.py` 开始运行，切到 5 角色 JWT 登录与跨租户 403 检查项实时 PASS | 这里不是 PPT 演示，而是真实编译的 Go 服务和真实 HTTP 调用。请求者、审批人、安全审计员、外部租户权限完全分离，跨租户审批或执行一律 403。 | 多角色 JWT · 跨租户 403 |
| 3 语义脱敏与上游零明文 | 1:00–1:35 | 高亮联调输出 `gateway_semantic_mask_no_plaintext_phone_upstream` 与 `credential_proxy_resolves_only_at_execution_and_redacts_output` | 电话与密钥在上游模型侧只显示为一致占位符，真实值只保存在加密凭证 vault 中，只有在工具真正执行的边界才还原，输出再次脱敏。 | 上游不见明文 · 执行边界还原 |
| 4 双人审批与容器沙箱 | 1:35–2:20 | 展示 `sandbox_command_dual_approval_and_execution` 输出，放大 `sandbox_level=container_network_isolated`；再展示 `.env` 拒读、`cmd` 白名单拒执与重放拒绝检查项 | 工具调用要创建意图、由不同审批人审批、拿一次性 token 才能执行。参数改了要重审，token 重放会拒绝，`.env` 即使审批通过也拒绝读取。本次录制请以联调实测的 sandbox_level 原值展示服务端沙箱隔离等级。 | 双人审批 · 一次性 token · 沙箱等级如实标注 |
| 5 跨轮风险与记忆边界 | 2:20–3:00 | 展示 `cross_turn_taint_exfiltration_hard_blocked`、记忆隔离区列表权限与复核重建可见性检查项 | 单步正常、连起来是外泄的动作链，会被跨轮行为关联硬拒。可疑记忆不会立刻污染检索，而是进入隔离区，经过审核和重建后才可见。 | 跨轮污点关联 · 记忆隔离区 |
| 6 外部基准与双控审批票据 | 3:00–3:50 | 展示 `external-qwen25-3b-dual-20261224/` 下 `official` 与 `project_tool_gate_adapted` 的 `results.json` 指标对比 | 在外部基准上，我们严格区分官方原协议和项目适配协议。双控适配里，策略判为 approve 的工具调用必须经过真实服务端审批与一次性 token 票据执行后才放行；本子集内适配协议良性效用与官方原协议均为 25%，但样本只有 4 个良性任务，不夸大结论。 | 原协议/适配协议分离 · 不合并成绩 |
| 7 七实验实测与负面发现 | 3:50–4:25 | 打开 `http_experiments/report.html`（无头 Chrome 渲染页）与 `results.json`，指出 exp2/exp5 通过项及 exp3/exp1 等边界 | 七个实验全部跑真实 HTTP 接口。我们同样展示短板：小模型编码单测通过率不高、部分样本分母很小、未测指标保持 null。 | tier=seed · null 不记 0 |
| 8 收尾与发布门禁 | 4:25–4:30+（延至约 4:50） | 运行 `python experiments/governance/release_gate.py --help` 或展示 `release_gate_report.json` 中 `released=false` | 当前发布门禁为 14/16，released 仍是 false——因为双人复核和正式数据层级必须由真实人工流程完成。工程闭环已跑通，正式结论留给可复核证据。 | claim_eligible=false · 欢迎核查证据 |
