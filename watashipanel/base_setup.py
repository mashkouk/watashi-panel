# watashi v12.3.40dev: the old project name was taken out of this file (names, paths and links only)
from flask import request, g
import redis
# from watashipanel.cache import cache
from watashipanel.models import *

import flask_bootstrap
from flask_babel import Babel
from flask_session import Session

import datetime
import secrets

from dotenv import dotenv_values
import os
import sys
from werkzeug.middleware.proxy_fix import ProxyFix
from loguru import logger
from sonora.wsgi import grpcWSGI

# watashi v12.2.130ad: the languages the panel actually carries a full
# catalogue for. Everything else falls back to English.
WS_SPOKEN = ('en', 'fa', 'ru', 'zh')  # watashi v12.3.49dev: ru and zh have full catalogs and were offered on the sign-in page but never answered here, so those pages fell back to English mid-sentence



WS_INSECURE_SECRETS = {'', 'asdsad', 'Pl3453Ch4ng3', 'changeme', 'secret', 'dev'}


def ws_secret_key(app):
    # watashi v12.3.100dev: the signing key was the same short literal on every
    # install. A configured key still wins; otherwise one is generated once and
    # kept beside the config so restarts and workers share it.
    configured = str(app.config.get('SECRET_KEY') or os.environ.get('SECRET_KEY') or '').strip()
    if configured and configured not in WS_INSECURE_SECRETS:
        return configured
    folder = os.path.join((os.environ.get('WATASHI_CONFIG_PATH') or '/opt/watashi-manager').rstrip('/'), 'watashi-panel')
    path = os.path.join(folder, '.secret_key')
    try:
        with open(path, 'r') as handle:
            saved = handle.read().strip()
        if len(saved) >= 32:
            return saved
    except OSError:
        pass
    key = secrets.token_urlsafe(48)
    try:
        os.makedirs(folder, exist_ok=True)
        fd = os.open(path, os.O_WRONLY | os.O_CREAT | os.O_TRUNC, 0o600)
        with os.fdopen(fd, 'w') as handle:
            handle.write(key)
    except OSError as problem:
        logger.warning(f'the signing key could not be saved: {problem}')
    return key


def init_app(app):
        from watashipanel import auth
        app.config["PREFERRED_URL_SCHEME"] = "https"
        app.wsgi_app = ProxyFix(
            app.wsgi_app, x_for=1, x_proto=1, x_host=1, x_prefix=1,
        )
        

        app.secret_key = ws_secret_key(app)
        app.servers = {
            'name': 'current',
            'url': '',
        }  # type: ignore
        app.info = {
            'description': 'Watashi is a free and open source software. It is as it is.',
            'termsOfService': 'https://watashi.cyou',
            'contact': {
                'name': 'API Support',
                # watashi v12.3.40dev: the old support address is gone and the new name has no
                # mail box yet, so the contact carries the web site only
                'url': 'https://watashi.cyou'
            },
            'license': {
                'name': 'Creative Commons Zero v1.0 Universal',
                'url': 'https://github.com/mn-hacker/Watashi-Manager/blob/main/LICENSE'
            }
        }
        # setup flask server-side session
        # app.config['APPLICATION_ROOT'] = './'
        # app.config['SESSION_COOKIE_DOMAIN'] = '/'
        

        app.jinja_env.line_statement_prefix = '%'
        from watashipanel import hutils
        app.jinja_env.filters['b64encode'] = hutils.encode.do_base_64
        app.view_functions['admin.static'] = {}  # fix bug in apiflask
        flask_bootstrap.Bootstrap4(app)

        def get_locale():
            # watashi v12.2.130ad: which tongue this request is answered in.
            #
            # The admin side used to read the workspace-wide setting and
            # nothing else, so the language a person chose for their own
            # account was written to the database and then never looked
            # at. Both sides now ask the signed in account first and fall
            # back to the workspace setting, so one admin switching to
            # English does not drag everybody else along with them.
            #
            # Anything the panel cannot actually speak - an old value in
            # the database, a language that was offered once and has no
            # catalogue - lands on English rather than on a half
            # translated page.
            admin_side = 'admin' in request.base_url
            picked = None
            try:
                # watashi v12.3.49dev: an explicit ?lang= in the address wins
                # over everything, the same way the user page honours it.
                picked = request.args.get('lang')
            except BaseException:
                picked = None
            try:
                if not ws_spoken(picked):
                    picked = getattr(auth.current_account, 'lang', None)
            except BaseException:
                picked = None
            # watashi v12.3.49dev: the language switch on the sign-in page
            # drops a watashi_lang cookie that nothing ever read back; the
            # choice died with the next request. It sits between the account
            # and the workspace default: a person's own setting still wins,
            # but a visitor's pick is honoured instead of ignored.
            if not ws_spoken(picked):
                picked = request.cookies.get('watashi_lang')
            fallback = hconfig(ConfigEnum.admin_lang if admin_side else ConfigEnum.lang)
            g.locale = ws_spoken(picked) or ws_spoken(fallback) or 'en'
            return g.locale
        def ws_spoken(value):
            """watashi v12.2.130ad: the value if the panel speaks it, else None."""
            name = getattr(value, 'name', None) or value
            name = str(name or '').strip().replace('-', '_').split('_')[0].lower()
            return name if name in WS_SPOKEN else None

        app.jinja_env.globals['get_locale'] = get_locale
        babel = Babel(app, locale_selector=get_locale)
        
        app.config['SESSION_TYPE'] = 'redis'
        
        app.config['SESSION_REDIS'] = redis.from_url(os.environ['REDIS_URI_MAIN'])
        app.config['SESSION_PERMANENT'] = True
        # watashi v12.3.86dev: a month, renewed on every request — an admin is
        # signed out by their own hand only.
        app.config['PERMANENT_SESSION_LIFETIME'] = datetime.timedelta(days=30)
        app.security_schemes = {  # equals to use config SECURITY_SCHEMES
            'Watashi-API-Key': {
                'type': 'apiKey',
                'in': 'header',
                'name': 'Watashi-API-Key',
            }
        }
        Session(app)
        app.wsgi_app = grpcWSGI(app.wsgi_app)