"""Per-admin simple / advanced mode.

The mode belongs to the admin account, not to the whole panel: an account that
holds at least one page of the advanced mode (inbounds, outbounds, routing,
advanced settings) may switch itself between the two faces, and the choice is
kept in WsSetting under a key of its own. An account that holds none of those
pages always stays in the simple mode, whatever is stored for it.
"""
from watashipanel.models import WsSetting
from watashipanel.models.admin_perms import ws_can_advanced

MODE_SIMPLE = 'simple'
MODE_ADVANCED = 'advanced'


def ws_mode_setting_key(account):
    ident = getattr(account, 'id', None)
    if ident in (None, ''):
        ident = getattr(account, 'username', '')
    return 'panel_mode:{}'.format(ident)


def ws_current_account(account=None):
    if account is not None:
        return account
    try:
        from flask import g as _g
        return getattr(_g, 'account', None)
    except BaseException:
        return None


def ws_admin_mode(account=None):
    """'simple' or 'advanced' for this account, never raising."""
    account = ws_current_account(account)
    if account is None or not ws_can_advanced(account):
        return MODE_SIMPLE
    try:
        stored = str(WsSetting.get(ws_mode_setting_key(account), MODE_SIMPLE) or '')
    except BaseException:
        return MODE_SIMPLE
    return MODE_ADVANCED if stored == MODE_ADVANCED else MODE_SIMPLE


def ws_admin_is_advanced(account=None):
    return ws_admin_mode(account) == MODE_ADVANCED


def ws_set_admin_mode(account, mode):
    from watashipanel.database import db
    value = MODE_ADVANCED if mode == MODE_ADVANCED else MODE_SIMPLE
    WsSetting.put(ws_mode_setting_key(account), value)
    db.session.commit()
    return value
