# watashi v12.3.40dev: the old project name was taken out of this file (names, paths and links only)

from celery import shared_task
from sqlalchemy import func
from typing import Dict
import datetime

from watashipanel.drivers import user_driver
from watashipanel.models import *
from watashipanel.panel import watashi
from watashipanel.database import db, db_execute, text
from watashipanel import cache, hutils
from loguru import logger
import json
to_gig_d = 1024**3

# ------------------------------------------------------------ watashi v12.2.47
# get_users_usage() drains the cores, and draining resets their counters. From
# that moment the only copy of those bytes lives in this process, so a failed
# database write used to throw them away: the user kept browsing and the panel
# never learned about the traffic. Every drained batch is written to a small
# redis journal first and cleared only after the database has taken it.
WS_PENDING_KEY = "ws:usage:pending"
WS_LAST_RUN_KEY = "ws:usage:last-run"
WS_APPLY_KEY = "ws:usage:apply-users"
WS_DEFAULT_INTERVAL = 30
_ws_mem_pending: Dict[str, int] = {}


def ws_usage_interval() -> int:
    """Seconds between two usage polls. Owner configurable, clamped to 10..600."""
    try:
        value = int(hconfig(ConfigEnum.usage_update_interval) or WS_DEFAULT_INTERVAL)
    except Exception:
        value = WS_DEFAULT_INTERVAL
    return min(600, max(10, value))


def ws_load_pending() -> Dict[str, int]:
    """Bytes drained by an earlier run that the database has not taken yet."""
    try:
        raw = cache.redis_client.get(WS_PENDING_KEY)
        if raw:
            return {str(u): int(v) for u, v in json.loads(raw).items() if int(v) > 0}
    except Exception as e:
        logger.warning(f"watashi: cannot read the usage journal ({e}); using the in-process copy")
        return dict(_ws_mem_pending)
    return {}


def ws_save_pending(pending: Dict[str, int]) -> None:
    _ws_mem_pending.clear()
    _ws_mem_pending.update(pending)
    try:
        if pending:
            cache.redis_client.set(WS_PENDING_KEY, json.dumps(pending))
        else:
            cache.redis_client.delete(WS_PENDING_KEY)
    except Exception as e:
        logger.warning(f"watashi: cannot write the usage journal ({e}); memory copy only")


def ws_apply_users_once(min_gap: int = 20) -> None:
    """apply-users rebuilds every config and reloads the cores, so it must not be
    started twice in the same breath when several users run out together."""
    try:
        if not cache.redis_client.set(WS_APPLY_KEY, "1", nx=True, ex=min_gap):
            logger.info("watashi: apply-users was just started; not starting a second one")
            return
    except Exception:
        pass
    watashi.quick_apply_users()


def _ws_apply_log_path():
    import os

    candidates = []
    env = os.environ.get("WATASHI_CONFIG_PATH")
    if env:
        candidates.append(env)
    candidates.append("/opt/watashi-manager")
    for base in candidates:
        path = os.path.join(base, "log/system/0-install.log")
        if os.path.exists(path):
            return path
    return os.path.join(candidates[-1], "log/system/0-install.log")


