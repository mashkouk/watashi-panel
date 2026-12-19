# watashi v12.3.40dev: the old project name was taken out of this file (names, paths and links only)
"""Watashi v12.2.129: the nodes page.

A node is an exit this server can send traffic through. WARP is the first one,
and Psiphon, Tor and a plain WireGuard peer for a paid provider are meant to
sit beside it later, which is why nothing here is written as "the warp page".

Everything this page has to know needs root: engine.conf is owned by root with
mode 600 and systemctl is not something the panel user may call. So reading
and writing both go through sudo common/commander.py, which validates its own
input again and lands in other/warp/node.sh, which validates it a third time.
A broken form on this page can never turn into a shell command.

What goes behind a node is a panel decision, not a hardcoded one any more. Up
to this round both routing templates carried a fixed list of about forty five
sites that were forced through WARP with no way to take anything out of it.
The list is grouped now, the groups live in the warp_presets config key, and
the only group that is on by default is the local one, which goes THROUGH the
node on purpose so the real address of this server never touches an Iranian
site and never gets it blocked.
"""
import ipaddress
import json
import os
import re
import subprocess
import threading
import time

from flask import render_template, request
from flask_classful import FlaskView, route
from flask_babel import gettext as _
from flask import current_app as app

from watashipanel.auth import login_required
from watashipanel.database import db
from watashipanel.models import ConfigEnum, Role, hconfig, set_hconfig
from watashipanel.panel.run_commander import commander, Command
from watashipanel.hutils.proxy import custom as wc
from watashipanel.hutils.proxy.wg_node import (
    WS_NODE_PREFIX, ws_conf_from_row, ws_conf_to_row, ws_node_by_name,
    ws_node_rows, ws_validate as wg_validate_row)

# The groups both routing templates know. The names are the contract between
# this file, the templates and the warp_presets key, so they are checked here
# and never taken from the browser as they came.
WS_PRESETS = ('ir', 'google', 'ai', 'streaming', 'social', 'dev', 'tools')

# watashi: the unit whose journal the WARP live log reads.
WS_WARP_UNIT = 'watashi-warp.service'

# watashi v12.3.101dev: the live log must stay cheap. Reading journalctl with
# no time limit walks the whole journal when a unit has no entries; doing that
# every poll while the modal is open starved the cores and dropped users. The
# panel now reads the cores' own log files, asks the commander for a journal
# window of a few minutes (journal access and sudo are root's), caches the
# answer for a few seconds and runs at most one read per target at a time.
WS_LIVE_FILES = (
    ('watashi-xray', 'log/xray_access.log'),
    ('watashi-singbox', 'log/singbox.log'),
)
WS_LIVE_CORE_UNITS = {'xray': 'watashi-xray.service', 'singbox': 'watashi-singbox.service'}
WS_LIVE_BYTES = 262144
WS_LIVE_TTL = 3.0
WS_LIVE_LOCK = threading.Lock()
WS_LIVE_LAST = {}
WS_LIVE_RUNNING = set()


def ws_live_root():
    return os.environ.get('WATASHI_CONFIG_PATH') or '/opt/watashi-manager'


def ws_log_tail(path, max_bytes=WS_LIVE_BYTES):
    try:
        size = os.path.getsize(path)
        if size <= 0:
            return []
        with open(path, 'rb') as fh:
            fh.seek(max(0, size - max_bytes))
            raw = fh.read()
    except OSError:
        return []
    rows = raw.decode('utf-8', 'replace').splitlines()
    if size > max_bytes and rows:
        rows = rows[1:]
    return rows


def ws_unit_journal(unit, lines):
    """The last few minutes of one unit's journal. The commander runs the
    bounded, low-priority journalctl as root; when it cannot be reached the
    same bounded call is tried directly (fast fail when the panel user has no
    journal access, never an unbounded scan). Returns (answered, lines)."""
    from watashipanel.panel.run_commander import ws_commander_cmd
    answered = False
    try:
        done = subprocess.run(
            ws_commander_cmd('journal') + ['--unit', unit, '--lines', str(lines)],
            capture_output=True, text=True, timeout=5)
        out = (done.stdout or '').strip()
        if out:
            data = json.loads(out.splitlines()[-1])
            if isinstance(data, dict) and data.get('ok'):
                answered = True
                return True, str(data.get('log') or '').splitlines()
    except (OSError, subprocess.TimeoutExpired, ValueError):
        pass
    try:
        done = subprocess.run(
            ['nice', '-n', '19', 'journalctl', '-u', unit, '--since=-3min',
             '-n', str(lines), '--no-pager', '-o', 'short-iso'],
            capture_output=True, text=True, timeout=3)
    except (OSError, subprocess.TimeoutExpired):
        return answered, []
    return answered, (done.stdout or '').splitlines()


def ws_live_build(key, build):
    """One read per target, shared for a few seconds: overlapping polls get
    the last answer instead of each starting another read."""
    now = time.monotonic()
    with WS_LIVE_LOCK:
        hit = WS_LIVE_LAST.get(key)
        if hit and now - hit[0] < WS_LIVE_TTL:
            return hit[1]
        if key in WS_LIVE_RUNNING:
            return hit[1] if hit else {'ok': True, 'log': '', 'busy': True}
        WS_LIVE_RUNNING.add(key)
    try:
        payload = build()
    finally:
        with WS_LIVE_LOCK:
            WS_LIVE_RUNNING.discard(key)
    with WS_LIVE_LOCK:
        WS_LIVE_LAST[key] = (time.monotonic(), payload)
    return payload

# watashi v12.3.77dev: the sites inside every group, exposed so the admin can
# untick parts of a group. 'geo' entries are geosite rule-set names (they ride
# MetaCubeX's remote rule-sets and follow that list's updates), 'dom' entries
# are plain domains this repo adds by hand. This dict is the single source: the
# Nodes page reads it to render the per-group pickers and the routing
# templates receive the admin's final pick, so a site added upstream only
# reaches the panel when it lands here (or by hand in the sites box).
WS_PRESET_SITES = {
    'google':    {'geo': ['google'],
                  'dom': []},
    'ai':        {'geo': ['openai'],
                  'dom': ['openai.com', 'ai.com']},
    'streaming': {'geo': ['netflix', 'spotify', 'tiktok', 'bytedance'],
                  'dom': ['lookmovie2.to', '9anime.me', 'livechart.me', 'myanimelist.net', 'tunetank.com', 'kmplayer.com']},
    'social':    {'geo': ['reddit'],
                  'dom': ['snapchat.com', 'clubhouse.com', 'omegle.com', 'behance.net']},
    'dev':       {'geo': ['nvidia', 'unity'],
                  'dom': ['developer.mozilla.org', 'flutter.dev', 'xda-developers.com', 'gamebanana.com', 'sourcemod.net', 'alliedmods.net', 'pagespeed.web.dev', 'alldatasheet.com', 'pixelexperience.org', 'evolution-x.org', 'kenvyra.xyz', 'spark-os.live', 'pixelos.net', 'adbtc.top']},
    'tools':     {'geo': ['speedtest'],
                  'dom': ['ip.gs', 'ipinfo.io', 'freepik.com', 'flaticon.com', 'adobe.com', 'remini.com', 'giglio.com', 'homedepot.com', 'axieinfinity.com']},
}

# watashi v12.3.77dev: what each geosite rule-set actually covers, shown in the
# Nodes page so "Google" is not a black box. These are display strings under
# each geo entry — the routing rule itself stays `geosite:<name>`, so the real
# domain list inside the rule-set follows the upstream dat updates by itself
# and does not depend on anything written here. v2fly names (github.com/
# v2fly/domain-list-community) are the ones both cores ship.
WS_PRESET_COVERS = {
    'google': ['جستجو', 'یوتیوب', 'جمینی (Gemini)', 'Gmail', 'Google Drive', 'Google Play',
               'Google Maps', 'Google Photos', 'Google Cloud', 'Android / Firebase', 'Blogger'],
    'openai': ['ChatGPT', 'API OpenAI', 'Sora', 'Auth OpenAI'],
    'netflix': ['Netflix وب و اپ'],
    'spotify': ['Spotify وب و اپ'],
    'tiktok': ['TikTok وب'],
    'bytedance': ['CapCut', 'سرویس‌های ByteDance'],
    'reddit': ['Reddit وب و اپ'],
    'nvidia': ['NVIDIA (GeForce، درایور، CUDA)'],
    'unity': ['Unity (asset store، مجوزها)'],
    'speedtest': ['Speedtest (Ookla)'],
}

