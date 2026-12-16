# watashi v12.3.40dev: the old project name was taken out of this file (names, paths and links only)
import datetime

from watashipanel.database import db

# watashi v12.3.85dev: the stand-in id built from (user, User-Agent) for apps
# that never send one. It is recorded for the monitoring page only and never
# counted towards a device limit, because every app update would then look
# like a brand new device.
DERIVED_HWID_PREFIX = 'ua '


class UserHWID(db.Model):
    """Hardware/device identifiers (HWID) reported by client apps for a user."""
    __tablename__ = 'user_hwid'
    id = db.Column(db.Integer, primary_key=True, autoincrement=True)
    user_id = db.Column(db.Integer, db.ForeignKey('user.id', ondelete='CASCADE'), nullable=False, index=True)
    hwid = db.Column(db.String(256), nullable=False)
    device_os = db.Column(db.String(64), default='', nullable=False)
    ver_os = db.Column(db.String(64), default='', nullable=False)
    device_model = db.Column(db.String(128), default='', nullable=False)
    # watashi v12.3.50dev: the app that reported the id (Happ, Hiddify, v2box,
    # ...) and the carrier the device is on, for the monitoring page
    app_name = db.Column(db.String(64), default='', nullable=False)
    operator = db.Column(db.String(64), default='', nullable=False)
    created_at = db.Column(db.DateTime, nullable=False, default=datetime.datetime.now)
    last_seen = db.Column(db.DateTime, nullable=False, default=datetime.datetime.now)
    # watashi v12.3.80dev: bytes credited to this device since the user's last
    # usage reset. The cores count per user, not per device, so each usage
    # round is split between the devices active in that round
    # (see distribute_device_usage); the numbers are an estimate.
    usage_bytes = db.Column(db.BigInteger, default=0, nullable=False)

    __table_args__ = (db.UniqueConstraint('user_id', 'hwid', name='uq_user_hwid'),)


DEVICE_ACTIVE_WINDOW = 120  # seconds, the same window the monitoring page calls online


def distribute_device_usage(user_id, round_bytes, now=None):
    """Credit one usage round of a user to its devices.

    The round goes in equal parts to the devices seen within
    DEVICE_ACTIVE_WINDOW; when none is that fresh (apps report their id only
    when they fetch the subscription), the most recently seen device takes it.
    A user without any recorded device is skipped. Does not commit."""
    round_bytes = int(round_bytes or 0)
    if round_bytes <= 0:
        return 0
    devices = UserHWID.query.filter(UserHWID.user_id == user_id).order_by(UserHWID.last_seen.desc()).all()
    if not devices:
        return 0
    now = now or datetime.datetime.now()
    edge = now - datetime.timedelta(seconds=DEVICE_ACTIVE_WINDOW)
    active = [d for d in devices if d.last_seen and d.last_seen >= edge] or devices[:1]
    share, rest = divmod(round_bytes, len(active))
    for i, d in enumerate(active):
        d.usage_bytes = int(d.usage_bytes or 0) + share + (1 if i < rest else 0)
    return len(active)


def reset_device_usage(user_id):
    """Zero the per-device counters together with the user's usage. Does not commit."""
    UserHWID.query.filter(UserHWID.user_id == user_id).update({UserHWID.usage_bytes: 0}, synchronize_session=False)


def get_user_hwids(user_id):
    return UserHWID.query.filter(UserHWID.user_id == user_id).order_by(UserHWID.last_seen.desc()).all()


def get_user_hwid_count(user_id):
    # watashi v12.3.85dev: the User-Agent stand-ins stay out of the count; the
    # device limit judges real device ids only.
    return UserHWID.query.filter(UserHWID.user_id == user_id,
                                 UserHWID.hwid.notlike(DERIVED_HWID_PREFIX + '%')).count()


def get_user_hwid_by_value(user_id, hwid):
    return UserHWID.query.filter(UserHWID.user_id == user_id, UserHWID.hwid == hwid).first()


class UserUsageDay(db.Model):
    """watashi v12.3.64dev: per-user daily usage snapshot, one row per user per
    day. DailyUsage is admin-wide and has no user column, so the monitoring
    modal's 7-day wave needs its own table. The usage collector upserts
    today's row (usage_total = the user's cumulative current_usage at that
    moment); the modal turns consecutive totals into per-day deltas."""
    __tablename__ = 'user_usage_day'
    id = db.Column(db.Integer, primary_key=True, autoincrement=True)
    user_id = db.Column(db.Integer, db.ForeignKey('user.id', ondelete='CASCADE'), nullable=False, index=True)
    day = db.Column(db.Date, nullable=False, index=True)
    usage_total = db.Column(db.BigInteger, default=0, nullable=False)

    __table_args__ = (db.UniqueConstraint('user_id', 'day', name='uq_user_usage_day'),)


def snapshot_user_usage(user_id, usage_total, day=None):
    """Upsert today's cumulative-usage snapshot for one user (idempotent)."""
    import datetime as _dt
    d = day or _dt.date.today()
    row = UserUsageDay.query.filter(UserUsageDay.user_id == user_id, UserUsageDay.day == d).first()
    if row:
        if usage_total > row.usage_total:
            row.usage_total = int(usage_total)
    else:
        db.session.add(UserUsageDay(user_id=user_id, day=d, usage_total=int(usage_total)))


def register_user_hwid(user_id, hwid, device_os='', ver_os='', device_model='',
                       app_name='', operator='', commit=True):
    now = datetime.datetime.now()
    rec = get_user_hwid_by_value(user_id, hwid)
    if rec:
        rec.last_seen = now
        if device_os:
            rec.device_os = device_os[:64]
        if ver_os:
            rec.ver_os = ver_os[:64]
        if device_model:
            rec.device_model = device_model[:128]
        if app_name:
            rec.app_name = app_name[:64]
        if operator:
            rec.operator = operator[:64]
    else:
        rec = UserHWID(
            user_id=user_id,
            hwid=(hwid or '')[:256],
            device_os=(device_os or '')[:64],
            ver_os=(ver_os or '')[:64],
            device_model=(device_model or '')[:128],
            app_name=(app_name or '')[:64],
            operator=(operator or '')[:64],
            created_at=now,
            last_seen=now,
        )
        db.session.add(rec)
    if commit:
        db.session.commit()
    return rec


def delete_user_hwid(user_id, hwid, commit=True):
    rec = get_user_hwid_by_value(user_id, hwid)
    if rec:
        db.session.delete(rec)
        if commit:
            db.session.commit()
        return True
    return False


def reset_user_hwids(user_id, commit=True):
    n = UserHWID.query.filter(UserHWID.user_id == user_id).delete()
    if commit:
        db.session.commit()
    return n


def upsert_user_hwid(user_id, hwid, device_os='', ver_os='', device_model='',
                     app_name='', operator='', commit=True):
    """watashi v12.3.50dev: remember a device even when no limit applies. The
    row is the same the limit keeps, so the monitoring page sees every app
    that ever asked, not only the flagged users; it carries no connection
    state and never blocks anybody."""
    if not hwid:
        return None
    return register_user_hwid(user_id, hwid, device_os=device_os, ver_os=ver_os,
                              device_model=device_model, app_name=app_name,
                              operator=operator, commit=commit)