def _ws_apply_notify_check():
    """Send the bot 'apply finished' message once the install job log shows the end.

    The pending state lives in the database because a full apply restarts this
    panel process, while this periodic task runs in the background worker,
    which a panel restart does not touch.
    """
    import os
    import time

    raw = str(hconfig(ConfigEnum.telegram_apply_notify) or "").strip()
    if not raw:
        return
    try:
        chat_id_s, offset_s, started_s = raw.split(":")[:3]
        chat_id, offset, started = int(chat_id_s), int(offset_s), int(started_s)
    except (ValueError, IndexError):
        set_hconfig(ConfigEnum.telegram_apply_notify, "")
        return
    text = ""
    done = failed = False
    try:
        path = _ws_apply_log_path()
        with open(path, "rb") as fh:
            fh.seek(max(0, os.path.getsize(path) - 262144))
            text = fh.read().decode("utf-8", "ignore")
        # The install job truncates this log when it starts (tee without -a),
        # so the recorded offset can land at EOF of the new log and hide the
        # done line. The log tail plus a fresh mtime is the reliable signal:
        # a previous apply's done line has an mtime older than this press.
        fresh = os.path.getmtime(path) >= started - 2
        done = fresh and "watashi-job: install done" in text
        failed = fresh and "watashi-job: install failed" in text
    except OSError:
        pass
    if not (done or failed or time.time() - started > 120 * 60):
        return
    set_hconfig(ConfigEnum.telegram_apply_notify, "")
    if not (done or failed) or not hconfig(ConfigEnum.telegram_bot_token):
        return
    from flask_babel import force_locale, lazy_gettext as _

    from watashipanel.panel.commercial.telegrambot import bot

    try:
        from watashipanel.panel.user_notifications import ws_ensure_bot

        ws_ensure_bot()
    except Exception:
        pass
    admin = AdminUser.query.filter(AdminUser.telegram_id == chat_id).first()
    msg = f"✅ {_('Apply changes completed')}" if done else f"❌ {_('Apply changes failed')}"
    try:
        with force_locale((admin.lang if admin else None) or hconfig(ConfigEnum.admin_lang)):
            bot.send_message(chat_id, msg)
    except Exception:
        logger.exception("watashi: could not send the apply-done bot message")


@shared_task(ignore_result=True)
def update_local_usage():
    lock_key = "lock-update-local-usage"
    have_lock = True
    try:
        have_lock = bool(cache.redis_client.set(lock_key, "locked", nx=True, ex=max(120, ws_usage_interval() * 4)))
    except Exception as e:
        # a redis hiccup must never stop the accounting, or nobody gets cut off
        logger.warning(f"watashi: the usage lock is unavailable ({e}); running without it")
    if not have_lock:
        return {"msg": "last update task is not finished yet."}
    try:
        return update_local_usage_not_lock()
    except Exception as e:
        logger.exception("Exception in update usage")
        return {"msg": f"Exception in update usage: {e}"}
    finally:
        # watashi v12.2.47: the lock is released here instead of being left
        # behind with a fixed 60s life, which used to block the next run
        # whenever the interval was shorter than that.
        import time as _time
        try:
            cache.redis_client.delete(lock_key)
            cache.redis_client.set(WS_LAST_RUN_KEY, int(_time.time()), ex=86400)
        except Exception:
            pass


def update_local_usage_not_lock():
    try:
        _ws_apply_notify_check()
    except Exception:
        logger.exception("watashi: apply notify check failed")
    # 1. drain the cores; their counters are zero now, so these bytes are only here
    res = user_driver.get_users_usage(reset=True)
    fresh = {uuid: int(uinfo.get("usage") or 0) for uuid, uinfo in res.items() if (uinfo.get("usage") or 0) > 0}

    # 2. add whatever an earlier run drained but could not store
    merged = ws_load_pending()
    for uuid, value in fresh.items():
        merged[uuid] = merged.get(uuid, 0) + value

    # 3. journal first, database second
    if merged:
        ws_save_pending(merged)
        logger.debug(f"watashi: {len(merged)} users and {sum(merged.values())} bytes are waiting for the database")

    stored = {"done": False}

    def _stored():
        stored["done"] = True
        ws_save_pending({})

    result = add_users_usage_new(
        [{"uuid": uuid, "usage": value} for uuid, value in merged.items()],
        child_id=0,
        on_usage_committed=_stored,
    )
    if merged and not stored["done"]:
        logger.error("watashi: the usage was not stored; it stays in the journal for the next run")
    return result


def add_users_usage_uuid(uuids_bytes: Dict[str, Dict], child_id, sync=False):
    uuids_bytes = {u: v for u, v in uuids_bytes.items() if v and v.get('usage', 0) > 0}
    uuids = uuids_bytes.keys()
    users = db.session.query(User).filter(User.uuid.in_(uuids))
    dbusers_bytes = {u: uuids_bytes.get(u.uuid, {"usage": 0}) for u in users}
    _add_users_usage(dbusers_bytes, child_id, sync)  # type: ignore


