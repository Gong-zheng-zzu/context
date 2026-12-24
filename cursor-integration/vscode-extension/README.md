# Context Keeper VS Code / Cursor 扩展（v1.1.0）

在既有编程上下文记忆能力之上，接入项目共享记忆 MCP 端点 `/api/v1/mcp/project-memory`。

## 新增命令

- `Context Keeper: 设置项目记忆登录 JWT`：输入登录后的 JWT，保存在 VS Code **SecretStorage**（密钥链），不写入 `settings.json`。
- `Context Keeper: 查询项目共享经验 (MCP)`：调用白名单工具 `query_project_experience`（只读），在新 Markdown 文档中展示同项目已审核发布的摘要；无命中明确显示 `count=0`，不展示预置样例；失败显示脱敏错误，不回退展示旧数据。
- `Context Keeper: 提交项目共享经验草稿 (MCP)`：调用 `submit_experience_draft`，仅生成 `pending_review` 草稿；必须由独立审核员在 Web 端批准后，同伴才能通过 MCP 检索到。

## 配置

- `contextKeeper.serverURL`：服务端 HTTP 根地址（例如 `http://127.0.0.1:18080`，客户端固定请求其 `/api/v1/mcp/project-memory`）。

## 安全边界

- 插件只允许调用 `query_project_experience` 与 `submit_experience_draft` 两个工具；审批与成员管理只能在 Web 端完成。
- 客户端与服务端双重拒绝 `user_id` / `tenant_id` 等身份覆盖参数，身份只取请求头中的 Bearer JWT。
- 客户端校验来源服务 URL 禁止内嵌用户名密码，错误提示对 JWT/Bearer 串做脱敏，HTML/Markdown 特殊字符转义。
