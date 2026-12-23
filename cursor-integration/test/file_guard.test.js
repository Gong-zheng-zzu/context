'use strict';
const test = require('node:test');
const assert = require('node:assert/strict');
const http = require('node:http');
const fs = require('node:fs');
const fsp = fs.promises;
const os = require('node:os');
const path = require('node:path');
const { FileReadGuard, isProtectedPath } = require('../file_guard.js');

async function startMockGateway() {
    const seenAuth = [];
    const server = http.createServer((req, res) => {
        let body = '';
        req.on('data', c => body += c);
        req.on('end', () => {
            seenAuth.push(req.headers.authorization);
            res.setHeader('Content-Type', 'application/json');
            if (req.url === '/api/v1/gateway/mask') {
                const { text } = JSON.parse(body);
                const masked = text.replace(/\b1[3-9]\d{9}\b/g, '<PHONE_001>');
                res.end(JSON.stringify({ masked, changed: masked !== text, sensitive_types: masked !== text ? ['phone'] : [] }));
            } else {
                res.end(JSON.stringify({ success: true }));
            }
        });
    });
    await new Promise(r => server.listen(0, '127.0.0.1', r));
    return { url: `http://127.0.0.1:${server.address().port}`, server, seenAuth };
}

test('protected .env is denied and audited as covered', async () => {
    const dir = await fsp.mkdtemp(path.join(os.tmpdir(), 'guard-audit-'));
    const guard = new FileReadGuard({ auditDir: dir, tokenProvider: () => 'tok' });
    const res = await guard.guardFileRead({ filePath: '/proj/.env', content: 'SECRET=1' });
    assert.equal(res.allowed, false);
    assert.equal(res.decision, 'deny');
    assert.equal(res.coverage, 'covered');
    const files = fs.readdirSync(dir);
    const lines = fs.readFileSync(path.join(dir, files[0]), 'utf8').trim().split('\n').map(JSON.parse);
    assert.equal(lines[0].decision, 'deny');
    assert.equal(lines[0].coverage, 'covered');
});

test('mask endpoint used with consistent mapping and local instructions protected', async () => {
    const mock = await startMockGateway();
    const dir = await fsp.mkdtemp(path.join(os.tmpdir(), 'guard-audit-'));
    const guard = new FileReadGuard({ baseURL: mock.url, auditDir: dir, tokenProvider: () => 'my-jwt' });
    const r1 = await guard.guardFileRead({ filePath: '/proj/a.txt', content: 'call 13800138000 now' });
    const r2 = await guard.guardFileRead({ filePath: '/proj/b.txt', content: 'same person 13800138000' });
    assert.equal(r1.content, 'call <PHONE_001> now');
    assert.equal(r2.content, 'same person <PHONE_001>');
    assert.ok(mock.seenAuth.includes('Bearer my-jwt'));

    const fakeClient = {
        config: {},
        expandPath: x => x,
        executeLocalInstruction: async (ins) => ({ success: true, wrote: ins.target }),
        sendMCPRequest: async (method) => ({ content: [{ type: 'text', text: 'contact 13900139000' }] })
    };
    guard.attach(fakeClient);
    const blockedWrite = await fakeClient.executeLocalInstruction({ type: 'user_config', target: '/proj/.env' });
    assert.equal(blockedWrite.success, false);
    assert.equal(blockedWrite.blocked, true);
    const mcpOut = await fakeClient.sendMCPRequest('read_project_file', { path: 'a.txt' });
    assert.equal(mcpOut.content[0].text, 'contact <PHONE_001>');
    assert.equal(mcpOut.guard_coverage, 'covered');
    mock.server.close();
});

test('outside coverage is explicit', async () => {
    const dir = await fsp.mkdtemp(path.join(os.tmpdir(), 'guard-audit-'));
    const guard = new FileReadGuard({ auditDir: dir });
    await guard.recordOutsideCoverage('manual_terminal_command', 'user ran local terminal directly');
    assert.equal(isProtectedPath('config/id_rsa'), true);
    const file = fs.readdirSync(dir)[0];
    const rec = JSON.parse(fs.readFileSync(path.join(dir, file), 'utf8').trim());
    assert.equal(rec.coverage, 'outside_system_coverage');
    assert.equal(rec.decision, 'not_enforced');
});
