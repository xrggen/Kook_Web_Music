"""Cloud's public Bot identities, device bindings and per-Bot access grants.

No KOOK Bot Token is received or persisted here. Device credentials and one-use
pairing codes are hashed before persistence.
"""
from __future__ import annotations

import hashlib
import hmac
import re
import secrets
import time
from typing import Any

from . import agent_registry as agents

ID = re.compile(r"^[A-Za-z0-9_-]{1,128}$")
ROLES = {"viewer", "operator", "manager"}


def identity(value: Any, name: str = "identifier") -> str:
    if not isinstance(value, str) or not ID.fullmatch(value):
        raise ValueError(f"invalid {name}")
    return value


def init_schema() -> None:
    with agents._LOCK, agents._connect() as db:
        db.executescript("""
            CREATE TABLE IF NOT EXISTS cloud_bots (
                bot_id TEXT PRIMARY KEY, name TEXT NOT NULL, avatar TEXT NOT NULL DEFAULT '',
                enabled INTEGER NOT NULL DEFAULT 1, created_at INTEGER NOT NULL, updated_at INTEGER NOT NULL
            );
            CREATE TABLE IF NOT EXISTS bot_claims (
                agent_id TEXT PRIMARY KEY REFERENCES edge_agents(agent_id),
                bot_id TEXT NOT NULL REFERENCES cloud_bots(bot_id), created_at INTEGER NOT NULL
            );
            CREATE TABLE IF NOT EXISTS bot_bindings (
                bot_id TEXT PRIMARY KEY REFERENCES cloud_bots(bot_id),
                agent_id TEXT NOT NULL UNIQUE REFERENCES edge_agents(agent_id),
                revision INTEGER NOT NULL DEFAULT 1, updated_at INTEGER NOT NULL
            );
            CREATE TABLE IF NOT EXISTS bot_memberships (
                bot_id TEXT NOT NULL REFERENCES cloud_bots(bot_id), user_id INTEGER NOT NULL REFERENCES users(id) ON DELETE CASCADE,
                role TEXT NOT NULL CHECK(role IN ('viewer','operator','manager')),
                PRIMARY KEY(bot_id,user_id)
            );
            CREATE TABLE IF NOT EXISTS bot_scopes (
                bot_id TEXT NOT NULL, user_id INTEGER NOT NULL, guild_id TEXT NOT NULL DEFAULT '',
                channel_id TEXT NOT NULL DEFAULT '', PRIMARY KEY(bot_id,user_id,guild_id,channel_id),
                FOREIGN KEY(bot_id,user_id) REFERENCES bot_memberships(bot_id,user_id) ON DELETE CASCADE
            );
            CREATE TABLE IF NOT EXISTS bot_guilds (
                bot_id TEXT NOT NULL REFERENCES cloud_bots(bot_id), guild_id TEXT NOT NULL,
                name TEXT NOT NULL DEFAULT '', PRIMARY KEY(bot_id,guild_id)
            );
            CREATE TABLE IF NOT EXISTS bot_channels (
                bot_id TEXT NOT NULL REFERENCES cloud_bots(bot_id), guild_id TEXT NOT NULL,
                channel_id TEXT NOT NULL, name TEXT NOT NULL DEFAULT '', PRIMARY KEY(bot_id,channel_id)
            );
            CREATE TABLE IF NOT EXISTS edge_pairing_codes (
                code_hash TEXT PRIMARY KEY, expected_bot_id TEXT NOT NULL DEFAULT '',
                expires_at INTEGER NOT NULL, used_at INTEGER, created_by INTEGER NOT NULL
            );
        """)


def configure_legacy_binding(bot_id: str, agent_id: str) -> None:
    """Only called for an administrator's explicit legacy identity mapping."""
    identity(bot_id); identity(agent_id)
    now=int(time.time())
    with agents._LOCK,agents._connect() as db:
        if not db.execute("SELECT 1 FROM edge_agents WHERE agent_id=?",(agent_id,)).fetchone():
            raise ValueError("configured legacy agent is not registered")
        db.execute("INSERT OR IGNORE INTO cloud_bots(bot_id,name,created_at,updated_at) VALUES(?,?,?,?)",(bot_id,bot_id,now,now))
        db.execute("INSERT OR IGNORE INTO bot_claims VALUES(?,?,?)",(agent_id,bot_id,now))
        db.execute("INSERT OR IGNORE INTO bot_bindings(bot_id,agent_id,updated_at) VALUES(?,?,?)",(bot_id,agent_id,now))