# watashi v12.3.78dev: what each cover chip is worth in the routing. The chips
# under a group used to be display only — the whole rule-set rode as one. A
# cover the admin unticks gets a direct rule placed BEFORE the parent group's
# WARP rule (first match wins), so youtube can stay off while google rides.
# Covers with their own geosite category use it; the rest carry the known
# domains of that service. Covers with no entry here have no split, so their
# chips stay disabled in the modal.
WS_COVER_RULES = {
    'google': {
        'youtube':       {'geo': 'youtube'},
        'gemini':        {'geo': 'google-gemini'},
        'gmail':         {'dom': ['mail.google.com', 'gmail.com', 'googlemail.com']},
        'drive':         {'dom': ['drive.google.com', 'docs.google.com']},
        'play':          {'dom': ['play.google.com']},
        'maps':          {'dom': ['maps.google.com', 'googleusercontent.com']},
        'photos':        {'dom': ['photos.google.com']},
        'cloud':         {'dom': ['cloud.google.com', 'console.cloud.google.com']},
        'android':       {'geo': 'firebase'},
        'blogger':       {'dom': ['blogger.com', 'blogspot.com']},
    },
    'openai': {
        'chatgpt':       {'geo': 'openai'},
        'api':           {'dom': ['api.openai.com']},
        'sora':          {'dom': ['sora.com', 'sora.chatgpt.com']},
        'auth':          {'dom': ['auth.openai.com', 'auth0.com']},
    },
}

# stable ids the UI and the templates both speak (index into WS_PRESET_COVERS)
WS_COVER_IDS = {
    'google':  ['search', 'youtube', 'gemini', 'gmail', 'drive', 'play', 'maps', 'photos', 'cloud', 'android', 'blogger'],
    'openai':  ['chatgpt', 'api', 'sora', 'auth'],
    'netflix': ['app'],
    'spotify': ['app'],
    'tiktok':  ['app'],
    'bytedance': ['capcut', 'services'],
    'reddit':  ['app'],
    'nvidia':  ['app'],
    'unity':   ['app'],
    'speedtest': ['app'],
}

# The engine settings that live in engine.conf. node.sh refuses anything else.
# watashi v12.3.73dev: masque joins — the watashi-masque engine (usque) serves
# the same SOCKS port, so the panel treats it as a fourth working mode.
WS_MODES = ('warp', 'gool', 'cfon', 'masque')
WS_IPVS = ('auto', '4', '6')
WS_COUNTRIES = ('AT', 'AU', 'BE', 'BG', 'CA', 'CH', 'CZ', 'DE', 'DK', 'EE', 'ES', 'FI',
                'FR', 'GB', 'HR', 'HU', 'IE', 'IN', 'IT', 'JP', 'LV', 'NL', 'NO', 'PL',
                'PT', 'RO', 'RS', 'SE', 'SG', 'SK', 'US')
WS_DNS_RE = re.compile(r'^[0-9a-fA-F:.]{3,45}$')
# Measured in round 128 and kept as a rule: an https readiness address never
# lets the socks port open, so only a plain http one is accepted.
WS_TEST_URL_RE = re.compile(r'^http://[A-Za-z0-9._~:/?#@!$&()*+,;=%-]{3,120}$')
# A WARP+ key looks like 4YHZ86Q7-D9xT82P1-62E8P0ZT. Empty clears it.
WS_KEY_RE = re.compile(r'^[A-Za-z0-9]{8}-[A-Za-z0-9]{8}-[A-Za-z0-9]{8}$')
WS_SITE_RE = re.compile(r'^[A-Za-z0-9]([A-Za-z0-9._-]{0,251}[A-Za-z0-9])?$')
WS_SITES_MAX = 300
WS_READ_TIMEOUT = 30
WS_MODE_KEYS = ('MODE', 'COUNTRY', 'IPV', 'SCAN', 'DNS', 'TEST_URL')


def ws_form_token():
    """The token every write on this page carries, the same habit the account
    and the backup pages already keep."""
    try:
        from flask_wtf.csrf import generate_csrf
        return generate_csrf()
    except BaseException:
        return ''


def ws_signed():
    sent = (request.form.get('csrf_token')
            or request.headers.get('X-CSRFToken')
            or request.headers.get('X-CSRF-Token') or '')
    if not sent:
        body = request.get_json(silent=True) or {}
        sent = str(body.get('csrf_token', '') or '')
    if not sent:
        return False
    try:
        from flask_wtf.csrf import validate_csrf
        validate_csrf(sent)
        return True
    except BaseException:
        return False


def ws_presets_now():
    """The groups that are on, cleaned of anything this panel does not know."""
    raw = str(hconfig(ConfigEnum.warp_presets) or '')
    # watashi v12.2.130bo: none is how an empty pick is stored.
    picked = [p.strip() for p in raw.split(',') if p.strip() and p.strip() != 'none']
    return [p for p in WS_PRESETS if p in picked]


def ws_ask(action, key='', value='', background=False):
    """Hand one node action to the commander. Returns (ok, text)."""
    try:
        out = commander(Command.node, run_in_background=background,
                        action=action, key=key, value=value)
        return True, (out or '').strip()[-4000:]
    except subprocess.CalledProcessError as problem:
        raw = problem.output
        text = raw.decode('utf-8', 'replace') if isinstance(raw, bytes) else str(raw or '')
        return False, text.strip()[-4000:] or _('The node refused this change.')
    except Exception as problem:
        app.logger.error(f'the node action {action} failed: {problem}')
        return False, str(problem)[-400:]


def ws_server_ip():
    """The public address of this machine with no node in the way.

    watashi v12.2.129.3: the node script asks cloudflare's trace endpoint for
    this, and on a server whose own traffic is warped that answer is either the
    node address or nothing at all. The panel already knows its own public
    address - QuickSetup writes it on every domain - so the page asks the panel
    instead. hutils caches the answer for ten minutes, so opening this page in a
    loop does not talk to the network in a loop.
    """
    try:
        from watashipanel import hutils
        return str(hutils.network.get_ip_str(4) or '')
    except Exception as problem:
        app.logger.error(f'the server ip could not be read: {problem}')
        return ''


def ws_job_now():
    """The name of the node job running right now, or an empty string.

    watashi v12.2.129.3: every write on this page takes longer than a click
    feels, so an impatient second click - or a second tab, or a refresh in the
    middle - used to start the same work twice. The page guards itself, but the
    page is not the only caller, so the door checks as well. This asks the node
    for its job file only: no network, no systemctl, so it is cheap enough to
    run before every write.
    """
    ok, text = ws_ask('job')
    if not ok:
        # a node that cannot even be asked is not a node that is busy; the
        # write below will fail on its own and say why.
        return ''
    try:
        line = [x for x in text.splitlines() if x.strip().startswith('{')]
        return str((json.loads(line[-1]) if line else {}).get('job', '') or '').strip()
    except Exception as problem:
        app.logger.error(f'the node job file could not be read: {problem}')
        return ''


