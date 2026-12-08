import json
import os
import sqlite3
import tempfile
import unittest
from pathlib import Path
from unittest import mock
from shared.favorites import FavoritesStore, source_metadata, track_source


class FavoritesTests(unittest.TestCase):
    def setUp(self):
        self.temp = tempfile.TemporaryDirectory(prefix='kook-favorites-',dir=os.environ.get('KOOK_FAVORITES_TEST_TEMP'))
        self.path = Path(self.temp.name)/'favorites.sqlite3'
        self.store = FavoritesStore.local(self.path)
        self.wy = {'platform':'wy','source_id':'123','name':'同名歌曲','artist':'歌手'}

    def tearDown(self): self.temp.cleanup()

    def test_identity_idempotence_platform_page_and_restart(self):
        first = self.store.add(0, self.wy)
        self.assertEqual(first['id'], self.store.add(0, self.wy)['id'])
        self.store.add(0, {**self.wy,'platform':'qq'})
        for page in (1,2): self.store.add(0, {'platform':'bili','source_id':'BV1ob411377C','page':page})
        self.assertEqual(4, FavoritesStore.local(self.path).list(0)['total'])
        self.assertEqual(2, self.store.list(0, {'platform':'bili'})['total'])
        self.assertEqual(2, self.store.list(0, {'keyword':'同名'})['total'])

    def test_owners_cannot_read_or_delete_each_others_favorites(self):
        identifier=self.store.add(1,self.wy)['id']
        self.assertEqual(0,self.store.list(2)['total'])
        self.assertFalse(self.store.remove(2,identifier)['removed'])
        self.assertEqual(1,self.store.list(1)['total'])

    def test_import_roundtrip_strips_unknown_metadata_and_merges_duplicates(self):
        self.store.add(0,{**self.wy,'url':'https://ignored.invalid/'})
        data=self.store.export(0)
        self.assertNotIn('url',data['items'][0])
        raw=json.dumps({**data,'items':[data['items'][0],{'platform':'bili','source_id':'BV1ob411377C','page':2},{'platform':'unknown','source_id':'123'}]}).encode()
        preview=self.store.preview(0,raw)
        self.assertEqual((1,1,1),(preview['added'],preview['duplicates'],len(preview['invalid'])))
        self.assertEqual(1,self.store.list(0)['total'])
        self.store.merge(0,preview['items'])
        self.assertEqual(2,self.store.list(0)['total'])

    def test_invalid_source_and_file_inputs_do_not_write(self):
        for item in [{**self.wy,'source_id':123},{**self.wy,'source_id':'https://example.invalid/'},{**self.wy,'page':2},{**self.wy,'page':True}]:
            with self.assertRaises(ValueError): self.store.add(0,item)
        for raw in [b'[]',b'{"format":"kookmusic-favorites","schema_version":2,"items":[]}',b'['*3000,b'x'*(4*1024*1024+1)]:
            with self.assertRaises(ValueError): self.store.preview(0,raw)
        self.assertEqual(0,self.store.list(0)['total'])

    def test_transaction_rolls_back_count_and_content_limits(self):
        with mock.patch('shared.favorites.MAX_ITEMS',1):
            with self.assertRaises(ValueError): self.store.merge(0,[self.wy,{**self.wy,'source_id':'124'}])
        self.assertEqual(0,self.store.list(0)['total'])
        with mock.patch('shared.favorites.MAX_FILE_BYTES',20):
            with self.assertRaises(ValueError): self.store.add(0,self.wy)
        self.assertEqual(0,self.store.list(0)['total'])

    def test_paging_and_keys_cover_all_items_without_truncating(self):
        self.store.merge(0,[{**self.wy,'source_id':str(i)} for i in range(112)])
        data=self.store.list(0,{'page':'3'})
        self.assertEqual((112,3,12,112),(data['total'],data['pages'],len(data['items']),len(data['keys'])))

    def test_only_explicit_identity_or_owned_playlist_markers_are_accepted(self):
        self.assertEqual({},track_source({'platform':'qq'},'https://example.invalid/id/123'))
        self.assertEqual({},source_metadata('qq',None))
        self.assertEqual({'platform':'bili','source_id':'BV1ob411377C','page':2},track_source({},'BILI_PLAYLIST_SONG:BV1ob411377C:2:Title:Artist'))
        self.assertEqual('qq',track_source({},'QQ_PLAYLIST_SONG:mid123:Title:Artist')['platform'])
