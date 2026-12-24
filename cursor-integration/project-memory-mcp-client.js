#!/usr/bin/env node

/**
 * 忆安项目共享记忆 —— 最小 Streamable HTTP MCP 适配器（D11/D12）
 *
 * 与旧 mcp-client.js 的区别：
 *  - 只连接专用端点 /api/v1/mcp/project-memory（不连接旧 /mcp 的 10 个会话工具）。
 *  - 客户端侧硬编码工具白名单：query_project_experience、submit_experience_draft。
 *    审批、撤回、成员管理与旧会话工具在本适配器中直接拒绝，不发出网络请求。
 *  - 身份仅来自调用方提供的 JWT（Authorization: Bearer ...）。拒绝在 arguments 中
 *    传入 user_id / userId / tenant_id / role 等身份字段。
 *  - 不执行服务端返回的任何 localInstruction / 脚本，也不自动重试写操作。
 *  - 日志与异常不输出 JWT、Authorization 头或完整凭证映射。
 *
 * 运行要求：Node.js >= 18（使用全局 fetch 与 AbortController），零第三方依赖。
 */

'use strict';

const PROJECT_MCP_PATH = '/api/v1/mcp/project-memory';
const PROTOCOL_VERSION = '2024-11-05';
const CLIENT_INFO = Object.freeze({ name: 'yian-project-memory-minimal-client', version: '1.0.0' });

const TOOLS = Object.freeze({
  QUERY: 'query_project_experience',
  SUBMIT_DRAFT: 'submit_experience_draft',
});
const ALLOWED_TOOLS = new Set([TOOLS.QUERY, TOOLS.SUBMIT_DRAFT]);
const FORBIDDEN_ARG_KEYS = new Set([
  'user_id', 'userId', 'tenant_id', 'tenantId', 'author_id', 'authorId',
  'role', 'project_role', 'jwt', 'token', 'authorization', 'Authorization',
]);

class ProjectMemoryMCPError extends Error {
  constructor(message, { kind = 'protocol_error', status = 0, code = 0, cause } = {}) {
    super(message);
    this.name = 'ProjectMemoryMCPError';
    this.kind = kind;
    this.status = status;
    this.code = code;
    if (cause) this.cause = cause;
  }
}

function redactText(value) {
  return String(value == null ? '' : value)
    .replace(/Bearer\s+[A-Za-z0-9._~+/=-]+/gi, 'Bearer [REDACTED]')
    .replace(/eyJ[A-Za-z0-9_-]{8,}\.[A-Za-z0-9_-]{8,}\.[A-Za-z0-9_-]{8,}/g, '[REDACTED_JWT]')
    .slice(0, 300);
}

function resolveEndpoint(input) {
  const raw = String(input || process.env.PROJECT_MEMORY_MCP_URL || 'http://127.0.0.1:8080').trim();
  let u;
  try {
    u = new URL(raw);
  } catch {
    throw new ProjectMemoryMCPError('invalid MCP endpoint URL', { kind: 'config_error' });
  }
  if (u.protocol !== 'http:' && u.protocol !== 'https:') {
    throw new ProjectMemoryMCPError('MCP endpoint must use http or https', { kind: 'config_error' });
  }
  if (u.username || u.password) {
    throw new ProjectMemoryMCPError('credentials must not be embedded in MCP endpoint URL', { kind: 'config_error' });
  }
  if (u.search || u.hash) {
    throw new ProjectMemoryMCPError('tokens or query parameters must not be placed in MCP endpoint URL', { kind: 'config_error' });
  }
  if (u.pathname === '' || u.pathname === '/') {
    u.pathname = PROJECT_MCP_PATH;
  } else if (u.pathname !== PROJECT_MCP_PATH) {
    throw new ProjectMemoryMCPError(`minimal adapter only connects to ${PROJECT_MCP_PATH}`, { kind: 'config_error' });
  }
  return u.toString();
}

function assertSafeArguments(toolName, args) {
  if (!ALLOWED_TOOLS.has(toolName)) {
    throw new ProjectMemoryMCPError(`tool "${redactText(toolName)}" is not allowed by the minimal client (web-only or legacy tool)`, { kind: 'tool_not_allowed' });
  }
  const obj = args && typeof args === 'object' && !Array.isArray(args) ? args : {};
  for (const key of Object.keys(obj)) {
    if (FORBIDDEN_ARG_KEYS.has(key)) {
      throw new ProjectMemoryMCPError(`identity override argument "${key}" is forbidden; identity comes from JWT only`, { kind: 'identity_spoof_blocked' });
    }
  }
}

