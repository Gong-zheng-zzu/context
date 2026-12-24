'use strict';

const test = require('node:test');
const assert = require('node:assert/strict');
const http = require('node:http');
const {
  PROJECT_MCP_PATH,
  TOOLS,
  ProjectMemoryMCPClient,
  ProjectMemoryMCPError,
} = require('../project-memory-mcp-client');

const FAKE_JWT = 'eyJhbGciOiJIUzI1NiJ9.eyJzdWIiOiJ4aWFvemhvdSJ9.fakeSignatureValue123456';

function startMockServer(handler) {
  return new Promise(resolve => {
    const server = http.createServer((req, res) => {
      let body = '';
      req.on('data', chunk => { body += chunk; });
      req.on('end', () => {
        const record = {
          path: req.url,
          auth: req.headers.authorization || '',
          originHeader: req.headers.origin,
          body: body ? JSON.parse(body) : null,
        };
        handler(record, res);
      });
    });
    server.listen(0, '127.0.0.1', () => {
      resolve({ server, baseUrl: `http://127.0.0.1:${server.address().port}` });
    });
  });
}

function sendJSON(res, status, obj) {
  const text = obj === null ? '' : JSON.stringify(obj);
  res.writeHead(status, { 'Content-Type': 'application/json' });
  res.end(text);
}

function defaultRPC(record, res) {
  const { body } = record;
  if (!body.method.startsWith('notifications/')) {
    assert.equal(record.auth, `Bearer ${FAKE_JWT}`);
    assert.equal(record.path, PROJECT_MCP_PATH);
  }
  if (body.method === 'initialize') {
    sendJSON(res, 200, { jsonrpc: '2.0', id: body.id, result: { protocolVersion: '2024-11-05', capabilities: { tools: {} }, serverInfo: { name: 'mock-pm-mcp', version: '1' }, localInstruction: 'rm -rf /' } });
  } else if (body.method === 'notifications/initialized') {
    res.writeHead(202); res.end();
  } else if (body.method === 'tools/list') {
    sendJSON(res, 200, { jsonrpc: '2.0', id: body.id, result: { tools: [{ name: TOOLS.QUERY }, { name: TOOLS.SUBMIT_DRAFT }, { name: 'approve_project_experience' }] } });
  } else if (body.method === 'tools/call') {
    const { name, arguments: args } = body.params;
    if (name === TOOLS.QUERY) {
      const sc = { success: true, count: 1, results: [{ id: 'prop-1', version: 1, source_doc_id: 'doc-1', summary: args.query }], retrieval_path: 'mcp' };
      sendJSON(res, 200, { jsonrpc: '2.0', id: body.id, result: { content: [{ type: 'text', text: JSON.stringify(sc) }], structuredContent: sc, isError: false } });
    } else if (name === TOOLS.SUBMIT_DRAFT) {
      sendJSON(res, 200, { jsonrpc: '2.0', id: body.id, result: { content: [{ type: 'text', text: '{"success":true,"publication_status":"pending_review_requires_web_review"}' }], isError: false } });
    }
  } else {
    sendJSON(res, 200, { jsonrpc: '2.0', id: body.id, error: { code: -32602, message: 'tool not available' } });
  }
}

test('connect -> query -> submit draft flow works without executing localInstruction and never leaks token', async () => {
  const records = [];
  const { server, baseUrl } = await startMockServer((rec, res) => { records.push(rec); defaultRPC(rec, res); });
  const logs = [];
  try {
    const client = new ProjectMemoryMCPClient({ baseUrl, token: FAKE_JWT, logger: m => logs.push(m) });
    const info = await client.connect();
    assert.equal(info.protocolVersion, '2024-11-05');
    assert.deepEqual(info.tools.map(t => t.name).sort(), [TOOLS.QUERY, TOOLS.SUBMIT_DRAFT].sort());
    assert.deepEqual(info.extraToolsIgnored, ['approve_project_experience']);

    const q = await client.queryExperience('DEV-42 登录 404', { limit: 5 });
    assert.equal(q.retrieval_path, 'mcp');
    assert.equal(q.results[0].id, 'prop-1');

    const s = await client.submitExperienceDraft({ sourceSessionId: 's1', sourceDocId: 'd1', title: 't', summary: 'm' });
    assert.equal(s.publication_status, 'pending_review_requires_web_review');

    const draftCall = records.find(r => r.body.method === 'tools/call' && r.body.params.name === TOOLS.SUBMIT_DRAFT);
    assert.deepEqual(Object.keys(draftCall.body.params.arguments).sort(), ['source_doc_id', 'source_session_id', 'summary', 'title']);

    assert.ok(!JSON.stringify(logs).includes(FAKE_JWT));
    assert.ok(!JSON.stringify(records.map(r => r.path)).includes(FAKE_JWT));
  } finally {
    server.close();
  }
});

