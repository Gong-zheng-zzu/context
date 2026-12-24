import axios from "axios";

export const PROJECT_MEMORY_MCP_PATH = '/api/v1/mcp/project-memory';
export const TOOL_QUERY_EXPERIENCE = 'query_project_experience';
export const TOOL_SUBMIT_DRAFT = 'submit_experience_draft';
export const ALLOWED_PROJECT_TOOLS: ReadonlySet<string> = new Set([
    TOOL_QUERY_EXPERIENCE,
    TOOL_SUBMIT_DRAFT,
]);

const FORBIDDEN_IDENTITY_ARGS = new Set([
    'user_id', 'userId', 'tenant_id', 'tenantId', 'author_id', 'role',
    'token', 'jwt', 'authorization', 'Authorization',
]);

export type HttpPostFn = (url: string, data: any, config: any) => Promise<{ status: number; data: any }>;

export interface ProjectMemoryMcpOptions {
    baseUrl: string;
    tokenProvider: () => Promise<string | undefined> | string | undefined;
    timeoutMs?: number;
    httpPost?: HttpPostFn;
}

export class ProjectMemoryMcpError extends Error {
    kind: string;
    status: number;

    constructor(message: string, kind: string, status: number = 0) {
        super(message);
        this.name = 'ProjectMemoryMcpError';
        this.kind = kind;
        this.status = status;
    }
}

export interface SubmitDraftInput {
    sourceSessionId: string;
    sourceDocId: string;
    title: string;
    summary: string;
    sourceContentHash?: string;
    workspaceId?: string;
}

function redact(message: string, token?: string): string {
    let out = String(message || '');
    if (token) out = out.split(token).join('[REDACTED]');
    out = out.replace(/Bearer\s+[A-Za-z0-9._~+/=-]+/gi, 'Bearer [REDACTED]');
    return out.slice(0, 300);
}

function escapeHtml(text: string): string {
    return String(text == null ? '' : text).replace(/[&<>"'`]/g, ch => ({
        '&': '&amp;', '<': '&lt;', '>': '&gt;', '"': '&quot;', "'": '&#39;', '`': '&#96;',
    } as Record<string, string>)[ch]);
}

export function formatExperienceMarkdown(data: any): string {
    const results = data && Array.isArray(data.results) ? data.results : [];
    const lines: string[] = [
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
    results.forEach((item: any, idx: number) => {
        lines.push(
            `## ${idx + 1}. ${escapeHtml(item.title || '(无标题)')}`,
            `- 版本：v${escapeHtml(item.version)}　|　来源编号：\`${escapeHtml(item.source_doc_id)}\`　|　提案 ID：\`${escapeHtml(item.id)}\``,
            `- 发布状态：${escapeHtml(item.visibility || 'workspace')} · ${escapeHtml(item.published_at || '')}`,
            '',
            escapeHtml(item.summary || ''),
            '',
            '---',
            '',
        );
    });
    return lines.join('\n');
}

export class ProjectMemoryMcpClient {
    private endpoint: string;
    private tokenProvider: () => Promise<string | undefined> | string | undefined;
    private timeoutMs: number;
    private httpPost: HttpPostFn;
    private nextId: number = 1;

    constructor(options: ProjectMemoryMcpOptions) {
        let u: URL;
        try {
            u = new URL(options.baseUrl);
        } catch (e) {
            throw new ProjectMemoryMcpError('无效的 MCP 服务地址', 'config_error');
        }
        if (u.protocol !== 'http:' && u.protocol !== 'https:') {
            throw new ProjectMemoryMcpError('MCP 服务地址仅支持 http/https', 'config_error');
        }
        if (u.username || u.password) {
            throw new ProjectMemoryMcpError('禁止在 URL 中内嵌用户名或密码', 'config_error');
        }
        this.endpoint = `${u.origin}${PROJECT_MEMORY_MCP_PATH}`;
        this.tokenProvider = options.tokenProvider;
        this.timeoutMs = options.timeoutMs && options.timeoutMs > 0 ? options.timeoutMs : 15000;
        this.httpPost = options.httpPost || ((url, data, config) => axios.post(url, data, config));
    }

    private validateArgs(toolName: string, args: Record<string, any>): void {
        if (!ALLOWED_PROJECT_TOOLS.has(toolName)) {
            throw new ProjectMemoryMcpError(`工具 "${toolName}" 未在项目记忆 MCP 白名单内（审批/成员管理仅限 Web）`, 'tool_not_allowed');
        }
        for (const key of Object.keys(args || {})) {
            if (FORBIDDEN_IDENTITY_ARGS.has(key)) {
                throw new ProjectMemoryMcpError(`禁止通过工具参数传入身份字段 ${key}，身份只取登录 JWT`, 'identity_spoof_blocked');
            }
        }
    }

    async callTool(toolName: string, args: Record<string, any>): Promise<any> {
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

        let resp: { status: number; data: any };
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
        } catch (err: any) {
            const isTimeout = err && (err.code === 'ECONNABORTED' || err.code === 'ETIMEDOUT');
            throw new ProjectMemoryMcpError(
                isTimeout ? `MCP 请求超时（${this.timeoutMs}ms）` : `MCP 服务未接通（网络连接失败）`,
                isTimeout ? 'timeout' : 'network_error',
                0,
            );
        }

        const data = resp.data || {};
        if (resp.status !== 200) {
            throw new ProjectMemoryMcpError(
                redact(data.error || data.message || `MCP 端点返回 HTTP ${resp.status}`, token),
                resp.status === 401 || resp.status === 403 ? 'forbidden' : 'http_error',
                resp.status,
            );
        }
        if (data.error) {
            throw new ProjectMemoryMcpError(redact(data.error.message || 'JSON-RPC 错误', token), 'rpc_error', resp.status);
        }
        const result = data.result;
        if (!result || typeof result !== 'object' || !Array.isArray(result.content)) {
            throw new ProjectMemoryMcpError('MCP tools/call 返回结构不完整', 'protocol_error', resp.status);
        }
        let sc: any = result.structuredContent;
        if (!sc || typeof sc !== 'object') {
            const textBlock = result.content.find((b: any) => b && b.type === 'text' && typeof b.text === 'string');
            if (textBlock) {
                try { sc = JSON.parse(textBlock.text); } catch (e) { sc = null; }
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

    async queryExperience(query: string, limit: number = 10, workspaceId?: string): Promise<any> {
        const args: Record<string, any> = { query: String(query || '') };
        if (limit && limit > 0) args.limit = limit;
        if (workspaceId) args.workspace_id = workspaceId;
        return this.callTool(TOOL_QUERY_EXPERIENCE, args);
    }

    async submitDraft(input: SubmitDraftInput): Promise<any> {
        const args: Record<string, any> = {
            source_session_id: String(input.sourceSessionId || ''),
            source_doc_id: String(input.sourceDocId || ''),
            title: String(input.title || ''),
            summary: String(input.summary || ''),
        };
        if (input.sourceContentHash) args.source_content_hash = input.sourceContentHash;
        if (input.workspaceId) args.workspace_id = input.workspaceId;
        return this.callTool(TOOL_SUBMIT_DRAFT, args);
    }
}
