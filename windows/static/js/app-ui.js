(() => {
    'use strict';

    const KEYS = {
        theme: 'kook.ui.theme',
        density: 'kook.ui.density',
        reducedMotion: 'kook.ui.reducedMotion'
    };

    const THEME_STYLESHEET_ID = 'kook-theme-stylesheet';
    const DEFAULT_THEME = document.querySelector('meta[name="kook-default-theme"]')?.content === 'light' ? 'light' : 'dark';
    const systemThemeQuery = window.matchMedia?.('(prefers-color-scheme: dark)') || null;

    function ensureThemeStylesheet() {
        if (document.getElementById(THEME_STYLESHEET_ID)) return;
        const link = document.createElement('link');
        link.id = THEME_STYLESHEET_ID;
        link.rel = 'stylesheet';
        link.href = '/static/css/theme.css?v=1.0';
        document.head.appendChild(link);
    }

    function readBoolean(key, fallback = false) {
        try {
            const value = localStorage.getItem(key);
            if (value === null) return fallback;
            return value === 'true';
        } catch (error) {
            console.warn('无法读取界面偏好:', error);
            return fallback;
        }
    }

    function resolveTheme(theme) {
        if (theme === 'system') {
            return systemThemeQuery?.matches ? 'dark' : 'light';
        }
        return theme === 'light' ? 'light' : 'dark';
    }

    function getPreferences() {
        let density = 'comfortable';
        let theme = DEFAULT_THEME;
        try {
            density = localStorage.getItem(KEYS.density) || 'comfortable';
            theme = localStorage.getItem(KEYS.theme) || DEFAULT_THEME;
        } catch (error) {
            console.warn('无法读取界面偏好:', error);
        }
        if (!['comfortable', 'compact'].includes(density)) {
            density = 'comfortable';
        }
        if (!['dark', 'light', 'system'].includes(theme)) {
            theme = DEFAULT_THEME;
        }
        return {
            theme,
            resolvedTheme: resolveTheme(theme),
            density,
            reducedMotion: readBoolean(KEYS.reducedMotion, false)
        };
    }

    function applyPreferences() {
        ensureThemeStylesheet();
        const preferences = getPreferences();
        const root = document.documentElement;
        root.classList.toggle('ui-density-compact', preferences.density === 'compact');
        root.classList.toggle('ui-reduced-motion', preferences.reducedMotion);
        root.dataset.uiDensity = preferences.density;
        root.dataset.uiThemeMode = preferences.theme;
        root.dataset.uiTheme = preferences.resolvedTheme;
        root.dataset.bsTheme = preferences.resolvedTheme;
        root.style.colorScheme = preferences.resolvedTheme;
        const themeColor = document.querySelector('meta[name="theme-color"]');
        if (themeColor) themeColor.content = preferences.resolvedTheme === 'light' ? '#f4f6fa' : '#0d0f12';
        window.dispatchEvent(new CustomEvent('kookui:preferences-changed', { detail: preferences }));
        return preferences;
    }

    function setPreference(name, value) {
        try {
            if (name === 'theme') {
                const normalized = ['dark', 'light', 'system'].includes(value) ? value : DEFAULT_THEME;
                localStorage.setItem(KEYS.theme, normalized);
            } else if (name === 'density') {
                const normalized = value === 'compact' ? 'compact' : 'comfortable';
                localStorage.setItem(KEYS.density, normalized);
            } else if (name === 'reducedMotion') {
                localStorage.setItem(KEYS.reducedMotion, value ? 'true' : 'false');
            }
        } catch (error) {
            console.warn('无法保存界面偏好:', error);
        }
        return applyPreferences();
    }

    async function setThemePreference(value, origin) {
        const next = ['dark', 'light', 'system'].includes(value) ? value : DEFAULT_THEME;
        const before = getPreferences();
        const resolved = resolveTheme(next);
        const reduceMotion = before.reducedMotion || window.matchMedia?.('(prefers-reduced-motion: reduce)')?.matches;
        const root = document.documentElement;
        if (resolved === before.resolvedTheme || reduceMotion || !origin ||
            typeof document.startViewTransition !== 'function' || root.dataset.themeTransition) {
            return setPreference('theme', next);
        }

        const bounds = origin.getBoundingClientRect();
        const x = bounds.left + bounds.width / 2;
        const y = bounds.top + bounds.height / 2;
        const radius = Math.hypot(Math.max(x, innerWidth - x), Math.max(y, innerHeight - y)) + 2;
        const revealDark = resolved === 'dark';
        root.dataset.themeTransition = revealDark ? 'reveal-dark' : 'collapse-dark';
        const transition = document.startViewTransition(() => setPreference('theme', next));
        try {
            await transition.ready;
            await root.animate(
                { clipPath: revealDark
                    ? [`circle(0 at ${x}px ${y}px)`, `circle(${radius}px at ${x}px ${y}px)`]
                    : [`circle(${radius}px at ${x}px ${y}px)`, `circle(0 at ${x}px ${y}px)`] },
                { duration: 520, easing: 'cubic-bezier(.22, 1, .36, 1)',
                    fill: 'both', pseudoElement: revealDark
                        ? '::view-transition-new(root)' : '::view-transition-old(root)' }
            ).finished;
        } catch (error) {
            transition.skipTransition?.();
        } finally {
            await transition.finished.catch(() => {});
            delete root.dataset.themeTransition;
        }
        return getPreferences();
    }

    function resetPreferences() {
        try {
            Object.values(KEYS).forEach(key => localStorage.removeItem(key));
        } catch (error) {
            console.warn('无法重置界面偏好:', error);
        }
        return applyPreferences();
    }

    function isFreshAge(value, thresholdSeconds) {
        const age = Number(value);
        return Number.isFinite(age) && age >= 0 && age <= thresholdSeconds;
    }

    function applySidebarHealth(state) {
        const dot = document.getElementById('sidebar-health-dot');
        if (!dot) return;
        dot.classList.remove('online', 'warning', 'error');
        if (state) dot.classList.add(state);
    }

    async function refreshSidebarHealth() {
        const dot = document.getElementById('sidebar-health-dot');
        if (!dot) return;
        try {
            const response = await fetch('/api/debug', { cache: 'no-store' });
            const data = await response.json();
            if (!response.ok || data.status !== 'success') {
                throw new Error(data.error || `HTTP ${response.status}`);
            }
            const botHealthy = /运行中/.test(String(data.bot_status || '')) || data.bot_state === 'running';
            const loopFresh = isFreshAge(data.bot_loop_heartbeat_age, 120);
            const gatewayHealthy = !data.kook_gateway_probe_available || isFreshAge(data.kook_gateway_heartbeat_age, 150);
            const dependenciesReady = Boolean(data.token_valid) && Boolean(data.ffmpeg_path);
            if (botHealthy && loopFresh && gatewayHealthy && dependenciesReady) {
                applySidebarHealth('online');
                dot.title = '系统状态正常';
            } else if (botHealthy) {
                applySidebarHealth('warning');
                dot.title = '系统运行中，但存在需要关注的项目';
            } else {
                applySidebarHealth('error');
                dot.title = '系统状态异常';
            }
        } catch (error) {
            applySidebarHealth('error');
            dot.title = '无法读取系统状态';
        }
    }

    window.KookUI = {
        getPreferences,
        applyPreferences,
        setPreference,
        setThemePreference,
        resetPreferences,
        refreshSidebarHealth
    };

    if (systemThemeQuery) {
        const handleSystemThemeChange = () => {
            if (getPreferences().theme === 'system') applyPreferences();
        };
        if (typeof systemThemeQuery.addEventListener === 'function') {
            systemThemeQuery.addEventListener('change', handleSystemThemeChange);
        } else if (typeof systemThemeQuery.addListener === 'function') {
            systemThemeQuery.addListener(handleSystemThemeChange);
        }
    }

    applyPreferences();
    document.addEventListener('DOMContentLoaded', refreshSidebarHealth, { once: true });
})();
