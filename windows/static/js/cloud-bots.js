(() => {
    'use strict';
    const el = id => document.getElementById(id);
    async function call(path, options = {}) {
        const response = await fetch(path, { cache: 'no-store', ...options, headers: { 'Content-Type': 'application/json', ...options.headers } });
        const body = await response.json();
        if (!response.ok || !body.success) throw new Error(body.error || '操作未完成');
        return body;
    }
    function option(select, id, name) { const node = document.createElement('option'); node.value = id; node.textContent = name; select.append(node); }
    async function members() {
        const id = el('member-bot').value, target = el('bot-members-list'); target.replaceChildren();
        if (!id) return;
        try {
            const data = await call(`/api/admin/cloud/bots/${encodeURIComponent(id)}/members`);
            if (el('member-bot').value !== id) return;
            for (const row of data.members || []) {
                const line = document.createElement('p'); line.className = 'muted-copy';
                line.textContent = `用户 ${row.username || row.user_id} · ${row.role} · ${JSON.stringify(row.scopes || [])}`; target.append(line);
            }
        } catch (error) { target.textContent = error.message; }
    }
    async function refresh() {
        const target = el('cloud-bots-list'); target.textContent = '正在加载…';
        try {
            const [data, users] = await Promise.all([call('/api/admin/cloud/bots'), call('/api/admin/users')]);
            target.replaceChildren(); const choice = el('member-bot').value; el('member-bot').replaceChildren(); el('member-user').replaceChildren();
            for (const user of users.users || []) option(el('member-user'), user.id, user.username);
            for (const bot of data.bots || []) {
                const id = String(bot.bot_id || bot.id); option(el('member-bot'), id, `${bot.name || id} · ${id}`);
                const card = document.createElement('div'); card.className = 'settings-note mb-3';
                const title = document.createElement('strong'); title.textContent = `${bot.name || id} · ${id}`;
                const detail = document.createElement('p'); detail.className = 'muted-copy';
                detail.textContent = `${bot.connected ? '连接在线' : '离线'} · ${bot.binding_status || '待核对'} · 客户端 ${bot.agent_id || bot.active_agent_id || '未绑定'}`;
                card.append(title, detail);
                for (const claim of bot.claims || []) {
                    const agent = claim.agent_id;
                    if (!agent || agent === bot.agent_id) continue;
                    const claimLabel = document.createElement('p'); claimLabel.className = 'muted-copy';
                    claimLabel.textContent = `申请客户端：${claim.display_name || agent} · ${agent}`; card.append(claimLabel);
                    const button = document.createElement('button'); button.className = 'app-header-button'; button.textContent = '批准此客户端'; button.type = 'button';
                    button.addEventListener('click', async () => {
                        button.disabled = true;
                        try { await call(`/api/admin/cloud/bots/${encodeURIComponent(id)}/binding`, { method: 'PATCH', body: JSON.stringify({ agent_id: agent, approve: true }) }); await refresh(); }
                        catch (error) { detail.textContent = error.message; button.disabled = false; }
                    }); card.append(button);
                }
                if (bot.agent_id) {
                    const revoke = document.createElement('button'); revoke.type = 'button'; revoke.className = 'app-header-button'; revoke.textContent = '撤销当前绑定';
                    revoke.addEventListener('click', async () => {
                        if (!window.confirm(`撤销机器人 ${bot.name || id} 的远程客户端绑定？本地播放不会因此停止。`)) return;
                        revoke.disabled = true;
                        try { await call(`/api/admin/cloud/bots/${encodeURIComponent(id)}/binding`, { method: 'PATCH', body: JSON.stringify({ revoke: true }) }); await refresh(); }
                        catch (error) { detail.textContent = error.message; revoke.disabled = false; }
                    }); card.append(revoke);
                }
                target.append(card);
            }
            if (!target.childNodes.length) target.textContent = '暂无机器人。请先生成配对码并在客户端接入。';
            if ([...el('member-bot').options].some(item => item.value === choice)) el('member-bot').value = choice;
            await members();
        } catch (error) { target.textContent = error.message; }
    }
    el('cloud-pair-form').addEventListener('submit', async event => {
        event.preventDefault(); const output = el('pair-output'), button = event.submitter; button.disabled = true; output.textContent = '';
        try {
            const bot_id = el('pair-bot-id').value.trim();
            const data = await call('/api/admin/cloud/pairing-codes', { method: 'POST', body: JSON.stringify(bot_id ? { bot_id } : {}) });
            output.textContent = `配对码：${data.code} · 到期：${new Date(Number(data.expires_at) * 1000).toLocaleString()}。仅交给要接入的客户端。`;
        } catch (error) { output.textContent = error.message; } finally { button.disabled = false; }
    });
    el('bot-member-form').addEventListener('submit', async event => {
        event.preventDefault(); const output = el('member-output');
        try {
            const id = el('member-bot').value; if (!id) throw new Error('请先选择机器人');
            await call(`/api/admin/cloud/bots/${encodeURIComponent(id)}/members`, { method: 'POST', body: JSON.stringify({
                user_id: Number(el('member-user').value), role: el('member-role').value, scopes: JSON.parse(el('member-scopes').value),
            }) }); output.textContent = '授权已保存'; await members();
        } catch (error) { output.textContent = error.message; }
    });
    el('member-bot').addEventListener('change', members); el('cloud-bots-refresh').addEventListener('click', refresh); refresh();
})();
