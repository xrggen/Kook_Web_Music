'use strict';

(() => {
    const pill = document.getElementById('v3-cloud-status');
    if (!pill) return;
    const label = pill.querySelector('.v3-connection-label');
    const states = {
        connected: ['connected', 'Cloud 已连接'],
        connecting: ['connecting', 'Cloud 连接中'],
        starting: ['connecting', 'Cloud 启动中'],
        disabled: ['idle', 'Cloud 已禁用'],
        disconnected: ['error', 'Cloud 已断开'],
        configuration_error: ['error', 'Cloud 配置异常'],
        local_runtime_unavailable: ['error', '本地服务异常'],
        failed: ['error', 'Cloud Agent 异常'],
    };
    let inFlight = false;
    let lastText = '';

    function display(state, text) {
        pill.dataset.state = state;
        if (lastText !== text) {
            label.textContent = text;
            pill.setAttribute('aria-label', 'Cloud 连接状态：' + text);
            lastText = text;
        }
    }

    async function refresh() {
        if (inFlight || document.visibilityState === 'hidden') return;
        inFlight = true;
        try {
            const response = await fetch('/api/admin/edge/status', { cache: 'no-store' });
            const data = await response.json();
            if (!response.ok || data.success !== true) throw new Error('status');
            const [state, text] = states[data.edge?.state] || ['error', 'Cloud 状态未知'];
            display(state, text);
        } catch {
            display('error', 'Cloud 状态读取失败');
        } finally {
            inFlight = false;
        }
    }

    refresh();
    const timer = window.setInterval(refresh, 10000);
    document.addEventListener('visibilitychange', () => {
        if (document.visibilityState === 'visible') refresh();
    });
    window.addEventListener('pagehide', () => window.clearInterval(timer), { once: true });
})();
