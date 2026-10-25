/* Explicit localhost-only, read-only browser verification. No chat or storage writes. */
'use strict';
const assert = require('node:assert/strict');
const fs = require('node:fs');
const {execFileSync} = require('node:child_process');
const puppeteer = require('puppeteer');

(async () => {
    const base = process.env.ROLE_TEST_BASE_URL || 'http://127.0.0.1:8088';
    assert.ok(['localhost', '127.0.0.1'].includes(new URL(base).hostname));
    const password = process.env.DEMO_AUTH_PASSWORD || execFileSync('docker', [
        'compose', 'exec', '-T', 'context-keeper', 'printenv', 'DEMO_AUTH_PASSWORD'
    ], {encoding:'utf8', stdio:['ignore','pipe','pipe']}).trim();
    assert.ok(password, 'demo password required');
    const executablePath = ['C:/Program Files/Google/Chrome/Application/chrome.exe',
        'C:/Program Files (x86)/Microsoft/Edge/Application/msedge.exe'].find(fs.existsSync);
    const browser = await puppeteer.launch({headless:true, executablePath, args:['--no-sandbox']});
    let checked = 0;
    try {
        for (const [role, file] of Object.entries({caregiver:'caregiver_chat.html', doctor:'doctor_chat.html', family:'family_chat.html', elder:'elder_voice_chat.html'})) {
            const response = await fetch(`${base}/api/role/demo-accounts?role=${role}`);
            assert.equal(response.status, 200, 'backend must expose configured demo accounts');
            const body = await response.json();
            const ids = body.data.user_ids;
            assert.ok(ids.length, `${role} must have a usable account in this demo environment`);
            assert.ok(!JSON.stringify(body).includes(password), 'discovery must not leak passwords');
            for (const id of ids) {
                const context = await browser.createBrowserContext();
                try {
                    const page = await context.newPage();
                    const errors = [];
                    page.on('pageerror', error => errors.push(error.message));
                    await page.goto(`${base}/web/${file}`, {waitUntil:'networkidle0'});
                    await page.waitForFunction(() => document.querySelectorAll('.test-user-btn').length > 0);
                    const rendered = await page.$$eval('.test-user-id', nodes => nodes.map(n => n.textContent));
                    assert.deepEqual(rendered, ids, 'UI must show exactly the configured identities');
                    await page.type('#demoPasswordInput', password + '-intentionally-invalid');
                    await page.evaluate(async id => { await window.quickLogin('验证账号', id); }, id);
                    assert.ok(await page.$eval('#loginStatusMessage', node => node.innerText.includes('登录失败')));
                    assert.ok(await page.$eval('#loginOverlay', node => node.style.display !== 'none'), 'failed auth keeps login retryable');
                    await page.$eval('#demoPasswordInput', (node, value) => { node.value = value; }, password);
                    // Click the actual generated card, not an injected token.
                    await page.evaluate(id => {
                        const button = [...document.querySelectorAll('.test-user-btn')].find(b => b.querySelector('.test-user-id').textContent === id);
                        button.click();
                    }, id);
                    await page.waitForFunction(() => document.getElementById('loginOverlay').style.display === 'none', {timeout:15000});
                    const status = await page.evaluate(async () => {
                        const response = await fetch(CONFIG.API_BASE_URL + '/api/dashboard', {headers:{Authorization:'Bearer ' + JWT_TOKEN}});
                        return {status:response.status, body:await response.json()};
                    });
                    assert.equal(status.status, 200, 'role token must access its dashboard');
                    assert.equal(status.body.data.role, role);
                    assert.equal(status.body.data.user_id, id);
                    assert.deepEqual(errors, [], 'no uncaught role page errors');
                    checked++;
                    console.log(`PASS ${role}: ${id} login, retry and dashboard`);
                } finally { await context.close(); }
            }
        }
        // Switching pages must not reuse a token with a different role.
        const context = await browser.createBrowserContext();
        try {
            const page = await context.newPage();
            await page.goto(`${base}/web/family_chat.html`, {waitUntil:'networkidle0'});
            await page.$eval('#demoPasswordInput', (node, value) => { node.value = value; }, password);
            await page.click('.test-user-btn');
            await page.waitForFunction(() => document.getElementById('loginOverlay').style.display === 'none');
            await page.goto(`${base}/web/elder_voice_chat.html`, {waitUntil:'networkidle0'});
            assert.ok(await page.$eval('#loginOverlay', node => node.style.display !== 'none'), 'cross-role token must not enter the next role');
        } finally { await context.close(); }
        for (const mode of ['empty', 'unavailable']) {
            const context = await browser.createBrowserContext();
            try {
                const page = await context.newPage();
                await page.setRequestInterception(true);
                page.on('request', request => {
                    if (new URL(request.url()).pathname === '/api/role/demo-accounts') {
                        request.respond({status:mode === 'empty' ? 200 : 503, contentType:'application/json',
                            body:JSON.stringify({success:mode === 'empty', data:{role:'family',user_ids:[]}})});
                    } else request.continue();
                });
                await page.goto(`${base}/web/family_chat.html`, {waitUntil:'networkidle0'});
                assert.equal(await page.$$eval('.test-user-btn', nodes => nodes.length), 0, 'no stale sample cards on missing config or unavailable backend');
                const text = await page.$eval('.test-users-grid', node => node.innerText);
                assert.match(text, mode === 'empty' ? /尚未配置/ : /点击重试/);
            } finally { await context.close(); }
        }
        console.log(JSON.stringify({status:'passed', roles:4, accounts:checked, wrong_password_retry:true, cross_role_token_rejected:true, writes:0}));
    } finally { await browser.close(); }
})().catch(error => { console.error(error.message); process.exitCode = 1; });
