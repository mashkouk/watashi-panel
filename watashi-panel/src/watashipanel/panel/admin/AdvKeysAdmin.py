"""The advanced API keys: create, list, pause and revoke.

The keys live in adv_api_key. A key is shown once when it is made; after that
only its masked prefix is listed, because only the hash is stored.
"""
import datetime

from flask import g, jsonify, request
from flask_babel import gettext as _
from flask_classful import FlaskView, route

from watashipanel.auth import login_required
from watashipanel.database import db
from watashipanel.models import Role
from watashipanel.models.adv_api_key import (AdvApiKey, WS_ADV_KEY_MAX_DAYS,
                                             WS_ADV_KEY_SCOPES,
                                             WS_ADV_KEY_SCOPE_KEYS)
from watashipanel.panel.admin.NodesAdmin import ws_signed


class AdvKeysAdmin(FlaskView):
    decorators = [login_required({Role.super_admin, Role.custom})]

    @route('/list', methods=['GET'])
    def list_keys(self):
        rows = AdvApiKey.query.order_by(AdvApiKey.id.desc()).all()
        return jsonify({
            'ok': True,
            'keys': [r.to_public() for r in rows],
            'scopes': [{'key': k, 'label': l} for k, l in WS_ADV_KEY_SCOPES],
            'max_days': WS_ADV_KEY_MAX_DAYS,
        })

    @route('/create', methods=['POST'])
    def create(self):
        if not ws_signed():
            return jsonify({'ok': False, 'errors': [_('Refresh the page and try again.')]}), 403
        body = request.get_json(silent=True) or {}
        name = str(body.get('name', '') or '').strip()
        if not name or len(name) > 64:
            return jsonify({'ok': False, 'errors': [_('Give the key a name.')]}), 400
        raw_scopes = body.get('scopes') or []
        picked = {s for s in raw_scopes if s in WS_ADV_KEY_SCOPE_KEYS} if isinstance(raw_scopes, list) else set()
        scopes = [k for k, _l in WS_ADV_KEY_SCOPES if k in picked]
        if not ({'read', 'write'} & picked):
            return jsonify({'ok': False, 'errors': [_('Pick read or write for this key.')]}), 400
        raw_days = body.get('days', 0)
        try:
            days = int(raw_days or 0)
        except Exception:
            days = -1
        if days < 0 or days > WS_ADV_KEY_MAX_DAYS:
            return jsonify({'ok': False, 'errors': [_('Expiry must be between 0 and %(max)s days (0 means never).', max=WS_ADV_KEY_MAX_DAYS)]}), 400
        account = getattr(g, 'account', None)
        creator = str(getattr(account, 'uuid', '') or getattr(account, 'username', '') or '')
        row, token = AdvApiKey.make(name, scopes, creator, days)
        return jsonify({'ok': True, 'key': row.to_public(), 'token': token,
                        'message': _('The key was made. Copy it now: it will not be shown again.')})

    @route('/revoke', methods=['POST'])
    def revoke(self):
        if not ws_signed():
            return jsonify({'ok': False, 'errors': [_('Refresh the page and try again.')]}), 403
        body = request.get_json(silent=True) or {}
        try:
            ident = int(body.get('id', 0) or 0)
        except Exception:
            ident = 0
        row = db.session.get(AdvApiKey, ident) if ident else None
        if row is None:
            return jsonify({'ok': False, 'errors': [_('Key not found')]}), 404
        db.session.delete(row)
        db.session.commit()
        return jsonify({'ok': True, 'message': _('The key was revoked.')})

    @route('/toggle', methods=['POST'])
    def toggle(self):
        if not ws_signed():
            return jsonify({'ok': False, 'errors': [_('Refresh the page and try again.')]}), 403
        body = request.get_json(silent=True) or {}
        try:
            ident = int(body.get('id', 0) or 0)
        except Exception:
            ident = 0
        row = db.session.get(AdvApiKey, ident) if ident else None
        if row is None:
            return jsonify({'ok': False, 'errors': [_('Key not found')]}), 404
        row.enable = not bool(row.enable)
        db.session.commit()
        return jsonify({'ok': True, 'key': row.to_public(),
                        'message': _('The key was updated.')})
