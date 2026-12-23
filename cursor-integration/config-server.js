#!/usr/bin/env node
'use strict';

/**
 * Context-Keeper 本地配置服务。
 *
 * 只监听回环地址，为 cursor-config-ui.html 提供同源接口，避免用 file:// 打开
 * 页面时无法调用 fetch。所有文件写入均采用“临时文件 + rename”的原子替换，
 * 且只允许操作配置目录内的文件。
 */

const fs = require('fs');
const http = require('http');
const https = require('https');
const path = require('path');

const DEFAULT_HOST = '127.0.0.1';
const DEFAULT_PORT = 8765;
const MAX_BODY_BYTES = 256 * 1024;
const HEALTH_TIMEOUT_MS = 3000;
const LOOPBACK_HOSTNAMES = new Set(['127.0.0.1', 'localhost', '::1']);

// 静态托管只允许这些目录之外的普通文件；config/ 保存访问码，绝不可下载。
const STATIC_DENY_SEGMENTS = new Set(['config', 'node_modules', '.git', 'vscode-extension', 'out', 'src']);

const CONTENT_TYPES = {
  '.html': 'text/html; charset=utf-8',
  '.css': 'text/css; charset=utf-8',
  '.js': 'text/javascript; charset=utf-8',
  '.json': 'application/json; charset=utf-8',
  '.svg': 'image/svg+xml',
  '.png': 'image/png',
  '.jpg': 'image/jpeg',
  '.jpeg': 'image/jpeg',
  '.ico': 'image/x-icon',
  '.md': 'text/markdown; charset=utf-8',
  '.txt': 'text/plain; charset=utf-8'
};

const SECURITY_HEADERS = {
  'X-Content-Type-Options': 'nosniff',
  'Referrer-Policy': 'no-referrer',
  'Content-Security-Policy':
    "default-src 'self'; script-src 'self' 'unsafe-inline'; style-src 'self' 'unsafe-inline'; img-src 'self' data:; connect-src 'self'; frame-ancestors 'none'"
};

function loadSchema() {
  const schemaPath = path.join(__dirname, 'config-schema.json');
  const parsed = JSON.parse(fs.readFileSync(schemaPath, 'utf8'));
  if (!parsed || typeof parsed !== 'object' || Array.isArray(parsed)) {
    throw new Error('config-schema.json 必须是 JSON 对象');
  }
  return parsed;
}

function defaultConfigFromSchema(schema) {
  const config = {};
  for (const [sectionKey, section] of Object.entries(schema)) {
    config[sectionKey] = {};
    for (const [fieldKey, field] of Object.entries(section.fields || {})) {
      config[sectionKey][fieldKey] = field.default;
    }
  }
  return config;
}

function validateField(sectionKey, fieldKey, field, value) {
  const label = `${sectionKey}.${fieldKey}`;
  if (value === undefined || value === null) {
    if (field.required) {
      throw new Error(`${label} 为必填项`);
    }
    return field.default;
  }

  switch (field.type) {
    case 'boolean':
      if (typeof value !== 'boolean') {
        throw new Error(`${label} 必须是布尔值`);
      }
      return value;

    case 'number': {
      const number = typeof value === 'number' ? value : Number(value);
      if (!Number.isFinite(number)) {
        throw new Error(`${label} 必须是数字`);
      }
      if (field.min !== undefined && number < field.min) {
        throw new Error(`${label} 不能小于 ${field.min}`);
      }
      if (field.max !== undefined && number > field.max) {
        throw new Error(`${label} 不能大于 ${field.max}`);
      }
      return number;
    }

    case 'select': {
      const options = (field.options || []).map((option) => option.value);
      if (!options.includes(value)) {
        throw new Error(`${label} 只能是 ${options.join(' / ')}`);
      }
      return value;
    }

    default: {
      if (typeof value !== 'string') {
        throw new Error(`${label} 必须是字符串`);
      }
      const trimmed = value.trim();
      if (field.required && trimmed === '') {
        throw new Error(`${label} 为必填项`);
      }
      return trimmed === '' ? field.default : trimmed;
    }
  }
}

/**
 * 按 schema 归一化并校验配置。未知配置段直接拒绝，避免把任意数据写进配置文件。
 */
