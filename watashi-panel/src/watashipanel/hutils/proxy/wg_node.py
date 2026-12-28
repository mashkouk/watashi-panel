# watashi v12.3.58dev: the WireGuard node (the Nodes page's second node).
"""Turns a pasted WireGuard conf (the file an Android/iOS/Windows client or a
provider hands out) into the dict a CustomOutbound wireguard row carries, the
same shape the Outbounds page's builder writes by hand. The node itself is not
a new table: it is a CustomOutbound row whose tag_name starts with 'wg-node-',
so the render, the probe and the backup all treat it like any other outbound
and nothing new has to ride the apply."""

import base64
import re

from watashipanel.database import db
from watashipanel.models.custom_outbound import CustomOutbound

WS_NODE_PREFIX = 'wg-node-'

# the keys of a WireGuard conf we understand; everything else is kept as a
# warning so a missing DNS or a strange section never kills the node silently
_WS_KNOWN = {'privatekey', 'address', 'dns', 'publickey', 'presharedkey',
             'endpoint', 'allowedips', 'keepalive', 'mtu', 'listenport',
             'table', 'saveconfig', 'postup', 'postdown', 'preup', 'predown'}

_WS_KEY_RE = re.compile(r'^([A-Za-z][A-Za-z0-9_]*)\s*=\s*(.*)$')
_WS_BASE64_RE = re.compile(r'^[A-Za-z0-9+/]{42}[A-Za-z0-9+/]{1,2}=$')


def ws_parse_conf(text: str) -> tuple[dict | None, list[str]]:
    """A pasted WireGuard conf -> the fields the node form needs.

    Returns (parsed, warnings). parsed is None when the text is not a WireGuard
    conf at all. The parser never raises: a broken conf comes back as None plus
    the first problem, which the form shows as a translated message.
    """
    text = str(text or '').replace('\r', '')
    lines = text.split('\n')
    parsed: dict = {}
    unknown: list[str] = []
    in_peer = False
    seen_interface = False
    for raw_line in lines:
        line = raw_line.strip()
        if not line or line.startswith('#') or line.startswith(';'):
            continue
        if line.lower() == '[interface]':
            in_peer = False
            seen_interface = True
            continue
        if line.lower() == '[peer]':
            in_peer = True
            continue
        match = _WS_KEY_RE.match(line)
        if not match:
            return None, []
        key, value = match.group(1).lower(), match.group(2).strip()
        if key not in _WS_KNOWN:
            unknown.append(key)
            continue
        if key == 'privatekey':
            parsed['private_key'] = value
        elif key == 'address':
            parsed['address'] = value
        elif key == 'dns':
            parsed['dns'] = value
        elif key == 'mtu':
            parsed['mtu'] = value
        elif key == 'listenport':
            parsed['listen_port'] = value
        elif in_peer:
            if key == 'publickey':
                parsed['peer_public_key'] = value
            elif key == 'presharedkey':
                parsed['pre_shared_key'] = value
            elif key == 'endpoint':
                parsed['endpoint'] = value
            elif key == 'allowedips':
                parsed['allowed_ips'] = value
            elif key == 'keepalive':
                parsed['persistent_keepalive'] = value
        elif key in ('mtu', 'listenport', 'dns', 'address'):
            pass  # already handled above
        else:
            unknown.append(key)
    if not seen_interface:
        return None, []
    if not parsed.get('private_key'):
        return None, []
    # the endpoint is the one field the node cannot live without
    if not parsed.get('endpoint'):
        return None, []
    parsed['warnings'] = ', '.join(sorted(set(unknown)))
    return parsed, []


def _endpoint(parsed: dict) -> tuple[str, int]:
    endpoint = str(parsed.get('endpoint') or '')
    if endpoint.startswith('['):
        host, _, rest = endpoint.partition(']:')
        return host.lstrip('['), int(rest or 0)
    host, _, rest = endpoint.rpartition(':')
    return host, int(rest or 0)