async function loginWithRole({ baseUrl, userId, password, role, fetchImpl = globalThis.fetch, timeoutMs = 15000 }) {
  const origin = new URL(baseUrl);
  origin.pathname = origin.pathname.replace(/\/+$/, '') + '/api/role/login';
  origin.search = '';
  origin.hash = '';
  const controller = new AbortController();
  const timer = setTimeout(() => controller.abort(), timeoutMs);
  try {
    const resp = await fetchImpl(origin.toString(), {
      method: 'POST',
      headers: { 'Content-Type': 'application/json' },
      body: JSON.stringify({ user_id: userId, password, role }),
      signal: controller.signal,
    });
    const text = await resp.text();
    let body = {};
    try { body = text ? JSON.parse(text) : {}; } catch { body = {}; }
    const token = body.token || (body.data && body.data.token) || '';
    if (!resp.ok || !token) {
      throw new ProjectMemoryMCPError(`role login failed (HTTP ${resp.status})`, { kind: 'auth_error', status: resp.status });
    }
    return token;
  } catch (err) {
    if (err instanceof ProjectMemoryMCPError) throw err;
    throw new ProjectMemoryMCPError('role login request failed or timed out', { kind: 'auth_error', cause: err });
  } finally {
    clearTimeout(timer);
  }
}

class ProjectMemoryMCPClient {
  /**
   * @param {object} opts
   * @param {string} [opts.baseUrl] 服务 origin（如 http://127.0.0.1:8080）或完整 MCP 端点 URL
   * @param {string|Function} [opts.token] JWT 字符串或返回 JWT 的异步函数（从内存/外部可信登录态传入）
   * @param {Function} [opts.fetchImpl] 可注入的 fetch（测试用）
   * @param {number} [opts.timeoutMs] 单次请求超时（毫秒）
   * @param {Function} [opts.logger] 可选审计日志回调，仅收到无敏感元数据对象
   */
  constructor(opts = {}) {
    this.endpoint = resolveEndpoint(opts.baseUrl || opts.endpoint);
    this.tokenSource = opts.token || (() => process.env.PROJECT_MEMORY_MCP_TOKEN || '');
    this.fetchImpl = opts.fetchImpl || globalThis.fetch;
    this.timeoutMs = Number.isInteger(opts.timeoutMs) && opts.timeoutMs > 0 ? opts.timeoutMs : 15000;
    this.logger = typeof opts.logger === 'function' ? opts.logger : null;
    this._nextId = 1;
    this.initialized = false;
    this.tools = [];
    if (typeof this.fetchImpl !== 'function') {
      throw new ProjectMemoryMCPError('global fetch unavailable; use Node >= 18', { kind: 'config_error' });
    }
  }

  async _resolveToken() {
    const raw = typeof this.tokenSource === 'function' ? await this.tokenSource() : this.tokenSource;
    const token = String(raw || '').trim();
    if (!token) {
      throw new ProjectMemoryMCPError('missing JWT token; provide an authenticated token from login state', { kind: 'auth_error' });
    }
    return token;
  }

