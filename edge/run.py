#!/usr/bin/env python3
from __future__ import annotations

import logging
import json
import os
import sys
import uuid
from pathlib import Path

from dotenv import load_dotenv
from jinja2 import ChoiceLoader, FileSystemLoader

ROOT = Path(__file__).resolve().parents[1]
EDGE_DIR = Path(__file__).resolve().parent
if str(ROOT) not in sys.path:
    sys.path.insert(0, str(ROOT))


def _platform_dir() -> Path:
    configured = os.environ.get("EDGE_PLATFORM_DIR", "").strip()
    if configured:
        path = Path(configured).expanduser()
        if not path.is_absolute():
            path = ROOT / path
        return path.resolve()
    return (ROOT / ("windows" if sys.platform == "win32" else "Ubuntu")).resolve()


def _load_configuration(platform_dir: Path):
    if os.environ.get("KOOK_MUSIC_SKIP_DOTENV") != "1":
        load_dotenv(platform_dir / ".env", override=False)
        edge_env = Path(os.environ.get("EDGE_ENV_FILE", EDGE_DIR / ".env")).expanduser()
        if not edge_env.is_absolute():
            edge_env = ROOT / edge_env
        load_dotenv(edge_env, override=True)

    os.environ.setdefault("EDGE_LOCAL_WEB_HOST", "127.0.0.1")
    if sys.platform == 'win32':
        os.environ['EDGE_LOCAL_WEB_HOST'] = '127.0.0.1'
        os.environ['KOOK_MUSIC_EDGE_LOCAL_OPEN'] = '1'
    os.environ.setdefault("EDGE_LOCAL_PORT", os.environ.get("PORT", "18473"))
    os.environ["HOST"] = os.environ["EDGE_LOCAL_WEB_HOST"]
    os.environ["PORT"] = os.environ["EDGE_LOCAL_PORT"]
    os.environ.setdefault("AUTH_COOKIE_SECURE", "false")
    os.environ.setdefault("AUTH_TRUST_PROXY_HEADERS", "false")
    if sys.platform == "win32":
        from edge.local_settings import LocalSettingsStore

        local_settings = LocalSettingsStore()
        local_settings.apply_to_environment()
        _prepare_v3_runtime(local_settings.data_dir)
        return local_settings
    return None


def _prepare_v3_runtime(data_dir: Path) -> None:
    """Keep installation data and each verified Bot's music data outside source."""
    from edge.identity import probe_bot_identity

    data_dir = Path(data_dir).resolve()
    identity = probe_bot_identity(os.environ.get("BOT_TOKEN", "").strip())
    generation = str(uuid.uuid4())
    profile = data_dir / "profiles" / (identity["bot_id"] if identity["verified"] else "unbound-" + generation)
    for path in (data_dir, profile / "Cookie", profile / "logs"):
        path.mkdir(parents=True, exist_ok=True)
    os.environ["KOOK_MUSIC_BOT_PUBLIC_IDENTITY"] = json.dumps(identity, ensure_ascii=False)
    os.environ["KOOK_MUSIC_SERVICE_GENERATION"] = generation
    os.environ.setdefault("KOOK_MUSIC_INSTANCE_ID", str(uuid.uuid4()))
    overrides = {
        "AUTH_DATABASE_PATH": data_dir / "control.db",
        "INITIAL_ADMIN_CREDENTIAL_PATH": data_dir / "bootstrap-admin.json",
        "EDGE_CONFIG_DATABASE_PATH": data_dir / "edge_config.db",
        "EDGE_AGENT_SECRET_PATH": data_dir / "edge-agent.dpapi",
        "NETEASE_COOKIE_PATH": profile / "Cookie" / "cookie.txt",
        "NETEASE_COOKIE_JSON_PATH": profile / "Cookie" / "cookie.json",
        "QQ_COOKIE_PATH": profile / "Cookie" / "qq_cookie.txt",
        "QQ_CREDENTIAL_PATH": profile / "Cookie" / "qq_credential.json",
        "BILI_COOKIE_PATH": profile / "Cookie" / "bili_cookie.txt",
        "KOOK_MUSIC_LOG_PATH": profile / "logs" / "debug.log",
        "KOOK_MUSIC_RUNTIME_LOG_PATH": profile / "logs" / "debug.log",
        "KOOK_MUSIC_LOG_DIR": profile / "logs",
        "KOOK_BOT_HEARTBEAT_PATH": profile / ".bot_heartbeat",
        "KOOK_WEB_HEARTBEAT_PATH": profile / ".web_heartbeat",
    }
    for name, path in overrides.items():
        os.environ[name] = str(path)


