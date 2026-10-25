/* Opt-in local live check. Uses an isolated session and deletes only that session.
 * Run: node experiments/scripts/verify_caregiver_memory_live.js
 * Reads the existing local container's demo password in memory; never prints it. */
'use strict';
const assert = require('node:assert/strict');
const fs = require('node:fs');
const os = require('node:os');
const path = require('node:path');
const {execFileSync} = require('node:child_process');
const puppeteer = require('puppeteer');

(async () => {
    const base = process.env.CAREGIVER_TEST_BASE_URL || 'http://127.0.0.1:8088';
    assert.ok(['localhost','127.0.0.1'].includes(new URL(base).hostname), 'live verification is restricted to localhost');
    const password = process.env.DEMO_AUTH_PASSWORD || execFileSync('docker',[
        'compose','exec','-T','context-keeper','printenv','DEMO_AUTH_PASSWORD'
    ], {encoding:'utf8',stdio:['ignore','pipe','pipe']}).trim();
    assert.ok(password, 'configure the demo password before live verification');
    const loginResponse = await fetch(base + '/api/role/login', {
        method:'POST', headers:{'Content-Type':'application/json'},
        body:JSON.stringify({user_id:'caregiver_001',password,role:'caregiver',workspace_id:'default'})
    });
    assert.equal(loginResponse.status, 200, 'demo role authentication failed');
    const login = await loginResponse.json();
    const token = login.data && login.data.token;
    assert.ok(token, 'login must return a real JWT');
    const sessionID = 'ui-memory-verification-' + Date.now();
    const browserPath = ['C:/Program Files/Google/Chrome/Application/chrome.exe',
        'C:/Program Files (x86)/Microsoft/Edge/Application/msedge.exe'].find(fs.existsSync);
    const browser = await puppeteer.launch({headless:true,executablePath:browserPath,args:['--no-sandbox']});
    const output = fs.mkdtempSync(path.join(os.tmpdir(),'memory-composer-'));
    let wrote = false;
    try {
        const page = await browser.newPage();
        const errors = [], routes = [];
        page.on('pageerror', error => errors.push(error.message));
        page.on('request', req => {if(new URL(req.url()).pathname.startsWith('/api/')) routes.push(new URL(req.url()).pathname);});
        await page.setViewport({width:1440,height:1000});
        await page.goto(base + '/web/caregiver_chat.html',{waitUntil:'networkidle0'});
        await page.evaluate(({token,sessionID}) => {
            JWT_TOKEN = token; USER_ID = 'caregiver_001'; USER_NAME = '合成验证账号';
            persistAuth(token, USER_ID, USER_NAME);
            document.getElementById('loginOverlay').style.display = 'none';
            initializeAfterLogin();
            currentSessionID = sessionID;
        },{token,sessionID});
        page.on('dialog', dialog => dialog.accept());
        async function send(mode,text) {
            await page.select('#memoryAction',mode);
            await page.$eval('#messageInput',(input,value)=>{input.value=value;},text);
            await page.click('#sendBtn');
            await page.waitForFunction(() => !document.getElementById('sendBtn').disabled,{timeout:180000});
            return page.$eval('#messagesContainer',el=>el.innerText);
        }
        const inspect = await send('inspect','合成住民A体温36.5度，无异常。');
        assert.match(inspect,/安全检查完成/);
        const stored = await send('chat','请帮我保存：合成住民A体温36.5度，无异常。');
        wrote = true; // cleanup is safe even if a backend write partially failed
        assert.match(stored,/记忆已保存/);
        const retrieved = await send('retrieve','合成住民A体温');
        assert.match(retrieved,/当前会话检索结果/);
        assert.match(retrieved,/检索模式/);
        const causal = await send('causal','合成住民A服用降压药后出现头晕并跌倒。');
        assert.match(causal,/因果候选|未形成可验证/);
        assert.ok(!causal.includes('操作失败：'), 'causal API should return an actual analysis');
        const chat = await send('chat','你好，请用一句话介绍你能做什么。');
        assert.ok(!chat.includes('操作失败：'), 'chat should return a real answer');
        await page.screenshot({path:path.join(output,'desktop.png'),fullPage:true});
        for (const width of [1440,390]) {
            await page.setViewport({width,height:960});
            const layout = await page.evaluate(() => {
                const button = document.getElementById('sendBtn').getBoundingClientRect();
                return {scroll:document.documentElement.scrollWidth,width:innerWidth,top:button.top,bottom:button.bottom,height:innerHeight};
            });
            assert.ok(layout.scroll <= width + 2, 'no horizontal overflow');
            assert.ok(layout.top >= 0 && layout.bottom <= layout.height, 'send action remains visible');
        }
        await page.screenshot({path:path.join(output,'mobile.png'),fullPage:true});
        assert.ok(!routes.includes('/api/v1/agent/execute'),'memory commands must never use the read-only Agent');
        assert.deepEqual(errors,[],'no uncaught page errors');
        console.log(JSON.stringify({status:'passed',inspect:true,store:true,retrieve:true,causal:true,chat:true,viewports:[1440,390],output_dir:output}));
    } finally {
        await browser.close();
        if (wrote) {
            const deletion = await fetch(base + '/api/sessions/' + encodeURIComponent(sessionID) + '?dry_run=false', {
                method:'DELETE',headers:{Authorization:'Bearer ' + token}
            });
            const proof = await deletion.json();
            assert.equal(deletion.status,200,'isolated test session cleanup must succeed');
            assert.equal(proof.complete ?? (proof.data && proof.data.complete),true,'test session deletion must be verified');
            console.log('PASS: isolated live test session deletion verified');
        }
    }
})().catch(error => {console.error(error.message);process.exitCode = 1;});
