"""API keys of the advanced mode.

Each row is one key the owner (or an admin granted the advkeys page) made for
an external client. Only the SHA-256 of the token is kept; the full key is
shown once at creation. The key belongs to the account that created it, so the
API answers with that account's permissions.
"""
import datetime
import hashlib
import json
import secrets

from sqlalchemy import Boolean, Column, DateTime, Integer, String, Text

from watashipanel.database import db


def ws_mask_key(token):
    token = str(token or '')
    if len(token) <= 8:
        return '****'
    return token[:6] + '…' + token[-4:]


def ws_hash_key(token):
    return hashlib.sha256(str(token or '').encode('utf-8')).hexdigest()


class AdvApiKey(db.Model):  # type: ignore
    __tablename__ = 'adv_api_key'
    id = Column(Integer, primary_key=True, autoincrement=True)
    child_id = Column(Integer, default=0, nullable=False)
    name = Column(String(64), default='', nullable=False)
    prefix = Column(String(16), default='', nullable=False)
    key_hash = Column(String(64), default='', nullable=False, unique=True, index=True)
    scopes = Column(Text, default='[]')
    created_by = Column(String(64), default='', nullable=False)
    enable = Column(Boolean, default=True, nullable=False)
    created_at = Column(DateTime, default=datetime.datetime.utcnow)
    last_used_at = Column(DateTime, nullable=True)
    expires_at = Column(DateTime, nullable=True)

    @staticmethod
    def make(name, scopes, created_by, days=0):
        token = 'wtk_' + secrets.token_urlsafe(30)
        key = AdvApiKey(
            name=str(name or '')[:64],
            prefix=token[:12],
            key_hash=ws_hash_key(token),
            scopes=json.dumps(list(scopes or []), ensure_ascii=False),
            created_by=str(created_by or ''),
            enable=True,
            created_at=datetime.datetime.utcnow(),
        )
        if days and int(days) > 0:
            key.expires_at = datetime.datetime.utcnow() + datetime.timedelta(days=int(days))
        db.session.add(key)
        db.session.commit()
        return key, token

    @staticmethod
    def by_token(token):
        token = str(token or '').strip()
        if not token:
            return None
        row = AdvApiKey.query.filter_by(key_hash=ws_hash_key(token)).first()
        if row is None or not row.enable:
            return None
        if row.expires_at is not None and row.expires_at < datetime.datetime.utcnow():
            return None
        try:
            row.last_used_at = datetime.datetime.utcnow()
            db.session.commit()
        except Exception:
            db.session.rollback()
        return row

    def scope_list(self):
        try:
            data = json.loads(self.scopes or '[]')
            return data if isinstance(data, list) else []
        except Exception:
            return []

    def to_public(self):
        return {
            'id': self.id,
            'name': self.name,
            'prefix': self.prefix,
            'scopes': self.scope_list(),
            'created_by': self.created_by,
            'enable': bool(self.enable),
            'created_at': self.created_at.isoformat() if self.created_at else '',
            'last_used_at': self.last_used_at.isoformat() if self.last_used_at else '',
            'expires_at': self.expires_at.isoformat() if self.expires_at else '',
        }
