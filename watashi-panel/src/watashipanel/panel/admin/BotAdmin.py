"""watashi v12.3.66dev: the Telegram bot page.

The panel keeps the address and the API token of the companion bot
(watashi-bot) here and talks to its management API from the server, so the
token never reaches the browser and the browser makes no cross-origin call.
The token is stored in ws_setting and only ever shown masked.
"""
import json
import re
import urllib.error
import urllib.parse
import urllib.request

from flask import render_template, request
from flask_babel import gettext as _
from flask_classful import FlaskView, route
from loguru import logger

from watashipanel.auth import login_required
from watashipanel.database import db
from watashipanel.models import Role
from watashipanel.models.ws_setting import WsSetting

URL_KEY = 'bot_api_url'
TOKEN_KEY = 'bot_api_token'
URL_RE = re.compile(r'^https?://[^\s/]+(?:/[^\s]*)?$')
TIMEOUT = 12


def bot_signed():
    """The page's own form token, sent in the header or in the body."""
    sent = (request.headers.get('X-CSRFToken') or request.headers.get('X-CSRF-Token') or '')
    if not sent:
        body = request.get_json(silent=True) or {}
        sent = str(body.get('csrf_token', '') or '') if isinstance(body, dict) else ''
    if not sent:
        return False
    try:
        from flask_wtf.csrf import validate_csrf
        validate_csrf(sent)
        return True
    except Exception:
        return False


def bot_mask(token):
    token = str(token or '')
    if not token:
        return ''
    if len(token) <= 8:
        return '••••'
    return token[:4] + '…' + token[-4:]


def bot_endpoint():
    base = WsSetting.get(URL_KEY, '').strip().rstrip('/')
    if not base:
        return ''
    if base.endswith('.php'):
        return base
    return base + '/api/manage.php'


def bot_state():
    token = WsSetting.get(TOKEN_KEY, '').strip()
    return {
        'ok': True,
        'url': WsSetting.get(URL_KEY, '').strip(),
        'token_set': bool(token),
        'token_hint': bot_mask(token),
    }


def bot_call(action, payload=None, params=None, timeout=TIMEOUT):
    url = bot_endpoint()
    token = WsSetting.get(TOKEN_KEY, '').strip()
    if not url or not token:
        return {'ok': False, 'msg': _('Connect the bot first.')}
    query = {'action': action}
    for key, value in (params or {}).items():
        if value is not None and str(value) != '':
            query[str(key)] = str(value)
    full = url + ('&' if '?' in url else '?') + urllib.parse.urlencode(query)
    data = json.dumps(payload).encode('utf-8') if payload is not None else None
    req = urllib.request.Request(full, data=data, method='POST' if data is not None else 'GET')
    req.add_header('Token', token)
    req.add_header('Accept', 'application/json')
    req.add_header('User-Agent', 'Watashi-Manager')
    if data is not None:
        req.add_header('Content-Type', 'application/json')
    try:
        with urllib.request.urlopen(req, timeout=timeout) as res:
            raw = res.read().decode('utf-8', 'replace')
    except urllib.error.HTTPError as err:
        raw = err.read().decode('utf-8', 'replace')
        if err.code == 401:
            return {'ok': False, 'msg': _('The bot refused this token.')}
        try:
            answer = json.loads(raw)
        except Exception:
            answer = {}
        if isinstance(answer, dict) and answer.get('msg'):
            return {'ok': False, 'msg': str(answer.get('msg'))}
        return {'ok': False, 'msg': _('The bot answered with an error.')}
    except Exception as err:
        logger.warning(f"watashi: the bot did not answer ({action}): {err}")
        return {'ok': False, 'msg': _('The bot did not answer.')}
    try:
        answer = json.loads(raw)
    except Exception:
        return {'ok': False, 'msg': _('The bot did not answer correctly.')}
    if not isinstance(answer, dict):
        return {'ok': False, 'msg': _('The bot did not answer correctly.')}
    return {
        'ok': bool(answer.get('status')),
        'msg': str(answer.get('msg') or ''),
        'obj': answer.get('obj') if isinstance(answer.get('obj'), (dict, list)) else {},
    }