def migrate_legacy_scopes(bot_id: str) -> None:
    """Pin existing legacy scopes to the explicitly identified old Bot only."""
    with agents._LOCK,agents._connect() as db:
        db.execute("CREATE TABLE IF NOT EXISTS cloud_bot_migrations(name TEXT PRIMARY KEY,applied_at INTEGER NOT NULL)")
        marker="legacy-scopes:"+identity(bot_id)
        if db.execute("SELECT 1 FROM cloud_bot_migrations WHERE name=?",(marker,)).fetchone():return
        for row in db.execute("SELECT DISTINCT user_id FROM user_scopes WHERE domain='playback'").fetchall():
            db.execute("INSERT OR IGNORE INTO bot_memberships VALUES(?,?,'operator')",(bot_id,row[0]))
        rows=db.execute("SELECT s.user_id,g.kook_guild_id,c.kook_channel_id FROM user_scopes s LEFT JOIN guilds g ON g.id=s.guild_id LEFT JOIN channels c ON c.id=s.channel_id WHERE s.domain='playback'").fetchall()
        db.executemany("INSERT OR IGNORE INTO bot_scopes VALUES(?,?,?,?)",[(bot_id,r[0],r[1] or '',r[2] or '') for r in rows])
        db.execute("INSERT INTO cloud_bot_migrations VALUES(?,?)",(marker,int(time.time())))


def _hash(value: str) -> str:
    return hashlib.sha256(value.encode("utf-8")).hexdigest()


def create_pairing_code(actor: int, bot_id: str = "") -> dict:
    if bot_id:
        identity(bot_id, "bot_id")
    code = secrets.token_urlsafe(24)
    expires = int(time.time()) + 600
    with agents._LOCK, agents._connect() as db:
        db.execute("DELETE FROM edge_pairing_codes WHERE expires_at<?", (int(time.time()) - 86400,))
        db.execute("INSERT INTO edge_pairing_codes VALUES(?,?,?,NULL,?)", (_hash(code), bot_id, expires, actor))
    return {"code": code, "expires_at": expires}


def redeem_pairing(payload: dict, existing_token: str = "") -> dict:
    if not isinstance(payload, dict):
        raise ValueError("请求体必须为 JSON 对象")
    code = payload.get("code")
    if not isinstance(code, str) or not 16 <= len(code) <= 128:
        raise ValueError("配对码无效或已过期")
    agent_id = identity(payload.get("agent_id"), "agent_id")
    bot = payload.get("bot")
    if not isinstance(bot, dict):
        raise ValueError("机器人身份无效")
    bot_id = identity(bot.get("id"), "bot_id")
    name = str(bot.get("name") or bot_id)[:128]
    avatar = str(bot.get("avatar") or "")[:1024]
    if avatar and not avatar.startswith("https://"):
        avatar = ""
    agent_name = str(payload.get("agent_name") or agent_id)[:128]
    now = int(time.time())
    token = secrets.token_urlsafe(48)
    with agents._LOCK, agents._connect() as db:
        db.execute("BEGIN IMMEDIATE")
        row = db.execute("SELECT * FROM edge_pairing_codes WHERE code_hash=?", (_hash(code),)).fetchone()
        if not row or row["used_at"] is not None or row["expires_at"] < now:
            raise ValueError("配对码无效或已过期")
        if row["expected_bot_id"] and not hmac.compare_digest(row["expected_bot_id"], bot_id):
            raise ValueError("机器人与配对码限定身份不一致")
        # Reusing an installation identity must not rotate an existing device's
        # secret or silently steal its binding.
        existing=db.execute("SELECT token_hash,enabled FROM edge_agents WHERE agent_id=?",(agent_id,)).fetchone()
        if existing:
            if (not existing["enabled"] or not existing_token or not hmac.compare_digest(existing["token_hash"],_hash(existing_token))
                    or db.execute("SELECT 1 FROM bot_bindings WHERE agent_id=?",(agent_id,)).fetchone()):
                raise ValueError("设备重新配对需要原设备认证，且先撤销原机器人绑定")
        db.execute("UPDATE edge_pairing_codes SET used_at=? WHERE code_hash=?", (now, _hash(code)))
        db.execute("INSERT INTO edge_agents(agent_id,display_name,token_hash,enabled,connected,created_at,updated_at) VALUES(?,?,?,1,0,?,?) ON CONFLICT(agent_id) DO UPDATE SET display_name=excluded.display_name,token_hash=excluded.token_hash,connected=0,updated_at=excluded.updated_at", (agent_id, agent_name, _hash(token), now, now))
        db.execute("INSERT OR IGNORE INTO cloud_bots(bot_id,name,avatar,created_at,updated_at) VALUES(?,?,?,?,?)", (bot_id, name, avatar, now, now))
        db.execute("INSERT INTO bot_claims VALUES(?,?,?) ON CONFLICT(agent_id) DO UPDATE SET bot_id=excluded.bot_id,created_at=excluded.created_at", (agent_id, bot_id, now))
        occupied = db.execute("SELECT agent_id FROM bot_bindings WHERE bot_id=?", (bot_id,)).fetchone()
        approved = bool(row["expected_bot_id"]) and not occupied
        if approved:
            db.execute("INSERT INTO bot_bindings(bot_id,agent_id,updated_at) VALUES(?,?,?)", (bot_id, agent_id, now))
    return {"agent_id": agent_id, "agent_token": token, "bot_id": bot_id,
            "approved": approved, "binding_status": "approved" if approved else "pending",
            "relay_path": "/edge/v2/connect"}