def _reset_priodic_usage() -> bool:
    apply_changes = False
    last_usage_check: int = hconfig(ConfigEnum.last_priodic_usage_check) or 0
    import time
    current_time = int(time.time())
    if current_time - last_usage_check < 60 * 60 * 6:
        return apply_changes
    # reset as soon as possible in the day
    if datetime.datetime.now().hour > 5 and current_time - last_usage_check < 60 * 60 * 24:
        return apply_changes
    logger.debug("reseting user usage if needed")
    # for user in db.session.query(User).filter(User.mode != UserMode.no_reset).all():
    #     if user.user_should_reset():
    #         logger.info(f"reseting user usage for {user.uuid}")
    #         user.reset_usage(commit=False)

    today = datetime.date.today()

    db_change = False
    # watashi: portable expiry filter v12.2.58
    # 'User.start_date+User.package_days' is built as SQL, and in SQL a DATE
    # plus an INT is numeric addition, not date arithmetic: 2026-08-27 + 90
    # evaluates to 20260917, not 2026-11-25. Every package that crosses a
    # month end therefore disagreed with User.remaining_days, and users were
    # dropped out of this loop while their package was still running, so
    # their periodic usage never reset again. The day comparison is done in
    # python now, with the exact arithmetic the model itself uses.
    not_expired = [u for u in db.session.query(User).filter(User.mode != UserMode.no_reset, User.start_date != None).all() if u.remaining_days >= 0]
    for user in not_expired:
        if user.user_should_reset():
            logger.info(f"reseting user usage for {user.uuid}")
            old_active = user.is_active
            user.reset_usage(commit=False)
            db_change = True

            if not old_active and user.is_active:
                logger.info(f"adding enabled client {user.uuid} ")
                user_driver.add_client(user)
                apply_changes = True
                send_bot_message(user)

    if db_change:
        db.session.commit()

    # watashi: portable expiry filter v12.2.58 - same numeric-date trap as
    # above, kept in step with User.remaining_days and therefore with
    # User.is_active, which this loop's guard relies on.
    expired = [u for u in db.session.query(User).filter(User.start_date != None).all() if u.remaining_days < 0]
    for user in expired:
        # watashi: honest log v12.2.55 - this line used to be printed for
        # every expired row, including the ones left untouched below.
        if not user.is_active:
            logger.info(f"Removing enabled client {user.uuid} ")
            user_driver.remove_client(user)
            apply_changes = True

    set_hconfig(ConfigEnum.last_priodic_usage_check, current_time, commit=True)
    return apply_changes