def main() -> None:
    platform_dir = _platform_dir()
    if not platform_dir.is_dir():
        raise RuntimeError(f"platform directory not found: {platform_dir}")
    local_settings = _load_configuration(platform_dir)
    os.environ['KOOK_MUSIC_PLATFORM_ASSET_DIR'] = str(platform_dir)

    platform_text = str(platform_dir)
    if platform_text not in sys.path:
        sys.path.insert(0, platform_text)
    root_text = str(ROOT)
    if root_text not in sys.path:
        sys.path.insert(0, root_text)

    import run as platform_run
    platform_run._configure_restart_entrypoint(EDGE_DIR / "run.py")
    from app import create_app
    from runtime_health import runtime_health
    from edge.agent import EdgeAgentSupervisor
    from edge.config_store import EdgeConfigStore
    from edge.management import register_edge_management
    from edge.secret_store import EdgeSecretStore

    os.chdir(platform_dir)
    platform_run._install_shutdown_hooks()
    platform_run.start_music_api()
    platform_run.start_qq_music_api()

    application = create_app(local_desktop=sys.platform == 'win32')
    # Frozen top-level Python modules live at _MEIPASS/app.py, while the
    # product assets intentionally retain their windows/ or Ubuntu/ directory.
    application.template_folder = str(platform_dir / 'templates')
    application.static_folder = str(platform_dir / 'static')
    application.jinja_loader = ChoiceLoader([
        FileSystemLoader(str(EDGE_DIR / "templates")),
        FileSystemLoader(str(platform_dir / 'templates')),
    ])
    application.jinja_env.globals["deployment_role"] = "edge"
    application.jinja_env.globals["desktop_config_available"] = local_settings is not None
    if local_settings is not None:
        application.extensions["v3_local_settings"] = local_settings
        from edge.local_playback import register_local_playback
        register_local_playback(application)

    runtime_health.mark_supervisor_ready()
    platform_run._start_watchdog_once()

    local_port = int(os.environ["PORT"])
    config_store = EdgeConfigStore(platform_dir)
    secret_store = EdgeSecretStore(platform_dir)
    supervisor = EdgeAgentSupervisor(platform_dir, local_port, config_store, secret_store)
    register_edge_management(application, supervisor, config_store, secret_store, EDGE_DIR)
    application.extensions["edge_agent_supervisor"] = supervisor
    application.extensions["edge_config_store"] = config_store
    supervisor.start()

    host = os.environ.get("EDGE_LOCAL_WEB_HOST", "127.0.0.1").strip() or "127.0.0.1"
    logging.basicConfig(
        level=getattr(logging, os.environ.get("LOG_LEVEL", "INFO").upper(), logging.INFO),
        format="%(asctime)s - %(levelname)s - %(name)s - %(message)s",
    )
    logging.getLogger(__name__).info("Edge Local WebUI listening on http://%s:%d", host, local_port)
    logging.getLogger(__name__).info("Edge remote supervisor started; local WebUI/Bot/playback remain independent from Cloud")
    application.run(host=host, port=local_port, debug=False, use_reloader=False, threaded=True)


if __name__ == "__main__":
    main()