def ws_conf_to_row(text: str, tag_name: str, remark: str = '') -> tuple[CustomOutbound | None, str]:
    """A parsed conf -> a CustomOutbound wireguard row. The second value is the
    empty string on success or the translated message key on failure."""
    parsed, _warnings = ws_parse_conf(text)
    if parsed is None:
        return None, 'This text is not a usable WireGuard conf (the [Interface] section with a PrivateKey and a Peer with an Endpoint is needed).'
    host, port = _endpoint(parsed)
    if not host or not (0 < port < 65536):
        return None, 'The Endpoint of the conf is not a host:port pair.'
    address = parsed.get('address') or ''
    if not address:
        return None, 'The conf has no Address in its [Interface] section.'
    allowed = [v.strip() for v in str(parsed.get('allowed_ips') or '0.0.0.0/0, ::/0').split(',') if v.strip()]
    row = CustomOutbound()
    row.tag_name = tag_name
    row.remark = remark or 'WireGuard node'
    row.protocol = 'wireguard'
    row.address = host
    row.port = port
    row.network = 'udp'
    row.security = 'none'
    row.opts = {
        'secret_key': parsed['private_key'],
        'peer_pub': parsed.get('peer_public_key', ''),
        'pre_shared_key': parsed.get('pre_shared_key', ''),
        'local_ips': [v.strip() for v in address.split(',') if v.strip()],
        'allowed_ips': allowed,
        'keepalive': int(parsed.get('persistent_keepalive') or 0),
        'dns': parsed.get('dns', ''),
        'mtu': int(parsed.get('mtu') or 1420),
    }
    return row, ''


def ws_conf_from_row(row: CustomOutbound) -> str:
    """The CustomOutbound wireguard row back into a conf file text, for the
    edit form of the node."""
    o = row.opts
    lines = [
        '[Interface]',
        f'PrivateKey = {o.get("secret_key", "")}',
        f'Address = {", ".join(o.get("local_ips") or ["172.16.0.2/32"])}',
    ]
    if o.get('dns'):
        lines.append(f'DNS = {o["dns"]}')
    if o.get('mtu'):
        lines.append(f'MTU = {o["mtu"]}')
    lines += [
        '',
        '[Peer]',
        f'PublicKey = {o.get("peer_pub", "")}',
        f'AllowedIPs = {", ".join(o.get("allowed_ips") or ["0.0.0.0/0", "::/0"])}',
        f'Endpoint = {row.address}:{int(row.port)}',
    ]
    if o.get('pre_shared_key'):
        lines.append(f'PresharedKey = {o["pre_shared_key"]}')
    if o.get('keepalive'):
        lines.append(f'PersistentKeepalive = {o["keepalive"]}')
    return '\n'.join(lines)


def ws_is_node_row(row) -> bool:
    """A WireGuard node row of the Nodes page (stored in the same table, owned
    by that page alone)."""
    return str(getattr(row, 'tag_name', '') or '').startswith(WS_NODE_PREFIX)


def ws_outbound_rows() -> list[CustomOutbound]:
    """The rows of the Outbounds page: the hand built outbounds. The WireGuard
    nodes of the Nodes page live in the same table but never show there, the
    same way the Inbounds page never shows the Proxies."""
    return [r for r in CustomOutbound.all_rows() if not ws_is_node_row(r)]


def ws_node_rows() -> list[CustomOutbound]:
    """The WireGuard nodes: the wireguard rows whose tag starts with the node
    prefix. The Outbounds page never shows these rows and the Nodes page does."""
    try:
        return [r for r in CustomOutbound.all_rows()
                if r.protocol == 'wireguard' and str(r.tag_name or '').startswith(WS_NODE_PREFIX)]
    except Exception:
        return []


def ws_node_by_name(name: str) -> CustomOutbound | None:
    name = str(name or '').strip()
    if not name:
        return None
    for row in ws_node_rows():
        if row.tag_name == f'{WS_NODE_PREFIX}{name}' or row.tag_name == name:
            return row
    return None


def ws_validate(row: CustomOutbound) -> list[str]:
    """The problems that must block a save, in the Outbounds page's wording."""
    problems = []
    o = row.opts
    if not row.tag_name or not re.match(r'^wg-node-[a-z0-9][a-z0-9_-]{0,31}$', row.tag_name):
        problems.append('node.name.invalid')
    if not o.get('secret_key') or not _WS_BASE64_RE.match(str(o.get('secret_key') or '')):
        problems.append('node.privatekey.invalid')
    peer = str(o.get('peer_pub') or '')
    if not peer or not _WS_BASE64_RE.match(peer):
        problems.append('node.peerkey.invalid')
    if not row.address:
        problems.append('node.endpoint.required')
    try:
        port = int(row.port or 0)
        if not (0 < port < 65536):
            raise ValueError
    except (TypeError, ValueError):
        problems.append('node.endpoint.required')
    for ip in o.get('allowed_ips') or []:
        if '/' not in str(ip):
            problems.append('node.allowedips.invalid')
            break
    return problems
