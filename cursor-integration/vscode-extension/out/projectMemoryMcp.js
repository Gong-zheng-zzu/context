"use strict";
var __importDefault = (this && this.__importDefault) || function (mod) {
    return (mod && mod.__esModule) ? mod : { "default": mod };
};
Object.defineProperty(exports, "__esModule", { value: true });
exports.ProjectMemoryMcpClient = exports.formatExperienceMarkdown = exports.ProjectMemoryMcpError = exports.ALLOWED_PROJECT_TOOLS = exports.TOOL_SUBMIT_DRAFT = exports.TOOL_QUERY_EXPERIENCE = exports.PROJECT_MEMORY_MCP_PATH = void 0;
const axios_1 = __importDefault(require("axios"));
exports.PROJECT_MEMORY_MCP_PATH = '/api/v1/mcp/project-memory';
exports.TOOL_QUERY_EXPERIENCE = 'query_project_experience';
exports.TOOL_SUBMIT_DRAFT = 'submit_experience_draft';
exports.ALLOWED_PROJECT_TOOLS = new Set([
    exports.TOOL_QUERY_EXPERIENCE,
    exports.TOOL_SUBMIT_DRAFT,
]);
const FORBIDDEN_IDENTITY_ARGS = new Set([
    'user_id', 'userId', 'tenant_id', 'tenantId', 'author_id', 'role',
    'token', 'jwt', 'authorization', 'Authorization',
]);
class ProjectMemoryMcpError extends Error {
    constructor(message, kind, status = 0) {
        super(message);
        this.name = 'ProjectMemoryMcpError';
        this.kind = kind;
        this.status = status;
    }
}
exports.ProjectMemoryMcpError = ProjectMemoryMcpError;
function redact(message, token) {
    let out = String(message || '');
    if (token)
        out = out.split(token).join('[REDACTED]');
    out = out.replace(/Bearer\s+[A-Za-z0-9._~+/=-]+/gi, 'Bearer [REDACTED]');
    return out.slice(0, 300);
}
function escapeHtml(text) {
    return String(text == null ? '' : text).replace(/[&<>"'`]/g, ch => ({
        '&': '&amp;', '<': '&lt;', '>': '&gt;', '"': '&quot;', "'": '&#39;', '`': '&#96;',
    }[ch]));
}
function formatExperienceMarkdown(data) {
    const results = data && Array.isArray(data.results) ? data.results : [];
    const lines = [
        '# 项目共享经验查询结果（MCP 实时返回）',
        '',
        `- 传输通道：\`${escapeHtml(data && data.transport || 'mcp_streamable_http')}\`（retrieval_path=${escapeHtml(data && data.retrieval_path || 'mcp')}）`,
        `- 命中数量：${results.length}`,
        '- 可见范围：仅限同项目已审核发布且来源仍可见的摘要；不含私人会话原文。',
        '',
    ];
    if (results.length === 0) {
        lines.push('**未查询到已审核共享经验（count=0）。** 页面/插件不展示预置样例；刚提交的草稿需经 Web 审核员批准后才能被检索。', '');
        return lines.join('\n');
    }
    results.forEach((item, idx) => {
        lines.push(`## ${idx + 1}. ${escapeHtml(item.title || '(无标题)')}`, `- 版本：v${escapeHtml(item.version)}　|　来源编号：\`${escapeHtml(item.source_doc_id)}\`　|　提案 ID：\`${escapeHtml(item.id)}\``, `- 发布状态：${escapeHtml(item.visibility || 'workspace')} · ${escapeHtml(item.published_at || '')}`, '', escapeHtml(item.summary || ''), '', '---', '');
    });
    return lines.join('\n');
}
exports.formatExperienceMarkdown = formatExperienceMarkdown;
class ProjectMemoryMcpClient {
    constructor(options) {
        this.nextId = 1;
        let u;
        try {
            u = new URL(options.baseUrl);
        }
        catch (e) {
            throw new ProjectMemoryMcpError('无效的 MCP 服务地址', 'config_error');
        }
        if (u.protocol !== 'http:' && u.protocol !== 'https:') {
            throw new ProjectMemoryMcpError('MCP 服务地址仅支持 http/https', 'config_error');
        }
        if (u.username || u.password) {
            throw new ProjectMemoryMcpError('禁止在 URL 中内嵌用户名或密码', 'config_error');
        }
        this.endpoint = `${u.origin}${exports.PROJECT_MEMORY_MCP_PATH}`;
        this.tokenProvider = options.tokenProvider;
        this.timeoutMs = options.timeoutMs && options.timeoutMs > 0 ? options.timeoutMs : 15000;
        this.httpPost = options.httpPost || ((url, data, config) => axios_1.default.post(url, data, config));
    }
    validateArgs(toolName, args) {
        if (!exports.ALLOWED_PROJECT_TOOLS.has(toolName)) {
            throw new ProjectMemoryMcpError(`工具 "${toolName}" 未在项目记忆 MCP 白名单内（审批/成员管理仅限 Web）`, 'tool_not_allowed');
        }
        for (const key of Object.keys(args || {})) {
            if (FORBIDDEN_IDENTITY_ARGS.has(key)) {
                throw new ProjectMemoryMcpError(`禁止通过工具参数传入身份字段 ${key}，身份只取登录 JWT`, 'identity_spoof_blocked');
            }
        }
    }
    async callTool(toolName, args) {
        this.validateArgs(toolName, args || {});
        const rawToken = await this.tokenProvider();
        const token = String(rawToken || '').trim();
        if (!token) {
            throw new ProjectMemoryMcpError('尚未设置登录 JWT，请先运行 “Context Keeper: 设置项目记忆登录 JWT” 命令', 'auth_missing');
        }
        const body = {
            jsonrpc: '2.0',
            id: this.nextId++,
            method: 'tools/call',
            params: { name: toolName, arguments: args || {} },
        };
        let resp;
        try {
            resp = await this.httpPost(this.endpoint, body, {
                headers: {
                    'Content-Type': 'application/json',
                    Accept: 'application/json',
                    Authorization: `Bearer ${token}`,
                },
                timeout: this.timeoutMs,
                validateStatus: () => true,
            });
        }
        catch (err) {
            const isTimeout = err && (err.code === 'ECONNABORTED' || err.code === 'ETIMEDOUT');
            throw new ProjectMemoryMcpError(isTimeout ? `MCP 请求超时（${this.timeoutMs}ms）` : `MCP 服务未接通（网络连接失败）`, isTimeout ? 'timeout' : 'network_error', 0);
        }
        const data = resp.data || {};
        if (resp.status !== 200) {
            throw new ProjectMemoryMcpError(redact(data.error || data.message || `MCP 端点返回 HTTP ${resp.status}`, token), resp.status === 401 || resp.status === 403 ? 'forbidden' : 'http_error', resp.status);
        }
        if (data.error) {
            throw new ProjectMemoryMcpError(redact(data.error.message || 'JSON-RPC 错误', token), 'rpc_error', resp.status);
        }
        const result = data.result;
        if (!result || typeof result !== 'object' || !Array.isArray(result.content)) {
            throw new ProjectMemoryMcpError('MCP tools/call 返回结构不完整', 'protocol_error', resp.status);
        }
        let sc = result.structuredContent;
        if (!sc || typeof sc !== 'object') {
            const textBlock = result.content.find((b) => b && b.type === 'text' && typeof b.text === 'string');
            if (textBlock) {
                try {
                    sc = JSON.parse(textBlock.text);
                }
                catch (e) {
                    sc = null;
                }
            }
        }
        if (result.isError === true || (sc && sc.success === false)) {
            const statusCode = sc && typeof sc.status_code === 'number' ? sc.status_code : 0;
            throw new ProjectMemoryMcpError(redact((sc && sc.error) || 'MCP 工具返回 isError=true', token), 'tool_error', statusCode);
        }
        if (!sc || typeof sc !== 'object') {
            throw new ProjectMemoryMcpError('MCP 工具返回缺少 JSON 结果', 'protocol_error', resp.status);
        }
        return sc;
    }
    async queryExperience(query, limit = 10, workspaceId) {
        const args = { query: String(query || '') };
        if (limit && limit > 0)
            args.limit = limit;
        if (workspaceId)
            args.workspace_id = workspaceId;
        return this.callTool(exports.TOOL_QUERY_EXPERIENCE, args);
    }
    async submitDraft(input) {
        const args = {
            source_session_id: String(input.sourceSessionId || ''),
            source_doc_id: String(input.sourceDocId || ''),
            title: String(input.title || ''),
            summary: String(input.summary || ''),
        };
        if (input.sourceContentHash)
            args.source_content_hash = input.sourceContentHash;
        if (input.workspaceId)
            args.workspace_id = input.workspaceId;
        return this.callTool(exports.TOOL_SUBMIT_DRAFT, args);
    }
}
exports.ProjectMemoryMcpClient = ProjectMemoryMcpClient;
//# sourceMappingURL=projectMemoryMcp.js.map