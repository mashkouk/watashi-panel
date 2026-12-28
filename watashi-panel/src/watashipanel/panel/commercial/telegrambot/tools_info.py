# watashi v12.3.45b: backups and users overview for the telegram bot (Persian)
import os
from datetime import datetime

from watashipanel.models import User

BACKUP_DIR = '/opt/watashi-manager/backup/'


def _human_bytes(n):
    n = float(n)
    for unit in ('B', 'KB', 'MB', 'GB'):
        if n < 1024.0 or unit == 'GB':
            break
        n /= 1024.0
    return f"{n:.1f} {unit}"


def ws_backup_rows(limit=15):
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


def ws_backup_text():
    lines = ["🗂 پشتیبان‌گیری", "➖➖➖➖➖➖➖"]
    rows = ws_backup_rows()
    if not rows:
        lines.append("هیچ بکاپی یافت نشد")
    else:
        for n, size, mtime in rows:
            lines.append(f"📦 {n[:28]}\n   {_human_bytes(size)} · {mtime.strftime('%Y-%m-%d %H:%M')}")
    return "\n".join(lines)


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


def ws_users_text(limit=50):
    try:
        total = User.query.count()
        users = User.query.order_by(User.id.asc()).limit(limit + 1).all()
    except Exception:
        total = 0
        users = []
    lines = [f"👥 کاربران (مجموع: {total})", "➖➖➖➖➖➖➖"]
    shown = 0
    for u in users:
        if shown >= limit:
            break
        shown += 1
        name = (getattr(u, 'name', None) or 'unknown')
        if name == 'default':
            name = 'بدون‌نام'
        uuid8 = (getattr(u, 'uuid', '') or '')[:8]
        try:
            usage = float(getattr(u, 'current_usage_GB', 0) or 0)
            lim = float(getattr(u, 'usage_limit_GB', 0) or 0)
        except Exception:
            usage, lim = 0.0, 0.0
        status, days = ws_user_status(u)
        lines.append(f"🔹 {name} `{uuid8}`\n   {usage:.2f}/{lim:.0f} GB · {status} · {days} روز")
    more = max(0, total - shown)
    if more:
        lines.append(f"... و {more} کاربر دیگر")
    return "\n".join(lines)
