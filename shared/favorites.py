"""Personal song metadata only. No media URLs, credentials or playback targets."""
from __future__ import annotations

import contextlib
import json
import re
import sqlite3
import time
import uuid
from pathlib import Path

MAX_ITEMS = 10000
MAX_FILE_BYTES = 4 * 1024 * 1024
FIELDS = ('platform', 'source_id', 'page', 'name', 'artist')
PATTERNS = {'wy': r'[0-9]{1,32}', 'qq': r'[A-Za-z0-9]{1,64}', 'bili': r'BV[A-Za-z0-9]{10}'}


def song(value):
    if not isinstance(value, dict):
        raise ValueError('歌曲信息格式无效')
    platform, source = value.get('platform'), value.get('source_id')
    if not isinstance(platform, str) or platform not in PATTERNS or not isinstance(source, str) or not re.fullmatch(PATTERNS[platform], source):
        raise ValueError('歌曲平台或来源 ID 无效')
    page = value.get('page', 1)
    if type(page) is not int or not 1 <= page <= 10000 or (platform != 'bili' and page != 1):
        raise ValueError('歌曲分 P 无效')
    result = {'platform': platform, 'source_id': source, 'page': page}
    for field in ('name', 'artist'):
        text = value.get(field, '')
        if not isinstance(text, str) or len(text) > 256 or any(ord(c) < 32 for c in text):
            raise ValueError('歌曲名称或歌手信息无效')
        result[field] = text.strip()
    result['name'] = result['name'] or source
    return result


def identity(value):
    item = song(value)
    return f"{item['platform']}:{item['source_id']}:{item['page']}"


def source_metadata(platform, source_id, page=1):
    """Allow old unresolvable queue entries to play without inventing an identity."""
    try:
        if not isinstance(source_id, (str, int)) or isinstance(source_id, bool): return {}
        item = song({'platform': platform, 'source_id': str(source_id), 'page': page})
        return {key: item[key] for key in ('platform', 'source_id', 'page')}
    except ValueError:
        return {}


def track_source(extra, marker=''):
    if not isinstance(extra, dict): extra = {}
    known = source_metadata(extra.get('platform'), extra.get('source_id'), extra.get('page', 1))
    if known: return known
    if not isinstance(marker, str): return {}
    parts = marker.split(':')
    provider = {'PLAYLIST_SONG': 'wy', 'QQ_PLAYLIST_SONG': 'qq', 'BILI_PLAYLIST_SONG': 'bili'}.get(parts[0])
    if provider and len(parts) >= 4:
        try: return source_metadata(provider, parts[1], int(parts[2]) if provider == 'bili' else 1)
        except ValueError: pass
    return {}


