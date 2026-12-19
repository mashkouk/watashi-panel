"""The simple / advanced switch, kept per admin account.

The old switch flipped one panel-wide setting and asked every admin of the
panel along. Now each account that is allowed into the advanced mode picks its
own face; the advanced pages themselves stay behind their own capability
switches (inbounds, outbounds, routing).
"""
from flask import g, jsonify, request
from flask_babel import gettext as _
from flask_classful import FlaskView, route

from watashipanel.auth import login_required
from watashipanel.database import db
from watashipanel.models import ConfigEnum, Role, hconfig, set_hconfig
from watashipanel.models.admin_perms import WS_ADV_PAGE_CAPS, ws_can_advanced, ws_granted
from watashipanel.panel.admin.NodesAdmin import ws_signed
from watashipanel.panel.adv_mode import (
    MODE_ADVANCED, MODE_SIMPLE, ws_admin_mode, ws_set_admin_mode,
)


def ws_mode_state(account):
    granted = ws_granted(account) if account is not None else set()
    return {
        'ok': True,
        'mode': ws_admin_mode(account),
        'can': bool(ws_can_advanced(account)),
        'pages': {cap: (cap in granted) for cap in WS_ADV_PAGE_CAPS},
    }


class AdvancedModeAdmin(FlaskView):
    decorators = [login_required({Role.super_admin, Role.admin, Role.agent, Role.custom})]

    @route('/state', methods=['GET'])
    def state(self):
        return jsonify(ws_mode_state(getattr(g, 'account', None)))

    @route('/set', methods=['POST'])
    def set_mode(self):
        if not ws_signed():
            return jsonify({'ok': False, 'errors': [_('Refresh the page and try again.')]}), 403
        account = getattr(g, 'account', None)
        if not ws_can_advanced(account):
            return jsonify({'ok': False, 'errors': [_('The advanced mode is not open to this account.')]}), 403
        body = request.get_json(silent=True) or {}
        want = str(body.get('mode', '') or '').strip()
        if want not in (MODE_SIMPLE, MODE_ADVANCED):
            return jsonify({'ok': False, 'errors': [_('That did not work.')]}), 400
        ws_set_admin_mode(account, want)
        # the hand built inbounds and outbounds keep serving once the advanced
        # mode has been opened at least once, even after every admin goes back
        # to the simple face; the old global setting is what the cores read
        try:
            if want == MODE_ADVANCED and not hconfig(ConfigEnum.advanced_mode):
                set_hconfig(ConfigEnum.advanced_mode, True)
                db.session.commit()
        except Exception:
            db.session.rollback()
        out = ws_mode_state(account)
        out['message'] = _('The mode was switched.')
        try:
            from watashipanel.hutils.flask import hurl_for
            out['go'] = hurl_for('admin.Dashboard:index')
        except BaseException:
            out['go'] = ''
        return jsonify(out)