def add_users_usage_new(usages: list[dict], child_id, sync=False, on_usage_committed=None):
    usages = [use for use in usages if use['usage'] > 0]
    # usages[0]['usage']=1000000000000
    before_enabled_users = user_driver.get_enabled_users()

    daily_usage = {}
    cur_time=datetime.datetime.now()
    today = cur_time.date()
    db_changes = False
    rows_by_admin = {}
    for row in db.session.query(DailyUsage).filter(DailyUsage.date == today, DailyUsage.child_id == child_id).all():
        rows_by_admin.setdefault(row.admin_id, row)
    day_start = datetime.datetime.combine(today, datetime.time.min)
    day_end = day_start + datetime.timedelta(days=1)
    online_by_admin = dict(db.session.query(User.added_by, func.count(User.id))
                           .filter(User.last_online >= day_start, User.last_online < day_end)
                           .group_by(User.added_by).all())
    for adm in db.session.query(AdminUser).all():
        daily_usage[adm.id] = rows_by_admin.get(adm.id)
        if daily_usage[adm.id] is None:
            logger.info(f"creating a new daily usage {today} admin={adm.id} child={child_id}")
            daily_usage[adm.id] = DailyUsage(date=today, admin_id=adm.id, child_id=child_id, usage=0)
            db.session.add(daily_usage[adm.id])
            db_changes = True
        daily_usage[adm.id].online = int(online_by_admin.get(adm.id, 0))
    if db_changes:
        db.session.commit()

    apply_changes = _reset_priodic_usage()
    
    # watashi v12.2.47: nothing to store is not an error, and the journal may be
    # cleared only after the database has really taken the bytes.
    if usages:
        db_execute("CALL add_usage_json(:usage_data,:cur_time)", usage_data=json.dumps(usages),cur_time=cur_time.strftime('%Y-%m-%d %H:%M:%S'), commit=True)
    if on_usage_committed is not None:
        try:
            on_usage_committed()
        except Exception:
            logger.exception("watashi: could not clear the usage journal")

    usage_map = {u['uuid']: u for u in usages}
    
    users = db.session.query(User).filter(User.uuid.in_(set(usage_map.keys()))).all()

    all_users_uuids = set()
    for user in users:
        all_users_uuids.add(user.uuid)

        user_before_active = before_enabled_users.get(user.uuid,False)
        user_active = user.is_active

        if not user_before_active and user_active:
            logger.info(f"Enabling disabled client {user.uuid} ")
            user_driver.add_client(user)
            send_bot_message(user)
            apply_changes = True
        elif user_before_active and not user_active:
            logger.info(f"Removing enabled client {user.uuid} ")
            user_driver.remove_client(user)
            send_bot_message(user)
            apply_changes = True

        daily_usage.get(user.added_by, daily_usage[1]).usage += usage_map[user.uuid]['usage']

        # watashi v12.3.64dev: the per-user snapshot the monitoring modal's
        # 7-day wave reads. Cheap upsert of the running total; consecutive
        # totals become per-day deltas in the modal.
        try:
            from watashipanel.models.hwid import snapshot_user_usage
            snapshot_user_usage(user.id, int(user.current_usage or 0))
        except Exception:
            logger.exception("watashi: user usage snapshot failed")

        # watashi v12.3.80dev: credit this round to the devices active in it.
        try:
            from watashipanel.models.hwid import distribute_device_usage
            distribute_device_usage(user.id, usage_map[user.uuid]['usage'], now=cur_time)
        except Exception:
            logger.exception("watashi: per-device usage split failed")

    db.session.commit()

    if len(users) != len(usage_map):
        # check for zombie-users
        check_users = set(before_enabled_users.keys())-all_users_uuids
        all_db_users = {u.uuid for u in db.session.query(User).filter(User.uuid.in_(check_users)).all()}
        zombie_users = check_users-all_db_users

        for uuid in zombie_users:
            logger.info(f"Remove zombiee users {uuid} ")
            user_driver.remove_client(User(uuid=uuid))
            apply_changes = True

    # watashi v12.2.47: a user who runs out of quota while idle never shows up
    # in usage_map again, and a cut-off that failed once was never retried. Sweep
    # the core user list against the database so nobody keeps a finished package.
    try:
        core_only = [uuid for uuid, on in before_enabled_users.items() if on and uuid not in all_users_uuids]
        if core_only:
            for user in db.session.query(User).filter(User.uuid.in_(core_only)).all():
                if not user.is_active:
                    logger.info(f"watashi: cutting off {user.uuid}, its package is finished")
                    user_driver.remove_client(user)
                    apply_changes = True
    except Exception:
        logger.exception("watashi: the idle cut-off sweep failed")

    if apply_changes:
        ws_apply_users_once()

    return {"status": 'success', "comments": usages, "date": hutils.convert.time_to_json(cur_time)}


# def _add_users_usage(users_usage_data: Dict[User, Dict], child_id, sync=False):
#     '''
#     sync: when enabled, it means we have received usages from the parent panel
#     '''
#     res = {}
#     have_change = False
#     before_enabled_users = user_driver.get_enabled_users()
#     daily_usage = {}
#     today = datetime.date.today()
#     changes = False
#     for adm in db.session.query(AdminUser).all():
#         daily_usage[adm.id] = db.session.query(DailyUsage).filter(DailyUsage.date == today, DailyUsage.admin_id == adm.id, DailyUsage.child_id == child_id).first()
#         if daily_usage[adm.id] is None:
#             logger.info(f"creating a new daily usage {today} admin={adm.id} child={child_id}")
#             daily_usage[adm.id] = DailyUsage(date=today, admin_id=adm.id, child_id=child_id)
#             db.session.add(daily_usage[adm.id])
#             changes = True
#         daily_usage[adm.id].online = db.session.query(User).filter(User.added_by == adm.id).filter(func.DATE(User.last_online) == today).count()
#     if changes:
#         db.session.commit()
#     _reset_priodic_usage()

