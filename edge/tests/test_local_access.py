import unittest
from urllib.parse import urlsplit
from unittest import mock

from flask import Flask, jsonify
from windows import auth


class LocalAccessTests(unittest.TestCase):
    def setUp(self):
        self.app = Flask(__name__)
        self.app.config['WINDOWS_EDGE_LOCAL_OPEN'] = True
        with mock.patch.object(auth, 'init_database', side_effect=AssertionError('No IAM DB for local desktop')):
            auth.register_auth(self.app)

        @self.app.get('/dashboard')
        def dashboard():
            return 'desktop-ready'

        @self.app.post('/api/local-test')
        def write():
            return jsonify(success=True, role=auth.current_user()['role'])

        self.client = self.app.test_client()

    def test_opens_without_password_session_or_csrf(self):
        self.assertEqual(200, self.client.get('/dashboard').status_code)
        result = self.client.post('/api/local-test', json={})
        self.assertEqual(200, result.status_code)
        self.assertEqual('admin', result.json['role'])
        self.assertNotIn('Set-Cookie', result.headers)
        self.assertEqual('/dashboard', urlsplit(self.client.get('/login').location).path)

    def test_external_client_host_and_origin_are_rejected(self):
        for headers, remote in [({'Host': 'attacker.example'}, '127.0.0.1'),
                                ({'Origin': 'https://attacker.example'}, '127.0.0.1'),
                                ({'Sec-Fetch-Site': 'cross-site'}, '127.0.0.1'),
                                ({}, '192.168.1.10')]:
            with self.subTest(headers=headers, remote=remote):
                self.assertEqual(403, self.client.post('/api/local-test', json={}, headers=headers,
                                                      environ_overrides={'REMOTE_ADDR': remote}).status_code)

    def test_no_local_iam_routes_and_no_topology_database_writes(self):
        self.assertEqual(404, self.client.get('/api/admin/users').status_code)
        with self.app.test_request_context('/api/guilds'), mock.patch.object(auth, '_connect', side_effect=AssertionError):
            self.assertEqual(0, auth.sync_guild('test-guild'))
            self.assertEqual(0, auth.sync_channel('test-guild', 'test-channel'))
