'use strict';
const assert = require('node:assert/strict');
const fs = require('node:fs');
const vm = require('node:vm');
const path = require('node:path');
const source = fs.readFileSync(path.join(__dirname, '../../web/js/caregiver-memory-workflow.js'), 'utf8');

function setup(mode = 'chat', confirm = true) {
    const calls = [], messages = [];
    let reply = {};
    const elements = {
        memoryAction: {value: mode}, messageInput: {value: 'draft', style: {}},
        sendBtn: {disabled: false}, messagesContainer: {appendChild() {}, scrollHeight: 0}
    };
    const sandbox = {
        window: {CONFIG: {API_BASE_URL: 'http://local'}, confirm: () => confirm},
        document: {getElementById: id => elements[id], createElement: () => ({append() {}, appendChild() {}})},
        CURRENT_ROLE_CONFIG: {role: 'caregiver'}, JWT_TOKEN: 'server-jwt',
        currentSessionID: 'owned-session', USER_ID: 'caregiver_001', messageHistory: [],
        isFirstMessage: false, selectedFiles: [], Date, crypto: {randomUUID: () => 'test-trace'},
        addMessage: (role, content) => messages.push({role, content}),
        maskSensitiveForDisplay: s => s, saveCurrentSession() {},
        dismissWelcomeScreen() {}, showTypingIndicator() {}, hideTypingIndicator() {},
        isOfflineToken: t => t.startsWith('offline_'),
        fetch: async (url, options) => {
            calls.push({url, ...options, body: JSON.parse(options.body)});
            return {ok: true, status: 200, json: async () => typeof reply === 'function' ? reply(url) : reply};
        },
    };
    sandbox.window.window = sandbox.window;
    vm.createContext(sandbox);
    vm.runInContext(source, sandbox);
    return {sandbox, calls, messages, elements, reply: value => {reply = value;}, send: text => sandbox.window.routeCaregiverMemoryMessage(text)};
}

(async () => {
    const save = setup();
    save.reply({success:true, stored:true, envelope:{security_decision:'allow', doc_id:'doc-1'}, trace_id:'test-trace'});
    await save.send('请帮我保存这份合成档案');
    assert.match(save.calls[0].url, /\/api\/v1\/memory\/ingest$/);
    assert.equal(save.calls[0].body.persist, true);
    assert.equal(save.calls[0].body.session_id, 'owned-session');
    assert.match(save.messages.at(-1).content, /doc-1/);

    const create = setup();
    create.reply({success:true,stored:true,envelope:{security_decision:'allow',doc_id:'doc-2'}});
    await create.send('请你帮我创建一份合成患者档案');
    assert.equal(create.calls[0].body.persist,true);

    const cancelled = setup('store', false);
    await cancelled.send('合成档案');
    assert.equal(cancelled.calls.length, 0);
    assert.equal(cancelled.elements.messageInput.value, 'draft');

    const blocked = setup();
    blocked.reply({success:true, stored:false, envelope:{security_decision:'block'}, threats:[{type:'memory_poisoning'}]});
    await blocked.send('普通对话');
    assert.equal(blocked.calls.length, 1);
    assert.match(blocked.messages.at(-1).content, /阻断/);

    const failedWrite = setup('store');
    failedWrite.reply({success:true, stored:false, envelope:{security_decision:'allow'}});
    await failedWrite.send('合成档案');
    assert.match(failedWrite.messages.at(-1).content, /未写入/);

    const retrieve = setup('retrieve');
    retrieve.reply({success:true, contexts:[], retrieval_metadata:{retrieval_contract_fusion_mode:'no_evidence'}});
    await retrieve.send('工具超时');
    assert.match(retrieve.calls[0].url, /\/api\/v1\/memory\/retrieve$/);
    assert.match(retrieve.messages.at(-1).content, /未找到/);

    const chat = setup();
    chat.reply(url => url.endsWith('/api/chat')
        ? {success:true,data:{message:'服务端脱敏答复', session_id:'owned-session'}}
        : {success:true,stored:false,envelope:{security_decision:'allow'}});
    await chat.send('你好');
    assert.equal(chat.calls.length, 2);
    assert.equal(chat.calls[1].body.agent_mode, false);
    assert.equal(chat.calls[0].body.persist, false);
    assert.match(chat.messages.at(-1).content, /服务端脱敏答复/);

    const offline = setup('store');
    offline.sandbox.window.CONFIG.OFFLINE_MODE = true;
    await offline.send('离线记录');
    assert.equal(offline.calls.length, 0);
    assert.match(offline.messages.at(-1).content, /离线/);

    const causal = setup('causal');
    causal.reply(url => url.endsWith('/causal/extract')
        ? {success:true,relations:[],quality:{confidence_level:'insufficient_evidence'}}
        : {success:true,stored:false,envelope:{security_decision:'allow'}});
    await causal.send('没有明确因果的合成文本');
    assert.equal(causal.calls[1].body.persist,false);
    assert.match(causal.messages.at(-1).content,/未形成可验证/);

    const badResponse = setup('inspect');
    badResponse.reply({success:true});
    await badResponse.send('证据缺失');
    assert.match(badResponse.messages.at(-1).content, /失败|缺少/);

    const forbidden = setup('retrieve');
    forbidden.sandbox.fetch = async () => ({ok:false,status:403,json:async()=>({success:false,error:'forbidden'})});
    await forbidden.send('其他会话');
    assert.match(forbidden.messages.at(-1).content,/没有当前会话的操作权限/);
    assert.equal(forbidden.elements.messageInput.value,'其他会话');
    for (const flow of [save, blocked, retrieve, chat]) {
        assert.ok(flow.calls.every(c => !c.url.includes('/agent/execute')));
        assert.equal(flow.elements.sendBtn.disabled, false);
    }
    console.log('PASS: memory write confirmation, block, empty retrieval, chat, offline and missing evidence');
})().catch(error => {console.error(error);process.exitCode = 1;});
