# watashi v12.3.40dev: the old project name was taken out of this file (names, paths and links only)
"""watashi v12.2.130aq: the API page.

The panel had a raw OpenAPI page and nothing else. It listed the parent and
child machinery beside the two calls a telegram bot really needs, never said
how a key is sent, and spoke no persian. This page answers the question the
people who build bots and reseller sites keep asking, with their own address
and their own key already filled in.

The page only reads. Nothing here can change anything, so the worst a broken
form could do is show the wrong sentence.
"""
from flask import jsonify, render_template
from flask_classful import FlaskView, route

from watashipanel.auth import login_required
from watashipanel.models import Role
from watashipanel.panel.admin import ws_api_book


class ApiAdmin(FlaskView):
    # the api page asks the account capability, which every mode carries
    # (v12.3.86dev): custom was refused here and the refusal signed them out.
    decorators = [login_required({Role.super_admin, Role.admin, Role.agent, Role.custom})]

    @route('/')
    def index(self):
        from watashipanel.models.admin_perms import ws_can
        from watashipanel.models.adv_api_key import WS_ADV_KEY_MAX_DAYS, WS_ADV_KEY_SCOPES
        return render_template('api_guide.html', can_advkeys=bool(ws_can('advkeys')),
                               adv_scopes=WS_ADV_KEY_SCOPES,
                               adv_max_days=WS_ADV_KEY_MAX_DAYS,
                               **ws_api_book.page_data())

    @route('/facts/')
    def facts(self):
        # the spa page is drawn once and shipped static, so the address and the
        # key of whoever is reading it come from here at open time.
        facts = ws_api_book.api_facts()
        groups = ws_api_book.raw_book()
        return jsonify({
            'root': facts['root'],
            'admin_base': facts['admin_base'],
            'user_base': facts['user_base'],
            'key': facts['key'],
            'mode': facts['mode'],
            'mode_word': facts['mode_word'],
            'total': sum(len(one['rows']) for one in groups),
            'mine': [row['key'] for one in groups for row in one['rows']
                     if ws_api_book.can_call(row, facts['mode'])],
        })
