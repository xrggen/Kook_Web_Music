"""Cloud-level enrollment and per-Bot authorization boundaries."""
from __future__ import annotations

import time
import os
import threading
from collections import OrderedDict
from flask import g, jsonify, request

from shared.relay_protocol import ACTIONS, HTTP_ROUTE_ACTIONS, PLAYBACK_WRITE_ACTIONS
from . import bot_registry as bots


def failure(message: str, code: str, status: int):
    return jsonify(success=False, error=message, code=code), status


def register_management(app, hub, auth):
    app.config["AUTH_PUBLIC_POST_PATHS"] = ("/api/edge/pair",)
    attempts = OrderedDict()
    attempt_lock=threading.Lock()

    def authorize(user):
        path = request.path
        if (path == '/api/me/favorites' and request.method in {'GET', 'POST'}) or (
            path.startswith('/api/me/favorites/') and request.method == 'DELETE'
        ):
            # Session, first-password-change and CSRF checks already ran.
            return True, None
        if path in {"/account","/status","/monitor"} and user.get("role")!="admin":
            selected=request.args.get("bot","")
            if selected and bots.member_role(user,selected)=="manager":
                return True,None
            return True,failure("需要所选机器人的管理权限","BOT_FORBIDDEN",403)
        if path == "/api/bots" and request.method == "GET":
            return True, None
        if path in {"/api/edge/state","/api/edge/status"}:
            return True,None if user.get("role")=="admin" else failure("需要Cloud管理员权限","FORBIDDEN",403)
        if not path.startswith("/api/bots/"):
            return False, None
        parts = path.split("/", 4)
        bot_id = parts[3]
        try:
            bots.identity(bot_id, "bot_id")
            guild, channel = auth._request_resource_ids()
            data = request.get_json(silent=True) if request.is_json else {}
            if request.args.getlist("bot_id") or (isinstance(data, dict) and "bot_id" in data):
                raise ValueError("bot_id 只能在请求路径中指定")
        except ValueError as exc:
            return True, failure(str(exc), "BAD_REQUEST", 400)
        role = bots.member_role(user, bot_id)
        if role is None or not any(row["bot_id"] == bot_id for row in bots.list_bots(user)):
            return True, failure("无权访问该机器人", "BOT_FORBIDDEN", 403)
        suffix = "/" + parts[4] if len(parts)>4 else ""
        if suffix == "/status" and request.method == "GET":
            g.cloud_bot_id=bot_id
            return True, None
        action = HTTP_ROUTE_ACTIONS.get((request.method,"/api"+suffix))
        if suffix == '/channels/members/subscribe' and request.method == 'POST': action = 'channel.members'
        if action is None:
            return True, failure("不支持的机器人动作", "UNKNOWN_ACTION", 404)
        spec = ACTIONS[action]
        account_read = action in {
            "netease.account.status", "netease.account.playlists", "qq.account.status",
            "qq.account.profile", "qq.account.playlists", "bili.account.status",
            "bili.account.profile", "bili.account.playlists",
        }
        if (action.startswith("runtime.") or (".account." in action and not account_read)) and role != "manager":
            return True, failure("需要机器人管理权限", "BOT_FORBIDDEN", 403)
        if spec.method != "GET" and role == "viewer":
            return True, failure("当前机器人仅有查看权限", "BOT_FORBIDDEN", 403)
        if action in PLAYBACK_WRITE_ACTIONS or action in {"playlist.current", "channel.members"}:
            if not guild or not channel:
                return True, failure("必须指定服务器和频道", "BAD_REQUEST", 400)
        if action in {"channel.list","channel.active"} and not guild:
            return True, failure("必须指定服务器", "BAD_REQUEST", 400)
        if channel and not guild:
            return True, failure("频道必须同时指定服务器", "BAD_REQUEST", 400)
        if guild:
            if not bots.resource_exists(bot_id,guild,channel or ""):
                return True, failure("目标资源不属于该机器人", "BOT_RESOURCE_MISMATCH", 403)
            if action in {"channel.list","channel.active"}:
                allowed=bots.visible_guild(user,bot_id,guild)
            else:
                allowed=bots.scope_allows(user,bot_id,guild,channel or "")
            if not allowed:
                return True, failure("目标不在机器人资源授权范围", "BOT_FORBIDDEN", 403)
        g.cloud_bot_id=bot_id
        return True, None

    app.extensions["cloud_request_authorizer"] = authorize

    @app.post("/api/edge/pair")
    def redeem():
        now=time.monotonic(); ip=auth.client_ip() or "unknown"
        with attempt_lock:
            values=[v for v in attempts.get(ip,[]) if now-v<60]
            if len(values)>=5:
                return failure("配对尝试过于频繁，请稍后再试", "RATE_LIMITED",429)
            values.append(now); attempts[ip]=values; attempts.move_to_end(ip)
            while len(attempts)>1000: attempts.popitem(last=False)
        try:
            bearer=request.headers.get("Authorization","")
            existing_token=bearer[7:] if bearer.startswith("Bearer ") and len(bearer)<=1024 else ""
            result=bots.redeem_pairing(request.get_json(silent=True),existing_token)
        except (TypeError, ValueError) as exc:
            return failure(str(exc),"PAIRING_FAILED",400)
        return jsonify(success=True,**result,
            port_start=int(os.environ.get("EDGE_PUBLIC_WSS_PORT_START","28470")),
            port_end=int(os.environ.get("EDGE_PUBLIC_WSS_PORT_END","28479")))

    @app.context_processor
    def bot_page_context():
        user=auth.current_user()
        selected=request.args.get("bot","")
        return {"can_manage_current_bot":bool(user and (user.get("role")=="admin"
            or (selected and bots.member_role(user,selected)=="manager")))}

    def public_rows(user):
        result=[]
        for row in bots.list_bots(user):
            row.update(hub.bot_status(row["bot_id"]))
            row["role"]=bots.member_role(user,row["bot_id"])
            result.append(row)
        return result

    @app.get("/api/bots")
    def bot_list():
        return jsonify(success=True,bots=public_rows(auth.current_user()),protocol="kook-multi-bot-v2")

    @app.get("/api/bots/<bot_id>/status")
    def bot_status(bot_id):
        return jsonify(success=True,bot_id=bot_id,**hub.bot_status(bot_id))

    @app.get("/api/admin/cloud/bots")
    def bot_admin_list():
        rows=public_rows(auth.current_user())
        for row in rows: row["claims"]=bots.claims(row["bot_id"])
        return jsonify(success=True,bots=rows)

    @app.post("/api/admin/cloud/pairing-codes")
    def pairing_code():
        data=request.get_json(silent=True)
        if not isinstance(data,dict): return failure("请求体必须是JSON对象","BAD_REQUEST",400)
        try: result=bots.create_pairing_code(auth.current_user()["id"],data.get("bot_id") or "")
        except ValueError as exc: return failure(str(exc),"BAD_REQUEST",400)
        return jsonify(success=True,**result)

    @app.patch("/api/admin/cloud/bots/<bot_id>/binding")
    def approve(bot_id):
        data=request.get_json(silent=True)
        if not isinstance(data,dict): return failure("请求体必须是JSON对象","BAD_REQUEST",400)
        try:
            if data.get("approve") is True: bots.approve_binding(bot_id,data.get("agent_id"))
            elif data.get("revoke") is True:
                bots.revoke_binding(bot_id); hub.disconnect_bot(bot_id)
            else: raise ValueError("必须明确批准或撤销绑定")
        except ValueError as exc: return failure(str(exc),"BINDING_CONFLICT",409)
        return jsonify(success=True)

    @app.route("/api/admin/cloud/bots/<bot_id>/members",methods=["GET","POST"])
    def memberships(bot_id):
        if request.method=="GET": return jsonify(success=True,members=bots.members(bot_id))
        try: bots.set_member(bot_id,request.get_json(silent=True))
        except (TypeError,ValueError) as exc: return failure(str(exc),"BAD_REQUEST",400)
        return jsonify(success=True,members=bots.members(bot_id))

    @app.delete("/api/admin/cloud/bots/<bot_id>/members/<int:user_id>")
    def remove_membership(bot_id,user_id):
        bots.remove_member(bot_id,user_id)
        return jsonify(success=True)
