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
    if remaining < 0:
        return '🔴 منقضی', remaining
    if usage >= limit:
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
    try:
        usage = float(getattr(u, 'current_usage_GB', 0) or 0)
        lim = float(getattr(u, 'usage_limit_GB', 0) or 0)
    except Exception:
        usage, lim = 0.0, 0.0
    unlimited = lim >= 1_000_000
    left = max(lim - usage, 0.0)
    status, days = ws_user_status(u)
    emoji, st_label = (status.split(' ', 1) + [''])[:2]
    start_date = getattr(u, 'start_date', None)
    if start_date is None and st_label == 'فعال':
        emoji, st_label = '⏸', 'آن‌هولد (شروع شمارش از اولین اتصال)'
    if start_date is None:
        expiry_s = '— (از اولین اتصال)'
    elif int(getattr(u, 'package_days', 0) or 0) >= 10000:
        expiry_s = 'هرگز'
    else:
        import datetime as _dt
        try:
            expiry_s = str(start_date + _dt.timedelta(days=int(getattr(u, 'package_days', 0) or 0)))
        except Exception:
            expiry_s = '—'
    last = getattr(u, 'last_online', None)
    last_s = last.strftime('%Y-%m-%d %H:%M') if last and last.year > 2000 else '—'
    cpath = str(hconfig(ConfigEnum.proxy_path_client) or '')
    sub = f"https://p2.panahimobile.fun/{cpath}/{u.uuid}/"
    note = (getattr(u, 'comment', None) or '').strip()
    lines = [
        f"{emoji} <b>وضعیت:</b> {st_label}",
        f"👤 <b>نام:</b> <code>{_html_escape(name)}</code>",
        f"🆔 <b>UUID:</b> <code>{u.uuid}</code>",
        f"📊 <b>حجم کل:</b> {'نامحدود' if unlimited else f'{lim:g} GB'}",
        f"📶 <b>مصرف‌شده:</b> {usage:.2f} GB",
        f"🔋 <b>باقی‌مانده:</b> {'—' if unlimited else f'{left:.2f} GB'}",
        f"📅 <b>تاریخ انقضا:</b> {expiry_s}",
        f"⏳ <b>روز باقی‌مانده:</b> {days}",
        f"🕒 <b>آخرین آنلاین:</b> {last_s}",
        f"📝 <b>یادداشت:</b> {_html_escape(note) if note else '—'}",
        f"🔗 <b>ساب:</b> {sub}",
    ]
    return "\n".join(lines)


def ws_names_taken(names):
    names = [str(n).strip() for n in (names or []) if str(n).strip()]
    if not names:
        return []
    try:
        rows = User.query.filter(User.name.in_(names)).all()
        return [getattr(r, 'name', '') for r in rows]
    except Exception:
        return []


def ws_bulk_names(base, count):
    import re as _re
    base = str(base or '').strip()
    try:
        count = int(count)
    except Exception:
        count = 1
    m = _re.search(r'(\d+)$', base)
    if m:
        n0 = int(m.group(1))
        prefix = base[:m.start()]
        return [f"{prefix}{n0 + i}" for i in range(count)]
    return [base if i == 0 else f"{base}{i + 1}" for i in range(count)]


def _ws_apply_users(users):
    try:
        from watashipanel.drivers import user_driver
        for u in users:
            try:
                if u.is_active:
                    user_driver.add_client(u)
                else:
                    user_driver.remove_client(u)
            except Exception:
                pass
    except Exception:
        pass


def _ws_sync_active_change(u, was_active):
    now_active = bool(u.is_active)
    if bool(was_active) == now_active:
        return
    try:
        from watashipanel.drivers import user_driver
        if now_active:
            user_driver.add_client(u)
        else:
            user_driver.remove_client(u)
    except Exception:
        pass


def ws_create_user(name, limit_gb, days, admin_id, start_date=None):
    import uuid as _uuid
    from watashipanel.database import db
    from watashipanel.models import UserMode
    u = User(
        name=str(name).strip(),
        uuid=str(_uuid.uuid4()),
        mode=UserMode.no_reset,
        usage_limit_GB=float(limit_gb),
        package_days=int(days),
        added_by=admin_id,
        comment='',
        enable=True,
        start_date=start_date,
    )
    db.session.add(u)
    db.session.commit()
    _ws_apply_users([u])
    return u


def ws_bulk_create_users(names, limit_gb, days, admin_id, start_date=None):
    import uuid as _uuid
    from watashipanel.database import db
    from watashipanel.models import UserMode
    created = []
    try:
        for name in names:
            u = User(
                name=str(name).strip(),
                uuid=str(_uuid.uuid4()),
                mode=UserMode.no_reset,
                usage_limit_GB=float(limit_gb),
                package_days=int(days),
                added_by=admin_id,
                comment='',
                enable=True,
                start_date=start_date,
            )
            db.session.add(u)
            created.append(u)
        db.session.commit()
    except Exception:
        db.session.rollback()
        raise
    _ws_apply_users(created)
    return created


def ws_user_sub_url(uuid):
    from watashipanel.models import ConfigEnum, hconfig
    u = User.query.filter(User.uuid == str(uuid)).first()
    if not u:
        return None
    cpath = str(hconfig(ConfigEnum.proxy_path_client) or '')
    return f"https://p2.panahimobile.fun/{cpath}/{u.uuid}/"


def ws_qr_png(data, scale=8):
    import io
    import segno
    qr = segno.make(str(data), error='m')
    buf = io.BytesIO()
    qr.save(buf, kind='png', scale=scale, border=4)
    buf.seek(0)
    return buf