class FavoritesStore:
    def __init__(self, connect):
        self.connect = connect

    @classmethod
    def local(cls, path):
        path = Path(path)
        def connect():
            path.parent.mkdir(parents=True, exist_ok=True)
            db = sqlite3.connect(path, timeout=5)
            db.row_factory = sqlite3.Row
            return db
        store = cls(connect)
        store.initialize()
        return store

    @contextlib.contextmanager
    def db(self):
        db = self.connect()
        try:
            db.row_factory = sqlite3.Row
            db.execute('PRAGMA foreign_keys=ON')
            with db:
                yield db
        finally:
            db.close()

    def initialize(self, cloud=False):
        owner = 'INTEGER NOT NULL REFERENCES users(id) ON DELETE CASCADE' if cloud else 'INTEGER NOT NULL'
        with self.db() as db:
            db.execute(f'''CREATE TABLE IF NOT EXISTS personal_favorites(
                id TEXT PRIMARY KEY, owner_id {owner}, platform TEXT NOT NULL,
                source_id TEXT NOT NULL, page INTEGER NOT NULL, name TEXT NOT NULL,
                artist TEXT NOT NULL, created_at INTEGER NOT NULL,
                UNIQUE(owner_id,platform,source_id,page))''')
            db.execute('CREATE INDEX IF NOT EXISTS personal_favorites_owner ON personal_favorites(owner_id,created_at DESC,id)')

    def list(self, owner, query=None):
        query = query or {}
        if not isinstance(query, dict) or set(query) - {'page', 'keyword', 'platform'}:
            raise ValueError('收藏查询参数无效')
        page = query.get('page', 1)
        if isinstance(page, str) and page.isdecimal(): page = int(page)
        keyword, platform = query.get('keyword', ''), query.get('platform', '')
        if type(page) is not int or not 1 <= page <= MAX_ITEMS or not isinstance(keyword, str) or len(keyword) > 200 or platform not in ('', *PATTERNS):
            raise ValueError('收藏查询参数无效')
        where, params = 'owner_id=?', [owner]
        if platform: where += ' AND platform=?'; params.append(platform)
        if keyword: where += ' AND (instr(lower(name),lower(?))>0 OR instr(lower(artist),lower(?))>0)'; params.extend([keyword, keyword])
        with self.db() as db:
            total = db.execute('SELECT count(*) FROM personal_favorites WHERE '+where, params).fetchone()[0]
            pages = max(1, (total+49)//50); page = min(page, pages)
            rows = db.execute('SELECT * FROM personal_favorites WHERE '+where+' ORDER BY created_at DESC,id DESC LIMIT 50 OFFSET ?', [*params, (page-1)*50]).fetchall()
            keys = {f"{r['platform']}:{r['source_id']}:{r['page']}": r['id'] for r in db.execute('SELECT id,platform,source_id,page FROM personal_favorites WHERE owner_id=?', (owner,))}
        return {'items': [{k: row[k] for k in ('id', *FIELDS, 'created_at')} for row in rows], 'total': total, 'page': page, 'pages': pages, 'keys': keys}

    def add(self, owner, value):
        item = song(value)
        with self.db() as db:
            db.execute('BEGIN IMMEDIATE')
            key = (owner, item['platform'], item['source_id'], item['page'])
            existing = db.execute('SELECT id FROM personal_favorites WHERE owner_id=? AND platform=? AND source_id=? AND page=?', key).fetchone()
            if existing: return {'id': existing['id'], 'created': False}
            if db.execute('SELECT count(*) FROM personal_favorites WHERE owner_id=?', (owner,)).fetchone()[0] >= MAX_ITEMS:
                raise ValueError('收藏数量已达到 10,000 首上限')
            identifier = self._insert(db, owner, item)
            self._check_size(db, owner)
        return {'id': identifier, 'created': True}

    @staticmethod
    def _insert(db, owner, item):
        identifier = uuid.uuid4().hex
        db.execute('INSERT INTO personal_favorites VALUES(?,?,?,?,?,?,?,?)', (identifier, owner, item['platform'], item['source_id'], item['page'], item['name'], item['artist'], time.time_ns()))
        return identifier

    def remove(self, owner, identifier):
        if not isinstance(identifier, str) or not re.fullmatch('[a-f0-9]{32}', identifier):
            raise ValueError('收藏编号无效')
        with self.db() as db:
            return {'removed': bool(db.execute('DELETE FROM personal_favorites WHERE owner_id=? AND id=?', (owner, identifier)).rowcount)}

    def export(self, owner):
        with self.db() as db:
            return self._export(db, owner)

    @staticmethod
    def _export(db, owner):
        items = [{k: row[k] for k in FIELDS} for row in db.execute('SELECT * FROM personal_favorites WHERE owner_id=? ORDER BY created_at,id', (owner,))]
        return {'format': 'kookmusic-favorites', 'schema_version': 1, 'items': items}

    def _check_size(self, db, owner):
        if len(json.dumps(self._export(db, owner), ensure_ascii=False, separators=(',', ':')).encode('utf-8')) > MAX_FILE_BYTES:
            raise ValueError('收藏内容已达到 4 MiB 容量上限，请先导出并整理收藏')

    def preview(self, owner, raw):
        if not isinstance(raw, bytes) or len(raw) > MAX_FILE_BYTES: raise ValueError('收藏文件不能超过 4 MiB')
        try: value = json.loads(raw.decode('utf-8-sig'))
        except (ValueError, UnicodeError, RecursionError): raise ValueError('收藏文件不是有效的 UTF-8 JSON') from None
        if not isinstance(value, dict) or value.get('format') != 'kookmusic-favorites' or type(value.get('schema_version')) is not int or value['schema_version'] != 1 or not isinstance(value.get('items'), list):
            raise ValueError('收藏文件格式或版本不支持')
        if len(value['items']) > MAX_ITEMS: raise ValueError('单份收藏不能超过 10,000 首')
        known = set(self.list(owner)['keys']); items, invalid, duplicates = [], [], 0
        for index, entry in enumerate(value['items'], 1):
            try: item = song(entry)
            except ValueError as exc: invalid.append({'row': index, 'error': str(exc)}); continue
            key = identity(item)
            if key in known: duplicates += 1; continue
            known.add(key); items.append(item)
        if len(known) > MAX_ITEMS: raise ValueError('导入后将超过 10,000 首上限')
        return {'items': items, 'added': len(items), 'duplicates': duplicates, 'invalid': invalid}

    def merge(self, owner, items):
        cleaned = [song(item) for item in items]
        added = 0
        with self.db() as db:
            db.execute('BEGIN IMMEDIATE')
            known = {(r['platform'], r['source_id'], r['page']) for r in db.execute('SELECT platform,source_id,page FROM personal_favorites WHERE owner_id=?', (owner,))}
            for item in cleaned:
                key = (item['platform'], item['source_id'], item['page'])
                if key in known: continue
                if len(known) >= MAX_ITEMS: raise ValueError('导入后将超过 10,000 首上限')
                self._insert(db, owner, item); known.add(key); added += 1
            self._check_size(db, owner)
        return {'added': added}
