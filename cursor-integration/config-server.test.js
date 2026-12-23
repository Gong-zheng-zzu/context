'use strict';

const { after, before, test } = require('node:test');
const assert = require('node:assert/strict');
const fs = require('fs');
const http = require('http');
const os = require('os');
const path = require('path');

const {
  defaultConfigFromSchema,
  isAllowedOrigin,
  isLoopbackHostHeader,
  loadSchema,
  startServer,
  validateConfig
} = require('./config-server.js');

const schema = loadSchema();
const tempDir = fs.mkdtempSync(path.join(os.tmpdir(), 'ck-config-server-'));
const configFile = path.join(tempDir, 'config', 'default-config.json');

let server;
let baseURL;
let port;

before(async () => {
  const started = await startServer({ port: 0, configFile, baseDir: __dirname });
  server = started.server;
  port = started.port;
  baseURL = `http://127.0.0.1:${port}`;
});

after(() => {
  if (server) {
    server.close();
  }
  fs.rmSync(tempDir, { recursive: true, force: true });
});

function readSavedConfig() {
  return JSON.parse(fs.readFileSync(configFile, 'utf8'));
}

test('GET /api/config/schema returns the UI contract', async () => {
  const response = await fetch(`${baseURL}/api/config/schema`);
  assert.equal(response.status, 200);
  const body = await response.json();
  assert.ok(body.serverConnection);
  assert.equal(body.serverConnection.fields.serverURL.type, 'string');
  assert.ok(body.userSettings.fields.accessCode);
  assert.equal(body.logging.fields.level.type, 'select');
});

test('GET / serves the configuration UI', async () => {
  const response = await fetch(`${baseURL}/`);
  assert.equal(response.status, 200);
  const html = await response.text();
  assert.match(html, /configForm/);
  assert.equal(response.headers.get('x-content-type-options'), 'nosniff');
});

test('GET /api/config returns schema defaults when no file exists', async () => {
  const response = await fetch(`${baseURL}/api/config`);
  assert.equal(response.status, 200);
  const body = await response.json();
  assert.deepEqual(body, defaultConfigFromSchema(schema));
});

test('POST /api/config writes the file atomically and is readable again', async () => {
  const payload = defaultConfigFromSchema(schema);
  payload.serverConnection.serverURL = 'http://127.0.0.1:8099';
  payload.userSettings.userId = 'user_test_1234';

  const response = await fetch(`${baseURL}/api/config`, {
    method: 'POST',
    headers: { 'Content-Type': 'application/json' },
    body: JSON.stringify(payload)
  });
  assert.equal(response.status, 200);

  const saved = readSavedConfig();
  assert.equal(saved.serverConnection.serverURL, 'http://127.0.0.1:8099');
  assert.equal(saved.userSettings.userId, 'user_test_1234');

  const leftovers = fs.readdirSync(path.dirname(configFile)).filter((name) => name.includes('.tmp-'));
  assert.deepEqual(leftovers, []);
});

test('POST /api/config rejects invalid types and unknown sections', async () => {
  const invalidType = defaultConfigFromSchema(schema);
  invalidType.serverConnection.timeout = 'not-a-number';

  const typeResponse = await fetch(`${baseURL}/api/config`, {
    method: 'POST',
    headers: { 'Content-Type': 'application/json' },
    body: JSON.stringify(invalidType)
  });
  assert.equal(typeResponse.status, 400);

  const unknownSection = defaultConfigFromSchema(schema);
  unknownSection.extra = { enabled: true };
  const unknownResponse = await fetch(`${baseURL}/api/config`, {
    method: 'POST',
    headers: { 'Content-Type': 'application/json' },
    body: JSON.stringify(unknownSection)
  });
  assert.equal(unknownResponse.status, 400);
});

test('POST /api/config rejects malformed JSON and oversized bodies', async () => {
  const malformed = await fetch(`${baseURL}/api/config`, {
    method: 'POST',
    headers: { 'Content-Type': 'application/json' },
    body: '{not json'
  });
  assert.equal(malformed.status, 400);

  const oversized = await fetch(`${baseURL}/api/config`, {
    method: 'POST',
    headers: { 'Content-Type': 'application/json' },
    body: JSON.stringify({ padding: 'x'.repeat(300 * 1024) })
  });
  assert.equal(oversized.status, 413);
});

