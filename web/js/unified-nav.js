/**
 * 忆安智护 - 统一导航系统
 * 自动检测当前页面并高亮对应导航项
 */

// 统一导航配置
const NAV_CONFIG = [
  { name: '主控台', url: 'index.html', key: 'index' },
  { name: '技术监控', url: 'tech_dashboard.html', key: 'tech' },
  { name: '记忆图谱', url: 'memory_graph.html', key: 'memory_graph' },
  { name: '多模态', url: 'multimodal_demo.html', key: 'multimodal' },
  { name: '因果证明', url: 'causal_reasoning_viz.html', key: 'causal' },
  { name: '删除验证', url: 'deletion_proof.html', key: 'deletion' },
  { name: '演示链路', url: 'competition_console.html', key: 'competition' },
  { name: '审计追踪', url: 'competition-audit.html', key: 'audit' }
];

/**
 * 获取当前页面的key
 */
function getCurrentPageKey() {
  const path = window.location.pathname;
  const filename = path.split('/').pop() || 'index.html';

  for (const item of NAV_CONFIG) {
    if (item.url === filename) {
      return item.key;
    }
  }

  return 'index';
}

/**
 * 渲染统一导航
 */
function ensureUnifiedNav(containerId = 'unifiedNav') {
  const existing = document.getElementById(containerId);
  if (existing) return existing;

  // memory-security-shell.js already owns navigation on legacy extension
  // pages.  Do not create a second row when that shell is present.
  if (containerId === 'unifiedNav' && document.querySelector('.memory-nav')) return null;

  // Legacy extension pages do not have the command-center header markup.
  // Add only the navigation row so their existing content and interactions
  // remain unchanged while their entry point stays consistent.
  if (containerId !== 'unifiedNav' || !document.body) return null;
  const fallback = document.createElement('div');
  fallback.id = containerId;
  fallback.className = 'unified-nav-fallback';
  document.body.insertBefore(fallback, document.body.firstElementChild);
  return fallback;
}

function renderUnifiedNav(containerId = 'unifiedNav') {
  const container = ensureUnifiedNav(containerId);
  if (!container) return;

  const currentKey = getCurrentPageKey();

  const navHTML = NAV_CONFIG.map(item => {
    const isActive = item.key === currentKey;
    const className = isActive ? 'on' : '';
    return `<span class="${className}" onclick="location.href='${item.url}'">${item.name}</span>`;
  }).join('');

  container.innerHTML = navHTML;
}

/**
 * 初始化导航（自动执行）
 */
document.addEventListener('DOMContentLoaded', () => {
  renderUnifiedNav();
});

// 导出供外部使用
window.UnifiedNav = {
  render: renderUnifiedNav,
  config: NAV_CONFIG,
  getCurrentPageKey: getCurrentPageKey
};
