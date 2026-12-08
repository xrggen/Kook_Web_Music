import sqlite3
import contextlib
import os
import tempfile
import unittest
from pathlib import Path
from unittest import mock
from flask import Flask
from cloud.favorites import register_favorites
from cloud.management import register_management
from windows import auth


class CloudFavoritesTests(unittest.TestCase):
    def setUp(self):
        self.temp=tempfile.TemporaryDirectory(prefix='kook-cloud-favorites-',dir=os.environ.get('KOOK_FAVORITES_TEST_TEMP'))
        self.path=Path(self.temp.name)/'favorites.sqlite3'
        def connect(): return sqlite3.connect(self.path)
        self.connect=connect
        with contextlib.closing(connect()) as db, db:
            db.execute('CREATE TABLE users(id INTEGER PRIMARY KEY)')
            db.executemany('INSERT INTO users VALUES(?)',[(1,),(2,)])
        self.patch=mock.patch.object(auth,'_connect',connect);self.patch.start()
        self.sessions=mock.patch.object(auth,'_load_session',side_effect=lambda token: (
            ({'id':1 if token=='alice' else 2,'role':'user','must_change_password':False},{'csrf_hash':auth._token_hash('fixture-csrf')}) if token in ('alice','bob') else (None,None)))
        self.sessions.start()
        self.app=Flask(__name__)
        register_management(self.app,mock.Mock(),auth)
        register_favorites(self.app,auth)
        self.app.before_request(auth._request_guard)
        self.client=self.app.test_client();self.client.set_cookie(auth.SESSION_COOKIE,'alice')
        self.song={'platform':'qq','source_id':'mid123','name':'测试歌曲','page':1}
        self.headers={'X-CSRF-Token':'fixture-csrf'}

    def tearDown(self): self.sessions.stop();self.patch.stop();self.temp.cleanup()

    def test_requires_login_and_csrf_but_not_robot_selection(self):
        self.assertEqual(200,self.client.get('/api/me/favorites').status_code)
        self.assertEqual(403,self.client.post('/api/me/favorites',json=self.song).status_code)
        self.assertEqual(200,self.client.post('/api/me/favorites',json=self.song,headers=self.headers).status_code)
        self.client.delete_cookie(auth.SESSION_COOKIE)
        self.assertEqual(401,self.client.get('/api/me/favorites').status_code)

    def test_isolation_ownership_and_user_deletion_cascade(self):
        identifier=self.client.post('/api/me/favorites',json=self.song,headers=self.headers).json['id']
        self.client.set_cookie(auth.SESSION_COOKIE,'bob')
        self.assertEqual([],self.client.get('/api/me/favorites').json['items'])
        self.assertEqual(404,self.client.delete('/api/me/favorites/'+identifier,headers=self.headers).status_code)
        self.assertEqual(400,self.client.post('/api/me/favorites',json={**self.song,'owner_id':1},headers=self.headers).status_code)
        with contextlib.closing(self.connect()) as db, db:
            db.execute('PRAGMA foreign_keys=ON');db.execute('DELETE FROM users WHERE id=1')
            self.assertEqual(0,db.execute('SELECT count(*) FROM personal_favorites').fetchone()[0])

    def test_query_validation_and_duplicate_add_are_idempotent(self):
        a=self.client.post('/api/me/favorites',json=self.song,headers=self.headers).json
        b=self.client.post('/api/me/favorites',json=self.song,headers=self.headers).json
        self.assertEqual(a['id'],b['id']);self.assertFalse(b['created'])
        for query in ['?owner_id=1','?page=-1','?platform=bad','?page=1&page=2']:
            self.assertEqual(400,self.client.get('/api/me/favorites'+query).status_code)