def approve_binding(bot_id: str, agent_id: str) -> None:
    identity(bot_id, "bot_id"); identity(agent_id, "agent_id")
    with agents._LOCK, agents._connect() as db:
        claim = db.execute("SELECT 1 FROM bot_claims JOIN edge_agents USING(agent_id) WHERE agent_id=? AND bot_id=? AND enabled=1", (agent_id, bot_id)).fetchone()
        if not claim:
            raise ValueError("没有可批准的设备申请")
        occupied = db.execute("SELECT agent_id FROM bot_bindings WHERE bot_id=?", (bot_id,)).fetchone()
        if occupied and occupied["agent_id"] != agent_id:
            raise ValueError("机器人已绑定另一设备；请先明确撤销原绑定")
        db.execute("INSERT INTO bot_bindings(bot_id,agent_id,updated_at) VALUES(?,?,?) ON CONFLICT(bot_id) DO UPDATE SET updated_at=excluded.updated_at", (bot_id, agent_id, int(time.time())))


def revoke_binding(bot_id: str) -> None:
    with agents._LOCK, agents._connect() as db:
        db.execute("DELETE FROM bot_bindings WHERE bot_id=?", (identity(bot_id),))


def binding(bot_id: str) -> dict | None:
    with agents._LOCK, agents._connect() as db:
        row = db.execute("SELECT b.*,a.enabled FROM bot_bindings b JOIN edge_agents a USING(agent_id) JOIN cloud_bots c USING(bot_id) WHERE bot_id=? AND a.enabled=1 AND c.enabled=1", (bot_id,)).fetchone()
    return dict(row) if row else None


def approved_identity(agent_id: str, bot_id: str) -> bool:
    current = binding(bot_id)
    return bool(current and current["agent_id"] == agent_id)


def update_identity(bot_id: str, bot: dict) -> None:
    name = str(bot.get("name") or bot_id)[:128]
    avatar = str(bot.get("avatar") or "")[:1024]
    if not avatar.startswith("https://"):
        avatar = ""
    with agents._LOCK, agents._connect() as db:
        db.execute("UPDATE cloud_bots SET name=?,avatar=?,updated_at=? WHERE bot_id=?", (name, avatar, int(time.time()), bot_id))


def list_bots(user: dict) -> list[dict]:
    with agents._LOCK, agents._connect() as db:
        sql = "SELECT c.*,b.agent_id FROM cloud_bots c LEFT JOIN bot_bindings b USING(bot_id) WHERE c.enabled=1"
        parameters = ()
        if user.get("role") != "admin":
            sql += " AND EXISTS(SELECT 1 FROM bot_memberships m WHERE m.bot_id=c.bot_id AND m.user_id=?)"
            parameters = (user["id"],)
        rows = db.execute(sql + " ORDER BY c.name,c.bot_id", parameters).fetchall()
    return [{**dict(row), "id": row["bot_id"], "binding_status": "approved" if row["agent_id"] else "pending"} for row in rows]


def claims(bot_id: str) -> list[dict]:
    with agents._LOCK, agents._connect() as db:
        return [dict(r) for r in db.execute("SELECT c.agent_id,a.display_name,a.enabled FROM bot_claims c JOIN edge_agents a USING(agent_id) WHERE c.bot_id=?", (bot_id,)).fetchall()]


def member_role(user: dict, bot_id: str) -> str | None:
    if user.get("role") == "admin":
        return "manager"
    with agents._LOCK, agents._connect() as db:
        row = db.execute("SELECT role FROM bot_memberships WHERE bot_id=? AND user_id=?", (bot_id, user["id"])).fetchone()
    return row[0] if row else None


def members(bot_id: str) -> list[dict]:
    with agents._LOCK, agents._connect() as db:
        rows = db.execute("SELECT m.user_id,m.role,u.username FROM bot_memberships m JOIN users u ON u.id=m.user_id WHERE m.bot_id=?", (bot_id,)).fetchall()
        result = []
        for r in rows:
            scopes = db.execute("SELECT guild_id,channel_id FROM bot_scopes WHERE bot_id=? AND user_id=?", (bot_id,r["user_id"])).fetchall()
            result.append({**dict(r), "scopes": [dict(s) for s in scopes]})
        return result