#     # userDetails = {p.user_id: p for p in UserDetail.query.filter(UserDetail.child_id == child_id).all()}
#     for user, uinfo in users_usage_data.items():
#         usage_bytes = uinfo['usage']

#         # UserDetails things
#         # detail = UserDetail(user_id=user.id, child_id=child_id)
#         # detail = userDetails.get(user.id)
#         # if not detail:
#         #     detail = UserDetail(user_id=user.id, child_id=child_id)
#         #     db.session.add(detail)
#         # if uinfo['devices'] != detail.connected_devices:
#         #     detail.connected_devices = uinfo['devices']

#         # Enable the user if isn't already
#         if not before_enabled_users[user.uuid] and user.is_active:
#             logger.info(f"Enabling disabled client {user.uuid} ")
#             user_driver.add_client(user)
#             send_bot_message(user)
#             have_change = True

#         # Check if there's new usage value
#         if not isinstance(usage_bytes, int) or usage_bytes == 0:
#             res[user.uuid] = "No usage"
#         else:
#             # Set new daily usage of the user
#             if sync and daily_usage.get(user.added_by, daily_usage[1]).usage != usage_bytes:
#                 daily_usage.get(user.added_by, daily_usage[1]).usage = usage_bytes
#             else:
#                 daily_usage.get(user.added_by, daily_usage[1]).usage += usage_bytes

#             # Set new current usage of the user
#             if sync and user.current_usage != usage_bytes:
#                 user.current_usage = usage_bytes
#                 # detail.current_usage_GB = in_gig
#             else:
#                 user.current_usage += usage_bytes
#                 # detail.current_usage = detail.current_usage or 0
#                 # detail.current_usage += usage_bytes

#             # Change last online time of the user
#             user.last_online = datetime.datetime.now()
#             # detail.last_online = datetime.datetime.now()

#             # Set start date of user to the current datetime if it hasn't been set already
#             if user.start_date is None:
#                 user.start_date = datetime.date.today()

#             res[user.uuid] = f'{usage_bytes/1000000:0.3f}MB'

#         # Remove user from drivers(singbox, xray, wireguard etc.) if they're inactive
#         # print(before_enabled_users[user.uuid], user.is_active)
#         if before_enabled_users[user.uuid] and not user.is_active:
#             logger.info(f"Removing enabled client {user.uuid} ")

#             user_driver.remove_client(user)
#             have_change = True
#             res[user.uuid] = f"{res[user.uuid]} !OUT of USAGE! Client Removed"

#     db.session.commit()  # type: ignore

#     # Remove invalid users
#     for uuid in before_enabled_users:
#         if uuid in res:
#             continue

#         user = db.session.query(User).filter(User.uuid == uuid).first()
#         if not user:
#             user_driver.remove_client(User(uuid=uuid))
#         elif not user.is_active:
#             user_driver.remove_client(user)

#     # print("------------------", res)
#     # Apply the changes to the drivers
#     if have_change:
#         watashi.quick_apply_users()

#     # Sync the new data with the parent node if the data has not been set by the parent node itself and the current panel is a child panel
#     if not sync and hutils.node.is_child():
#         hutils.node.child.sync_users_usage_with_parent()

#     return {"status": 'success', "comments": res, "date": hutils.convert.time_to_json(datetime.datetime.now())}


def send_bot_message(user):
    if not (hconfig(ConfigEnum.telegram_bot_token) or hutils.node.is_child()):
        return
    if not user.telegram_id:
        return
    from flask_babel import lazy_gettext as _
    from watashipanel.panel.commercial.telegrambot import bot, Usage
    try:
        msg = Usage.get_usage_msg(user.uuid)
        msg = _("User activated!") if user.is_active else _("Package ended!") + "\n" + msg
        bot.send_message(user.telegram_id, msg, reply_markup=Usage.user_keyboard(user.uuid))
    except BaseException:
        pass
