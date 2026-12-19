"""Serve the built dashboard SPA from inside the panel.

The build lives in ``dashboard-spa/dist`` under the panel root. The panel opens
it at ``/<proxy_path>/admin/`` (where the old dashboard lived), and its index
asks for ``./assets/...`` and ``./panel/...`` next to that address, so two
rules are enough. Both sit behind the panel's own sign in and the page
permission gate, exactly like the old pages.
"""
import os

from flask import abort, current_app, g, jsonify, redirect, request, send_from_directory

from watashipanel.auth import login_required

SPA_DIR_ENV = 'WATASHI_SPA_DIR'
SPA_BUILD_REL = os.path.join('dashboard-spa', 'dist')

# watashi v12.3.5xdev: the page the SPA asks for each address, and the capability
# that opens it in the menu. The SPA asks the panel for these at run time, so a
# page is always the real page of this server and never a copy saved at build time.
SPA_PAGES = {
    'dashboard': 'admin.Dashboard:fragment',
    'monitoring': 'admin.MonitoringAdmin:index',
    'usage': 'admin.UsageAdmin:index',
    'users': 'flask.user.index_view',
    'admins': 'flask.adminuser.index_view',
    'account': 'admin.AccountAdmin:index',
    'domains': 'flask.domain.index_view',
    'proxies': 'admin.ProxyAdmin:index',
    'health': 'admin.ConfigHealthAdmin:index',
    'tunnels': 'admin.TunnelAdmin:index',
    'nodes': 'admin.NodesAdmin:index',
    'settings': 'admin.SettingAdmin:index',
    'actions': 'admin.Actions:index',
    'backup': 'admin.Backup:index',
    'cores': 'admin.CoreAdmin:index',
    'api': 'admin.ApiAdmin:index',
    'personalize': 'admin.PersonalizeAdmin:index',
    'userpage': 'admin.UserPageAdmin:index',
    'bot': 'admin.BotAdmin:index',
    # The wizard that runs after the first sign in. It has no menu door, but it
    # is a page like the others: without it here the first thing a new admin saw
    # was the old layout.
    'quicksetup': 'admin.QuickSetup:index',
    # the advanced mode pages, each behind its own capability switch
    'inbounds': 'admin.InboundAdmin:index',
    'outbounds': 'admin.OutboundAdmin:index',
    'routing': 'admin.RoutingAdmin:index',
}

SPA_CAPS = {
    'dashboard': 'dashboard',
    'monitoring': 'monitoring',
    'usage': 'usage',
    'users': 'users',
    'admins': 'admins',
    'account': 'account',
    'domains': 'domains',
    'proxies': 'proxies',
    'health': 'proxies',
    'tunnels': 'tunnel',
    'nodes': 'settings',
    'settings': 'settings',
    'actions': 'actions',
    'backup': 'backup',
    'cores': 'settings',
    'api': 'account',
    'quicksetup': 'settings',
    'bot': 'settings',
    'inbounds': 'inbounds',
    'outbounds': 'outbounds',
    'routing': 'routing',
}


def spa_dir():
    """The folder that holds index.html, or None when this panel has no SPA."""
    env = os.environ.get(SPA_DIR_ENV)
    if env and os.path.isfile(os.path.join(env, 'index.html')):
        return env
    # panel/spa.py -> panel -> watashipanel -> src -> <panel root>
    panel_root = os.path.dirname(os.path.dirname(os.path.dirname(os.path.dirname(os.path.abspath(__file__)))))
    for base in (panel_root, os.getcwd()):
        candidate = os.path.join(base, SPA_BUILD_REL)
        if os.path.isfile(os.path.join(candidate, 'index.html')):
            return candidate
    return None


def spa_index_response():
    """The SPA shell, or None when the build is not installed."""
    folder = spa_dir()
    if not folder:
        return None
    response = send_from_directory(folder, 'index.html')
    response.headers['Cache-Control'] = 'no-cache'
    # held in memory the shell goes as a third of its size under gzip
    response.direct_passthrough = False
    return response


def _page_paths():
    """Every panel page the SPA has, as a path -> key map, for this request."""
    from watashipanel.hutils.flask import hurl_for

    found = {}
    for key, endpoint in SPA_PAGES.items():
        try:
            url = hurl_for(endpoint) or ''
        except BaseException:
            continue
        path = url.split('?')[0].split('#')[0]
        if path.endswith('/'):
            path = path[:-1]
        if path:
            found[path] = key
    return found


def _wants_the_page():
    """True for a top level browser navigation, not for a page's own fetch."""
    if request.method != 'GET':
        return False
    if request.args.get('ws_spa'):
        return False
    mode = request.headers.get('Sec-Fetch-Mode', '')
    if mode:
        return mode == 'navigate'
    if request.headers.get('X-Requested-With'):
        return False
    return 'text/html' in (request.headers.get('Accept') or '')