def ws_state():
    """What the WARP node is doing right now, plus what the panel asked of it.

    Never raises: a server where the engine was never installed still has to
    be able to open this page and read why.
    """
    node = {
        'name': 'warp', 'installed': 'no', 'engine': '', 'state': 'absent',
        'enabled': '', 'warp': '', 'ip': '', 'colo': '', 'loc': '', 'org': '',
        'city': '', 'job': '', 'job_log': '', 'settings': {},
        # watashi v12.2.129.2: carrying says the proxy moved real traffic,
        # server_ip is what this server looks like with no node at all.
        'carrying': '', 'server_ip': '',
    }
    error = ''
    ok, text = ws_ask('show')
    if ok:
        try:
            # the commander prints nothing else, but a stray line from sudo
            # would be enough to break a strict parse, so the object is taken
            # from the last line that looks like one.
            line = [x for x in text.splitlines() if x.strip().startswith('{')]
            node.update(json.loads(line[-1]) if line else {})
        except Exception as problem:
            app.logger.error(f'the node state could not be read: {problem}')
            error = _('The node did not answer in a way this page can read.')
    else:
        error = text or _('The node state could not be read.')

    settings = node.get('settings') or {}
    node['settings'] = {k: str(settings.get(k, '') or '') for k in WS_MODE_KEYS}
    node['panel_mode'] = str(hconfig(ConfigEnum.warp_mode) or 'disable')
    node['on'] = node['panel_mode'] != 'disable'
    node['all'] = node['panel_mode'] == 'all'
    # watashi v12.2.129.2: working used to mean "cloudflare says warp=on". In
    # psiphon mode the traffic leaves through a psiphon server, so cloudflare
    # answers warp=off and a perfectly healthy node was reported as dead. The
    # node tells us whether it is carrying traffic; for the cloudflare modes we
    # still ask for the warp flag, because there it is the whole point.
    carrying = str(node.get('carrying', '')) == 'yes'
    mode = str(node['settings'].get('MODE', '') or 'warp')
    # watashi v12.3.73dev: masque leaves through cloudflare too (warp=on holds),
    # but its engine speaks HTTP/3 — the trace answer is the same shape as warp.
    if mode == 'cfon':
        node['working'] = carrying
    else:
        node['working'] = str(node.get('warp', '')) in ('on', 'plus')
    node['plus'] = str(node.get('warp', '')) == 'plus'
    node['presets'] = ws_presets_now()
    node['sites'] = str(hconfig(ConfigEnum.warp_sites) or '')
    # watashi v12.3.77dev: sites unticked inside the chosen groups. Anything
    # not on this list counts as in — so a group's fresh upstream sites are
    # picked up without the panel knowing them.
    node['excluded'] = [s for s in str(hconfig(ConfigEnum.warp_excluded) or '').split(',') if s.strip()]
    # watashi v12.3.78dev: the covers the admin unticked inside the geosite
    # rule-sets ("google:youtube" shape) — these get a direct rule before the
    # parent's WARP rule in the routing templates.
    node['cover_excluded'] = ws_cover_excluded_now()
    node['has_key'] = bool(str(hconfig(ConfigEnum.warp_plus_code) or '').strip())
    node['busy'] = bool(node.get('job'))
    if not str(node.get('server_ip', '') or '').strip():
        node['server_ip'] = ws_server_ip()
    return node, error


def ws_cover_excluded_now():
    """The stored warp_cover_rules minus anything this build no longer knows —
    the modal renders the ticks straight from this."""
    try:
        stored = str(hconfig(ConfigEnum.warp_cover_rules) or '')
    except BaseException:
        return []
    out = []
    for item in stored.split(','):
        item = item.strip().lower()
        if ':' not in item:
            continue
        grp, _, cov = item.partition(':')
        if grp in WS_COVER_IDS and cov in WS_COVER_IDS[grp] and item not in out:
            out.append(item)
    return out


def ws_clean_sites(text):
    """The hand written domain box. One domain per line, nothing exotic."""
    lines = [l.strip().lower() for l in str(text or '').replace('\r', '').split('\n')]
    lines = [l for l in lines if l]
    if len(lines) > WS_SITES_MAX:
        return None, _('That is more domains than this box takes.')
    for line in lines:
        if not WS_SITE_RE.match(line):
            return None, _('This does not look like a domain: %(n)s', n=line)
    seen = []
    for line in lines:
        if line not in seen:
            seen.append(line)
    return '\n'.join(seen), ''


# watashi v12.3.61dev: the two roles a node keeps. 'exit' is the original one:
# the sites picked on the card go out of the node's address. 'multi' lets the
# admin make configs for the node, each one an address of its own that may send
# every site or only the picked ones through the node.
WS_NODE_ROLES = ('exit', 'multi')
# The protocols a node config is offered in: every protocol the panel serves as
# an inbound itself, minus the tunnel ones (the node itself is the tunnel). The
# transport and the security layer arrive with the config type, so the TLS
# kinds of the advanced mode need nothing extra here.
WS_NODE_CONFIG_PROTOCOLS = tuple(p for p in wc.PROTOCOLS if p not in ('wireguard', 'amnezia'))


def ws_node_settings(row) -> dict:
    """The settings tab of a node, with a working value for every field a row
    saved before this tab existed does not carry."""
    opts = row.opts or {}
    roles = [r for r in (opts.get('roles') or []) if r in WS_NODE_ROLES]
    try:
        mtu = int(opts.get('mtu') or 1420)
    except (TypeError, ValueError):
        mtu = 1420
    try:
        keepalive = int(opts.get('keepalive') or 0)
    except (TypeError, ValueError):
        keepalive = 0
    domain = ''
    try:
        from watashipanel.models.domain import Domain
        owned = Domain.query.filter(Domain.node_owner == row.tag_name.removeprefix(WS_NODE_PREFIX)).first()
        domain = owned.domain if owned else ''
    except Exception:
        pass
    return {'roles': roles or ['exit'], 'dns': str(opts.get('dns') or ''),
            'mtu': mtu, 'keepalive': keepalive, 'node_domain': domain}


def ws_node_config_rows(name: str) -> list:
    """The configs that belong to one node and nothing else."""
    from watashipanel.models.custom_inbound import CustomInbound
    try:
        return [row for row in CustomInbound.all_rows() if str(row.node_name or '') == name]
    except Exception:
        return []


def ws_node_config_types() -> list:
    """The kinds of config the panel builds on its own for the proxies the
    admin turned on. The settings tab offers these kinds, never the addresses
    themselves: a new node config takes only a protocol, a transport and a
    security layer from here, and its address stays the node's own."""
    from watashipanel.models.proxy import Proxy
    seen = {}
    try:
        rows = Proxy.query.filter(Proxy.enable.is_(True)).all()
    except Exception:
        rows = []
    for one in rows:
        proto = str(getattr(one.proto, 'value', one.proto) or '').lower()
        transport = str(getattr(one.transport, 'value', one.transport) or '').lower()
        l3 = str(getattr(one.l3, 'value', one.l3) or '').lower()
        if proto not in WS_NODE_CONFIG_PROTOCOLS:
            continue
        if transport in ('ws',):
            network = 'ws'
        elif transport in ('grpc', 'httpupgrade', 'xhttp'):
            network = transport
        else:
            network = 'tcp'
        if l3 == 'reality':
            security = 'reality'
        elif l3.startswith('tls') or l3 in ('h3_quic', 'http'):
            security = 'tls'
        else:
            security = 'none'
        key = (proto, network, security)
        if key in seen:
            seen[key]['count'] += 1
            continue
        seen[key] = {'proto': proto, 'network': network, 'security': security,
                     'count': 1,
                     'label': '%s · %s · %s' % (proto.upper(), network, security)}
    order = {proto: index for index, proto in enumerate(WS_NODE_CONFIG_PROTOCOLS)}
    return sorted(seen.values(), key=lambda item: (order.get(item['proto'], 99), item['proto'],
                                                   item['network'], item['security']))


