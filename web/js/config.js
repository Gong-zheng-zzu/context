// 忆安智护 前端配置文件
// 根据部署环境自动选择 API 地址

// The API can be overridden per launch (for example, `?api=http://127.0.0.1:8088`).
// This is useful when the static files are served from a different local port.
// Deployments can also set `window.__CONTEXT_KEEPER_API_BASE__` before loading
// this file, or provide `<meta name="context-keeper-api" content="...">`.
function resolveApiBaseUrl() {
    if (typeof window === 'undefined') return 'http://localhost:8088';

    const queryValue = new URLSearchParams(window.location.search).get('api');
    const metaValue = typeof document !== 'undefined'
        ? document.querySelector('meta[name="context-keeper-api"]')?.content
        : '';
    const configuredValue = queryValue || window.__CONTEXT_KEEPER_API_BASE__ || metaValue;

    const normalize = value => {
        if (!value) return '';
        try {
            const parsed = new URL(value, window.location.href);
            if (!['http:', 'https:'].includes(parsed.protocol)) return '';
            return parsed.origin.replace(/\/$/, '');
        } catch (_) {
            return '';
        }
    };

    const configured = normalize(configuredValue);
    if (configured) return configured;

    const { protocol, hostname, port, origin } = window.location;
    if (protocol === 'http:' || protocol === 'https:') {
        // Static development servers commonly use these ports while the API
        // remains on 8088. A deployed UI served by the API keeps same-origin.
        const staticPorts = new Set(['3000', '5173', '5500', '8000', '8080', '8090', '8099', '8889']);
        if (staticPorts.has(port)) return `${protocol}//${hostname}:8088`;
        return origin.replace(/\/$/, '');
    }
    return 'http://localhost:8088';
}

const CONFIG = {
    // 离线演示模式：无需后端，所有数据保存在 localStorage
    OFFLINE_MODE: false,

    // API 基础地址配置
    API_BASE_URL: resolveApiBaseUrl(),

    // 默认工作空间
    DEFAULT_WORKSPACE: 'default',

    // 登录态仅保存在当前浏览器会话，避免长期持久化
    AUTH_STORAGE: 'session',

    // 文件上传配置
    FILE_UPLOAD: {
        MAX_SIZE: 10 * 1024 * 1024, // 10MB
        ALLOWED_TYPES: ['.jpg', '.jpeg', '.png', '.gif', '.bmp', '.pdf', '.doc', '.docx', '.txt'],
        ALLOWED_MIME_TYPES: [
            'image/jpeg', 'image/png', 'image/gif', 'image/bmp',
            'application/pdf',
            'application/msword',
            'application/vnd.openxmlformats-officedocument.wordprocessingml.document',
            'text/plain'
        ]
    },

    // 会话配置
    SESSION: {
        MAX_HISTORY_LENGTH: 10, // 发送给后端的最大历史消息数
        AUTO_SAVE: true, // 自动保存会话
        STORAGE_PREFIX: 'chatSessions_' // localStorage 前缀
    },

    // UI 配置
    UI: {
        MESSAGE_ANIMATION: true,
        TYPING_INDICATOR: true,
        AUTO_SCROLL: true
    },

    // 调试模式
    DEBUG: false,

    // Shared request helper for pages that do not need a custom wrapper.
    apiUrl: function(path) {
        const suffix = String(path || '');
        return `${this.API_BASE_URL}${suffix.startsWith('/') ? suffix : `/${suffix}`}`;
    },

    // 日志函数
    log: function(...args) {
        if (this.DEBUG) {
            console.log('[忆安智护]', ...args);
        }
    },

    error: function(...args) {
        console.error('[忆安智护 Error]', ...args);
    },

    warn: function(...args) {
        console.warn('[忆安智护 Warning]', ...args);
    }
};

// 打印配置信息
CONFIG.log('配置加载完成:', {
    API_BASE_URL: CONFIG.API_BASE_URL,
    protocol: window.location.protocol,
    hostname: window.location.hostname
});

// 导出配置（兼容不同的模块系统）
if (typeof module !== 'undefined' && module.exports) {
    module.exports = CONFIG;
}
if (typeof window !== 'undefined') {
    window.resolveContextKeeperApiBase = resolveApiBaseUrl;
    window.CONFIG = CONFIG;
}