function validateConfig(raw, schema) {
  if (!raw || typeof raw !== 'object' || Array.isArray(raw)) {
    throw new Error('配置必须是 JSON 对象');
  }

  const unknownSections = Object.keys(raw).filter((key) => !Object.prototype.hasOwnProperty.call(schema, key));
  if (unknownSections.length > 0) {
    throw new Error('存在未知配置段: ' + unknownSections.join(', '));
  }

  const normalized = {};
  for (const [sectionKey, section] of Object.entries(schema)) {
    const sectionValue = raw[sectionKey];
    if (sectionValue === undefined) {
      normalized[sectionKey] = {};
      for (const [fieldKey, field] of Object.entries(section.fields || {})) {
        normalized[sectionKey][fieldKey] = field.default;
      }
      continue;
    }
    if (!sectionValue || typeof sectionValue !== 'object' || Array.isArray(sectionValue)) {
      throw new Error(`配置段 ${sectionKey} 必须是对象`);
    }

    const unknownFields = Object.keys(sectionValue).filter(
      (key) => !Object.prototype.hasOwnProperty.call(section.fields || {}, key)
    );
    if (unknownFields.length > 0) {
      throw new Error(`配置段 ${sectionKey} 存在未知字段: ${unknownFields.join(', ')}`);
    }

    normalized[sectionKey] = {};
    for (const [fieldKey, field] of Object.entries(section.fields || {})) {
      normalized[sectionKey][fieldKey] = validateField(sectionKey, fieldKey, field, sectionValue[fieldKey]);
    }
  }

  return normalized;
}

/**
 * 宽松读取现有配置：缺失字段回填默认值，类型不符的字段同样回退，避免页面因
 * 手改文件而无法打开。真正写入前仍会走完整校验。
 */
function mergeWithDefaults(raw, schema) {
  const defaults = defaultConfigFromSchema(schema);
  if (!raw || typeof raw !== 'object' || Array.isArray(raw)) {
    return defaults;
  }

  const merged = {};
  for (const [sectionKey, section] of Object.entries(schema)) {
    merged[sectionKey] = {};
    const sectionValue = raw[sectionKey];
    const sectionObject = sectionValue && typeof sectionValue === 'object' && !Array.isArray(sectionValue) ? sectionValue : {};
    for (const [fieldKey, field] of Object.entries(section.fields || {})) {
      const value = sectionObject[fieldKey];
      const expected = field.type;
      const matches =
        (expected === 'boolean' && typeof value === 'boolean') ||
        (expected === 'number' && typeof value === 'number' && Number.isFinite(value)) ||
        ((expected === 'string' || expected === 'select' || !expected) && typeof value === 'string');
      merged[sectionKey][fieldKey] = matches ? value : defaults[sectionKey][fieldKey];
    }
  }
  return merged;
}

function readConfig(configFile, schema) {
  if (!fs.existsSync(configFile)) {
    return defaultConfigFromSchema(schema);
  }
  const text = fs.readFileSync(configFile, 'utf8');
  return mergeWithDefaults(JSON.parse(text), schema);
}

/**
 * 原子写入：同目录临时文件 → fsync → rename。读取方永远看到完整文件。
 */
function writeConfigAtomic(configFile, config) {
  const directory = path.dirname(configFile);
  fs.mkdirSync(directory, { recursive: true });

  const tempFile = `${configFile}.tmp-${process.pid}-${Date.now()}`;
  const payload = JSON.stringify(config, null, 2) + '\n';
  let descriptor;
  try {
    descriptor = fs.openSync(tempFile, 'w', 0o600);
    fs.writeFileSync(descriptor, payload, 'utf8');
    fs.fsyncSync(descriptor);
  } finally {
    if (descriptor !== undefined) {
      fs.closeSync(descriptor);
    }
  }

  try {
    fs.renameSync(tempFile, configFile);
  } catch (error) {
    fs.rmSync(tempFile, { force: true });
    throw error;
  }
}

function backupConfig(configFile) {
  if (!fs.existsSync(configFile)) {
    return null;
  }
  const backupFile = `${configFile}.bak-${new Date().toISOString().replace(/[:.]/g, '-')}`;
  fs.copyFileSync(configFile, backupFile);
  return backupFile;
}

function requestHostname(hostHeader) {
  if (!hostHeader) {
    return '';
  }
  if (hostHeader.startsWith('[')) {
    const end = hostHeader.indexOf(']');
    return end === -1 ? '' : hostHeader.slice(1, end).toLowerCase();
  }
  return hostHeader.split(':')[0].toLowerCase();
}

function isLoopbackHostHeader(hostHeader) {
  return LOOPBACK_HOSTNAMES.has(requestHostname(hostHeader));
}