def ws_user_name(uuid):
    u = User.query.filter(User.uuid == str(uuid)).first()
    if not u:
        return None
    return (getattr(u, 'name', None) or 'unknown')


def ws_user_enabled(uuid):
    u = User.query.filter(User.uuid == str(uuid)).first()
    if not u:
        return None
    return bool(getattr(u, 'enable', True))


def ws_toggle_user(uuid):
    from watashipanel.database import db
    u = User.query.filter(User.uuid == str(uuid)).first()
    if not u:
        raise ValueError('کاربر یافت نشد')
    was_active = bool(u.is_active)
    u.enable = not bool(getattr(u, 'enable', True))
    db.session.commit()
    _ws_sync_active_change(u, was_active)
    return u


def ws_reset_user_usage(uuid):
    import datetime as _dt
    from watashipanel.database import db
    u = User.query.filter(User.uuid == str(uuid)).first()
    if not u:
        raise ValueError('کاربر یافت نشد')
    was_active = bool(u.is_active)
    u.current_usage_GB = 0
    try:
        u.last_reset_time = _dt.date.today()
    except Exception:
        pass
    db.session.commit()
    _ws_sync_active_change(u, was_active)
    return u


def ws_delete_user(uuid):
    from watashipanel.database import db
    u = User.query.filter(User.uuid == str(uuid)).first()
    if not u:
        raise ValueError('کاربر یافت نشد')
    if User.query.count() <= 1:
        raise ValueError('حداقل یک کاربر باید وجود داشته باشد')
    try:
        from watashipanel.drivers import user_driver
        try:
            user_driver.remove_client(u)
        except Exception:
            pass
    except Exception:
        pass
    db.session.delete(u)
    db.session.commit()
    return True


def ws_update_user_name(uuid, name):
    from watashipanel.database import db
    name = str(name or '').strip()
    if not name or len(name) > 64:
        raise ValueError('نام نامعتبر است')
    u = User.query.filter(User.uuid == str(uuid)).first()
    if not u:
        raise ValueError('کاربر یافت نشد')
    other = User.query.filter(User.name == name, User.uuid != u.uuid).first()
    if other:
        raise ValueError('این نام قبلاً وجود دارد')
    u.name = name
    db.session.commit()
    return u


def ws_update_user_limit(uuid, limit_gb):
    from watashipanel.database import db
    if limit_gb is None:
        limit_gb = 1_000_000.0
    try:
        limit_gb = float(str(limit_gb).replace(',', ''))
    except Exception:
        raise ValueError('حجم نامعتبر است')
    if limit_gb == 0:
        limit_gb = 1_000_000.0
    if limit_gb < 0 or limit_gb > 1_000_000:
        raise ValueError('حجم باید بین ۰ تا ۱۰۰۰۰۰۰ باشد (۰ = نامحدود)')
    u = User.query.filter(User.uuid == str(uuid)).first()
    if not u:
        raise ValueError('کاربر یافت نشد')
    was_active = bool(u.is_active)
    u.usage_limit_GB = limit_gb
    db.session.commit()
    _ws_sync_active_change(u, was_active)
    return u


def ws_update_user_days(uuid, days):
    import datetime as _dt
    from watashipanel.database import db
    try:
        days = int(days)
    except Exception:
        raise ValueError('مدت نامعتبر است')
    if days < 0 or days > 36500:
        raise ValueError('مدت باید بین ۰ تا ۳۶۵۰۰ روز باشد')
    u = User.query.filter(User.uuid == str(uuid)).first()
    if not u:
        raise ValueError('کاربر یافت نشد')
    was_active = bool(u.is_active)
    if getattr(u, 'start_date', None):
        elapsed = max(0, (_dt.date.today() - u.start_date).days)
        u.package_days = elapsed + days
    else:
        u.package_days = days
    db.session.commit()
    _ws_sync_active_change(u, was_active)
    return u


def ws_update_user_note(uuid, note):
    from watashipanel.database import db
    note = str(note or '').strip()
    if len(note) > 500:
        raise ValueError('یادداشت حداکثر ۵۰۰ کاراکتر است')
    u = User.query.filter(User.uuid == str(uuid)).first()
    if not u:
        raise ValueError('کاربر یافت نشد')
    u.comment = note
    db.session.commit()
    return u


def ws_set_user_on_hold(uuid):
    from watashipanel.database import db
    u = User.query.filter(User.uuid == str(uuid)).first()
    if not u:
        raise ValueError('کاربر یافت نشد')
    was_active = bool(u.is_active)
    u.start_date = None
    db.session.commit()
    _ws_sync_active_change(u, was_active)
    return u


def ws_renew_user_uuid(uuid, new_uuid=None):
    import uuid as _uuid
    from types import SimpleNamespace as _NS
    from watashipanel.database import db
    u = User.query.filter(User.uuid == str(uuid)).first()
    if not u:
        raise ValueError('کاربر یافت نشد')
    old_uuid = str(u.uuid)
    new_uuid = str(new_uuid or _uuid.uuid4())
    if new_uuid == old_uuid:
        raise ValueError('UUID جدید باید متفاوت باشد')
    if User.query.filter(User.uuid == new_uuid).first():
        raise ValueError('این UUID قبلاً وجود دارد')
    was_active = bool(u.is_active)
    old_snapshot = _NS(uuid=old_uuid, ed25519_public_key=getattr(u, 'ed25519_public_key', None))
    u.uuid = new_uuid
    db.session.commit()
    try:
        from watashipanel.drivers import user_driver
        user_driver.remove_client(old_snapshot)
        if was_active:
            user_driver.add_client(u)
        else:
            user_driver.remove_client(u)
    except Exception:
        pass
    return u