  async _rpc(method, params, { notification = false } = {}) {
    const token = await this._resolveToken();
    const isNotification = notification || method.startsWith('notifications/');
    const reqBody = { jsonrpc: '2.0', method };
    if (params !== undefined) reqBody.params = params;
    if (!isNotification) reqBody.id = this._nextId++;

    const controller = new AbortController();
    const timer = setTimeout(() => controller.abort(), this.timeoutMs);
    const started = Date.now();
    let status = 0;
    try {
      const resp = await this.fetchImpl(this.endpoint, {
        method: 'POST',
        headers: {
          'Content-Type': 'application/json',
          Accept: 'application/json',
          Authorization: `Bearer ${token}`,
        },
        body: JSON.stringify(reqBody),
        signal: controller.signal,
      });
      status = resp.status;
      const rawText = await resp.text();
      if (isNotification && (status === 202 || rawText.trim() === '')) {
        this._log({ event: 'mcp_rpc', method, http_status: status, duration_ms: Date.now() - started, ok: status >= 200 && status < 300 });
        if (status < 200 || status >= 300) {
          throw new ProjectMemoryMCPError(`MCP notification rejected (HTTP ${status})`, { kind: 'http_error', status });
        }
        return null;
      }
      if (status < 200 || status >= 300) {
        throw new ProjectMemoryMCPError(`MCP HTTP request failed (HTTP ${status})`, { kind: 'http_error', status });
      }
      let payload;
      try {
        payload = JSON.parse(rawText);
      } catch (cause) {
        throw new ProjectMemoryMCPError('MCP response is not valid JSON', { kind: 'protocol_error', status, cause });
      }
      if (payload && payload.jsonrpc !== '2.0') {
        throw new ProjectMemoryMCPError('MCP response missing jsonrpc=2.0', { kind: 'protocol_error', status });
      }
      if (payload && payload.error) {
        const code = Number(payload.error.code || 0);
        const err = new ProjectMemoryMCPError(redactText(payload.error.message || 'JSON-RPC error'), { kind: 'rpc_error', status, code });
        this._log({ event: 'mcp_rpc', method, http_status: status, duration_ms: Date.now() - started, ok: false, error_kind: err.kind, rpc_code: code });
        throw err;
      }
      this._log({ event: 'mcp_rpc', method, http_status: status, duration_ms: Date.now() - started, ok: true });
      return payload.result;
    } catch (err) {
      if (err instanceof ProjectMemoryMCPError) {
        this._log({ event: 'mcp_rpc', method, http_status: err.status || status, duration_ms: Date.now() - started, ok: false, error_kind: err.kind });
        throw err;
      }
      const isTimeout = err && err.name === 'AbortError';
      this._log({ event: 'mcp_rpc', method, http_status: status, duration_ms: Date.now() - started, ok: false, error_kind: isTimeout ? 'timeout' : 'network_error' });
      throw new ProjectMemoryMCPError(isTimeout ? `MCP request timed out after ${this.timeoutMs}ms` : 'MCP network request failed', {
        kind: isTimeout ? 'timeout' : 'network_error', cause: err,
      });
    } finally {
      clearTimeout(timer);
    }
  }

  _log(meta) {
    if (!this.logger) return;
    try {
      this.logger(Object.assign({ endpoint_path: new URL(this.endpoint).pathname }, meta));
    } catch (_) { /* logger must never break tool calls */ }
  }

  async connect() {
    const init = await this._rpc('initialize', {
      protocolVersion: PROTOCOL_VERSION,
      capabilities: {},
      clientInfo: { ...CLIENT_INFO },
    });
    if (!init || !init.serverInfo || !init.capabilities) {
      throw new ProjectMemoryMCPError('invalid initialize result from MCP server', { kind: 'protocol_error' });
    }
    await this._rpc('notifications/initialized', {}, { notification: true });
    const listed = await this._rpc('tools/list', {});
    const tools = listed && Array.isArray(listed.tools) ? listed.tools : [];
    const names = tools.map(t => t && t.name);
    for (const required of ALLOWED_TOOLS) {
      if (!names.includes(required)) {
        throw new ProjectMemoryMCPError(`MCP server missing required tool ${required}`, { kind: 'tool_surface_mismatch' });
      }
    }
    this.tools = tools.filter(t => t && ALLOWED_TOOLS.has(t.name));
    this.serverInfo = init.serverInfo;
    this.protocolVersion = init.protocolVersion || PROTOCOL_VERSION;
    this.initialized = true;
    return { serverInfo: this.serverInfo, protocolVersion: this.protocolVersion, tools: this.tools, extraToolsIgnored: names.filter(n => !ALLOWED_TOOLS.has(n)) };
  }

  async listTools() {
    const res = await this._rpc('tools/list', {});
    return (res && Array.isArray(res.tools) ? res.tools : []).filter(t => t && ALLOWED_TOOLS.has(t.name));
  }

  async callTool(toolName, args = {}) {
    assertSafeArguments(toolName, args);
    const res = await this._rpc('tools/call', { name: toolName, arguments: args });
    if (!res || typeof res !== 'object' || !Array.isArray(res.content)) {
      throw new ProjectMemoryMCPError('malformed MCP tools/call result', { kind: 'protocol_error' });
    }
    let data = null;
    if (res.structuredContent && typeof res.structuredContent === 'object') {
      data = res.structuredContent;
    } else {
      const textBlock = res.content.find(b => b && b.type === 'text' && typeof b.text === 'string');
      if (textBlock) {
        try { data = JSON.parse(textBlock.text); } catch (_) { data = null; }
      }
    }
    if (res.isError === true || (data && data.success === false)) {
      const sc = data && typeof data.status_code === 'number' ? data.status_code : 0;
      throw new ProjectMemoryMCPError(redactText((data && data.error) || `MCP tool ${toolName} returned isError=true`), {
        kind: 'tool_error', status: sc,
      });
    }
    if (data === null) {
      throw new ProjectMemoryMCPError('MCP tool result had neither structuredContent nor JSON text content', { kind: 'protocol_error' });
    }
    return { data, isError: false, rawContent: res.content.map(b => ({ type: b.type })) };
  }