function isAllowedOrigin(originHeader) {
  if (!originHeader) {
    return true;
  }
  try {
    const parsed = new URL(originHeader);
    if (parsed.protocol !== 'http:' && parsed.protocol !== 'https:') {
      return false;
    }
    return LOOPBACK_HOSTNAMES.has(parsed.hostname.toLowerCase());
  } catch (_error) {
    return false;
  }
}

function sendJSON(res, statusCode, payload) {
  const body = JSON.stringify(payload);
  res.writeHead(statusCode, {
    ...SECURITY_HEADERS,
    'Content-Type': 'application/json; charset=utf-8',
    'Content-Length': Buffer.byteLength(body),
    'Cache-Control': 'no-store'
  });
  res.end(body);
}

function readJsonBody(req) {
  return new Promise((resolve, reject) => {
    const chunks = [];
    let size = 0;
    let settled = false;

    const fail = (error) => {
      if (settled) {
        return;
      }
      settled = true;
      reject(error);
    };

    req.on('data', (chunk) => {
      if (settled) {
        return;
      }
      size += chunk.length;
      if (size > MAX_BODY_BYTES) {
        // 保留连接以便返回 413，但不再缓存后续数据
        fail(Object.assign(new Error('请求体超过 256KB 限制'), { statusCode: 413 }));
        return;
      }
      chunks.push(chunk);
    });

    req.on('error', (error) => fail(Object.assign(error, { statusCode: 400 })));
    req.on('end', () => {
      if (settled) {
        return;
      }
      const raw = Buffer.concat(chunks).toString('utf8').trim();
      if (raw === '') {
        settled = true;
        resolve({});
        return;
      }

      let parsed;
      try {
        parsed = JSON.parse(raw);
      } catch (_error) {
        fail(Object.assign(new Error('请求体不是合法 JSON'), { statusCode: 400 }));
        return;
      }
      settled = true;
      resolve(parsed);
    });
  });
}

function extractServerURL(payload) {
  if (!payload || typeof payload !== 'object') {
    return '';
  }
  const nested = payload.serverConnection && payload.serverConnection.serverURL;
  if (typeof nested === 'string' && nested.trim() !== '') {
    return nested.trim();
  }
  return typeof payload.serverURL === 'string' ? payload.serverURL.trim() : '';
}

function probeHealth(serverURL) {
  return new Promise((resolve) => {
    let target;
    try {
      target = new URL('/health', serverURL);
    } catch (_error) {
      resolve({ ok: false, message: 'serverConnection.serverURL 不是合法 URL' });
      return;
    }
    if (target.protocol !== 'http:' && target.protocol !== 'https:') {
      resolve({ ok: false, message: 'serverConnection.serverURL 只支持 http/https' });
      return;
    }

    const client = target.protocol === 'https:' ? https : http;
    const startedAt = Date.now();
    let finished = false;

    const finish = (result) => {
      if (finished) {
        return;
      }
      finished = true;
      resolve({ ...result, latency_ms: Date.now() - startedAt });
    };

    const request = client.request(
      target,
      { method: 'GET', headers: { Accept: 'application/json' }, timeout: HEALTH_TIMEOUT_MS },
      (response) => {
        response.resume();
        response.on('end', () => {
          const ok = response.statusCode >= 200 && response.statusCode < 400;
          finish({
            ok,
            statusCode: response.statusCode,
            message: ok ? '连接成功' : `服务返回 HTTP ${response.statusCode}`
          });
        });
      }
    );

    request.on('timeout', () => request.destroy(new Error('连接超时（3000ms）')));
    request.on('error', (error) => finish({ ok: false, message: error.message }));
    request.end();
  });
}

function resolveStaticPath(baseDir, urlPath) {
  let decoded;
  try {
    decoded = decodeURIComponent(urlPath);
  } catch (_error) {
    return null;
  }
  if (decoded.includes('\0')) {
    return null;
  }

  const relative = decoded.replace(/^[/\\]+/, '') || 'cursor-config-ui.html';
  const segments = relative.split(/[\\/]+/);
  if (segments.some((segment) => segment === '..' || segment === '.' || STATIC_DENY_SEGMENTS.has(segment))) {
    return null;
  }

  const target = path.resolve(baseDir, relative);
  if (target !== baseDir && !target.startsWith(baseDir + path.sep)) {
    return null;
  }
  const extension = path.extname(target).toLowerCase();
  if (!Object.prototype.hasOwnProperty.call(CONTENT_TYPES, extension)) {
    return null;
  }
  return target;
}