class BotAdmin(FlaskView):
    decorators = [login_required({Role.super_admin, Role.custom})]

    @route('/')
    def index(self):
        return render_template('bot.html', active_page='bot')

    @route('state')
    def state(self):
        return bot_state()

    @route('save', methods=['POST'])
    def save(self):
        if not bot_signed():
            return {'ok': False, 'msg': _('This page went stale, please reload it and try again.')}, 400
        body = request.get_json(silent=True) or {}
        if not isinstance(body, dict):
            return {'ok': False, 'msg': _('Nothing to save.')}, 400
        url = str(body.get('url') or '').strip().rstrip('/')
        token = str(body.get('token') or '').strip()
        if not URL_RE.match(url):
            return {'ok': False, 'msg': _('Enter a valid address starting with http:// or https://.')}, 400
        existing = WsSetting.get(TOKEN_KEY, '').strip()
        if not token and not existing:
            return {'ok': False, 'msg': _('Enter the bot API token.')}, 400
        try:
            WsSetting.put(URL_KEY, url)
            if token:
                WsSetting.put(TOKEN_KEY, token)
            db.session.commit()
        except Exception as err:
            db.session.rollback()
            logger.error(f"watashi: the bot connection could not be saved: {err}")
            return {'ok': False, 'msg': _('That did not work.')}, 500
        state = bot_state()
        state['msg'] = _('Saved.')
        return state

    @route('disconnect', methods=['POST'])
    def disconnect(self):
        if not bot_signed():
            return {'ok': False, 'msg': _('This page went stale, please reload it and try again.')}, 400
        try:
            WsSetting.put(URL_KEY, '')
            WsSetting.put(TOKEN_KEY, '')
            db.session.commit()
        except Exception as err:
            db.session.rollback()
            logger.error(f"watashi: the bot connection could not be cleared: {err}")
            return {'ok': False, 'msg': _('That did not work.')}, 500
        state = bot_state()
        state['msg'] = _('Disconnected.')
        return state

    @route('test', methods=['POST'])
    def test(self):
        if not bot_signed():
            return {'ok': False, 'msg': _('This page went stale, please reload it and try again.')}, 400
        answer = bot_call('status')
        return {'ok': answer['ok'], 'msg': answer['msg'] or _('Connected.'), 'obj': answer.get('obj') or {}}

    @route('status')
    def status(self):
        return bot_call('status')

    @route('panels')
    def panels(self):
        return bot_call('panels')

    @route('users')
    def users(self):
        args = request.args
        return bot_call('users', params={
            'search': args.get('search', ''),
            'limit': args.get('limit', '25'),
            'offset': args.get('offset', '0'),
        })

    @route('send', methods=['POST'])
    def send(self):
        if not bot_signed():
            return {'ok': False, 'msg': _('This page went stale, please reload it and try again.')}, 400
        body = request.get_json(silent=True) or {}
        if not isinstance(body, dict):
            return {'ok': False, 'msg': _('Nothing to send.')}, 400
        chat_id = str(body.get('chat_id') or '').strip()
        text = str(body.get('text') or '').strip()
        if not chat_id or not text:
            return {'ok': False, 'msg': _('Enter a chat id and a message.')}, 400
        return bot_call('send', payload={'action': 'send', 'chat_id': chat_id, 'text': text})

    @route('action', methods=['POST'])
    def action(self):
        if not bot_signed():
            return {'ok': False, 'msg': _('This page went stale, please reload it and try again.')}, 400
        body = request.get_json(silent=True) or {}
        if not isinstance(body, dict):
            return {'ok': False, 'msg': _('Nothing to do.')}, 400
        allowed = {
            'status', 'panels', 'panel_save', 'panel_delete',
            'users', 'user', 'user_action',
            'products', 'product_save', 'product_delete',
            'invoices', 'invoice_delete', 'payments',
            'discounts', 'discount_save', 'discount_delete',
            'settings', 'settings_save', 'send',
            'server_info', 'server_update', 'server_remove',
            'backups', 'backup_create', 'backup_download', 'backup_delete', 'backup_import', 'backup_schedule',
            'ssl_renew', 'domains', 'domain_change', 'domain_remove',
            'crons', 'cron_delete',
            'services', 'service_delete', 'cancel_services', 'cancel_service_delete', 'inbounds',
            'texts', 'texts_save', 'keyboard_get', 'keyboard_save', 'keyboard_reset',
            'categories', 'category_save', 'category_delete', 'xui_list', 'xui_save',
        }
        slow = {
            'server_update': 180, 'server_remove': 60, 'backup_create': 180,
            'backup_import': 180, 'backup_download': 90, 'ssl_renew': 180, 'domain_change': 180,
        }
        name = str(body.get('action') or '').strip()
        if name not in allowed:
            return {'ok': False, 'msg': _('Unknown action.')}, 400
        payload = dict(body)
        payload['action'] = name
        return bot_call(name, payload=payload, timeout=slow.get(name, TIMEOUT))

    @route('install-status')
    def install_status(self):
        from watashipanel.panel.admin import bot_install
        try:
            local = bot_install.local_status()
        except Exception as err:
            logger.warning(f"watashi: bot install status failed: {err}")
            local = {'installed': False, 'dir': bot_install.DEFAULT_DIR, 'running': False, 'port': bot_install.DEFAULT_PORT}
        return {'ok': True, 'local': local, 'state': bot_state(), 'panel_db': bot_install.panel_db_settings()}

    @route('install', methods=['POST'])
    def install(self):
        if not bot_signed():
            return {'ok': False, 'msg': _('This page went stale, please reload it and try again.')}, 400
        body = request.get_json(silent=True) or {}
        if not isinstance(body, dict):
            return {'ok': False, 'msg': _('Nothing to install.')}, 400
        from watashipanel.panel.admin import bot_install

        def save_connection(url, token):
            saved = WsSetting.get(URL_KEY, '').strip()
            old_token = WsSetting.get(TOKEN_KEY, '').strip()
            WsSetting.put(URL_KEY, url)
            WsSetting.put(TOKEN_KEY, token)
            if old_token and old_token != token:
                pass
            db.session.commit()
            if saved:
                logger.info('watashi: bot connection replaced after install')

        result = bot_install.install(body, save_connection)
        if result.get('ok', True) is False:
            return result, 400
        result['ok'] = True
        result['msg'] = _('The bot was installed and connected.')
        result['state'] = bot_state()
        try:
            result['local'] = bot_install.local_status()
        except Exception:
            result['local'] = {}
        return result

    @route('uninstall', methods=['POST'])
    def uninstall(self):
        if not bot_signed():
            return {'ok': False, 'msg': _('This page went stale, please reload it and try again.')}, 400
        from watashipanel.panel.admin import bot_install
        try:
            bot_install.uninstall_local()
            WsSetting.put(URL_KEY, '')
            WsSetting.put(TOKEN_KEY, '')
            db.session.commit()
        except Exception as err:
            db.session.rollback()
            logger.error(f"watashi: the local bot could not be removed: {err}")
            return {'ok': False, 'msg': _('That did not work.')}, 500
        return {'ok': True, 'msg': _('Removed.'), 'state': bot_state(), 'local': bot_install.local_status()}
