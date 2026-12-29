# watashi v12.3.45b: backups (file send) and paginated users for the telegram bot (Persian)
import math
import os
from datetime import datetime
from html import escape as _html_escape

from watashipanel.models import User

BACKUP_DIR = '/opt/watashi-manager/backup/'


def _human_bytes(n):
    try:
        size = float(n or 0)
    except (TypeError, ValueError):
        size = 0.0
    if size <= 0:
        return "0 B"
    units = ("B", "KB", "MB", "GB", "TB", "PB", "EB")
    idx = 0
    while size >= 1024.0 and idx < len(units) - 1:
        size /= 1024.0
        idx += 1
    return f"{round(size, 2)} {units[idx]}"


def _ws_relative_time(value):
    if value is None:
        return "-"
    try:
        import datetime as _dt
        if isinstance(value, _dt.datetime):
            pass
        elif isinstance(value, _dt.date):
            value = _dt.datetime.combine(value, _dt.time.min)
        else:
            return "-"
        if getattr(value, 'year', 0) <= 2000:
            return "-"
        if getattr(value, 'tzinfo', None) is not None:
            value = value.replace(tzinfo=None)
    except Exception:
        return "-"
    seconds = (datetime.now() - value).total_seconds()
    if -60 < seconds < 60:
        return "همین الان" if seconds >= 0 else "به‌زودی"
    past = seconds >= 0
    seconds = abs(seconds)
    days = int(seconds // 86400)
    hours = int(seconds % 86400 // 3600)
    minutes = int(seconds % 3600 // 60)
    if days:
        number, unit = days, "روز"
    elif hours:
        number, unit = hours, "ساعت"
    else:
        number, unit = max(minutes, 1), "دقیقه"
    text = f"حدود <code>{number}</code> {unit}"
    return f"{text} پیش" if past else f"{text} دیگر"


def _ws_days_left_text(days):
    try:
        days = int(days)
    except (TypeError, ValueError):
        return "-"
    if days == 0:
        return "امروز"
    if days == 1:
        return "تا حدود <code>1</code> روز دیگر"
    if days > 1:
        return f"تا حدود <code>{days}</code> روز دیگر"
    if days == -1:
        return "حدود <code>1</code> روز پیش"
    return f"حدود <code>{-days}</code> روز پیش"


def _ws_card_status(u):
    try:
        days = int(getattr(u, 'remaining_days', 0) or 0)
    except Exception:
        days = 0
    if getattr(u, 'enable', True) is False:
        return 'disabled', '❌', 'غیرفعال', days
    if days < 0:
        return 'expired', '🕰', 'منقضی', days
    try:
        limit = float(getattr(u, 'usage_limit', 0) or 0)
        used = float(getattr(u, 'current_usage', 0) or 0)
    except Exception:
        limit, used = 0.0, 0.0
    unlimited = limit <= 0 or limit >= 1_000_000 * (1024 ** 3)
    if not unlimited and used >= limit:
        return 'limited', '🪫', 'محدودشده', days
    if getattr(u, 'start_date', None) is None:
        return 'on_hold', '🔌', 'در انتظار', days
    return 'active', '✅', 'فعال', days

def ws_backup_rows(limit=10):
    rows = []
    try:
        names = os.listdir(BACKUP_DIR)
    except Exception:
        return rows
    for n in names:
        if not n.endswith(('.json', '.zip')):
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
    name = (getattr(u, 'name', None) or 'نامشخص')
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


def _ws_user_card_text(u, sub_url=None):
    name = (getattr(u, 'name', None) or getattr(u, 'username', None) or 'نامشخص')
    if name == 'default':
        name = 'نامشخص'
    status_key, status_emoji, status_title, days = _ws_card_status(u)
    try:
        limit_bytes = float(getattr(u, 'usage_limit', 0) or 0)
        used_bytes = float(getattr(u, 'current_usage', 0) or 0)
    except Exception:
        limit_bytes, used_bytes = 0.0, 0.0
    unlimited = limit_bytes <= 0 or limit_bytes >= 1_000_000 * (1024 ** 3)
    data_limit = 'نامحدود' if unlimited else _human_bytes(limit_bytes)
    used_traffic = _human_bytes(used_bytes) if used_bytes else '-'
    data_left = '-' if unlimited else _human_bytes(max(limit_bytes - used_bytes, 0))
    try:
        package_days = int(getattr(u, 'package_days', 0) or 0)
    except (TypeError, ValueError):
        package_days = 0
    start_date = getattr(u, 'start_date', None)
    if status_key == 'on_hold':
        expiry_text = f"⏰ <b>مدت انتظار:</b> <code>{package_days} روز</code> (شروع خودکار از <code>اولین اتصال</code>)"
    elif start_date is None:
        expiry_text = f"📅 <b>تاریخ انقضا:</b> <code>هرگز</code>"
    elif package_days >= 10000:
        expiry_text = f"📅 <b>تاریخ انقضا:</b> <code>هرگز</code>"
    else:
        try:
            import datetime as _dt
            expiry_date = start_date + _dt.timedelta(days=package_days)
            if isinstance(expiry_date, _dt.datetime):
                expiry_date = expiry_date.date()
            expiry_text = f"📅 <b>تاریخ انقضا:</b> <code>{expiry_date}</code> ({_ws_days_left_text(days)})"
        except Exception:
            expiry_text = f"📅 <b>تاریخ انقضا:</b> <code>—</code>"
    online_at = _ws_relative_time(getattr(u, 'last_online', None))
    note = (getattr(u, 'comment', None) or '').strip() or 'خالی'
    admin_name = '-'
    try:
        added_by = getattr(u, 'added_by', None)
        if added_by:
            from watashipanel.models import AdminUser
            admin_obj = AdminUser.query.filter(AdminUser.id == added_by).first()
            if admin_obj:
                admin_name = (getattr(admin_obj, 'name', None)
                              or getattr(admin_obj, 'username', None)
                              or str(admin_obj.id))
    except Exception:
        admin_name = '-'
    if sub_url is None:
        try:
            sub_url = ws_user_sub_url(getattr(u, 'uuid', ''))
        except Exception:
            sub_url = ''
    sub_url = str(sub_url or '')
    return f"""\
{status_emoji} <b>وضعیت:</b> <code>{status_title}</code>

🔤 <b>نام کاربری:</b> <code>{_html_escape(str(name))}</code>

🔋 <b>سقف حجم:</b> <code>{data_limit}</code>
📶 <b>حجم مصرف‌شده:</b> <code>{used_traffic}</code> (<code>{data_left}</code> باقی‌مانده)
{expiry_text}

🔌 <b>آخرین آنلاین:</b> {online_at}
🚀 <b><a href="{_html_escape(sub_url, quote=True)}">لینک اشتراک کاربر</a>:</b> <code>{_html_escape(sub_url)}</code>"""


def ws_user_info_text(uuid):
    u = User.query.filter(User.uuid == str(uuid)).first()
    if not u:
        return 'کاربر یافت نشد'
    return _ws_user_card_text(u)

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


def ws_notify_status_changes():
    """Run the admin status diff after an action so bot/panel changes notify
    immediately instead of waiting for the next usage poll."""
    try:
        from watashipanel.panel.user_notifications import check_admin_status_changes
        return check_admin_status_changes()
    except Exception:
        return None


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
    ws_notify_status_changes()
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
    ws_notify_status_changes()
    return created


def ws_user_sub_url(uuid):
    from watashipanel.models import ConfigEnum, hconfig, Domain
    u = User.query.filter(User.uuid == str(uuid)).first()
    if not u:
        return None
    cpath = str(hconfig(ConfigEnum.proxy_path_client) or '')
    host = None
    try:
        for _d in (Domain.get_domains() or []):
            _name = str(getattr(_d, 'domain', '') or '')
            if _name and '*' not in _name:
                host = _name
                break
    except Exception:
        host = None
    if not host:
        try:
            host = Domain.get_panel_link()
        except Exception:
            host = None
    if not host:
        return f"/{cpath}/{u.uuid}/"
    host = str(host).rstrip('/')
    if '://' not in host:
        host = f"https://{host}"
    return f"{host}/{cpath}/{u.uuid}/"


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
    return (getattr(u, 'name', None) or 'نامشخص')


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
    ws_notify_status_changes()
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
    ws_notify_status_changes()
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
    ws_notify_status_changes()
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
    ws_notify_status_changes()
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
    ws_notify_status_changes()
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
    ws_notify_status_changes()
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
