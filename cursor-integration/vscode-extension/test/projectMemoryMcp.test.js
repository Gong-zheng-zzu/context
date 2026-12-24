'use strict';

const test = require('node:test');
const assert = require('node:assert/strict');
const http = require('node:http');
const Module = require('node:module');
const {
  ProjectMemoryMcpClient,
  ProjectMemoryMcpError,
  formatExperienceMarkdown,
} = require('../out/projectMemoryMcp');

const JWT = 'eyJhbGciOiJIUzI1NiJ9.eyJ1c2VyIjoieGlhb3pob3UifQ.sigPartLongEnough12345';

test('queryExperience calls dedicated MCP endpoint with Bearer JWT and returns structuredContent', async () => {
  const seen = [];
  const client = new ProjectMemoryMcpClient({
    baseUrl: 'http://127.0.0.1:19999/some/prefix',
    tokenProvider: async () => JWT,
    httpPost: async (url, body, config) => {
      seen.push({ url, body, config });
      const sc = { success: true, count: 1, results: [{ id: 'p1', title: 'DEV-42', version: 1, source_doc_id: 'd1', summary: 'use /api/v1/auth/token' }], transport: 'mcp_streamable_http', retrieval_path: 'mcp' };
      return { status: 200, data: { jsonrpc: '2.0', id: body.id, result: { structuredContent: sc, content: [{ type: 'text', text: JSON.stringify(sc) }], isError: false } } };
    },
  });
  const res = await client.queryExperience('DEV-42', 5);
  assert.equal(res.count, 1);
  assert.equal(res.retrieval_path, 'mcp');
  assert.equal(seen.length, 1);
  assert.equal(seen[0].url, 'http://127.0.0.1:19999/api/v1/mcp/project-memory');
  assert.equal(seen[0].config.headers.Authorization, `Bearer ${JWT}`);
  assert.deepEqual(seen[0].body.params.arguments, { query: 'DEV-42', limit: 5 });
});

test('client-side allowlist and identity spoof arguments are rejected before HTTP', async () => {
  let calls = 0;
  const client = new ProjectMemoryMcpClient({
    baseUrl: 'http://127.0.0.1:19999', tokenProvider: () => JWT,
    httpPost: async () => { calls++; return { status: 200, data: {} }; },
  });
  await assert.rejects(() => client.callTool('approve_project_experience', {}), e => e.kind === 'tool_not_allowed');
  await assert.rejects(() => client.callTool('query_project_experience', { query: 'x', user_id: 'other' }), e => e.kind === 'identity_spoof_blocked');
  await assert.rejects(() => client.callTool('query_project_experience', { query: 'x', tenant_id: 't2' }), e => e.kind === 'identity_spoof_blocked');
  assert.equal(calls, 0);
});

test('isError and HTTP 403 surface explicit status without leaking token in message', async () => {
  const client = new ProjectMemoryMcpClient({
    baseUrl: 'http://127.0.0.1:19999', tokenProvider: () => JWT,
    httpPost: async () => ({ status: 200, data: { jsonrpc: '2.0', id: 1, result: { isError: true, content: [{ type: 'text', text: '{"success":false,"status_code":403,"error":"not a project member"}' }] } } }),
  });
  await assert.rejects(() => client.queryExperience('DEV-42'), e => e instanceof ProjectMemoryMcpError && e.status === 403 && !e.message.includes(JWT));

  const http401 = new ProjectMemoryMcpClient({
    baseUrl: 'http://127.0.0.1:19999', tokenProvider: () => JWT,
    httpPost: async () => ({ status: 401, data: { error: `invalid token ${JWT}` } }),
  });
  await assert.rejects(() => http401.queryExperience('x'), e => e.status === 401 && !e.message.includes(JWT));
});

