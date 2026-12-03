import importlib
import json
from pathlib import Path
from types import SimpleNamespace
import unittest
from unittest import mock

from flask import Flask,request
from shared.member_events import NoticeBus

module=importlib.import_module(Path(__file__).resolve().parents[1].name+'.member_stream')


class MemberStreamTests(unittest.TestCase):
    def test_local_stream_opens_without_member_queries_and_closes_subscription(self):
        app=Flask(__name__);app.config['WINDOWS_EDGE_LOCAL_OPEN']=True
        directory=mock.Mock()
        auth=SimpleNamespace(SESSION_COOKIE='synthetic_session',_request_resource_ids=lambda:(request.args.get('guild_id'),request.args.get('channel_id')))
        bus=NoticeBus()
        with mock.patch.object(module,'SERVICE_MEMBERS',bus):
            module.register_member_stream(app,directory,auth)
            response=app.test_client().get('/api/channels/members/events?guild_id=guild&channel_id=voice',buffered=False)
            self.assertEqual(200,response.status_code)
            ready=next(response.response).decode();self.assertIn('"type":"ready"',ready)
            directory.get.assert_not_called();directory.validate_target.assert_called_once_with('guild','voice')
            bus.publish('voice',channel_id='voice');changed=next(response.response).decode()
            self.assertIn('"type":"changed"',changed);directory.get.assert_not_called()
            response.close();self.assertEqual(0,len(bus.subscribers))