def ws_node_domain_set(name: str, domain: str):
    """Make the domain of a node, or clear it when the field is emptied. The
    domain is a panel row with node_owner set, so the Domains page shows it with
    a badge and get_domains() keeps it out of every normal config."""
    from watashipanel.models.domain import Domain, DomainType
    from watashipanel.models import Child
    domain = (domain or '').strip().lower()
    owned = Domain.query.filter(Domain.node_owner == name).all()
    if not domain:
        for row in owned:
            db.session.delete(row)
        return ''
    if len(domain) > 253 or not re.match(r'^(?=.{1,253}$)[a-z0-9](?:[a-z0-9-]{0,61}[a-z0-9])?'
                                         r'(?:\.[a-z0-9](?:[a-z0-9-]{0,61}[a-z0-9])?)*$', domain):
        raise ValueError(_('The domain is not a domain name.'))
    taken = Domain.query.filter(db.func.lower(Domain.domain) == domain).first()
    if taken is not None and str(taken.node_owner or '') != name:
        raise ValueError(_('This domain already belongs to another row.'))
    if not owned:
        child = Child.current()
        row = Domain(domain=domain, mode=DomainType.direct, child_id=child.id if child else 0,
                     node_owner=name, enable=True, sort_order=0, resolve_ip=True)
        db.session.add(row)
    else:
        owned[0].domain = domain
        for extra in owned[1:]:
            db.session.delete(extra)
    return domain


# watashi v12.3.81dev: where a node comes out and who runs it. The panel's own
# geo database answers when it is installed, the ipapi fallback otherwise, and
# the answer is kept on the node for six hours so a page render never waits on
# the network. The browser asks for it after the cards are drawn.
WS_GEO_TTL = 6 * 3600


def ws_node_geo(row) -> dict:
    cached = (row.opts or {}).get('geo') or {}
    try:
        if cached.get('at') and time.time() - float(cached.get('at')) < WS_GEO_TTL:
            return {'loc': str(cached.get('loc') or ''), 'org': str(cached.get('org') or '')}
    except (TypeError, ValueError):
        pass
    address = str(row.address or '').strip()
    loc = org = ''
    try:
        from watashipanel.hutils.network.net import is_ip
        from watashipanel.hutils.network.auto_ip_selector import get_country
        if is_ip(address):
            country = str(get_country(address) or '')
            loc = '' if country in ('', 'unknown') else country.upper()
    except Exception:
        loc = ''
    try:
        from watashipanel.hutils.network.net import get_ip_asn
        org = str(get_ip_asn(address) or '').strip()[:60]
        if org == 'unknown':
            org = ''
    except Exception:
        org = ''
    try:
        row.opts = dict(row.opts or {}, geo={'loc': loc, 'org': org, 'at': time.time()})
        db.session.commit()
    except Exception:
        db.session.rollback()
    return {'loc': loc, 'org': org}


