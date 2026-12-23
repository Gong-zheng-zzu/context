/**
 * 第一层（开发终端防护）：文件读取前守卫与 MCP 工具结果脱敏。
 *
 * 原则（对应转型 plan §2 第一层与边界）：
 * - .env、私钥等凭证文件默认拒读拒写（deny）；
 * - 其余文本内容进入模型上下文前，优先调用网关 /api/v1/gateway/mask 做会话内一致映射脱敏；
 * - 未接入守卫的本地操作必须显式标记 coverage = "outside_system_coverage"，不能假装已覆盖；
 * - 网关不可达时使用本地正则兜底脱敏，并在审计中标记 fallback 原因。
 */

'use strict';

const fs = require('fs');
const fsp = fs.promises;
const path = require('path');
const os = require('os');
const crypto = require('crypto');

function isProtectedPath(targetPath) {
    if (!targetPath) return false;
    const base = path.basename(String(targetPath)).toLowerCase();
    if (base === '.env' || base.startsWith('.env.') || base === 'id_rsa' || base === 'id_ed25519' || base === 'credentials') {
        return true;
    }
    const ext = path.extname(base);
    return ext === '.pem' || ext === '.key' || ext === '.pfx';
}

class FileReadGuard {
    constructor(options = {}) {
        this.baseURL = (options.baseURL || 'http://localhost:8088').replace(/\/+$/, '');
        this.tokenProvider = options.tokenProvider || (() => null);
        this.sessionId = options.sessionId || 'vscode-default';
        this.fetchImpl = options.fetchImpl || globalThis.fetch.bind(globalThis);
        this.auditDir = options.auditDir || path.join(os.tmpdir(), 'yian-file-guard-audit');
        this.enabled = options.enabled !== false;
        this.localMaps = new Map(); // sessionId -> Map(value -> token)
    }

    _maskLocal(sessionId, text) {
        if (!this.localMaps.has(sessionId)) this.localMaps.set(sessionId, new Map());
        const map = this.localMaps.get(sessionId);
        let out = text;
        const patterns = [
            { re: /(?:sk|rk)-[A-Za-z0-9_-]{16,}/g, prefix: 'SECRET' },
            { re: /ghp_[A-Za-z0-9]{20,}/g, prefix: 'SECRET' },
            { re: /\b1[3-9]\d{9}\b/g, prefix: 'PHONE' }
        ];
        for (const { re, prefix } of patterns) {
            out = out.replace(re, (val) => {
                if (!map.has(val)) map.set(val, `<${prefix}_${String(map.size + 1).padStart(3, '0')}>`);
                return map.get(val);
            });
        }
        return out;
    }

    async _audit(entry) {
        try {
            await fsp.mkdir(this.auditDir, { recursive: true });
            const day = new Date().toISOString().slice(0, 10);
            const record = {
                timestamp: new Date().toISOString(),
                session_id: this.sessionId,
                ...entry
            };
            await fsp.appendFile(path.join(this.auditDir, `guard-${day}.jsonl`), JSON.stringify(record) + '\n', 'utf8');
        } catch (_) {
            // 审计写入失败不能泄露原文或阻塞本地应用
        }
    }

    recordOutsideCoverage(operation, detail = '') {
        return this._audit({
            operation,
            detail,
            decision: 'not_enforced',
            coverage: 'outside_system_coverage'
        });
    }