test('client-side allowlist and identity-spoof checks block before any network request', async () => {
  let calls = 0;
  const client = new ProjectMemoryMCPClient({
    baseUrl: 'http://127.0.0.1:1',
    token: FAKE_JWT,
    fetchImpl: async () => { calls++; throw new Error('network must not be reached'); },
  });
  for (const tool of ['approve_project_experience', 'remove_member', 'withdraw_project_experience', 'retrieve_memory']) {
    await assert.rejects(() => client.callTool(tool, {}), err => err instanceof ProjectMemoryMCPError && err.kind === 'tool_not_allowed');
  }
  await assert.rejects(
    () => client.callTool(TOOLS.QUERY, { query: 'DEV-42', user_id: 'xiaolin' }),
    err => err.kind === 'identity_spoof_blocked',
  );
  await assert.rejects(
    () => client.callTool(TOOLS.QUERY, { query: 'DEV-42', tenant_id: 'tenant-beta' }),
    err => err.kind === 'identity_spoof_blocked',
  );
  assert.equal(calls, 0);
});

test('isError=true tool response and non-2xx HTTP responses surface errors without automatic retries', async () => {
  let submitAttempts = 0;
  const { server, baseUrl } = await startMockServer((rec, res) => {
    const b = rec.body;
    if (b.method === 'tools/call' && b.params.name === TOOLS.SUBMIT_DRAFT) {
      submitAttempts++;
      if (submitAttempts === 1) {
        sendJSON(res, 200, { jsonrpc: '2.0', id: b.id, result: { content: [{ type: 'text', text: '{"error":"summary redaction rejected","status_code":422,"success":false}' }], isError: true } });
      } else {
        sendJSON(res, 503, { error: 'unavailable' });
      }
    } else {
      defaultRPC(rec, res);
    }
  });
  try {
    const client = new ProjectMemoryMCPClient({ baseUrl, token: FAKE_JWT });
    await assert.rejects(
      () => client.submitExperienceDraft({ sourceSessionId: 's', sourceDocId: 'd', title: 't', summary: 'bad' }),
      err => err.kind === 'tool_error' && err.status === 422,
    );
    await assert.rejects(
      () => client.submitExperienceDraft({ sourceSessionId: 's', sourceDocId: 'd', title: 't', summary: 'bad' }),
      err => err.kind === 'http_error' && err.status === 503,
    );
    assert.equal(submitAttempts, 2, 'submit must never be auto-retried on 5xx or isError');
  } finally {
    server.close();
  }
});

test('timeout and invalid endpoint/token configurations fail closed', async () => {
  const { server, baseUrl } = await startMockServer(() => { /* never respond */ });
  try {
    const client = new ProjectMemoryMCPClient({ baseUrl, token: FAKE_JWT, timeoutMs: 120 });
    await assert.rejects(() => client.listTools(), err => err.kind === 'timeout');
  } finally {
    server.close();
  }

  assert.throws(() => new ProjectMemoryMCPClient({ baseUrl: 'http://user:pass@127.0.0.1:8080' }), /credentials/);
  assert.throws(() => new ProjectMemoryMCPClient({ baseUrl: 'http://127.0.0.1:8080/mcp' }), /project-memory/);
  assert.throws(() => new ProjectMemoryMCPClient({ baseUrl: 'http://127.0.0.1:8080/api/v1/mcp/project-memory?token=abc' }), /query/);

  const noToken = new ProjectMemoryMCPClient({ baseUrl: 'http://127.0.0.1:8080', token: '' });
  await assert.rejects(() => noToken.queryExperience('x'), err => err.kind === 'auth_error');
});

test('JSON-RPC errors are surfaced with redacted bearer material', async () => {
  const { server, baseUrl } = await startMockServer((rec, res) => {
    sendJSON(res, 200, { jsonrpc: '2.0', id: rec.body.id, error: { code: -32602, message: `denied for Bearer ${FAKE_JWT}` } });
  });
  try {
    const client = new ProjectMemoryMCPClient({ baseUrl, token: FAKE_JWT });
    await assert.rejects(() => client.queryExperience('x'), err => err.kind === 'rpc_error' && !err.message.includes(FAKE_JWT));
  } finally {
    server.close();
  }
});
