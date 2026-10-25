/* Chat, inspection, confirmed writes and retrieval have separate API contracts.
 * Never delegate a memory write to the read-only research Agent. */
(function () {
    'use strict';
    let busy = false;
    const $ = id => document.getElementById(id);
    const labels = {allow:'通过', redact:'需要脱敏', block:'已阻断', insufficient_evidence:'证据不足'};

    function inferAction(text, selected) {
        if (selected !== 'chat') return selected;
        const prefix = '(?:请你|请|麻烦你|麻烦)?\\s*(?:帮我|帮忙)?\\s*';
        if (new RegExp('^' + prefix + '(?:保存|存入|记住|记录|新增记录|护理记录|保存记录)').test(text) ||
            new RegExp('^' + prefix + '(?:把|将).{1,80}(?:保存|存入|记住)').test(text) ||
            new RegExp('^' + prefix + '(?:建立|创建|新增).{0,30}(?:档案|记录|记忆)').test(text)) return 'store';
        if (/^(?:请|帮我|请帮我)?\s*(?:查询|检索|查找|搜索)(?:.*记录|.*记忆|.*档案|.*事件)/.test(text)) return 'retrieve';
        return 'chat';
    }

    async function request(path, body, trace) {
        const base = (window.CONFIG && window.CONFIG.API_BASE_URL || location.origin).replace(/\/$/, '');
        let response;
        try {
            response = await fetch(base + path, {
                method:'POST', headers:{'Content-Type':'application/json', Authorization:'Bearer ' + JWT_TOKEN, 'X-Trace-ID':trace},
                body:JSON.stringify(body)
            });
        } catch (_) { throw new Error('无法连接后端，请检查 Docker 服务和 API 地址。'); }
        const value = await response.json().catch(() => null);
        if (!response.ok || !value || value.success === false) {
            const hints = {401:'登录已过期，请重新登录',403:'没有当前会话的操作权限',404:'会话或接口不存在',503:'服务依赖未就绪'};
            throw new Error(hints[response.status] || value && (value.error || value.message) || '接口未返回有效 JSON');
        }
        return value;
    }

    function evidence(body, action) {
        const envelope = body.envelope || {};
        const meta = body.retrieval_metadata || {};
        const panel = document.createElement('section');
        panel.className = 'memory-evidence';
        panel.setAttribute && panel.setAttribute('aria-label', '本次请求证据');
        const title = document.createElement('strong');
        title.textContent = action === 'chat' ? '对话前的输入安全检查' : '本次处理证据';
        panel.appendChild(title);
        const values = action === 'retrieve'
            ? [['检索模式',meta.retrieval_contract_fusion_mode || meta.retrieval_fusion_mode || '未返回'],
               ['命中记录',Array.isArray(body.contexts) ? body.contexts.length : 0],
               ...Object.entries(meta.retrieval_contract_source_statuses || {}).map(([k,v]) => [k,v])]
            : [['安全判定',labels[envelope.security_decision] || envelope.security_decision || '未返回'],
               ['写入状态',body.stored === true ? '已写入' : '未写入'],
               ['BM25 索引',body.bm25_indexed === true ? '已更新' : '未更新'],
               ['证据图',body.graph_status || '未请求']];
        const security = body.security_evidence || {};
        const profile = security.profile_evidence || {};
        if (security.profile) values.push(['检测链',security.profile]);
        for (const [key,value] of values) {
            const item = document.createElement('span');
            item.textContent = key + '：' + String(value);
            panel.appendChild(item);
        }
        if (action !== 'retrieve' && (security.asdf || profile.layers)) {
            const details = document.createElement('details');
            const summary = document.createElement('summary');
            summary.textContent = '查看检测层与归一化证据';
            details.appendChild(summary);
            const lines = document.createElement('div');
            const asdf = security.asdf || {};
            lines.textContent = [
                'ASDF 版本：' + (asdf.pipeline_version || '未返回'),
                '归一化步骤：' + (Array.isArray(asdf.normalization_steps) ? asdf.normalization_steps.length : '未返回'),
                '原始内容哈希：' + (asdf.original_sha256 || '未返回'),
                ...(Array.isArray(profile.layers) ? profile.layers.map(layer => `${layer.layer}：${layer.status} · 命中 ${layer.match_count ?? '未返回'}`) : []),
                '早停原因：' + (profile.early_stop_reason || '未返回')
            ].join('\n');
            details.appendChild(lines);
            panel.appendChild(details);
        }
        const detail = document.createElement('small');
        detail.textContent = 'trace：' + (body.trace_id || '未返回') +
            (typeof body.latency_ms === 'number' ? ' · ' + body.latency_ms + ' ms' : '');
        panel.appendChild(detail);
        $('messagesContainer').appendChild(panel);
        $('messagesContainer').scrollTop = $('messagesContainer').scrollHeight;
    }

    function remember(role, content) {
        addMessage(role, content);
        messageHistory.push({role, content, timestamp:Date.now()});
    }

    window.routeCaregiverMemoryMessage = async function (text) {
        if (typeof CURRENT_ROLE_CONFIG === 'undefined' || CURRENT_ROLE_CONFIG.role !== 'caregiver' || !$('memoryAction')) return false;
        // Existing attachment handling remains on the protected chat upload route.
        if (typeof selectedFiles !== 'undefined' && selectedFiles.length) {
            if ($('memoryAction').value !== 'chat') {
                addMessage('assistant','当前操作仅处理文本。请移除附件，或选择对话使用文件流程。');
                return true;
            }
            return false;
        }
        if (busy) return true;
        if (window.CONFIG && window.CONFIG.OFFLINE_MODE || !JWT_TOKEN || isOfflineToken(JWT_TOKEN)) {
            addMessage('assistant','当前为离线或未登录状态，未调用 API、未写入记忆。请先在线登录。');
            return true;
        }
        const action = inferAction(text, $('memoryAction').value);
        if (action === 'store' && !window.confirm('确认将当前输入保存到本人的当前会话？服务端会先检查并脱敏；取消则不会写入。')) return true;
        busy = true;
        $('sendBtn').disabled = true;
        $('memoryAction').disabled = true;
        if (isFirstMessage) dismissWelcomeScreen();
        const display = maskSensitiveForDisplay(text).replace(/((?:api[_-]?key|token|password|密码)\s*[:=：]\s*)\S+/gi,'$1[已隐藏]');
        remember('user', display);
        $('messageInput').value = '';
        $('messageInput').style.height = 'auto';
        showTypingIndicator();
        const trace = typeof crypto !== 'undefined' && crypto.randomUUID ? crypto.randomUUID() : 'memory-' + Date.now();
        try {
            if (action === 'retrieve') {
                const result = await request('/api/v1/memory/retrieve', {session_id:currentSessionID,query:text,limit:5}, trace);
                evidence(result, action);
                const contexts = Array.isArray(result.contexts) ? result.contexts : [];
                remember('assistant', contexts.length
                    ? '当前会话检索结果：\n' + contexts.map((item,index) => `${index + 1}. ${item.content || item.summary || '未提供摘要'}\n文档：${item.doc_id || item.id || '未返回'}`).join('\n\n')
                    : '当前授权会话未找到匹配记忆。请先保存一条记录后再查询；不会查询其他用户或会话。');
                return true;
            }
            const result = await request('/api/v1/memory/ingest', {
                session_id:currentSessionID, content:text, source_type:'agent_conversation', persist:action === 'store'
            }, trace);
            const envelope = result.envelope;
            if (!envelope || !labels[envelope.security_decision]) throw new Error('安全响应缺少有效判定，操作已停止。');
            evidence(result, action);
            const decision = envelope.security_decision;
            if (decision === 'block' || decision === 'insufficient_evidence') {
                const threats = (result.threats || []).map(item => item.type).filter(Boolean).join('、');
                remember('assistant', `安全${decision === 'block' ? '阻断' : '证据不足'}：未继续对话或写入。${threats ? '\n威胁类型：' + threats : ''}\n依据：${result.decision_reason || '服务端安全策略'}`);
                return true;
            }
            if (action === 'store') {
                remember('assistant', result.stored === true
                    ? `记忆已保存。\n文档 ID：${envelope.doc_id || '未返回'}\n范围：当前登录用户 / 当前会话。${decision === 'redact' ? '\n敏感字段已按服务端策略脱敏。' : ''}\n现在可以选择“查询记忆”查看来源。`
                    : '本次未写入记忆。服务端没有返回 stored=true，请检查安全证据或依赖状态后重试。');
            } else if (action === 'causal') {
                const response = await request('/api/v1/causal/extract', {
                    text, persist:false, use_rules:true, use_pmi:false, use_llm:true, min_confidence:0.5
                }, trace);
                const causal = response.data || response;
                const relations = Array.isArray(causal.relations) ? causal.relations : [];
                const quality = causal.quality || {};
                remember('assistant', relations.length
                    ? '因果候选（待人工复核，未写入记忆）：\n' + relations.map((item,index) =>
                        `${index + 1}. 对象：${item.object || '未抽取'}\n中介：${item.mediator || '未抽取'}\n属性：${item.property || '未抽取'}\n结果：${item.result || '未抽取'}`
                    ).join('\n\n') + '\n审查状态：' + (quality.confidence_level || '未返回')
                    : '本次未形成可验证的因果候选，未写入记忆。请补充原文证据后重试。');
            } else if (action === 'inspect') {
                remember('assistant', `安全检查完成：${labels[decision]}。本次仅分析，未保存记忆。\n依据：${result.decision_reason || '服务端安全策略'}`);
            } else {
                const response = await request('/api/chat', {session_id:currentSessionID,message:text,history:messageHistory.slice(-10),agent_mode:false}, trace);
                const chat = response.data || response;
                if (!chat.message) throw new Error('对话接口没有返回答复');
                if (chat.session_id) currentSessionID = chat.session_id;
                if (chat.user_message && typeof updateLastUserMessage === 'function') {
                    updateLastUserMessage(chat.user_message);
                    messageHistory[messageHistory.length - 1].content = chat.user_message;
                }
                remember('assistant', chat.message);
                if (chat.memory_write_applied && typeof addMemoryWriteStatus === 'function') addMemoryWriteStatus();
            }
        } catch (error) {
            remember('assistant', '操作失败：' + error.message + '\n未确认成功的写入不会显示为已保存。请保留输入后重试。');
            // Restore the submitted input for an explicit retry; never auto-retry a write.
            $('messageInput').value = text;
        } finally {
            hideTypingIndicator();
            $('sendBtn').disabled = false;
            $('memoryAction').disabled = false;
            busy = false;
            saveCurrentSession();
        }
        return true;
    };
}());