function serveStatic(res, method, baseDir, urlPath) {
  const target = resolveStaticPath(baseDir, urlPath);
  if (!target) {
    sendJSON(res, 404, { success: false, message: 'not found' });
    return;
  }

  let stats;
  try {
    stats = fs.statSync(target);
  } catch (_error) {
    sendJSON(res, 404, { success: false, message: 'not found' });
    return;
  }
  if (!stats.isFile()) {
    sendJSON(res, 404, { success: false, message: 'not found' });
    return;
  }

  res.writeHead(200, {
    ...SECURITY_HEADERS,
    'Content-Type': CONTENT_TYPES[path.extname(target).toLowerCase()] || 'application/octet-stream',
    'Content-Length': stats.size,
    'Cache-Control': 'no-store'
  });
  if (method === 'HEAD') {
    res.end();
    return;
  }
  fs.createReadStream(target).pipe(res);
}

function clearLocalData(baseDir) {
  const removed = [];
  for (const directoryName of ['cache', 'logs']) {
    const target = path.resolve(baseDir, directoryName);
    // 双保险：只允许删除 baseDir 直接子目录
    if (path.dirname(target) !== path.resolve(baseDir)) {
      continue;
    }
    if (!fs.existsSync(target)) {
      continue;
    }
    fs.rmSync(target, { recursive: true, force: true });
    removed.push(directoryName);
  }
  return removed;
}

function createConfigServer(options = {}) {
  const baseDir = path.resolve(options.baseDir || __dirname);
  // 静态资源目录与可清理的数据目录解耦：安装到 ~/.context-keeper/config 时，
  // 仍然可以清理 ~/.context-keeper 下的 cache/ 与 logs/。
  const dataDir = path.resolve(options.dataDir || process.env.CK_DATA_DIR || baseDir);
  const configFile = path.resolve(
    options.configFile || process.env.CK_CONFIG_PATH || path.join(baseDir, 'config', 'default-config.json')
  );
  const schema = options.schema || loadSchema();

  const server = http.createServer((req, res) => {
    handleRequest(req, res, { baseDir, dataDir, configFile, schema }).catch((error) => {
      console.error('[config-server] 未处理异常:', error.message);
      if (!res.headersSent) {
        sendJSON(res, 500, { success: false, message: 'internal error' });
      } else {
        res.destroy();
      }
    });
  });

  server.on('clientError', (_error, socket) => {
    socket.end('HTTP/1.1 400 Bad Request\r\n\r\n');
  });

  return { server, configFile, baseDir, schema };
}

async function handleRequest(req, res, context) {
  const { baseDir, dataDir, configFile, schema } = context;

  if (!isLoopbackHostHeader(req.headers.host)) {
    sendJSON(res, 403, { success: false, message: 'only loopback host is allowed' });
    return;
  }
  if (!isAllowedOrigin(req.headers.origin)) {
    sendJSON(res, 403, { success: false, message: 'origin is not allowed' });
    return;
  }

  let parsed;
  try {
    parsed = new URL(req.url, `http://${req.headers.host || DEFAULT_HOST}`);
  } catch (_error) {
    sendJSON(res, 400, { success: false, message: 'invalid request url' });
    return;
  }
  const pathname = parsed.pathname;
  const method = req.method || 'GET';

  if (pathname === '/' || pathname === '/index.html') {
    if (method !== 'GET' && method !== 'HEAD') {
      sendJSON(res, 405, { success: false, message: 'method not allowed' });
      return;
    }
    serveStatic(res, method, baseDir, 'cursor-config-ui.html');
    return;
  }

  if (pathname === '/api/config/schema') {
    if (method !== 'GET') {
      sendJSON(res, 405, { success: false, message: 'method not allowed' });
      return;
    }
    sendJSON(res, 200, schema);
    return;
  }

  if (pathname === '/api/config') {
    if (method === 'GET') {
      try {
        sendJSON(res, 200, readConfig(configFile, schema));
      } catch (error) {
        sendJSON(res, 500, { success: false, message: `配置文件无法解析: ${error.message}` });
      }
      return;
    }
    if (method === 'POST') {
      try {
        const payload = await readJsonBody(req);
        const normalized = validateConfig(payload, schema);
        writeConfigAtomic(configFile, normalized);
        sendJSON(res, 200, { success: true, message: '配置已保存', config: normalized });
      } catch (error) {
        sendJSON(res, error.statusCode || 400, { success: false, message: error.message });
      }
      return;
    }
    sendJSON(res, 405, { success: false, message: 'method not allowed' });
    return;
  }

  if (pathname === '/api/config/reset') {
    if (method !== 'POST') {
      sendJSON(res, 405, { success: false, message: 'method not allowed' });
      return;
    }
    try {
      const backupFile = backupConfig(configFile);
      const defaults = defaultConfigFromSchema(schema);
      writeConfigAtomic(configFile, defaults);
      sendJSON(res, 200, {
        success: true,
        message: '配置已重置为默认值',
        backup: backupFile ? path.basename(backupFile) : null,
        config: defaults
      });
    } catch (error) {
      sendJSON(res, 500, { success: false, message: `重置失败: ${error.message}` });
    }
    return;
  }

  if (pathname === '/api/test-connection') {
    if (method !== 'POST') {
      sendJSON(res, 405, { success: false, message: 'method not allowed' });
      return;
    }
    try {
      const payload = await readJsonBody(req);
      const serverURL = extractServerURL(payload);
      if (!serverURL) {
        sendJSON(res, 400, { success: false, message: '缺少 serverConnection.serverURL' });
        return;
      }
      const result = await probeHealth(serverURL);
      sendJSON(res, 200, {
        success: result.ok,
        message: result.message,
        latency_ms: result.latency_ms,
        status_code: result.statusCode === undefined ? null : result.statusCode
      });
    } catch (error) {
      sendJSON(res, error.statusCode || 400, { success: false, message: error.message });
    }
    return;
  }

  if (pathname === '/api/data/clear') {
    if (method !== 'POST') {
      sendJSON(res, 405, { success: false, message: 'method not allowed' });
      return;
    }
    try {
      const removed = clearLocalData(dataDir);
      sendJSON(res, 200, {
        success: true,
        message: removed.length > 0 ? `已清理: ${removed.join(', ')}` : '没有需要清理的缓存或日志',
        removed
      });
    } catch (error) {
      sendJSON(res, 500, { success: false, message: `清理失败: ${error.message}` });
    }
    return;
  }

  if (pathname === '/favicon.ico') {
    // 本地工具页没有图标，直接返回 204，避免浏览器控制台出现 404 噪声。
    res.writeHead(204);
    res.end();
    return;
  }

  if (method === 'GET' || method === 'HEAD') {
    serveStatic(res, method, baseDir, pathname);
    return;
  }

  sendJSON(res, 404, { success: false, message: 'not found' });
}