test('submitDraft maps fields to snake_case and formatExperienceMarkdown escapes HTML and handles empty', async () => {
  let bodySeen = null;
  const client = new ProjectMemoryMcpClient({
    baseUrl: 'http://127.0.0.1:19999', tokenProvider: () => JWT,
    httpPost: async (url, body) => { bodySeen = body; return { status: 200, data: { jsonrpc: '2.0', id: body.id, result: { isError: false, content: [{ type: 'text', text: '{"success":true,"proposal":{"id":"d9","state":"pending_review"},"publication_status":"pending_review_requires_web_review"}' }] } } }; },
  });
  const r = await client.submitDraft({ sourceSessionId: 's1', sourceDocId: 'd1', title: 'T', summary: 'S' });
  assert.equal(r.publication_status, 'pending_review_requires_web_review');
  assert.deepEqual(bodySeen.params.arguments, { source_session_id: 's1', source_doc_id: 'd1', title: 'T', summary: 'S' });

  const md = formatExperienceMarkdown({ results: [{ id: 'p', title: '<script>x</script>', version: 1, source_doc_id: 'd', summary: '<img onerror=1>`code`' }] });
  assert.ok(!md.includes('<script>'));
  assert.ok(md.includes('&lt;script&gt;'));
  const emptyMd = formatExperienceMarkdown({ count: 0, results: [] });
  assert.ok(emptyMd.includes('count=0'));
});

test('extension activate() registers all three project-memory commands backed by SecretStorage', async () => {
  const registered = new Map();
  const storedSecrets = new Map();
  const infoMessages = [];
  const errorMessages = [];
  const fakeVscode = {
    StatusBarAlignment: { Right: 2 },
    CodeActionKind: { QuickFix: 'quickfix' },
    window: {
      createStatusBarItem: () => ({ text: '', command: '', show() {}, dispose() {} }),
      showInputBox: async (opts) => (opts && opts.password ? JWT : 'DEV-42'),
      showInformationMessage: (m) => { infoMessages.push(m); },
      showErrorMessage: (m) => { errorMessages.push(m); },
      showTextDocument: async () => {},
      onDidSaveTextDocument: () => ({ dispose() {} }),
      onDidOpenTextDocument: () => ({ dispose() {} }),
      onDidChangeActiveTextEditor: () => ({ dispose() {} }),
      activeTextEditor: undefined,
    },
    workspace: {
      onDidSaveTextDocument: () => ({ dispose() {} }),
      onDidOpenTextDocument: () => ({ dispose() {} }),
      getConfiguration: () => ({ get: (k, def) => (k === 'autoCapture' ? false : k === 'websocketAutoConnect' ? false : def) }),
      onDidChangeConfiguration: () => ({ dispose() {} }),
      onDidChangeWorkspaceFolders: () => ({ dispose() {} }),
      openTextDocument: async (o) => ({ getText: () => o.content, languageId: o.language, uri: { scheme: 'untitled' } }),
      workspaceFolders: [],
    },
    commands: {
      registerCommand: (id, fn) => { registered.set(id, fn); return { dispose() {} }; },
      executeCommand: async () => {},
    },
    languages: { registerCompletionItemProvider: () => ({ dispose() {} }), registerHoverProvider: () => ({ dispose() {} }), registerCodeActionsProvider: () => ({ dispose() {} }) },
    CompletionItem: class {}, CompletionItemKind: {}, Hover: class {}, CodeAction: class {},
  };

  const origLoad = Module._load;
  Module._load = function (request, parent, isMain) {
    if (request === 'vscode') return fakeVscode;
    return origLoad.call(this, request, parent, isMain);
  };
  try {
    // Stub legacy network calls so activation stays offline.
    const axios = require('axios');
    const origPost = axios.post;
    axios.post = async () => ({ data: {} });
    let ext;
    try {
      ext = require('../out/extension.js');
      await ext.activate({
        subscriptions: [],
        secrets: {
          get: async k => storedSecrets.get(k),
          store: async (k, v) => { storedSecrets.set(k, v); },
          delete: async k => { storedSecrets.delete(k); },
        },
      });
    } finally {
      axios.post = origPost;
    }
  } finally {
    Module._load = origLoad;
  }

  try {
    assert.ok(registered.has('contextKeeper.queryProjectExperience'));
    assert.ok(registered.has('contextKeeper.submitExperienceDraft'));
    assert.ok(registered.has('contextKeeper.setProjectMemoryToken'));

    // Run setProjectMemoryToken -> verify stored in SecretStorage (never settings).
    await registered.get('contextKeeper.setProjectMemoryToken')();
    assert.equal(storedSecrets.get('contextKeeper.projectMemoryJwt'), JWT);

    // queryProjectExperience with no server running surfaces a sanitized error message (no token leak).
    await registered.get('contextKeeper.queryProjectExperience')();
    assert.ok(errorMessages.length >= 1, 'expected an error message when MCP server is unreachable');
    assert.ok(!errorMessages.some(m => m.includes(JWT)), 'error message must not contain JWT');
  } finally {
    const ext = require('../out/extension.js');
    ext.deactivate();
  }
});