  async queryExperience(query, { limit, workspaceId } = {}) {
    const args = { query: String(query || '') };
    if (limit !== undefined) args.limit = limit;
    if (workspaceId !== undefined) args.workspace_id = workspaceId;
    const { data } = await this.callTool(TOOLS.QUERY, args);
    return data;
  }

  async submitExperienceDraft({ sourceSessionId, sourceDocId, title, summary, sourceContentHash, workspaceId }) {
    const args = {
      source_session_id: String(sourceSessionId || ''),
      source_doc_id: String(sourceDocId || ''),
      title: String(title || ''),
      summary: String(summary || ''),
    };
    if (sourceContentHash !== undefined) args.source_content_hash = sourceContentHash;
    if (workspaceId !== undefined) args.workspace_id = workspaceId;
    const { data } = await this.callTool(TOOLS.SUBMIT_DRAFT, args);
    return data;
  }
}

function parseCli(argv) {
  const opts = { args: {} };
  let cmd = '';
  for (let i = 0; i < argv.length; i++) {
    const a = argv[i];
    const next = () => {
      if (i + 1 >= argv.length) throw new ProjectMemoryMCPError(`missing value for ${a}`, { kind: 'config_error' });
      return argv[++i];
    };
    if (!a.startsWith('--') && !cmd) { cmd = a; continue; }
    switch (a) {
      case '--base-url': opts.baseUrl = next(); break;
      case '--token': opts.token = next(); break;
      case '--user': opts.user = next(); break;
      case '--password': opts.password = next(); break;
      case '--role': opts.role = next(); break;
      case '--query': opts.query = next(); break;
      case '--limit': opts.limit = Number(next()); break;
      case '--workspace-id': opts.workspaceId = next(); break;
      case '--session': opts.session = next(); break;
      case '--doc': opts.doc = next(); break;
      case '--title': opts.title = next(); break;
      case '--summary': opts.summary = next(); break;
      default: throw new ProjectMemoryMCPError(`unknown CLI option ${redactText(a)}`, { kind: 'config_error' });
    }
  }
  opts.cmd = cmd;
  return opts;
}

async function runCli(argv = process.argv.slice(2)) {
  const opts = parseCli(argv);
  const baseUrl = opts.baseUrl || process.env.YIAN_BASE_URL || 'http://127.0.0.1:8080';
  let token = opts.token || process.env.PROJECT_MEMORY_MCP_TOKEN || '';
  if (!token && opts.user && opts.password && opts.role) {
    token = await loginWithRole({ baseUrl, userId: opts.user, password: opts.password, role: opts.role });
  }
  const client = new ProjectMemoryMCPClient({ baseUrl, token });
  const out = { ok: true, client: CLIENT_INFO.name, transport: 'mcp_streamable_http', model_used: false };
  if (opts.cmd === 'connect' || opts.cmd === 'list-tools') {
    const info = await client.connect();
    out.server_info = info.serverInfo;
    out.protocol_version = info.protocolVersion;
    out.tools = info.tools.map(t => t.name);
    out.extra_tools_ignored = info.extraToolsIgnored;
  } else if (opts.cmd === 'query') {
    const q = opts.query || 'DEV-42 登录 404';
    out.query = q;
    out.result = await client.queryExperience(q, { limit: opts.limit, workspaceId: opts.workspaceId });
  } else if (opts.cmd === 'submit') {
    out.result = await client.submitExperienceDraft({
      sourceSessionId: opts.session, sourceDocId: opts.doc, title: opts.title, summary: opts.summary, workspaceId: opts.workspaceId,
    });
  } else {
    throw new ProjectMemoryMCPError('usage: node project-memory-mcp-client.js <connect|query|submit> --base-url ... (--token ... | --user ... --password ... --role ...) [--query ...]', { kind: 'config_error' });
  }
  process.stdout.write(JSON.stringify(out, null, 2) + '\n');
  return out;
}

module.exports = {
  PROJECT_MCP_PATH,
  PROTOCOL_VERSION,
  TOOLS,
  ALLOWED_TOOLS,
  ProjectMemoryMCPClient,
  ProjectMemoryMCPError,
  loginWithRole,
};

if (require.main === module) {
  runCli().catch(err => {
    process.stdout.write(JSON.stringify({
      ok: false, client: CLIENT_INFO.name, model_used: false,
      error_kind: err.kind || 'error', status: err.status || 0, code: err.code || 0,
      error: redactText(err.message),
    }) + '\n');
    process.exitCode = 1;
  });
}
