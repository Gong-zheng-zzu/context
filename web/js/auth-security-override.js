// Role-page authentication override.
// Loaded after chat-common.js so all role pages share one login contract.
(function () {
    if (typeof window === 'undefined') return;

    function currentRole() {
        return (typeof CURRENT_ROLE_CONFIG !== 'undefined' && CURRENT_ROLE_CONFIG)
            ? CURRENT_ROLE_CONFIG.role : '';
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
                    ? `无法连接服务 ${apiBase}。请确认服务已启动，或用 ?api=http://127.0.0.1:8088 指定地址。`
                    : `角色登录失败：${error.message || '未知错误'}。请检查演示密码和服务端配置。`;
                showAuthError(`${detail} 如需纯本地展示，请在 web/js/config.js 中明确开启 OFFLINE_MODE。`);
            }
        }
    };

    // The chat page may restore an existing token without calling quickLogin.
    // Install the bridge after the page has created its header in that case too.
    if (document.readyState === 'loading') {
        document.addEventListener('DOMContentLoaded', installConsoleBridge, { once: true });
    } else {
        installConsoleBridge();
    }
})();