function startServer(options = {}) {
  const { server, configFile, baseDir, dataDir } = createConfigServer(options);
  const host = options.host || DEFAULT_HOST;
  const requestedPort = options.port !== undefined ? Number(options.port) : Number(process.env.CK_CONFIG_PORT || DEFAULT_PORT);

  return new Promise((resolve, reject) => {
    const listen = (port, allowFallback) => {
      const onError = (error) => {
        server.removeListener('listening', onListening);
        if (allowFallback && (error.code === 'EADDRINUSE' || error.code === 'EACCES')) {
          console.warn(`[config-server] 端口 ${port} 不可用（${error.code}），回退到随机端口`);
          listen(0, false);
          return;
        }
        reject(error);
      };
      const onListening = () => {
        server.removeListener('error', onError);
        const address = server.address();
        resolve({
          server,
          port: address.port,
          url: `http://${host}:${address.port}/`,
          configFile,
          baseDir,
          dataDir
        });
      };
      server.once('error', onError);
      server.once('listening', onListening);
      server.listen(port, host);
    };

    listen(Number.isFinite(requestedPort) ? requestedPort : DEFAULT_PORT, true);
  });
}

if (require.main === module) {
  startServer()
    .then(({ server, url, configFile, dataDir }) => {
      console.log('✅ Context-Keeper 本地配置服务已启动');
      console.log(`   访问地址: ${url}`);
      console.log(`   配置文件: ${configFile}`);
      console.log(`   数据目录: ${dataDir}（仅清理 cache/ 与 logs/）`);
      console.log(`   安全策略: 仅监听 ${DEFAULT_HOST}，校验 Host/Origin，令牌不落日志`);

      const shutdown = () => {
        console.log('\n正在关闭配置服务...');
        server.close(() => process.exit(0));
      };
      process.on('SIGINT', shutdown);
      process.on('SIGTERM', shutdown);
    })
    .catch((error) => {
      console.error('❌ 配置服务启动失败:', error.message);
      process.exitCode = 1;
    });
}

module.exports = {
  MAX_BODY_BYTES,
  DEFAULT_PORT,
  clearLocalData,
  createConfigServer,
  defaultConfigFromSchema,
  isAllowedOrigin,
  isLoopbackHostHeader,
  loadSchema,
  mergeWithDefaults,
  startServer,
  validateConfig,
  writeConfigAtomic
};
