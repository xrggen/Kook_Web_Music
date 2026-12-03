/* Cloud runtime requests always carry the robot selected by this document. */
(() => {
    'use strict';
    const user = document.querySelector('meta[name="kook-cloud-user"]')?.content;
    if (!user) return;
    const originalFetch = window.fetch.bind(window);
    const runtimePaths = new Set([
        '/api/guilds', '/api/channels', '/api/channels/active', '/api/channels/members', '/api/channels/members/subscribe', '/api/search',
        '/api/join', '/api/leave', '/api/play', '/api/playlist', '/api/playlist/add',
        '/api/playlist/current', '/api/playlist/repeat', '/api/playlist/single-repeat',
        '/api/playlist/promote', '/api/remove', '/api/clear', '/api/pause', '/api/resume',
        '/api/skip', '/api/stop', '/api/seek', '/api/stats', '/api/debug', '/api/logs',
        '/api/logs/clear', '/api/system/status', '/api/system/cleanup',
        '/api/system/cleanup/config', '/api/terminal/output', '/api/cache/test',
    ]);
    let selected = '', bots = [], generation = 0, changing = false;
    const active = new Set();
    const selectionKey = `kook.cloud.${user}.bot`;
    const failure = () => new DOMException('机器人上下文已改变', 'AbortError');
    const key = name => `kook.cloud.${user}.bot.${selected || 'none'}.${name}`;
    function stored(name) { try { return localStorage.getItem(name); } catch { return null; } }
    function save(name, value) { try { value == null ? localStorage.removeItem(name) : localStorage.setItem(name, value); } catch {} }
    const isRuntime = path => runtimePaths.has(path) || /^\/api\/(?:qq\/|bili\/)?account\//.test(path);
    function updateLinks() {
        if (!selected) return;
        if (bots.find(row => row.bot_id === selected)?.role === 'manager') {
            const nav = document.querySelector('.app-nav');
            for (const [path, title] of [['/account', '音乐账号'], ['/status', '系统状态']]) {
                if (nav && !nav.querySelector(`a[href^="${path}"]`)) {
                    const anchor = document.createElement('a'); anchor.className = 'app-nav-item'; anchor.href = path; anchor.textContent = title; nav.append(anchor);
                }
            }
        }
        for (const anchor of document.querySelectorAll('a[href]')) {
            const url = new URL(anchor.href, location.href);
            if (url.origin === location.origin && !url.pathname.startsWith('/api/')) {
                url.searchParams.set('bot', selected);
                anchor.href = url.pathname + url.search + url.hash;
            }
        }
    }
    function selectBot(id) {
        if (id === selected || changing || (id && !bots.some(bot => bot.bot_id === id))) return;
        changing = true; generation++;
        for (const controller of active) controller.abort();
        save(selectionKey, id || null);
        const url = new URL(location.href); url.searchParams.set('bot', id);
        const next = bots.find(row => row.bot_id === id);
        if (['/account', '/status', '/monitor'].includes(url.pathname) && next?.role !== 'manager') url.pathname = '/dashboard';
        location.replace(url.pathname + url.search + url.hash);
    }
    async function discoverBots() {
        const response = await originalFetch('/api/bots', { cache: 'no-store' });
        const data = await response.json();
        if (!response.ok || !data.success) throw new Error(data.error || '机器人列表读取失败');
        return (Array.isArray(data.bots) ? data.bots : []).filter(bot => typeof bot.bot_id === 'string');
    }
    function render(error = '') {
        updateLinks();
        const selector = document.getElementById('cloud-bot-selector');
        const list = document.getElementById('cloud-bot-list');
        const name = document.getElementById('cloud-bot-name');
        if (!selector || !list || !name) return;
        const current = bots.find(bot => bot.bot_id === selected);
        name.textContent = current ? (current.name || current.bot_id) : (error ? '机器人读取失败' : '选择机器人');
        list.replaceChildren();
        if (error || !bots.length) {
            const empty = document.createElement('div'); empty.className = 'dashboard-loading';
            empty.textContent = error || '暂无获准的机器人'; list.append(empty);
        } else for (const bot of bots) {
            const button = document.createElement('button'); button.type = 'button';
            button.className = 'guild-item bot-item'; button.dataset.botId = bot.bot_id;
            button.classList.toggle('active', bot.bot_id === selected);
            button.setAttribute('aria-pressed', String(bot.bot_id === selected));
            const avatar = document.createElement('span'); avatar.className = 'guild-avatar';
            const icon = document.createElement('i'); icon.className = 'bi bi-robot'; icon.setAttribute('aria-hidden', 'true'); avatar.append(icon);
            const copy = document.createElement('span'); copy.className = 'guild-copy';
            const title = document.createElement('strong'); title.textContent = bot.name || bot.bot_id;
            const status = document.createElement('span'); status.textContent = `${bot.connected && bot.service_ready ? '在线' : '离线 / 未就绪'} · ${bot.bot_id}`;
            copy.append(title, status);
            const check = document.createElement('i'); check.className = 'bi bi-check-lg guild-check'; check.setAttribute('aria-hidden', 'true');
            button.append(avatar, copy, check);
            button.addEventListener('click', () => { selector.open = false; selectBot(bot.bot_id); });
            list.append(button);
        }
        const refresh = document.getElementById('reload-bots-btn');
        if (refresh && !selector.dataset.botBound) {
            selector.dataset.botBound = 'true';
            refresh.addEventListener('click', async () => {
                if (refresh.disabled || changing) return;
                refresh.disabled = true;
                try {
                    bots = await discoverBots();
                    if (selected && !bots.some(bot => bot.bot_id === selected)) { selectBot(''); return; }
                    render();
                } catch (problem) { render(problem.message || '机器人列表读取失败'); }
                finally { refresh.disabled = false; }
            });
        }
    }
    const ready = (async () => {
        try {
            bots = await discoverBots();
            const requested = new URL(location.href).searchParams.get('bot');
            const choice = requested === null ? stored(selectionKey) : requested;
            if (bots.some(bot => bot.bot_id === choice)) selected = choice;
            else if (requested === null && !choice && bots.length === 1) selected = bots[0].bot_id;
            if (selected) save(selectionKey, selected);
            await new Promise(resolve => document.readyState === 'loading' ? document.addEventListener('DOMContentLoaded', resolve, { once: true }) : resolve());
            render();
        } catch (error) {
            await new Promise(resolve => document.readyState === 'loading' ? document.addEventListener('DOMContentLoaded', resolve, { once: true }) : resolve());
            render(error.message || '机器人列表读取失败');
        }
    })();
    window.KookBotContext = Object.freeze({ ready, get botId() { return selected; }, userId: user,
        storageKey: key, get bots() { return bots.slice(); },
        href(path) { const url = new URL(path, location.href); if (selected) url.searchParams.set('bot', selected); return url.pathname + url.search + url.hash; },
    });
    window.fetch = async function(input, init = {}) {
        const source = new URL(input instanceof Request ? input.url : String(input), location.href);
        if (source.origin !== location.origin || !isRuntime(source.pathname)) return originalFetch(input, init);
        await ready;
        if (!selected || changing) return new Response(JSON.stringify({ success: false, code: 'BOT_SELECTION_REQUIRED', error: '请先在播放页面选择机器人' }), { status: 409, headers: { 'Content-Type': 'application/json' } });
        const epoch = generation, controller = new AbortController();
        const signal = init.signal || (input instanceof Request ? input.signal : null);
        const abort = () => controller.abort();
        if (signal?.aborted) controller.abort(); else signal?.addEventListener('abort', abort, { once: true });
        active.add(controller);
        source.pathname = `/api/bots/${encodeURIComponent(selected)}` + source.pathname.slice(4);
        const options = { ...init, signal: controller.signal };
        const method = String(init.method || (input instanceof Request ? input.method : 'GET')).toUpperCase();
        if (!['GET', 'HEAD'].includes(method)) {
            const headers = new Headers(init.headers || (input instanceof Request ? input.headers : undefined));
            if (!headers.has('Idempotency-Key')) headers.set('Idempotency-Key', crypto.randomUUID());
            const bot = bots.find(row => row.bot_id === selected);
            if (bot?.service_generation) headers.set('X-Kook-Service-Generation', bot.service_generation);
            if (bot?.connection_epoch) headers.set('X-Kook-Connection-Epoch', bot.connection_epoch);
            options.headers = headers;
        }
        try {
            const response = await originalFetch(input instanceof Request ? new Request(source.href, new Request(input, options)) : source.href, options);
            if (epoch !== generation) throw failure();
            if (response.status === 409) {
                const problem = await response.clone().json().catch(() => ({}));
                if (problem.code === 'BOT_CONTEXT_CHANGED') {
                    const fresh = await originalFetch('/api/bots', { cache: 'no-store' });
                    const snapshot = await fresh.json().catch(() => ({}));
                    if (fresh.ok && snapshot.success && Array.isArray(snapshot.bots)) {
                        bots = snapshot.bots;
                        if (!bots.some(row => row.bot_id === selected)) selected = '';
                        render();
                    }
                }
            }
            const json = response.json.bind(response);
            response.json = async () => { const data = await json(); if (epoch !== generation) throw failure(); return data; };
            return response;
        } finally { active.delete(controller); signal?.removeEventListener('abort', abort); }
    };
})();
