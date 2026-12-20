"""Who is allowed to see and touch which part of the panel.

The panel has four admin modes. Owner, Admin and Agent carry a fixed set of
permissions. The fourth one, Custom, keeps its own list, so the owner can
hand craft a single account.

This file only knows about names. The granted keys of a custom account live
in one text column on the admin row.
"""
import json

# every page of the panel
WS_PAGE_CAPS = (
    'dashboard', 'monitoring', 'usage',
    'users', 'admins', 'account',
    'domains', 'proxies', 'tunnel',
    'settings', 'actions', 'backup', 'nodes',
    'inbounds', 'outbounds', 'routing', 'advkeys',
)

# the pages that only open in the advanced mode; the mode switch and its
# menu group appear only for an account that holds at least one of them
WS_ADV_PAGE_CAPS = ('inbounds', 'outbounds', 'routing')

# the things an account may do to rows, on top of simply opening a page
WS_ACTION_CAPS = (
    'user_add', 'user_edit', 'user_delete', 'user_reset',
    'admin_add', 'admin_edit', 'admin_delete',
)

WS_ALL_CAPS = WS_PAGE_CAPS + WS_ACTION_CAPS

# how the switches are grouped inside the create/edit window
WS_CAP_GROUPS = (
    ('overview', ('dashboard', 'monitoring', 'usage')),
    ('access', ('users', 'admins', 'account')),
    ('network', ('domains', 'proxies', 'tunnel')),
    ('advanced', ('inbounds', 'outbounds', 'routing', 'advkeys')),
    ('system', ('settings', 'actions', 'backup', 'nodes')),
    ('user_actions', ('user_add', 'user_edit', 'user_delete', 'user_reset')),
    ('admin_actions', ('admin_add', 'admin_edit', 'admin_delete')),
)

# the power that follows the "can add sub admin" switch
WS_ADMIN_POWER_CAPS = ('admin_add', 'admin_edit', 'admin_delete')

WS_MODE_CAPS = {
    'super_admin': set(WS_ALL_CAPS),
    'admin': set((
        'dashboard', 'monitoring', 'usage', 'users', 'admins', 'account',
        'domains', 'proxies',
        'user_add', 'user_edit', 'user_delete', 'user_reset',
    )),
    'agent': set((
        'dashboard', 'usage', 'users', 'admins', 'account',
        'user_add', 'user_edit', 'user_delete', 'user_reset',
    )),
    'custom': set(),
}

# which part of the panel an endpoint belongs to; matched by prefix so every
# helper route of a page follows the page itself
WS_ENDPOINT_CAPS = (
    # watashi v12.3.77dev: the sign in view is not a panel page — it is the
    # corner that ends a session. The strict unmapped rule below logged the
    # rejection of exactly that corner, so an admin or an agent clicking
    # "خروج از حساب" bounced back to the dashboard still signed in. Every
    # mode carries 'account', and a signed out visitor is not judged here.
    ('common_bp.LoginView:', 'account'),
    # watashi v12.3.77dev: the v2 admin API is part of the pages themselves —
    # the dashboard pulls its live numbers from server_status, so blocking the
    # api here loaded the page with an access flash and empty widgets. Each
    # mapping mirrors the roles that api class's own login_required already
    # carries: server_status and me serve the dashboard/account, user and
    # users serve the users page, admin_user serves the admins page, log
    # feeds the actions page.
    ('api_admin.AdminServerStatusApi', 'dashboard'),
    ('api_admin.AdminInfoApi', 'account'),
    ('api_admin.UserApi', 'users'),
    ('api_admin.UsersApi', 'users'),
    ('api_admin.AdminUserApi', 'admins'),
    ('api_admin.AdminUsersApi', 'admins'),
    ('api_admin.AdminLogApi', 'actions'),
    ('api_admin.UpdateUserUsageApi', 'users'),
    ('api_admin.AllConfigsApi', 'settings'),
    ('api_panel.', 'dashboard'),
    ('openapi.', 'dashboard'),
    # removing a node is server work, not dashboard work
    ('admin.Dashboard:remove_child', 'nodes'),    ('admin.Dashboard:', 'dashboard'),
    # the SPA shell, its bundles and its page fragments: anybody who may open
    # the dashboard may open the panel; the data behind each page keeps its own
    # capability, so a fragment alone shows no user data.
    ('spa_', 'dashboard'),
    # watashi v12.3.75dev: the users page reads its live online badges from the
    # monitoring heartbeat every 30s, so that one endpoint follows the users
    # capability instead of the whole monitoring page. Without it an agent,
    # who owns the users page, was thrown out of the panel by the badge fetch.
    ('admin.MonitoringAdmin:api_online_status', 'users'),
    ('admin.MonitoringAdmin:', 'monitoring'),
    ('admin.UsageAdmin:', 'usage'),
    ('admin.AccountAdmin:', 'account'),
    ('admin.CommercialInfo:', 'dashboard'),
    ('admin.SettingAdmin:', 'settings'),
    ('admin.QuickSetup:', 'settings'),
    ('admin.CoreAdmin:', 'settings'),  # watashi v12.2.68
    # watashi v12.2.129: the exits page. the 'nodes' capability in this
    # file has meant child panels since long before it, so this page asks
    # for the same capability the cores page asks for.
    ('admin.NodesAdmin:', 'settings'),
    # the advanced mode pages each have their own switch, so an admin level
    # account gets none of them unless the owner grants the key on a custom one
    ('admin.AdvancedModeAdmin:', 'account'),
    ('admin.InboundAdmin:', 'inbounds'),
    ('admin.OutboundAdmin:', 'outbounds'),
    ('admin.RoutingAdmin:', 'routing'),
    ('admin.AdvKeysAdmin:', 'advkeys'),
    # watashi v12.2.130ch: the live proxy dashboard is gone; the config
    # health page below answers the same question and asks the same capability.
    ('admin.ConfigHealthAdmin:', 'proxies'),
    ('admin.ProxyAdmin:', 'proxies'),
    ('admin.Actions:', 'actions'),
    ('admin.Backup:', 'backup'),
    ('admin.TunnelAdmin:', 'tunnel'),
    # watashi v12.2.130aq: the api page is about your own key, so it
    # asks the same capability the account page asks for. Every mode
    # has that one, and an agent builds bots too.
    ('admin.ApiAdmin:', 'account'),
    # watashi v12.3.43dev: the Personalization page only changes how the panel
    # looks for the admin who is signed in, so it asks what the account page asks
    ('admin.PersonalizeAdmin:', 'account'),
    # watashi v12.3.44dev: the designer of the user page only changes the page of
    # the admin's own customers, so it asks what the account page asks too
    ('admin.UserPageAdmin:', 'account'),
    # watashi v12.3.66dev: the bot page changes the panel's own bot connection,
    # so it asks for the settings capability
    ('admin.BotAdmin:', 'settings'),
    ('flask.user.', 'users'),
    ('flask.adminuser.', 'admins'),
    ('flask.domain.', 'domains'),
    ('flask.child.', 'nodes'),
    ('flask.proxydetails.', 'proxies'),
    ('flask.strconfig.', 'settings'),
    ('flask.boolconfig.', 'settings'),
)


