"""Authenticated user collections; deliberately independent of Bot routing."""
import sqlite3
from flask import jsonify, request
from shared.favorites import FavoritesStore


def register_favorites(app, auth):
    store = FavoritesStore(auth._connect)
    store.initialize(cloud=True)

    @app.route('/api/me/favorites', methods=['GET', 'POST'])
    def personal_favorites():
        owner = auth.current_user()['id']
        try:
            if request.method == 'GET':
                if any(len(request.args.getlist(k)) != 1 for k in request.args): raise ValueError('收藏查询参数不能重复')
                result = store.list(owner, request.args.to_dict())
            else:
                data = request.get_json(silent=True)
                if not isinstance(data, dict) or set(data) - {'platform','source_id','page','name','artist'}: raise ValueError('收藏参数无效')
                result = store.add(owner, data)
            return jsonify(success=True, **result)
        except ValueError as exc: return jsonify(success=False, error=str(exc)), 400
        except sqlite3.Error: return jsonify(success=False, error='收藏存储暂不可用'), 503

    @app.delete('/api/me/favorites/<identifier>')
    def remove_favorite(identifier):
        try:
            result = store.remove(auth.current_user()['id'], identifier)
            if not result['removed']: return jsonify(success=False, error='收藏不存在'), 404
            return jsonify(success=True, **result)
        except ValueError as exc: return jsonify(success=False, error=str(exc)), 400
        except sqlite3.Error: return jsonify(success=False, error='收藏存储暂不可用'), 503
