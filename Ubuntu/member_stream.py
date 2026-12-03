"""Authenticated local event stream. Heartbeats carry no member queries."""
import json
import queue

from flask import Response, jsonify, request, stream_with_context
from shared.member_events import SERVICE_MEMBERS


def register_member_stream(app, directory, auth=None):
    try:
        from .channel_members import MembersError
    except ImportError:
        from channel_members import MembersError
    if auth is None:
        try:
            from . import auth
        except ImportError:
            import auth
    @app.get('/api/channels/members/events')
    def member_events():
        try:
            guild, channel = auth._request_resource_ids()
            directory.validate_target(guild, channel)
            subscription = SERVICE_MEMBERS.subscribe(channel)
        except MembersError as error:
            return jsonify(success=False, error=error.message,code=error.code),error.status
        except ValueError:
            return jsonify(success=False, error='成员订阅繁忙或目标无效'), 429
        sid = request.cookies.get(auth.SESSION_COOKIE)
        local_open = app.config.get('WINDOWS_EDGE_LOCAL_OPEN') is True

        @stream_with_context
        def stream():
            try:
                while not subscription.closed:
                    try: notice = subscription.get(15)
                    except queue.Empty: notice = {}
                    if notice is None: break
                    if not local_open:
                        user, _ = auth._load_session(sid)
                        if not user or user.get('must_change_password') or not auth.scope_allows(user, guild, channel): break
                    if notice:
                        yield 'data: '+json.dumps({**notice,'guild_id':guild,'channel_id':channel},separators=(',',':'))+'\n\n'
                    else: yield ': keepalive\n\n'
            finally: subscription.close()
        return Response(stream(),mimetype='text/event-stream',headers={'Cache-Control':'no-store','X-Accel-Buffering':'no'})
