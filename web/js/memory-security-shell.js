(() => {
  const root = document.body;
  if (!root) return;
  const shellAlreadyMounted = root.dataset.memorySecurityShell === 'ready' || Boolean(root.querySelector('#unifiedNav'));
  root.dataset.memorySecurityShell = 'ready';
  root.classList.add('memory-security-theme');

  // Some legacy pages already render their own navigation. They still need
  // the shared theme, but must not receive a second navigation bar.
  if (shellAlreadyMounted) return;

  const pages = [
    ['总览', 'index.html'],
    ['比赛主链', 'competition_console.html'],
    ['技术监控', 'tech_dashboard.html'],
    ['因果证据', 'causal_reasoning_viz.html'],
    ['多模态', 'multimodal_demo.html'],
    ['记忆图谱', '三维协同记忆图.html'],
    ['删除验证', 'deletion_proof.html'],
    ['审计追踪', 'competition-audit.html']
  ];
  const current = location.pathname.split('/').pop() || 'index.html';
  const params = new URLSearchParams(location.search);
  const nav = document.createElement('nav');
  nav.className = 'memory-nav';
  nav.setAttribute('aria-label', '忆安记忆安全页面导航');

  const links = document.createElement('div');
  links.className = 'memory-nav-links';
  pages.forEach(([label, href]) => {
    const link = document.createElement('a');
    link.href = href;
    link.textContent = label;
    if (href === current) {
      link.classList.add('active');
      link.setAttribute('aria-current', 'page');
    }
    const target = new URL(link.href, location.href);
    if (params.has('mode')) target.searchParams.set('mode', params.get('mode'));
    if (params.has('presentation')) target.searchParams.set('presentation', params.get('presentation'));
    link.href = target.href;
    links.appendChild(link);
  });
  nav.appendChild(links);

  const status = document.createElement('span');
  status.className = 'memory-nav-mode';
  status.textContent = params.get('mode') === 'fixture' || params.get('mode') === 'offline_fixture' ? 'OFFLINE FIXTURE' : 'LIVE';
  nav.appendChild(status);

  const firstHeader = root.querySelector(':scope > header, :scope > .container > .header, :scope > .shell > .topbar');
  if (firstHeader) firstHeader.before(nav);
  else root.prepend(nav);

  const heading = root.querySelector('h1');
  if (heading && /智护|智能健康管理平台/.test(document.title)) {
    document.title = document.title.replace(/忆安智护|智能健康管理平台/g, '忆安 · AI Agent 记忆安全');
  }
  if (root.hasAttribute('data-ppt-page')) {
    const note = document.createElement('div');
    note.className = 'memory-legacy-note';
    note.innerHTML = '<strong>受控扩展 / 验证入口</strong><span>本页不与比赛主链重复计分；实时能力以服务端证据为准，静态样例不代表正式评测结果。</span>';
    nav.after(note);
  }
})();