def set_member(bot_id: str, payload: dict) -> None:
    identity(bot_id, "bot_id")
    if not isinstance(payload, dict) or not isinstance(payload.get("user_id"), int) or isinstance(payload["user_id"], bool):
        raise ValueError("user_id 必须为用户编号")
    user_id = payload["user_id"]
    role = payload.get("role")
    scopes = payload.get("scopes", [])
    if role not in ROLES or not isinstance(scopes, list) or len(scopes) > 100:
        raise ValueError("机器人角色或资源范围无效")
    cleaned = set()
    for scope in scopes:
        if not isinstance(scope, dict) or set(scope)-{"guild_id", "channel_id"}:
            raise ValueError("资源范围无效")
        guild = scope.get("guild_id") or ""; channel = scope.get("channel_id") or ""
        if guild: identity(guild, "guild_id")
        if channel:
            identity(channel, "channel_id")
            if not guild: raise ValueError("频道范围必须指定服务器")
        cleaned.add((guild,channel))
    with agents._LOCK, agents._connect() as db:
        if not db.execute("SELECT 1 FROM users WHERE id=?", (user_id,)).fetchone():
            raise ValueError("用户不存在")
        if not db.execute("SELECT 1 FROM cloud_bots WHERE bot_id=?", (bot_id,)).fetchone():
            raise ValueError("机器人不存在")
        db.execute("INSERT INTO bot_memberships VALUES(?,?,?) ON CONFLICT(bot_id,user_id) DO UPDATE SET role=excluded.role", (bot_id,user_id,role))
        db.execute("DELETE FROM bot_scopes WHERE bot_id=? AND user_id=?", (bot_id,user_id))
        db.executemany("INSERT INTO bot_scopes VALUES(?,?,?,?)", [(bot_id,user_id,g,c) for g,c in sorted(cleaned)])


def remove_member(bot_id: str, user_id: int) -> None:
    with agents._LOCK, agents._connect() as db:
        db.execute("DELETE FROM bot_memberships WHERE bot_id=? AND user_id=?", (bot_id,user_id))


def sync_topology(bot_id: str, guilds: list, channels: dict) -> None:
    # Replace only this Bot's topology. A shared KOOK guild never determines
    # ownership of another Bot or device.
    guild_rows = []; channel_rows = []
    for item in guilds[:1000]:
        if not isinstance(item,dict) or not ID.fullmatch(str(item.get("id", ""))): continue
        gid = str(item["id"])
        guild_rows.append((bot_id,gid,str(item.get("name") or "")[:255]))
        for ch in (channels.get(gid) or [])[:2000]:
            if isinstance(ch,dict) and ID.fullmatch(str(ch.get("id", ""))):
                channel_rows.append((bot_id,gid,str(ch["id"]),str(ch.get("name") or "")[:255]))
    with agents._LOCK, agents._connect() as db:
        db.execute("DELETE FROM bot_guilds WHERE bot_id=?",(bot_id,))
        db.execute("DELETE FROM bot_channels WHERE bot_id=?",(bot_id,))
        db.executemany("INSERT OR REPLACE INTO bot_guilds VALUES(?,?,?)",guild_rows)
        db.executemany("INSERT OR REPLACE INTO bot_channels VALUES(?,?,?,?)",channel_rows)


def resource_exists(bot_id: str, guild: str, channel: str = "") -> bool:
    with agents._LOCK, agents._connect() as db:
        if channel:
            return bool(db.execute("SELECT 1 FROM bot_channels WHERE bot_id=? AND guild_id=? AND channel_id=?",(bot_id,guild,channel)).fetchone())
        return bool(db.execute("SELECT 1 FROM bot_guilds WHERE bot_id=? AND guild_id=?",(bot_id,guild)).fetchone())


def scope_allows(user: dict, bot_id: str, guild: str, channel: str = "") -> bool:
    if member_role(user,bot_id) == "manager": return True
    with agents._LOCK, agents._connect() as db:
        rows=db.execute("SELECT guild_id,channel_id FROM bot_scopes WHERE bot_id=? AND user_id=?",(bot_id,user["id"])).fetchall()
    return any(not r["guild_id"] or (r["guild_id"]==guild and (not r["channel_id"] or (channel and r["channel_id"]==channel))) for r in rows)


def visible_guild(user: dict,bot_id: str,guild: str) -> bool:
    if scope_allows(user,bot_id,guild): return True
    with agents._LOCK,agents._connect() as db:
        return bool(db.execute("SELECT 1 FROM bot_scopes WHERE bot_id=? AND user_id=? AND guild_id=?",(bot_id,user["id"],guild)).fetchone())
