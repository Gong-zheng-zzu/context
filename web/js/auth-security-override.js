// Role-page authentication override.
// Loaded after chat-common.js so all role pages share one login contract.
(function () {
    if (typeof window === 'undefined') return;

    function currentRole() {
        return (typeof CURRENT_ROLE_CONFIG !== 'undefined' && CURRENT_ROLE_CONFIG)
            ? CURRENT_ROLE_CONFIG.role : '';
    }

    // The explicit server allowlist can differ from the sample cards in HTML.
    // Never send a sample identity that the active server has not advertised.
    let availableAccountIDs = null;
    let accountLoad = null;
    async function loadDemoAccounts() {
        if (window.CONFIG && window.CONFIG.OFFLINE_MODE) return;
        const grid = document.querySelector('.test-users-grid');
        if (!grid) return;
        if (typeof clearAuthError === 'function') clearAuthError();
        const role = currentRole();
        const labels = new Map();
        for (const button of grid.querySelectorAll('.test-user-btn')) {
            const id = button.querySelector('.test-user-id');
            const name = button.querySelector('.test-user-name');
            if (id && name) labels.set(id.textContent.trim(), name.textContent.trim());
        }
        grid.replaceChildren();
        const loading = document.createElement('p');
        loading.textContent = '正在读取服务端可用账号…';
        grid.appendChild(loading);
        const base = window.CONFIG ? window.CONFIG.API_BASE_URL : location.origin;
        const controller = new AbortController();
        const timer = setTimeout(() => controller.abort(), 10000);
        try {
            const response = await fetch(`${base}/api/role/demo-accounts?role=${encodeURIComponent(role)}`, {
                cache: 'no-store', signal: controller.signal
            });
            const body = await response.json();
            if (!response.ok || !body.success || !body.data || body.data.role !== role ||
                !Array.isArray(body.data.user_ids)) throw new Error('账号配置接口不可用');
            availableAccountIDs = new Set(body.data.user_ids.filter(id => typeof id === 'string' && id.startsWith(role + '_')));
            grid.replaceChildren();
            const roleNames = {caregiver:'护工',doctor:'医生',family:'家属',elder:'老人'};
            const icons = {caregiver:'护',doctor:'医',family:'家',elder:'老'};
            for (const id of availableAccountIDs) {
                const name = labels.get(id) || `${roleNames[role]}演示账号 ${id.slice(role.length + 1)}`;
                const button = document.createElement('button');
                button.type = 'button';
                button.className = 'test-user-btn';
                for (const [className, text] of [['test-user-avatar', icons[role]], ['test-user-name', name], ['test-user-id', id]]) {
                    const node = document.createElement('div');
                    node.className = className;
                    node.textContent = text;
                    button.appendChild(node);
                }
                button.addEventListener('click', () => window.quickLogin(name, id));
                grid.appendChild(button);
            }
            if (!availableAccountIDs.size) {
                const notice = document.createElement('p');
                notice.textContent = '服务端尚未配置此角色的演示账号，请管理员检查角色凭证配置。';
                grid.appendChild(notice);
            }
            const hint = document.querySelector('.login-hint');
            if (hint) hint.textContent = '仅显示服务端已配置账号；输入对应演示密码后选择账号登录。';
        } catch (_) {
            availableAccountIDs = new Set();
            grid.replaceChildren();
            const retry = document.createElement('button');
            retry.type = 'button';
            retry.textContent = '无法读取可用账号，点击重试';
            retry.addEventListener('click', () => { accountLoad = loadDemoAccounts(); });
            grid.appendChild(retry);
            if (typeof showAuthError === 'function') showAuthError('无法读取角色账号配置，请确认后端已更新并启动。');
        } finally {
            clearTimeout(timer);
        }
    }

    function tokenRole(token) {
        try {
            const part = String(token || '').split('.')[1];
            if (!part) return '';
            const normalized = part.replace(/-/g, '+').replace(/_/g, '/');
            const padded = normalized + '='.repeat((4 - normalized.length % 4) % 4);
            const claims = JSON.parse(atob(padded));
            return typeof claims.role === 'string' ? claims.role : '';
        } catch (_) { return ''; }
    }

    // A token from /api/auth/login has no role claim and must not enter a role page.
    window.isRoleTokenCompatible = function (token, role) {
        if (!token || String(token).startsWith('offline_')) return true;
        return Boolean(role) && tokenRole(token) === role;
    };

    function installConsoleBridge() {
        const userInfo = document.querySelector('.user-info');
        if (!userInfo || document.getElementById('openCompetitionConsole')) return;
        const button = document.createElement('button');
        button.id = 'openCompetitionConsole';
        button.type = 'button';
        button.textContent = '进入主控台';
        button.title = '使用当前角色令牌打开比赛主控台（只读）';
        button.style.cssText = 'margin-left:8px;padding:7px 10px;border:1px solid rgba(37,99,235,.35);border-radius:8px;background:rgba(37,99,235,.08);color:#1d4ed8;cursor:pointer;font-size:12px;';
        button.addEventListener('click', () => {
            const activeToken = typeof JWT_TOKEN === 'string' ? JWT_TOKEN : '';
            if (!activeToken || activeToken.startsWith('offline_')) {
                if (typeof showAuthError === 'function') showAuthError('请先在线登录角色，离线夹具不能连接实时主控台。');
                return;
            }
            const consoleWindow = window.open('competition_console.html?mode=live', 'contextkeeper-competition-console');
            if (!consoleWindow) {
                if (typeof showAuthError === 'function') showAuthError('浏览器阻止了新窗口，请允许本站打开主控台。');
                return;
            }
            const sendAuth = () => consoleWindow.postMessage({
                type: 'contextkeeper-auth',
                token: activeToken,
                role: currentRole(),
                user_id: USER_ID || ''
            }, location.origin);
            const onReady = event => {
                if (event.origin === location.origin && event.source === consoleWindow && event.data && event.data.type === 'contextkeeper-auth-ready') {
                    sendAuth();
                    window.removeEventListener('message', onReady);
                }
            };
            window.addEventListener('message', onReady);
            sendAuth();
        });
        userInfo.appendChild(button);
    }

    window.quickLogin = async function quickLogin(userName, userId) {
        if (typeof clearAuthError === 'function') clearAuthError();

        if (window.CONFIG && window.CONFIG.OFFLINE_MODE) {
            if (typeof loginWithExplicitOfflineMode === 'function') {
                loginWithExplicitOfflineMode(userName, userId);
            }
            return;
        }

        if (accountLoad) await accountLoad;
        if (!availableAccountIDs || !availableAccountIDs.has(userId)) {
            if (typeof showAuthError === 'function') showAuthError('此账号未在当前服务端配置，请选择页面中的可用账号。');
            return;
        }

        // Validate before changing the overlay so a failed attempt remains retryable.
        const password = typeof getDemoPassword === 'function' ? getDemoPassword() : '';
        if (!password) {
            if (typeof renderSecurityNotice === 'function') renderSecurityNotice();
            if (typeof showAuthError === 'function') showAuthError('请输入演示密码后再登录。');
            const input = document.getElementById('demoPasswordInput');
            if (input) input.focus();
            return;
        }

        const role = currentRole();
        if (!role) {
            if (typeof showAuthError === 'function') showAuthError('当前页面未声明角色，无法登录。');
            return;
        }

        const apiBase = window.CONFIG
            ? window.CONFIG.API_BASE_URL
            : (window.resolveContextKeeperApiBase ? window.resolveContextKeeperApiBase() : window.location.origin);
        const overlay = document.getElementById('loginOverlay');
        const status = document.getElementById('loginStatusMessage');
        if (status) status.style.display = 'none';
        if (overlay) {
            overlay.style.pointerEvents = 'none';
            overlay.style.opacity = '0.96';
        }

        try {
            const response = await fetch(`${apiBase}/api/role/login`, {
                method: 'POST',
                headers: { 'Content-Type': 'application/json' },
                body: JSON.stringify({
                    user_id: userId,
                    password,
                    role,
                    workspace_id: window.CONFIG ? window.CONFIG.DEFAULT_WORKSPACE : 'default'
                })
            });
            let body = null;
            try { body = await response.json(); } catch (_) { /* non-JSON error */ }
            const data = body && body.data ? body.data : body;
            if (!response.ok || !body || body.success === false || !data || !data.token) {
                throw new Error((body && body.error) || `HTTP ${response.status}`);
            }

            JWT_TOKEN = data.token;
            USER_ID = userId;
            USER_NAME = userName;
            if (typeof persistAuth === 'function') persistAuth(JWT_TOKEN, USER_ID, USER_NAME);
            const avatar = document.getElementById('userAvatar');
            if (avatar) avatar.textContent = userName;
            if (overlay) {
                overlay.style.display = 'none';
                overlay.style.pointerEvents = '';
                overlay.style.opacity = '';
            }
            if (typeof initializeAfterLogin === 'function') initializeAfterLogin();
            installConsoleBridge();
        } catch (error) {
            console.error('[auth] role login failed:', error);
            if (overlay) {
                overlay.style.pointerEvents = '';
                overlay.style.opacity = '';
            }
            if (typeof renderSecurityNotice === 'function') renderSecurityNotice();
            if (typeof showAuthError === 'function') {
                const detail = error && error.message === 'Failed to fetch'
                    ? `无法连接服务 ${apiBase}。请确认 Docker/服务已启动（后端 API 可用），或用 ?api=http://127.0.0.1:8088 指定地址。`
                    : `角色登录失败：${error.message || '未知错误'}。请检查演示密码和服务端配置。`;
                showAuthError(`${detail} 如需纯本地展示，请在 web/js/config.js 中明确开启 OFFLINE_MODE。`);
            }
        }
    };

    // The chat page may restore an existing token without calling quickLogin.
    // Install the bridge after the page has created its header in that case too.
    function initializeRolePage() {
        installConsoleBridge();
        accountLoad = loadDemoAccounts();
    }
    if (document.readyState === 'loading') {
        document.addEventListener('DOMContentLoaded', initializeRolePage, { once: true });
    } else {
        initializeRolePage();
    }
})();
