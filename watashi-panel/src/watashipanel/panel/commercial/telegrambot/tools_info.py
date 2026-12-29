# watashi v12.3.45b: backups (file send) and paginated users for the telegram bot (Persian)
import math
import os
from datetime import datetime
from html import escape as _html_escape

from watashipanel.models import User

BACKUP_DIR = '/opt/watashi-manager/backup/'


def _human_bytes(n):
    n = float(n)
    for unit in ('B', 'KB', 'MB', 'GB'):
        if n < 1024.0 or unit == 'GB':
            break
        n /= 1024.0
    return f"{n:.1f} {unit}"


def ws_backup_rows(limit=10):
    rows = []
    try:
        names = os.listdir(BACKUP_DIR)
    except Exception:
        return rows
    for n in names:
        if not n.endswith('.json'):
            continue
        p = os.path.join(BACKUP_DIR, n)
        try:
            st = os.stat(p)
        except Exception:
            continue
        if os.path.isfile(p):
            rows.append((n, st.st_size, datetime.fromtimestamp(st.st_mtime)))
    rows.sort(key=lambda r: r[2], reverse=True)
    return rows[:limit]


def ws_backup_path(name):
    name = str(name or '')
    import re as _re
    if not _re.match(r'^[A-Za-z0-9_.\-]+\.json$', name):
        return None
    p = os.path.join(BACKUP_DIR, name)
    if not os.path.isfile(p):
        return None
    return p


def ws_user_status(u):
    is_disabled = getattr(u, 'enable', True) is False
    try:
        remaining = int(getattr(u, 'remaining_days', 0) or 0)
    except Exception:
        remaining = 0
    limit = getattr(u, 'usage_limit', 0) or 0
    usage = getattr(u, 'current_usage', 0) or 0
    if is_disabled:
        return '⚫ غیرفعال', remaining
    if remaining <= 0:
        return '🔴 منقضی', remaining
    if limit and usage >= limit:
        return '🟣 معلق', remaining
    return '🟢 فعال', remaining


def _ws_user_item(u):
    name = (getattr(u, 'name', None) or 'unknown')
    if name == 'default':
        name = 'بدون‌نام'
    uuid = (getattr(u, 'uuid', '') or '')
    try:
        usage = float(getattr(u, 'current_usage_GB', 0) or 0)
    except Exception:
        usage = 0.0
    status, _days = ws_user_status(u)
    emoji = status.split(' ')[0]
    return (name, uuid, usage, emoji, status)


def ws_users_page(page=1, per=20):
    try:
        total = User.query.count()
        users = User.query.order_by(User.id.asc()).offset(max(0, (page - 1) * per)).limit(per).all()
    except Exception:
        total = 0
        users = []
    pages = max(1, math.ceil(total / per))
    items = [_ws_user_item(u) for u in users]
    return items, total, pages


def ws_search_users(query, limit=20):
    q = str(query or '').strip()
    if not q:
        return []
    users = []
    try:
        u = User.query.filter(User.uuid == q).first()
        if u:
            users = [u]
    except Exception:
        users = []
    if not users:
        try:
            users = User.query.filter(User.name.ilike(q)).limit(limit).all()
        except Exception:
            users = []
    if not users:
        try:
            like = f'%{q}%'
            users = User.query.filter(
                (User.name.ilike(like)) | (User.uuid.ilike(f'{q}%'))
            ).limit(limit).all()
        except Exception:
            users = []
    return [_ws_user_item(u) for u in users]


def ws_user_info_text(uuid):
    from watashipanel.models import ConfigEnum, hconfig
    u = User.query.filter(User.uuid == str(uuid)).first()
    if not u:
        return 'کاربر یافت نشد'
    name = (getattr(u, 'name', None) or 'unknown')
    if name == 'default':
        name = 'بدون‌نام'
    uuid8 = (u.uuid or '')[:8]
    try:
        usage = float(getattr(u, 'current_usage_GB', 0) or 0)
        lim = float(getattr(u, 'usage_limit_GB', 0) or 0)
    except Exception:
        usage, lim = 0.0, 0.0
    try:
        remaining = int(getattr(u, 'remaining_days', 0) or 0)
    except Exception:
        remaining = 0
    status, days = ws_user_status(u)
    last = getattr(u, 'last_online', None)
    last_s = last.strftime('%Y-%m-%d %H:%M') if last and last.year > 2000 else '—'
    cpath = str(hconfig(ConfigEnum.proxy_path_client) or '')
    sub = f"https://p2.panahimobile.fun/{cpath}/{u.uuid}/"
    lines = [
        f"👤 نام: {_html_escape(name)}",
        f"🆔 UUID: {u.uuid}",
        f"📊 مصرف: {usage:.2f}/{lim:.0f} GB",
        f"⏳ روز باقی‌مانده: {days}",
        f"📈 وضعیت: {status}",
        f"🕒 آخرین آنلاین: {last_s}",
        f"🔗 ساب: {sub}",
    ]
    return "\n".join(lines)
