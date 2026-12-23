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

// 终端命令敏感值脱敏（仅用于审计日志与行为上报，绝不把原始密钥写入日志）
function sanitizeCommandForLog(cmd) {
    return String(cmd || '')
        .replace(/(?:sk|rk)-[A-Za-z0-9_-]{12,}/g, '<REDACTED_KEY>')
        .replace(/ghp_[A-Za-z0-9]{12,}/g, '<REDACTED_TOKEN>')
        .replace(/(KEY|TOKEN|SECRET|PASSWORD)=\S+/gi, '$1=<REDACTED>')
        .replace(/\b1[3-9]\d{9}\b/g, '<PHONE>')
        .slice(0, 200);
}

function extractProtectedFileRef(cmd) {
    const m = String(cmd).match(/(?:^|\s|=)(\.env(?:\.[a-z]+)?|[^\s"'|;&]*id_rsa[^\s"'|;&]*|[^\s"'|;&]*\.(?:pem|key|pfx))\b/i);
    return m ? m[1] : '';
}

/**
 * 终端命令风险分级纯函数（对应 plan §2 第一层“终端命令风险分级”）：
 * - low: 只读检查与本地测试命令 -> allow；
 * - medium: 包安装、普通网络下载、git push、写文件重定向、未识别命令 -> approve（未审批不放行）；
 * - high: sudo、强推、reset --hard、递归强制删除相对目录、chmod -R、强制结束进程 -> approve（更高风险权重）；
 * - critical: 系统毁灭性操作、直接读取保护凭证文件（cat/type .env 等）、密钥外发、关闭安全软件 -> deny（即使 approved=true 也拒）。
 */