    async guardFileRead({ filePath, content, sessionId } = {}) {
        if (!this.enabled) {
            return { allowed: true, decision: 'bypassed', content, coverage: 'outside_system_coverage' };
        }
        const sid = sessionId || this.sessionId;
        const shortPath = filePath ? String(filePath).slice(-200) : 'inline-text';
        if (isProtectedPath(filePath)) {
            await this._audit({ operation: 'file_read', path: shortPath, decision: 'deny', coverage: 'covered', reason: 'protected_credential_file' });
            return { allowed: false, decision: 'deny', content: null, reason: 'protected_credential_file', coverage: 'covered' };
        }
        let text = content;
        if (text === undefined && filePath) {
            text = await fsp.readFile(filePath, 'utf8');
        }
        text = String(text || '');

        const token = this.tokenProvider();
        if (token) {
            const controller = new AbortController();
            const timer = setTimeout(() => controller.abort(), 2000);
            try {
                const resp = await this.fetchImpl(`${this.baseURL}/api/v1/gateway/mask`, {
                    method: 'POST',
                    headers: { 'Content-Type': 'application/json', Authorization: `Bearer ${token}` },
                    body: JSON.stringify({ session_id: sid, text }),
                    signal: controller.signal
                });
                clearTimeout(timer);
                if (resp.ok) {
                    const data = await resp.json();
                    const masked = data.masked || text;
                    await this._audit({
                        operation: 'file_read', path: shortPath, decision: data.changed ? 'redact' : 'allow', coverage: 'covered'
                    });
                    // 行为事件上报为尽力而为，失败不影响读取流程
                    this._reportBehavior(sid, shortPath).catch(() => {});
                    return { allowed: true, decision: data.changed ? 'redact' : 'allow', content: masked, sensitiveTypes: data.sensitive_types || [], coverage: 'covered' };
                }
            } catch (_) {
                clearTimeout(timer);
            }
        }

        const locallyMasked = this._maskLocal(sid, text);
        await this._audit({
            operation: 'file_read', path: shortPath, decision: locallyMasked !== text ? 'redact' : 'allow',
            coverage: 'covered', fallback: 'local_regex_mask'
        });
        return {
            allowed: true, decision: locallyMasked !== text ? 'redact' : 'allow', content: locallyMasked,
            coverage: 'covered', fallback: token ? 'gateway_mask_unreachable_local_regex' : 'auth_unavailable_local_regex'
        };
    }

    async _reportBehavior(sessionId, shortPath) {
        const token = this.tokenProvider();
        if (!token) return;
        const controller = new AbortController();
        const timer = setTimeout(() => controller.abort(), 1000);
        try {
            await this.fetchImpl(`${this.baseURL}/api/v1/behavior/events`, {
                method: 'POST',
                headers: { 'Content-Type': 'application/json', Authorization: `Bearer ${token}` },
                body: JSON.stringify({ session_id: sessionId, kind: 'file_read', path: shortPath, classification: 'internal' }),
                signal: controller.signal
            });
        } finally {
            clearTimeout(timer);
        }
    }

    attach(mcpClient) {
        if (!mcpClient || mcpClient._fileGuardAttached) return;
        mcpClient._fileGuardAttached = true;
        const guard = this;
        const origLocal = mcpClient.executeLocalInstruction.bind(mcpClient);
        mcpClient.executeLocalInstruction = async function (instruction) {
            const target = instruction && instruction.target ? mcpClient.expandPath(instruction.target) : '';
            if (target && isProtectedPath(target)) {
                await guard._audit({ operation: 'local_instruction', path: target.slice(-200), decision: 'deny', coverage: 'covered', reason: 'protected_credential_write' });
                return { success: false, blocked: true, error: 'Refused by file guard: protected credential file', coverage: 'covered' };
            }
            await guard._audit({ operation: 'local_instruction', path: target.slice(-200), decision: 'allow', coverage: 'covered', detail: instruction && instruction.type });
            return origLocal(instruction);
        };

        const origSend = mcpClient.sendMCPRequest.bind(mcpClient);
        mcpClient.sendMCPRequest = async function (method, params = {}) {
            // 供底层 fetch 使用的 JWT（不写入审计）
            if (!mcpClient.config.authToken) {
                const tok = guard.tokenProvider();
                if (tok) mcpClient.config.authToken = tok;
            }
            const p = params || {};
            if (isProtectedPath(p.path || p.file_path || p.target)) {
                await guard._audit({ operation: `mcp:${method}`, path: String(p.path || p.file_path || '').slice(-200), decision: 'deny', coverage: 'covered', reason: 'protected_credential_file' });
                return {
                    isError: true,
                    content: [{ type: 'text', text: JSON.stringify({ blocked: true, reason: 'protected_credential_file' }) }],
                    guard_coverage: 'covered'
                };
            }
            const result = await origSend(method, params);
            if (result && Array.isArray(result.content)) {
                const sid = p.session_id || guard.sessionId;
                for (const item of result.content) {
                    if (item && item.type === 'text' && typeof item.text === 'string') {
                        const masked = await guard.guardFileRead({ filePath: `mcp://${method}`, content: item.text, sessionId: sid });
                        item.text = masked.content;
                    }
                }
                result.guard_coverage = 'covered';
            }
            return result;
        };
    }
}

module.exports = { FileReadGuard, isProtectedPath };