def ws_mode_name(account):
    """The mode of an account as a plain string, never raising."""
    mode = getattr(account, 'mode', None)
    name = getattr(mode, 'name', None) or (str(mode) if mode else '')
    return name if name in WS_MODE_CAPS else ''


def ws_read_perms(account):
    """The keys stored on a custom account, cleaned of anything unknown."""
    raw = getattr(account, 'permissions', None)
    if not raw:
        return []
    if isinstance(raw, (list, tuple, set)):
        keys = list(raw)
    else:
        try:
            keys = json.loads(raw)
        except BaseException:
            keys = [part.strip() for part in str(raw).split(',')]
    known = set(WS_ALL_CAPS)
    return [str(key) for key in keys if str(key) in known]


def ws_write_perms(account, keys):
    """Store a granted list on an account. Order follows the catalog."""
    wanted = set(str(key) for key in (keys or []))
    kept = [cap for cap in WS_ALL_CAPS if cap in wanted]
    account.permissions = json.dumps(kept)
    return kept


def ws_granted(account):
    """Everything this account may do right now."""
    mode = ws_mode_name(account)
    if not mode:
        return set()
    if mode == 'custom':
        given = set(ws_read_perms(account))
        # a custom account always keeps its own page, otherwise signing in
        # would lead to a wall
        given.add('account')
        return given
    caps = set(WS_MODE_CAPS[mode])
    if mode != 'super_admin':
        if getattr(account, 'can_add_admin', False):
            caps |= set(WS_ADMIN_POWER_CAPS)
        else:
            caps -= set(WS_ADMIN_POWER_CAPS)
    return caps


def ws_account_can(account, cap):
    if account is None:
        return False
    return cap in ws_granted(account)


def ws_can_advanced(account=None):
    """Whether the account holds at least one page of the advanced mode."""
    if account is None:
        try:
            from flask import g as _g
            account = getattr(_g, 'account', None)
        except BaseException:
            account = None
    if account is None:
        return False
    granted = ws_granted(account)
    return any(cap in granted for cap in WS_ADV_PAGE_CAPS)


def ws_can(cap):
    """The same question for the account of the running request.

    Used by the templates, so the menu only shows what can be opened.
    """
    try:
        from flask import g
        return ws_account_can(getattr(g, 'account', None), cap)
    except BaseException:
        return False


def ws_plain_endpoint(endpoint):
    name = endpoint or ''
    if name.startswith('child_'):
        name = name[len('child_'):]
    return name


def ws_endpoint_cap(endpoint):
    name = ws_plain_endpoint(endpoint)
    for prefix, cap in WS_ENDPOINT_CAPS:
        if name.startswith(prefix):
            return cap
    return None


def ws_is_panel_endpoint(endpoint):
    name = ws_plain_endpoint(endpoint)
    if not name or name.endswith('.static'):
        return False
    return name.startswith('admin.') or name.startswith('flask.')


def ws_endpoint_allowed(account, endpoint):
    """Gate one request. End users and unknown corners are left alone."""
    mode = ws_mode_name(account)
    if not mode:
        return True  # not an admin account, other guards decide
    cap = ws_endpoint_cap(endpoint)
    if cap is None:
        # watashi v12.3.76dev: a panel corner nobody mapped is no longer a
        # free pass. the three fixed modes fall back to their role's default
        # answer (super_admin yes, admin/agent judged by their own caps list
        # carrying the generic 'panel' right), a hand made account gets
        # nothing unmapped. this is the hole that let a stripped or missing
        # decorator open a whole page to an agent.
        if mode == 'super_admin':
            return True
        if mode == 'custom':
            return not ws_is_panel_endpoint(endpoint)
        return False
    return cap in ws_granted(account)