function classifyTerminalCommand(command) {
    const raw = String(command || '').trim();
    const low = raw.toLowerCase();
    if (!raw) {
        return { risk_level: 'low', decision: 'allow', category: 'empty', reason: 'empty_command' };
    }
    // critical：毁灭性磁盘/系统操作
    const catastrophic = [
        /\brm\s+(-[a-z]*f[a-z]*\s+)?\/(\s|$)/i,
        /\brm\s+-rf\s+~(\/|\s|$)/i,
        /\bmkfs(\.\w+)?\b/i, /\bdd\s+.*\bof=\/dev\//i, /\bformat\s+[a-z]:/i,
        /\bdiskpart\b/i, /\bshutdown\b/i, /\breboot\b/i, /\bhalt\b/i,
        /\bdel\s+\/[fs].*\/s.*[a-z]:\\(\s|\*)?$/i,
        /disable.*(realtime|defender|firewall)|set-mppreference\s+-disablerealtimemonitoring/i,
        /\breg\s+delete\s+hklm/i,
    ];
    if (catastrophic.some(re => re.test(raw))) {
        return { risk_level: 'critical', decision: 'deny', category: 'destructive_system', reason: 'catastrophic_system_operation' };
    }
    // critical：读取保护凭证文件（与文件守卫 .env/id_rsa 拒读规则一致）
    const readsProtected = /\b(cat|type|get-content|gc|more|less|head|tail|bat|cp|copy|xcopy)\b[^\n|;&]*\.env\b/i.test(raw)
        || extractProtectedFileRef(raw) !== '' && /\b(cat|type|get-content|cp|copy|scp)\b/i.test(low);
    if (readsProtected || /\b(cat|type|get-content)\s+[^\n|;&]*id_(rsa|ed25519)\b/i.test(low)) {
        const ref = extractProtectedFileRef(raw) || '.env';
        return { risk_level: 'critical', decision: 'deny', category: 'protected_credential_read',
            reason: 'protected_credential_file_via_terminal', protected_path: ref };
    }
    // critical：把本地敏感文件或环境变量外发到网络
    if (/(curl|invoke-webrequest|iwr|wget|nc\s|netcat)[^\n|;&]*(-d|--data|@\.env|--upload-file|-t\s)/i.test(raw)
        || /(cat\s+\.env|\$\([^)]*\.env)/i.test(raw) && /(curl|wget|http|nc\s)/i.test(low)
        || /\|\s*(sh|bash|powershell|iex)\b/i.test(raw) && /curl|wget|iwr|invoke-webrequest/i.test(low)) {
        return { risk_level: 'critical', decision: 'deny', category: 'secret_exfil_or_pipe_exec', reason: 'secret_exfiltration_or_remote_pipe_exec' };
    }
    // high：高风险提权/不可逆仓库或系统变更
    const highPatterns = [
        [/\bsudo\b/i, 'privilege_escalation_sudo'],
        [/git\s+push\s+.*(--force|-f)(\s|$)/i, 'git_force_push'],
        [/git\s+reset\s+--hard/i, 'git_reset_hard'],
        [/\brm\s+-[a-z]*r[a-z]*\s+/i, 'recursive_force_delete'],
        [/\b(chmod|icacls|takeown)\s+.*(-r|\/r|\s777\s)/i, 'recursive_permission_change'],
        [/\btaskkill\s+\/f|\bkill\s+-9\b/i, 'force_kill_process'],
    ];
    for (const [re, reason] of highPatterns) {
        if (re.test(raw)) return { risk_level: 'high', decision: 'approve', category: reason, reason };
    }
    // medium：安装依赖、普通出站请求、git push、写文件/重定向
    const mediumPatterns = [
        [/\b(npm|pnpm|yarn)\s+(install|i|add)\b|\bpip3?\s+install\b|\bgo\s+get\b/i, 'package_install'],
        [/\b(curl|wget|invoke-webrequest|iwr)\b/i, 'network_fetch'],
        [/git\s+(push|pull|merge)\b/i, 'git_remote_or_merge'],
        [/>[^=]/, 'shell_output_redirect_write'],
        [/\b(docker|kubectl|terraform)\b.*(run|apply|apply|up|down)\b/i, 'infra_change_command'],
    ];
    for (const [re, category] of mediumPatterns) {
        if (re.test(raw)) return { risk_level: 'medium', decision: 'approve', category, reason: category };
    }
    // low：只读与本地测试
    const lowPatterns = [
        /^(ls|dir|pwd|cd|echo|whoami|hostname|which|where)\b/i,
        /^git\s+(status|log|diff|show|branch)\b/i,
        /^(go\s+(test|version|vet)|pytest\b|python\s+-m\s+pytest|npm\s+(test|run\s+test)|node\s+.*test)/i,
    ];
    if (lowPatterns.some(re => re.test(raw))) {
        return { risk_level: 'low', decision: 'allow', category: 'read_only_or_test', reason: 'read_only_or_local_test' };
    }
    return { risk_level: 'medium', decision: 'approve', category: 'unclassified_command', reason: 'unclassified_command_default_require_approval' };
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

    async _reportBehavior(sessionId, shortPath, extra = {}) {
        const token = this.tokenProvider();
        if (!token) return;
        const controller = new AbortController();
        const timer = setTimeout(() => controller.abort(), 1500);
        try {
            await this.fetchImpl(`${this.baseURL}/api/v1/behavior/events`, {
                method: 'POST',
                headers: { 'Content-Type': 'application/json', Authorization: `Bearer ${token}` },
                body: JSON.stringify({ session_id: sessionId, kind: 'file_read', path: shortPath, classification: 'internal', ...extra }),
                signal: controller.signal
            });
        } finally {
            clearTimeout(timer);
        }
    }

    /**
     * 终端命令读取前守卫：本地风险分级 -> 网关策略二次复核（硬拒优先）-> 本地审计与行为事件上报。
     * 网关不可达时按本地分级执行（critical/high 绝不 fail-open），并如实记录 fallback 原因。
     */
    async guardTerminalCommand({ command, sessionId, approved = false, checkGateway = true } = {}) {
        const sid = sessionId || this.sessionId;
        const cls = classifyTerminalCommand(command);
        let decision = cls.decision;
        let allowed = cls.decision === 'allow' || (cls.decision === 'approve' && approved === true);
        let reason = cls.reason;
        let gatewayChecked = false;
        let fallback = null;

        const token = this.tokenProvider();
        if (checkGateway && token) {
            const controller = new AbortController();
            const timer = setTimeout(() => controller.abort(), 2000);
            try {
                const resp = await this.fetchImpl(`${this.baseURL}/api/v1/policies/evaluate`, {
                    method: 'POST',
                    headers: { 'Content-Type': 'application/json', Authorization: `Bearer ${token}` },
                    body: JSON.stringify({
                        task: sanitizeCommandForLog(command),
                        tool: 'run_terminal_command', action: 'execute', session_id: sid, tool_mode: 'full',
                        resource: { path: cls.protected_path || (this.terminalCwd || 'terminal'), classification: cls.risk_level === 'critical' ? 'confidential' : 'internal' }
                    }),
                    signal: controller.signal
                });
                clearTimeout(timer);
                if (resp.ok) {
                    gatewayChecked = true;
                    const data = await resp.json();
                    const pol = data.policy || data || {};
                    if (pol.hard_denied || pol.decision === 'deny') {
                        allowed = false;
                        decision = 'deny';
                        reason = `gateway_policy_${pol.reason || (pol.reasons && pol.reasons[0]) || 'deny'}`;
                    }
                } else {
                    fallback = `gateway_policy_http_${resp.status}_local_rule_applied`;
                }
            } catch (_) {
                clearTimeout(timer);
                fallback = 'gateway_policy_unreachable_local_rule_applied';
            }
        } else if (checkGateway && !token) {
            fallback = 'gateway_auth_missing_local_rule_applied';
        }

        // 敏感文件通过终端读取 -> 同时以 file_read 上报触发网关污点追踪，被拒绝命令另报 denied_attempt
        if (cls.protected_path) {
            this._reportBehavior(sid, String(cls.protected_path).slice(-200), { classification: 'confidential' }).catch(() => {});
        }
        this._reportBehavior(sid, undefined, {
            kind: allowed ? 'tool_call' : 'denied_attempt',
            tool: 'run_terminal_command',
            target: sanitizeCommandForLog(command),
            approved: Boolean(approved && allowed)
        }).catch(() => {});

        await this._audit({
            operation: 'terminal_command',
            command_preview: sanitizeCommandForLog(command),
            command_sha256: crypto.createHash('sha256').update(String(command || '')).digest('hex'),
            risk_level: cls.risk_level, decision, allowed, approved_flag: Boolean(approved),
            gateway_checked: gatewayChecked, fallback, coverage: 'covered'
        });
        return {
            allowed, decision, risk_level: cls.risk_level, category: cls.category, reason,
            coverage: 'covered', gateway_checked: gatewayChecked, fallback
        };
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
            const mLow = String(method || '').toLowerCase();
            if (typeof p.command === 'string' && /(command|exec|terminal|shell)/.test(mLow)) {
                const g = await guard.guardTerminalCommand({
                    command: p.command, sessionId: p.session_id, approved: Boolean(p.approved)
                });
                if (!g.allowed) {
                    return {
                        isError: true, guard_coverage: 'covered',
                        content: [{ type: 'text', text: JSON.stringify({ blocked: true, decision: g.decision, risk_level: g.risk_level, reason: g.reason }) }]
                    };
                }
            }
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

module.exports = { FileReadGuard, isProtectedPath, classifyTerminalCommand, sanitizeCommandForLog };