def _spa_address(path, key, query):
    """The SPA's own address for a page: /<proxy>/admin/#<key>?<query>."""
    at = path.find('/admin/')
    base = path[:at] + '/admin/' if at >= 0 else '/admin/'
    target = base + '#' + key
    if query:
        target += '?' + query
    return target


def _spa_mode():
    try:
        from watashipanel.panel.adv_mode import ws_admin_mode
        return ws_admin_mode()
    except BaseException:
        return 'simple'


def _spa_can_advanced():
    try:
        from watashipanel.models.admin_perms import ws_can_advanced
        return bool(ws_can_advanced())
    except BaseException:
        return False


def init_app(app):
    @app.before_request
    def spa_keep_the_design():
        # watashi v12.3.4xdev: a plain link or a form that posts on its own would
        # load the old template of a page the SPA already has, and the admin would
        # land back on the old design. Every such navigation is sent to the SPA
        # address of that page instead; a page the SPA does not have is left alone.
        if not _wants_the_page() or not spa_dir():
            return None
        path = request.path
        if path.endswith('/'):
            path = path[:-1]
        # the shell itself lives at /<proxy>/admin/ and is answered by
        # Dashboard.index; a redirect there would come back to this same URL (a
        # hash never reaches the server) and loop
        if path.endswith('/admin'):
            return None
        key = _page_paths().get(path)
        if not key:
            return None
        query = request.query_string.decode('latin-1')
        return redirect(_spa_address(request.path, key, query), code=302)

    @login_required()
    def spa_asset(path):
        folder = spa_dir()
        if not folder:
            abort(404)
        response = send_from_directory(os.path.join(folder, 'assets'), path)
        # watashi v12.3.45dev: build file names carry a hash of the file itself
        # (main-BdazVCAI.js), so the browser may keep them: without this the
        # 250 KB bundle was asked for again on every load. ``no-cache`` is the
        # send_from_directory default and would cancel the max age, so it goes.
        response.cache_control.no_cache = None
        response.cache_control.max_age = 31536000
        response.cache_control.public = True
        response.cache_control.immutable = True
        # a file response streams straight from disk, which the gzip hook skips;
        # the bundle is 250 KB and goes as 80 KB when held in memory instead
        response.direct_passthrough = False
        return response

    @login_required()
    def spa_fragment(path):
        folder = spa_dir()
        if not folder:
            abort(404)
        response = send_from_directory(os.path.join(folder, 'panel'), path)
        if path.endswith('.html'):
            response.headers['Cache-Control'] = 'no-cache'
            # the shell is fetched on every boot; held in memory it goes as a
            # third of its size when the client reads gzip
            response.direct_passthrough = False
        return response

    app.add_url_rule('/<proxy_path>/admin/assets/<path:path>', 'spa_asset', spa_asset)
    app.add_url_rule('/<proxy_path>/admin/panel/<path:path>', 'spa_fragment', spa_fragment)

    @login_required()
    def spa_routes():
        """Where each SPA page lives on this panel (proxy path and child panels included)."""
        from watashipanel.hutils.flask import hurl_for
        from watashipanel.models.admin_perms import ws_can

        pages = {}
        caps = {}
        for key, endpoint in SPA_PAGES.items():
            try:
                pages[key] = hurl_for(endpoint)
            except BaseException:
                continue
            cap = SPA_CAPS.get(key)
            caps[key] = True if cap is None else bool(ws_can(cap))
        return jsonify({'pages': pages, 'caps': caps})

    @login_required()
    def spa_shell():
        """The signed in admin and the menu doors, for the SPA's own chrome."""
        from watashipanel.models import ConfigEnum, hconfig
        from watashipanel.panel.common import ws_avatar_index, ws_avatar_letter, ws_avatar_url, ws_layout_csrf, ws_ui_prefs

        account = getattr(g, 'account', None)
        # the language the panel itself answers this admin in (the same chain
        # the server-rendered pages use). The SPA asks for its fragments with
        # it as long as no local choice exists, so a panel set to English in
        # the quick setup does not open in Persian on a fresh browser.
        try:
            lang = current_app.jinja_env.globals['get_locale']()
        except BaseException:
            lang = ''
        return jsonify({
            'lang': lang,
            'name': getattr(account, 'name', '') or '',
            'username': getattr(account, 'username', '') or '',
            'photo': ws_avatar_url(),
            'letter': ws_avatar_letter(),
            'avatar': ws_avatar_index(),
            # the look picked on the Personalization page, applied on every boot
            'ui': ws_ui_prefs(),
            # the first setup was never finished: the SPA opens the wizard
            # instead of the dashboard, which is what Dashboard.index used to
            # redirect to (and looped on)
            'setup': bool(hconfig(ConfigEnum.first_setup)),
            # the simple / advanced face of this admin account
            'mode': _spa_mode(),
            'can_advanced': _spa_can_advanced(),
            'csrf': ws_layout_csrf(),
        })

    app.add_url_rule('/<proxy_path>/admin/spa/routes.json', 'spa_routes', spa_routes)
    app.add_url_rule('/<proxy_path>/admin/spa/shell.json', 'spa_shell', spa_shell)