class NodesAdmin(FlaskView):
    """Nodes: the exits this server can send traffic through."""

    # the same door the cores page keeps: a super admin, or a custom admin
    # who was given the system capability.
    decorators = [login_required({Role.super_admin, Role.custom})]

    # watashi v12.3.80dev: the add-node button reads the same 'nodes'
    # capability the page itself is gated by.
    def ws_may_write(self):
        from watashipanel.models.admin_perms import ws_can
        return bool(ws_can('nodes'))

    def index(self):
        node, error = ws_state()
        # watashi v12.3.77dev: the per-group site pickers read the shared site
        # dict; the display names stay here next to the icons they already use.
        nd_names = {'ir': _('Golden sites'), 'google': _('Google'), 'ai': _('AI sites'),
                    'streaming': _('Streaming sites'), 'social': _('Social media'),
                    'dev': _('Dev & tools'), 'tools': _('Tools & startup')}
        nd_notes = {'ir': _('All Iranian sites go out of the tunnel.'),
                    'google': _('Search, blog, photos and other Google services.'),
                    'ai': _('AI service sites. Untick the ones you do not want behind Warp.'),
                    'streaming': _('Streaming sites and music. Untick what you do not need behind Warp.'),
                    'social': _('Reddit, Snapchat, Clubhouse and other social sites.'),
                    'dev': _('Development, gaming, startup and learning sites.'),
                    'tools': _('Design sites, estimates and specialized tools.')}
        nd_icons = {'ir': 'fa-solid fa-star', 'google': 'fab fa-google', 'ai': 'fa-solid fa-robot',
                    'streaming': 'fa-solid fa-film', 'social': 'fa-solid fa-crown',
                    'dev': 'fa-solid fa-code', 'tools': 'fa-solid fa-toolbox'}
        # watashi v12.3.58dev: the WireGuard nodes ride the same page state.
        # watashi v12.3.81dev: each card carries the same small tiles the WARP
        # card has, so the figure comes from the node's cached geo lookup and
        # from the last probe; the page itself never waits on the network.
        nd_wg = self._wg_card_rows()
        return render_template('nodes.html', node=node, node_error=error,
                               ws_may_write=self.ws_may_write(),
                               nd_presets=WS_PRESETS, nd_countries=WS_COUNTRIES,
                               nd_presets_sites=WS_PRESET_SITES, nd_presets_covers=WS_PRESET_COVERS,
                               nd_cover_ids=WS_COVER_IDS, nd_cover_rules=WS_COVER_RULES,
                               nd_names=nd_names, nd_notes=nd_notes, nd_icons=nd_icons,
                               nd_wg_nodes=nd_wg,
                               nd_csrf=ws_form_token())

    def _wg_card_rows(self):
        # watashi v12.3.82dev: the rows the WireGuard card partial draws, both
        # on the first page render and when the list is refreshed live.
        try:
            rows = []
            for row in ws_node_rows():
                geo = (row.opts or {}).get('geo') or {}
                probe = (row.opts or {}).get('wg_probe') or {}
                rows.append(dict(tag_name=row.tag_name, address=row.address, port=row.port,
                                 enable=row.enable, opts=row.opts, settings=row.opts,
                                 core=getattr(row, 'core', '') or '',
                                 loc=str(geo.get('loc') or ''), org=str(geo.get('org') or ''),
                                 probe=dict(probe) if isinstance(probe, dict) else {},
                                 node_settings=ws_node_settings(row)))
            return rows
        except Exception:
            return []

    def _json(self, payload, code=200):
        return app.response_class(json.dumps(payload), mimetype='application/json', status=code)

    def _with_state(self, ok, log, code=200, applied=False):
        node, error = ws_state()
        return self._json({'ok': ok, 'log': log, 'node': node,
                           'error': error, 'needs_apply': applied}, code)

    @route('state')
    def state(self):
        """The same card, for the page to refresh itself without a reload."""
        node, error = ws_state()
        return self._json({'ok': not error, 'node': node, 'error': error})

    # watashi v12.3.58dev: the WireGuard nodes. A node is a wireguard outbound
    # row tagged wg-node-<name>; the routes, the probes and the backup all see
    # it through the same custom-outbound machinery, so nothing new rides the
    # apply. The conf paste is the whole form: everything else is derived.
    @route('wg-nodes', methods=['GET'])
    def wg_nodes(self):
        """Every node as the page's card list carries it, conf included."""
        rows = []
        for row in ws_node_rows():
            item = row.to_dict()
            item['conf'] = ws_conf_from_row(row)
            item['opts'] = item.get('settings') or {}
            item['node_settings'] = ws_node_settings(row)
            item['configs'] = len(ws_node_config_rows(row.tag_name.removeprefix(WS_NODE_PREFIX)))
            rows.append(item)
        cards = render_template('_wg_cards.html', nd_wg_nodes=self._wg_card_rows())
        return self._json({'ok': True, 'rows': rows, 'cards': cards})

    @route('wg-node/geo', methods=['GET'])
    def wg_node_geo(self):
        """Where each node comes out and who runs it, for the two little tiles
        the cards share with the WARP card. The page asks once after drawing
        the cards, so a slow geo answer never holds up the page."""
        rows = []
        for row in ws_node_rows():
            found = ws_node_geo(row)
            rows.append({'name': row.tag_name.removeprefix(WS_NODE_PREFIX),
                         'loc': found['loc'], 'org': found['org']})
        return self._json({'ok': True, 'rows': rows})

    @route('wg-node/save', methods=['POST'])
    def wg_node_save(self):
        """Create a node from a pasted conf, or update the fields of one."""
        if not ws_signed():
            return self._json({'ok': False, 'log': _('This form was not sent by this page.')}, 400)
        data = request.get_json(silent=True) or request.form or {}
        name = str(data.get('name') or '').strip().lower()
        if not re.match(r'^[a-z0-9][a-z0-9_-]{0,31}$', name):
            return self._json({'ok': False, 'log': _('The node name is 1-32 latin letters, digits, - or _ and starts with a letter or a digit.')}, 400)
        tag_name = f'{WS_NODE_PREFIX}{name}'
        existing = None
        for row in ws_node_rows():
            if row.tag_name == tag_name:
                existing = row
                break
        conf_text = str(data.get('conf') or '')
        if existing is None:
            if len(ws_node_rows()) >= 8:
                return self._json({'ok': False, 'log': _('Eight WireGuard nodes are the most this page keeps. Remove one first.')}, 400)
            row, problem = ws_conf_to_row(conf_text, tag_name, str(data.get('remark') or '')[:128])
            if row is None:
                return self._json({'ok': False, 'log': _(problem)}, 400)
            problems = wg_validate_row(row)
            if problems:
                return self._json({'ok': False, 'log': _('The conf was read but something in it is not usable: %(n)s', n=problems[0])}, 400)
            db.session.add(row)
        else:
            row, problem = ws_conf_to_row(conf_text, tag_name, existing.remark)
            if row is None:
                return self._json({'ok': False, 'log': _(problem)}, 400)
            problems = wg_validate_row(row)
            if problems:
                return self._json({'ok': False, 'log': _('The conf was read but something in it is not usable: %(n)s', n=problems[0])}, 400)
            existing.address = row.address
            existing.port = row.port
            existing.network = 'udp'
            # watashi v12.3.61dev: the settings tab lives in the same opts the
            # conf fills; saving a new conf must not wipe the roles, the DNS,
            # the MTU, the keepalive or the domain of the node.
            keep_keys = ('roles', 'dns', 'mtu', 'keepalive', 'node_domain', 'wg_route')
            kept = {k: v for k, v in (existing.opts or {}).items() if k in keep_keys}
            existing.opts = dict(row.opts, **kept)
        try:
            db.session.commit()
        except Exception as problem:
            db.session.rollback()
            app.logger.error(f'the wireguard node {name} could not be saved: {problem}')
            return self._json({'ok': False, 'log': _('The node could not be saved. The log has the reason.')}, 500)
        return self._with_state(True, _('The node %(n)s was saved. Apply the configs to put it to work.', n=name), applied=True)

    @route('wg-node/settings', methods=['POST'])
    def wg_node_settings_save(self):
        """The settings tab: the roles of the node, its tunnel settings and the
        domain its multi-location configs are offered on."""
        if not ws_signed():
            return self._json({'ok': False, 'log': _('This form was not sent by this page.')}, 400)
        data = request.get_json(silent=True) or request.form or {}
        row = ws_node_by_name(str(data.get('name') or ''))
        if row is None:
            return self._json({'ok': False, 'log': _('This node does not exist.')}, 404)
        name = row.tag_name.removeprefix(WS_NODE_PREFIX)
        raw_roles = data.get('roles')
        if isinstance(raw_roles, str):
            raw_roles = [r for r in raw_roles.split(',') if r.strip()]
        roles = [str(r).strip() for r in (raw_roles or [])]
        unknown = [r for r in roles if r not in WS_NODE_ROLES]
        if unknown:
            return self._json({'ok': False, 'log': _('That is not a role this page knows.')}, 400)
        roles = [r for r in WS_NODE_ROLES if r in roles] or ['exit']
        dns_list = []
        raw_dns = data.get('dns')
        if isinstance(raw_dns, str):
            raw_dns = re.split(r'[\s,]+', raw_dns)
        for one in (raw_dns or []):
            one = str(one or '').strip()
            if not one:
                continue
            try:
                ipaddress.ip_address(one)
            except ValueError:
                return self._json({'ok': False, 'log': _('The DNS of a node has to be an IP address.')}, 400)
            if one not in dns_list:
                dns_list.append(one)
        try:
            mtu = int(data.get('mtu') or 1420)
        except (TypeError, ValueError):
            mtu = 0
        if not 576 <= mtu <= 1500:
            return self._json({'ok': False, 'log': _('The MTU is a number from 576 to 1500.')}, 400)
        try:
            keepalive = int(data.get('keepalive') or 0)
        except (TypeError, ValueError):
            keepalive = -1
        if not 0 <= keepalive <= 65535:
            return self._json({'ok': False, 'log': _('The keepalive is a number of seconds, 0 turns it off.')}, 400)
        try:
            domain = ws_node_domain_set(name, str(data.get('node_domain') or ''))
        except ValueError as problem:
            return self._json({'ok': False, 'log': str(problem)}, 400)
        row.opts = dict(row.opts or {}, roles=roles, dns=','.join(dns_list), mtu=mtu,
                        keepalive=keepalive, node_domain=domain)
        try:
            db.session.commit()
        except Exception as problem:
            db.session.rollback()
            app.logger.error(f'the settings of the node {name} could not be saved: {problem}')
            return self._json({'ok': False, 'log': _('The node could not be saved. The log has the reason.')}, 500)
        return self._json({'ok': True, 'settings': ws_node_settings(row), 'needs_apply': True,
                           'log': _('The settings of the node %(n)s were saved. Apply the configs to put them to work.', n=name)})

    @route('wg-node/configs', methods=['GET'])
    def wg_node_configs(self):
        """The configs made for one node, for the multi-location tab."""
        row = ws_node_by_name(str(request.args.get('name') or ''))
        if row is None:
            return self._json({'ok': False, 'log': _('This node does not exist.')}, 404)
        name = row.tag_name.removeprefix(WS_NODE_PREFIX)
        rows = []
        for one in ws_node_config_rows(name):
            item = one.to_dict()
            item['sites'] = [str(s) for s in (one.opts.get('sites') or [])]
            rows.append(item)
        return self._json({'ok': True, 'rows': rows, 'settings': ws_node_settings(row)})

    @route('wg-node/types', methods=['GET'])
    def wg_node_types(self):
        """The kinds of config the panel builds by itself for the proxies on."""
        return self._json({'ok': True, 'rows': ws_node_config_types()})

    @route('wg-node/config/save', methods=['POST'])
    def wg_node_config_save(self):
        """Make or change one multi-location config of a node. The row is a
        normal hand built inbound, tagged with the node name, so the cores, the
        links and the backup already know it; the Inbounds page leaves it be."""
        if not ws_signed():
            return self._json({'ok': False, 'log': _('This form was not sent by this page.')}, 400)
        from watashipanel.models.custom_inbound import CustomInbound
        data = request.get_json(silent=True) or request.form or {}
        row = ws_node_by_name(str(data.get('name') or ''))
        if row is None:
            return self._json({'ok': False, 'log': _('This node does not exist.')}, 404)
        name = row.tag_name.removeprefix(WS_NODE_PREFIX)
        settings = ws_node_settings(row)
        if 'multi' not in settings['roles']:
            return self._json({'ok': False, 'log': _('This node is not a multi-location node. Turn that role on in its settings first.')}, 400)
        try:
            config_id = int(data.get('id') or 0)
        except (TypeError, ValueError):
            config_id = 0
        existing = None
        for one in ws_node_config_rows(name):
            if one.id == config_id:
                existing = one
                break
        if config_id and existing is None:
            return self._json({'ok': False, 'log': _('This config does not belong to this node.')}, 404)
        protocol = str(data.get('protocol') or 'vless').strip().lower()
        if protocol not in WS_NODE_CONFIG_PROTOCOLS:
            return self._json({'ok': False, 'log': _('Pick a protocol from the list.')}, 400)
        network = str(data.get('network') or 'tcp').strip().lower()
        security = str(data.get('security') or 'none').strip().lower()
        if network not in wc.NETWORKS or security not in wc.SECURITIES:
            return self._json({'ok': False, 'log': _('Pick a type from the list.')}, 400)
        try:
            port = int(data.get('port') or 0)
        except (TypeError, ValueError):
            port = 0
        remark = str(data.get('remark') or '').strip()
        if not remark:
            remark = f'{name}'
        raw_sites = data.get('sites')
        if isinstance(raw_sites, str):
            raw_sites = [s for s in re.split(r'[\s,]+', raw_sites) if s.strip()]
        sites = [str(s).strip().lower() for s in (raw_sites or []) if str(s).strip()]
        body = {
            'id': existing.id if existing else None,
            'enable': bool(data.get('enable', True)),
            'remark': remark, 'protocol': protocol, 'port': port,
            'network': network, 'security': security,
            'settings': {'outbound': row.tag, 'sites': sites, 'sub': True,
                         'sniffing': True, 'address': settings['node_domain'] or ''},
        }
        clean, errors = wc.ws_clean(body, existing.id if existing else None, check_live=True)
        if errors:
            return self._json({'ok': False, 'log': _('The config was not saved: %(n)s', n=errors[0])}, 400)
        if existing is None:
            one = CustomInbound.from_dict(clean, keep_id=False)
        else:
            one = existing
            one.enable = bool(clean['enable'])
            one.remark = clean['remark']
            one.protocol = clean['protocol']
            one.port = clean['port']
            one.listen = clean['listen']
            one.network = clean['network']
            one.security = clean['security']
            one.opts = clean['settings']
        one.node_name = name
        db.session.add(one)
        try:
            db.session.commit()
        except Exception as problem:
            db.session.rollback()
            app.logger.error(f'the config of the node {name} could not be saved: {problem}')
            return self._json({'ok': False, 'log': _('The config could not be saved. The log has the reason.')}, 500)
        return self._json({'ok': True, 'id': one.id, 'port': int(one.port or 0), 'needs_apply': True,
                           'log': _('The config of the node %(n)s was saved. Apply the configs to put it to work.', n=name)})

    @route('wg-node/config/delete', methods=['POST'])
    def wg_node_config_delete(self):
        """Remove one config of a node. The node itself and its other configs
        stay as they are."""
        if not ws_signed():
            return self._json({'ok': False, 'log': _('This form was not sent by this page.')}, 400)
        data = request.get_json(silent=True) or request.form or {}
        row = ws_node_by_name(str(data.get('name') or ''))
        if row is None:
            return self._json({'ok': False, 'log': _('This node does not exist.')}, 404)
        name = row.tag_name.removeprefix(WS_NODE_PREFIX)
        try:
            config_id = int(data.get('id') or 0)
        except (TypeError, ValueError):
            config_id = 0
        victim = None
        for one in ws_node_config_rows(name):
            if one.id == config_id:
                victim = one
                break
        if victim is None:
            return self._json({'ok': False, 'log': _('This config does not belong to this node.')}, 404)
        db.session.delete(victim)
        db.session.commit()
        return self._json({'ok': True, 'needs_apply': True,
                           'log': _('The config was removed. Apply the configs to let the cores forget it.')})

    @route('wg-node/toggle', methods=['POST'])
    def wg_node_toggle(self):
        """Switch one node on or off. Off keeps the conf so the node comes
        back with everything it had."""
        if not ws_signed():
            return self._json({'ok': False, 'log': _('This form was not sent by this page.')}, 400)
        data = request.get_json(silent=True) or request.form or {}
        row = ws_node_by_name(str(data.get('name') or ''))
        if row is None:
            return self._json({'ok': False, 'log': _('This node does not exist.')}, 404)
        row.enable = not row.enable
        db.session.commit()
        word = _('on') if row.enable else _('off')
        return self._with_state(True, _('The node %(n)s was switched %(w)s.', n=row.tag_name.removeprefix(WS_NODE_PREFIX), w=word), applied=True)

    @route('wg-node/delete', methods=['POST'])
    def wg_node_delete(self):
        """Remove the node. The inbounds that used it fall back to their
        validation error, which the Inbounds page shows at once."""
        if not ws_signed():
            return self._json({'ok': False, 'log': _('This form was not sent by this page.')}, 400)
        data = request.get_json(silent=True) or request.form or {}
        row = ws_node_by_name(str(data.get('name') or ''))
        if row is None:
            return self._json({'ok': False, 'log': _('This node does not exist.')}, 404)
        name = row.tag_name.removeprefix(WS_NODE_PREFIX)
        # watashi v12.3.61dev: the configs and the domain of the node are its
        # own; leaving them behind would list orphans on the other pages.
        from watashipanel.models.custom_inbound import CustomInbound
        from watashipanel.models.domain import Domain
        for one in ws_node_config_rows(name):
            db.session.delete(one)
        for owned in Domain.query.filter(Domain.node_owner == name).all():
            db.session.delete(owned)
        db.session.delete(row)
        db.session.commit()
        return self._with_state(True, _('The node %(n)s was removed. Apply the configs to let the cores forget it.', n=name), applied=True)

    @route('wg-node/test', methods=['POST'])
    def wg_node_test(self):
        """The same live probe the Outbounds page runs: a real handshake plus
        an http fetch through the tunnel, with the real core of the row."""
        if not ws_signed():
            return self._json({'ok': False, 'log': _('This form was not sent by this page.')}, 400)
        data = request.get_json(silent=True) or request.form or {}
        row = ws_node_by_name(str(data.get('name') or ''))
        if row is None:
            return self._json({'ok': False, 'log': _('This node does not exist.')}, 404)
        from watashipanel.panel.run_commander import ws_test_connect
        from watashipanel.hutils.proxy.custom_outbound import ws_probe_pair
        core, built = ws_probe_pair(row)
        result = ws_test_connect(core, built)
        ok = bool(result.get('ok'))
        log = str(result.get('log') or '')
        if ok and result.get('exit_ip'):
            return self._json({'ok': True, 'log': _(
                'The node answered: exit %(ip)s, %(ms)s ms.',
                ip=result.get('exit_ip'), ms=result.get('latency_ms'))})
        return self._json({'ok': ok, 'log': log or (_('The node answered.') if ok else _('The node did not answer.'))})

    @route('wg-node/speed', methods=['POST'])
    def wg_node_speed(self):
        """Ping and download through the tunnel of one WireGuard node: the
        commander runs the node's own core for a few seconds with a local
        socks listener, asks ipify through it for the connect time and pulls
        a real body from the cloudflare speed endpoint for the rate."""
        if not ws_signed():
            return self._json({'ok': False, 'log': _('This form was not sent by this page.')}, 400)
        data = request.get_json(silent=True) or request.form or {}
        row = ws_node_by_name(str(data.get('name') or ''))
        if row is None:
            return self._json({'ok': False, 'log': _('This node does not exist.')}, 404)
        from watashipanel.panel.run_commander import ws_test_connect
        from watashipanel.hutils.proxy.custom_outbound import ws_probe_pair
        core, built = ws_probe_pair(row)
        result = ws_test_connect(core, built, timeout=75, speed=True)
        # watashi v12.3.81dev: the card borrows the WARP card's look, so a node
        # that stops answering has to keep saying so after a reload; the last
        # probe rides on the node.
        try:
            row.opts = dict(row.opts or {}, wg_probe={'ok': bool(result.get('ok')), 'at': time.time()})
            db.session.commit()
        except Exception:
            db.session.rollback()
        if not result.get('ok'):
            return self._json({'ok': False, 'log': str(result.get('log') or '') or _(
                'The speed test got no answer through this node. Is the node on?')})
        if result.get('mbps') is None:
            return self._json({'ok': True, 'ping_ms': result.get('latency_ms'), 'mbps': None,
                               'exit_ip': result.get('exit_ip'), 'log': _(
                                   'Ping %(ms)s ms through this node; the download rate could not be read.',
                                   ms=result.get('latency_ms'))})
        return self._json({'ok': True, 'ping_ms': result.get('latency_ms'), 'mbps': result.get('mbps'),
                           'exit_ip': result.get('exit_ip'), 'log': _(
                               'Ping %(ms)s ms, download %(mb)s Mbit/s through this node.',
                               ms=result.get('latency_ms'), mb=result.get('mbps'))})

    @route('warp-speed', methods=['POST'])
    def warp_speed(self):
        """Ping and download through the running WARP engine: its own socks
        listener on 127.0.0.1 is the whole tunnel, so two curl runs through
        it give the same two numbers the WireGuard speed test reports."""
        if not ws_signed():
            return self._json({'ok': False, 'log': _('This form was not sent by this page.')}, 400)
        from watashipanel.hutils.ws_health import ws_socks_speed, ws_warp_port
        port = ws_warp_port()
        if port is None:
            return self._json({'ok': False, 'log': _(
                'The speed test got no answer through WARP. Is it on?')})
        result = ws_socks_speed(port)
        if not result.get('ok'):
            return self._json({'ok': False, 'log': str(result.get('log') or '') or _(
                'The speed test got no answer through WARP. Is it on?')})
        if result.get('mbps') is None:
            return self._json({'ok': True, 'ping_ms': result.get('latency_ms'), 'mbps': None,
                               'exit_ip': result.get('exit_ip'), 'log': _(
                                   'Ping %(ms)s ms through WARP; the download rate could not be read.',
                                   ms=result.get('latency_ms'))})
        return self._json({'ok': True, 'ping_ms': result.get('latency_ms'), 'mbps': result.get('mbps'),
                           'exit_ip': result.get('exit_ip'), 'log': _(
                               'Ping %(ms)s ms, download %(mb)s Mbit/s through WARP.',
                               ms=result.get('latency_ms'), mb=result.get('mbps'))})

    @route('warp-log', methods=['GET'])
    def warp_log(self):
        """The last lines of the WARP engine's journal. The live log modal
        polls this while it is open; the read is bounded to a few minutes,
        runs at low priority and is cached so polls do not load the server."""
        raw = str(request.args.get('lines') or '')
        lines = int(raw) if raw.isdigit() else 120
        lines = max(20, min(lines, 400))

        def build():
            _, rows = ws_unit_journal(WS_WARP_UNIT, lines)
            return {'ok': True, 'log': '\n'.join(rows[-lines:])[-12000:]}
        return self._json(ws_live_build('warp:%d' % lines, build))

    @route('wg-node/log', methods=['GET'])
    def wg_node_log(self):
        """The live connection log of this node. A WireGuard node has no
        service of its own: xray and sing-box hold the wireguard
        outbound/endpoint and write its connections to their access log file
        (when access logging is on) and, at a verbose level, to their journal.
        The files are read directly; the journal is only asked the bounded
        last few minutes. Lines that mention this node are shown when there
        are any; otherwise the newest core lines and a hint are returned."""
        name = str(request.args.get('name') or '').strip()
        row = ws_node_by_name(name) if name else None
        if row is None:
            return self._json({'ok': False, 'log': _('This node does not exist.')}, 404)
        raw = str(request.args.get('lines') or '')
        lines = int(raw) if raw.isdigit() else 160
        lines = max(20, min(lines, 400))

        def build():
            tags = [row.tag_name, 'custom-out-' + row.tag_name,
                    row.tag_name.removeprefix(WS_NODE_PREFIX)]
            if row.address:
                tags.append(str(row.address))
            tags = [t for t in tags if t]
            core = str(hconfig(ConfigEnum.core_type) or 'xray').lower()
            unit = WS_LIVE_CORE_UNITS.get(core, WS_LIVE_CORE_UNITS['xray'])
            root = ws_live_root()
            sources = []
            for unit_name, rel in WS_LIVE_FILES:
                rows = ws_log_tail(os.path.join(root, rel))
                if rows:
                    sources.append((unit_name, rows))

            def scan(pairs):
                hits, rest = [], []
                for _, rows in pairs:
                    got = [line for line in rows if any(tag in line for tag in tags)]
                    if got:
                        hits.extend(got)
                    elif not rest:
                        rest = rows
                return hits, rest

            matched, fallback = scan(sources)
            if not matched:
                _, jrows = ws_unit_journal(unit, lines)
                if jrows:
                    sources.append((unit, jrows))
                    matched, fallback = scan(sources)
            hint = ''
            if not sources:
                hint = 'logging_off'
            elif not matched:
                hint = 'no_match'
            return {'ok': True, 'log': '\n'.join((matched or fallback)[-lines:])[-12000:],
                    'match': bool(matched), 'hint': hint}
        return self._json(ws_live_build('wg:' + row.tag_name + ':%d' % lines, build))

    @route('wg-node/routing', methods=['POST'])
    def wg_node_routing(self):
        """What goes through one WireGuard node. The pick is kept on the node
        (settings.wg_route) and written into the routing table as real rules
        whose target is the node's own outbound tag, so the Routing page and
        the cores see the same thing the card promises."""
        from watashipanel.models.routing_rule import RoutingRule
        if not ws_signed():
            return self._json({'ok': False, 'log': _('This form was not sent by this page.')}, 400)
        data = request.get_json(silent=True) or request.form or {}
        row = ws_node_by_name(str(data.get('name') or ''))
        if row is None:
            return self._json({'ok': False, 'log': _('This node does not exist.')}, 404)
        mode = str(data.get('mode', '')).strip()
        if mode not in ('custom', 'all'):
            return self._json({'ok': False, 'log': _('That is not a routing mode this page knows.')}, 400)
        raw = data.get('presets')
        if isinstance(raw, str):
            raw = [p for p in raw.split(',') if p.strip()]
        picked = [str(p).strip() for p in (raw or [])]
        unknown = [p for p in picked if p not in WS_PRESETS]
        if unknown:
            return self._json({'ok': False, 'log': _('This group does not exist: %(n)s', n=unknown[0])}, 400)
        raw_out = data.get('excluded')
        if isinstance(raw_out, str):
            raw_out = [s for s in raw_out.split(',') if s.strip()]
        excluded = set(str(s).strip().lower() for s in (raw_out or []))
        sites, problem = ws_clean_sites(data.get('sites', ''))
        if problem:
            return self._json({'ok': False, 'log': problem}, 400)
        keep = [p for p in WS_PRESETS if p in picked]
        # the coverage an admin unticked inside a rule-set rides along with the
        # sheet, exactly as it does on the WARP card; unknown ids are dropped.
        raw_cov = data.get('cover_excluded')
        if isinstance(raw_cov, str):
            raw_cov = [s for s in raw_cov.split(',') if s.strip()]
        cov = [str(s).strip().lower() for s in (raw_cov or [])]
        cov_clean = []
        for item in cov:
            grp, sep, cid = item.partition(':')
            if sep and grp in keep and grp in WS_COVER_IDS and cid in WS_COVER_IDS[grp] and item not in cov_clean:
                cov_clean.append(item)
        name = row.tag_name.removeprefix(WS_NODE_PREFIX)
        target = row.tag
        db.session.query(RoutingRule).filter(RoutingRule.remark.like(f'wg:{name}:%')).delete(synchronize_session=False)
        last = db.session.query(RoutingRule).order_by(RoutingRule.order.desc()).first()
        order = (last.order if last else 0) + 10
        made = 0
        if mode == 'all':
            db.session.add(RoutingRule(child_id=row.child_id, enable=True, remark=f'wg:{name}:all',
                                       order=order, core='both', target=target))
            made = 1
        else:
            for key in keep:
                spec = WS_PRESET_SITES.get(key, {})
                lines = ['geosite:' + geo for geo in spec.get('geo', []) if geo not in excluded]
                lines += [dom for dom in spec.get('dom', []) if dom not in excluded]
                if not lines:
                    continue
                db.session.add(RoutingRule(child_id=row.child_id, enable=True, remark=f'wg:{name}:{key}',
                                           order=order, core='both', target=target,
                                           domains='\n'.join(lines)))
                order += 10
                made += 1
            if sites:
                db.session.add(RoutingRule(child_id=row.child_id, enable=True, remark=f'wg:{name}:manual',
                                           order=order, core='both', target=target, domains=sites))
                made += 1
        row.opts = dict(row.opts or {}, wg_route={'mode': mode, 'presets': keep,
                                                  'excluded': sorted(excluded), 'sites': sites,
                                                  'cover_excluded': cov_clean})
        db.session.commit()
        node, error = ws_state()
        return self._json({'ok': True, 'node': node, 'error': error, 'needs_apply': True,
                           'settings': row.opts, 'log': _(
                               'The routing of this node was saved: %(n)s rule(s) now hand their traffic to it.', n=made)})


    @route('change', methods=['POST'])
    def change(self):
        """Every write this page can do, one door."""
        if not ws_signed():
            return self._json({'ok': False, 'log': _('This form was not sent by this page.')}, 400)
        data = request.get_json(silent=True) or request.form or {}
        action = str(data.get('action', '')).strip()

        # watashi v12.2.129.3: one job at a time. 409 is the honest code here -
        # the request is fine, the node is simply not free - and the page shows
        # the log line of the job that is still running instead of starting a
        # second one on top of it.
        if action in ('on', 'off', 'change-ip', 'routing', 'engine'):
            # the state is deliberately not read here: ws_state talks to the
            # network and a refusal has to come back at once. The page keeps
            # polling anyway, so nothing is lost.
            if ws_job_now():
                return self._json({'ok': False, 'log': _(
                    'This node is still working on the last thing you asked. Wait for it to finish.')}, 409)

        if action in ('on', 'off'):
            # The database decides what the routing templates do, the unit
            # decides whether the tunnel exists. Writing only one of the two
            # is how a panel ends up claiming WARP is on while every rule
            # points somewhere else, so both move together.
            if action == 'on':
                mode = str(hconfig(ConfigEnum.warp_mode) or '')
                set_hconfig(ConfigEnum.warp_mode, mode if mode in ('all',) else 'custom')
            else:
                set_hconfig(ConfigEnum.warp_mode, 'disable')
            ok, log = ws_ask(action, background=True)
            return self._with_state(ok, log, 200 if ok else 400, applied=True)

        if action == 'change-ip':
            ok, log = ws_ask('change-ip', background=True)
            return self._with_state(ok, log, 200 if ok else 400)

        if action == 'routing':
            mode = str(data.get('mode', '')).strip()
            if mode not in ('custom', 'all'):
                return self._json({'ok': False, 'log': _('That is not a routing mode this page knows.')}, 400)
            raw = data.get('presets')
            if isinstance(raw, str):
                raw = [p for p in raw.split(',') if p.strip()]
            picked = [str(p).strip() for p in (raw or [])]
            unknown = [p for p in picked if p not in WS_PRESETS]
            if unknown:
                return self._json({'ok': False, 'log': _('This group does not exist: %(n)s', n=unknown[0])}, 400)
            sites, problem = ws_clean_sites(data.get('sites', ''))
            if problem:
                return self._json({'ok': False, 'log': problem}, 400)
            keep = [p for p in WS_PRESETS if p in picked]
            # watashi v12.2.130bo: an empty pick is written as the word none.
            # Stored as a bare empty string it reads as "nothing was ever set"
            # and the routing templates fall back to the local sites group, so
            # unticking the last group used to switch it straight back on.
            set_hconfig(ConfigEnum.warp_presets, ','.join(keep) if keep else 'none')
            set_hconfig(ConfigEnum.warp_sites, sites)
            # watashi v12.3.77dev: the unticked sites inside the chosen groups.
            # Only domains this panel actually knows can be excluded; a hand
            # written site goes through the sites box, not here.
            raw_out = data.get('excluded')
            if isinstance(raw_out, str):
                raw_out = [s for s in raw_out.split(',') if s.strip()]
            out = [str(s).strip().lower() for s in (raw_out or [])]
            known = set()
            for p in keep:
                known.update(WS_PRESET_SITES.get(p, {}).get('geo', []))
                known.update(WS_PRESET_SITES.get(p, {}).get('dom', []))
            out = [s for s in out if s in known]
            set_hconfig(ConfigEnum.warp_excluded, ','.join(sorted(set(out))))
            # watashi v12.3.78dev: covers unticked inside the geosite rule-sets.
            # Only ids this build knows are kept; a cover of a group that left
            # the pick is dropped with it.
            raw_cov = data.get('cover_excluded')
            if isinstance(raw_cov, str):
                raw_cov = [s for s in raw_cov.split(',') if s.strip()]
            cov = [str(s).strip().lower() for s in (raw_cov or [])]
            cov_clean = []
            for item in cov:
                grp, sep, cid = item.partition(':')
                if sep and grp in keep and grp in WS_COVER_IDS and cid in WS_COVER_IDS[grp] and item not in cov_clean:
                    cov_clean.append(item)
            set_hconfig(ConfigEnum.warp_cover_rules, ','.join(sorted(set(cov_clean))))
            # a node that is off stays off: the routing mode only picks
            # between "the chosen groups" and "everything".
            if str(hconfig(ConfigEnum.warp_mode) or 'disable') != 'disable':
                set_hconfig(ConfigEnum.warp_mode, mode)
            return self._with_state(True, _('The routing of this node was saved.'), applied=True)

        if action == 'engine':
            changes = data.get('settings') or {}
            if not isinstance(changes, dict):
                return self._json({'ok': False, 'log': _('This form was not sent by this page.')}, 400)
            wanted = {}
            for key in WS_MODE_KEYS:
                if key not in changes:
                    continue
                value = str(changes.get(key, '') or '').strip()
                if key == 'MODE' and value not in WS_MODES:
                    return self._json({'ok': False, 'log': _('That is not a mode the engine has.')}, 400)
                if key == 'IPV' and value not in WS_IPVS:
                    return self._json({'ok': False, 'log': _('That is not an IP version the engine has.')}, 400)
                if key == 'SCAN' and value not in ('0', '1'):
                    return self._json({'ok': False, 'log': _('The endpoint scan is either on or off.')}, 400)
                if key == 'COUNTRY' and value not in WS_COUNTRIES:
                    return self._json({'ok': False, 'log': _('The engine cannot use that country.')}, 400)
                if key == 'DNS' and not WS_DNS_RE.match(value):
                    return self._json({'ok': False, 'log': _('The DNS of a node has to be an IP address.')}, 400)
                if key == 'TEST_URL' and not WS_TEST_URL_RE.match(value):
                    return self._json(
                        {'ok': False,
                         'log': _('The readiness address has to be a plain http address, for example http://1.1.1.1')}, 400)
                wanted[key] = value
            key_code = data.get('plus_code', None)
            if key_code is not None:
                code = str(key_code or '').strip()
                if code and not WS_KEY_RE.match(code):
                    return self._json({'ok': False, 'log': _('That does not look like a WARP+ key.')}, 400)
                set_hconfig(ConfigEnum.warp_plus_code, code)
            log = []
            for key, value in wanted.items():
                ok, text = ws_ask('set', key=key, value=value)
                log.append(text or f'{key}={value}')
                if not ok:
                    return self._with_state(False, '\n'.join(log), 400)
            # engine.args is built by run.sh, so a saved setting only becomes
            # real when the node is brought up again. Doing it here is the
            # difference between a settings window that works and one that
            # quietly lies.
            restarted = False
            if (wanted or key_code is not None) and str(hconfig(ConfigEnum.warp_mode) or 'disable') != 'disable':
                ok, text = ws_ask('on', background=True)
                restarted = ok
                if text:
                    log.append(text)
            if not log:
                log.append(_('Nothing was changed.'))
            if restarted:
                log.append(_('The node is coming up again with the new settings.'))
            return self._with_state(True, '\n'.join(log))

        return self._json({'ok': False, 'log': _('That is not something this page can do.')}, 400)