test('POST /api/config/reset restores defaults and keeps a backup', async () => {
  const response = await fetch(`${baseURL}/api/config/reset`, { method: 'POST' });
  assert.equal(response.status, 200);
  const body = await response.json();
  assert.equal(body.success, true);
  assert.ok(body.backup);
  assert.ok(fs.existsSync(path.join(path.dirname(configFile), body.backup)));
  assert.deepEqual(readSavedConfig(), defaultConfigFromSchema(schema));
});

test('POST /api/test-connection reports failures without throwing', async () => {
  const response = await fetch(`${baseURL}/api/test-connection`, {
    method: 'POST',
    headers: { 'Content-Type': 'application/json' },
    body: JSON.stringify({ serverConnection: { serverURL: 'http://127.0.0.1:1' } })
  });
  assert.equal(response.status, 200);
  const body = await response.json();
  assert.equal(body.success, false);
  assert.equal(typeof body.latency_ms, 'number');
});

test('static serving blocks traversal and the config directory', async () => {
  const traversal = await fetch(`${baseURL}/..%2fpackage.json`);
  assert.equal(traversal.status, 404);

  const configDownload = await fetch(`${baseURL}/config/default-config.json`);
  assert.equal(configDownload.status, 404);

  const missing = await fetch(`${baseURL}/no-such-file.html`);
  assert.equal(missing.status, 404);
});

test('requests from non-loopback Origin or Host are rejected', async () => {
  const originResponse = await fetch(`${baseURL}/api/config`, {
    headers: { Origin: 'https://evil.example.com' }
  });
  assert.equal(originResponse.status, 403);

  const statusCode = await new Promise((resolve, reject) => {
    const request = http.request(
      {
        host: '127.0.0.1',
        port,
        path: '/api/config',
        headers: { Host: 'example.com' }
      },
      (response) => {
        response.resume();
        response.on('end', () => resolve(response.statusCode));
      }
    );
    request.on('error', reject);
    request.end();
  });
  assert.equal(statusCode, 403);
});

test('POST /api/data/clear only removes cache and logs', async () => {
  const cacheDir = path.join(__dirname, 'cache');
  const logsDir = path.join(__dirname, 'logs');
  fs.mkdirSync(cacheDir, { recursive: true });
  fs.mkdirSync(logsDir, { recursive: true });
  fs.writeFileSync(path.join(cacheDir, 'tmp.bin'), 'x');
  fs.writeFileSync(path.join(logsDir, 'app.log'), 'x');

  const response = await fetch(`${baseURL}/api/data/clear`, { method: 'POST' });
  assert.equal(response.status, 200);
  const body = await response.json();
  assert.deepEqual(body.removed.sort(), ['cache', 'logs']);
  assert.equal(fs.existsSync(cacheDir), false);
  assert.equal(fs.existsSync(logsDir), false);
  assert.ok(fs.existsSync(configFile), 'config file must survive data clear');
  assert.ok(fs.existsSync(path.join(__dirname, 'config-schema.json')), 'schema must survive data clear');
});

test('unsupported methods return 405', async () => {
  const response = await fetch(`${baseURL}/api/config/reset`);
  assert.equal(response.status, 405);
});

test('validateConfig enforces required fields and ranges', () => {
  const buildConfig = () => {
    const config = defaultConfigFromSchema(schema);
    config.userSettings.userId = 'user_test_1234';
    return config;
  };

  const missingServerURL = buildConfig();
  missingServerURL.serverConnection.serverURL = '';
  assert.throws(() => validateConfig(missingServerURL, schema), /必填/);

  const outOfRange = buildConfig();
  outOfRange.serverConnection.timeout = 10;
  assert.throws(() => validateConfig(outOfRange, schema), /不能小于/);

  const badEnum = buildConfig();
  badEnum.logging.level = 'verbose';
  assert.throws(() => validateConfig(badEnum, schema), /只能是/);
});

test('loopback helpers accept local addresses only', () => {
  assert.equal(isLoopbackHostHeader('127.0.0.1:8765'), true);
  assert.equal(isLoopbackHostHeader('localhost:8765'), true);
  assert.equal(isLoopbackHostHeader('[::1]:8765'), true);
  assert.equal(isLoopbackHostHeader('192.168.1.10:8765'), false);
  assert.equal(isLoopbackHostHeader(''), false);

  assert.equal(isAllowedOrigin(''), true);
  assert.equal(isAllowedOrigin('http://127.0.0.1:8765'), true);
  assert.equal(isAllowedOrigin('http://localhost:3000'), true);
  assert.equal(isAllowedOrigin('http://evil.example.com'), false);
  assert.equal(isAllowedOrigin('file://'), false);
});
