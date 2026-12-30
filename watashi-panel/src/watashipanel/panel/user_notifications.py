# watashi v12.3.40dev: the old project name was taken out of this file (names, paths and links only)
"""
User Notification System
Sends automatic Telegram notifications to users for:
1. Expiry warning (X days before)
2. Usage warning (80% consumed)
3. Subscription ended
"""

import datetime
import json
from celery import shared_task
from loguru import logger

from watashipanel.database import db
from watashipanel.models import User, hconfig, ConfigEnum
from watashipanel import hutils


@shared_task(ignore_result=True)
def check_user_notifications():
    """
    Celery task to check and send notifications to users.
    Only sends to users with telegram_id connected.
    """
    if not hconfig(ConfigEnum.telegram_bot_token):
        return {"status": "skipped", "reason": "No Telegram bot token configured"}

    # watashi v12.2.48: tgbot.py builds the bot with the placeholder token "1:2"
    # and only the web views ever called register_bot(). In this worker the
    # token was dead, so every send answered 404 and nobody was notified.
    if not ws_ensure_bot():
        logger.error("watashi: the telegram bot could not be woken, so no notification was sent")
        return {"status": "skipped", "reason": "the bot could not be woken with the saved token"}

    # while we are awake once an hour anyway, check that the usage
    # accounting is still ticking (the v12.2.47 heartbeat).
    ws_usage_heartbeat_alarm()
    
    results = {
        "expiry_notifications": 0,
        "usage_notifications": 0,
        "finished_notifications": 0,
        "errors": []
    }
    
    try:
        # Get notification settings
        notify_expiry_enable = hconfig(ConfigEnum.notify_expiry_enable)
        notify_usage_enable = hconfig(ConfigEnum.notify_usage_enable)
        notify_finished_enable = hconfig(ConfigEnum.notify_finished_enable)
        
        try:
            notify_expiry_days = int(hconfig(ConfigEnum.notify_expiry_days) or "3")
        except (ValueError, TypeError):
            notify_expiry_days = 3
        
        try:
            notify_usage_percent = int(hconfig(ConfigEnum.notify_usage_percent) or "80")
        except (ValueError, TypeError):
            notify_usage_percent = 80
        
        # Query users with telegram_id (connected to Telegram)
        users_with_telegram = db.session.query(User).filter(
            User.telegram_id != None,
            User.telegram_id != 0
        ).all()
        
        for user in users_with_telegram:
            try:
                # 1. Check expiry notification
                if notify_expiry_enable and not user.notified_expiry:
                    # watashi v12.2.48: 0 < ... skipped the very last day, the day
                    # the warning matters most.
                    if user.is_active and 0 <= user.remaining_days <= notify_expiry_days:
                        send_expiry_notification(user, user.remaining_days)
                        user.notified_expiry = True
                        results["expiry_notifications"] += 1
                
                # 2. Check usage notification (80%)
                if notify_usage_enable and not user.notified_usage_80:
                    if user.usage_limit > 0:
                        usage_percent = (user.current_usage / user.usage_limit) * 100
                        if usage_percent >= notify_usage_percent:
                            send_usage_notification(user, usage_percent)
                            user.notified_usage_80 = True
                            results["usage_notifications"] += 1
                
                # 3. Check subscription finished notification
                if notify_finished_enable and not user.notified_finished:
                    if not user.is_active and user.start_date is not None:
                        send_finished_notification(user)
                        user.notified_finished = True
                        results["finished_notifications"] += 1
                
                # Reset notification flags when user becomes active again
                if user.is_active:
                    if user.notified_finished:
                        user.notified_finished = False
                    # Reset usage notification if usage is reset
                    if user.usage_limit > 0:
                        usage_percent = (user.current_usage / user.usage_limit) * 100
                        # watashi v12.2.48: a hard 50% was wrong for an owner who
                        # warns at 30%; the gap follows the setting now.
                        if usage_percent < max(10, notify_usage_percent - 30):
                            user.notified_usage_80 = False
                    # Reset expiry notification if days increased
                    if user.remaining_days > notify_expiry_days:
                        user.notified_expiry = False
                        
            except Exception as e:
                logger.error(f"Error processing notifications for user {user.uuid}: {e}")
                results["errors"].append(f"{user.name}: {str(e)}")
        
        db.session.commit()
        logger.info(
            "watashi: notifications sent - expiry {}, usage {}, finished {}; "
            "errors {}; telegram users {}".format(
                results["expiry_notifications"], results["usage_notifications"],
                results["finished_notifications"], len(results["errors"]),
                len(users_with_telegram)))
        
    except Exception as e:
        logger.exception(f"Error in check_user_notifications: {e}")
        results["errors"].append(str(e))
    
    return results


def send_expiry_notification(user: User, days_remaining: int):
    """Send expiry warning notification to user"""
    from flask_babel import lazy_gettext as _
    from watashipanel.panel.commercial.telegrambot import bot, Usage
    
    try:
        msg = "⚠️ هشدار پایان اشتراک" + "\n\n"
        msg += f"اشتراک شما تا {days_remaining} روز دیگر تمام می‌شود." + "\n\n"
        msg += ws_usage_block(user)
        
        keyboard = Usage.user_keyboard(user.uuid)
        bot.send_message(user.telegram_id, msg, reply_markup=keyboard)
        logger.info(f"Sent expiry notification to user {user.name} ({user.telegram_id})")
    except Exception as e:
        logger.error(f"Failed to send expiry notification to {user.name}: {e}")
        raise


def send_usage_notification(user: User, usage_percent: float):
    """Send usage warning notification to user"""
    from flask_babel import lazy_gettext as _
    from watashipanel.panel.commercial.telegrambot import bot, Usage
    
    try:
        msg = "📊 هشدار مصرف" + "\n\n"
        msg += f"{usage_percent:.1f}% از حجم خود را مصرف کرده‌اید." + "\n\n"
        msg += ws_usage_block(user)
        
        keyboard = Usage.user_keyboard(user.uuid)
        bot.send_message(user.telegram_id, msg, reply_markup=keyboard)
        logger.info(f"Sent usage notification to user {user.name} ({user.telegram_id})")
    except Exception as e:
        logger.error(f"Failed to send usage notification to {user.name}: {e}")
        raise


def send_finished_notification(user: User):
    """Send subscription ended notification to user"""
    from flask_babel import lazy_gettext as _
    from watashipanel.panel.commercial.telegrambot import bot, Usage
    
    try:
        msg = "❌ اشتراک تمام شد" + "\n\n"
        
        # Determine why subscription ended
        if user.usage_limit > 0 and user.current_usage >= user.usage_limit:
            msg += "حجم شما تمام شده است." + "\n"
        elif user.remaining_days < 0:
            msg += "زمان اشتراک شما تمام شد." + "\n"
        else:
            msg += "اشتراک شما به پایان رسید." + "\n"
        
        msg += "\n" + "برای ادامهٔ استفاده از سرویس، اشتراک خود را تمدید کنید." + "\n\n"
        msg += ws_usage_block(user)
        
        keyboard = Usage.user_keyboard(user.uuid)
        bot.send_message(user.telegram_id, msg, reply_markup=keyboard)
        logger.info(f"Sent finished notification to user {user.name} ({user.telegram_id})")
    except Exception as e:
        logger.error(f"Failed to send finished notification to {user.name}: {e}")
        raise


# ---------------------------------------------------------------------------
# watashi v12.2.48 helpers
# ---------------------------------------------------------------------------


def ws_ensure_bot() -> bool:
    """Make sure the TeleBot in THIS process carries the real token.

    tgbot.py builds the object with the placeholder token "1:2"; register_bot()
    is what turns it into a real bot. The web side calls that, the celery worker
    never did. We call it here without touching the webhook, because the webhook
    belongs to the web side.
    """
    try:
        from watashipanel.panel.commercial.telegrambot import bot, register_bot
    except Exception as e:
        logger.error(f"watashi: the telegram bot module could not be loaded ({e})")
        return False
    token = hconfig(ConfigEnum.telegram_bot_token)
    if not token:
        return False
    if bot.token != token or not bot.username:
        register_bot()
    if bot.token != token:
        bot.token = token
    return bool(bot.token) and bot.token != "1:2"


def ws_usage_block(user) -> str:
    """The usage summary, with a plain fallback.

    Usage.get_usage_msg() needs a domain and an app context; on a fresh panel it
    raises IndexError on Domain.get_domains()[0] and took the whole notification
    down with it. A short line is better than no message at all.
    """
    try:
        from watashipanel.panel.commercial.telegrambot import Usage
        return Usage.get_usage_msg(user.uuid)
    except Exception as e:
        logger.warning(f"watashi: the usage message could not be built for {user.uuid} ({e})")
        try:
            return "{:.2f} GB / {:.2f} GB".format(user.current_usage_GB, user.usage_limit_GB)
        except Exception:
            return ""


def ws_notify_admins(text: str) -> int:
    """One short message to every super admin who connected the bot."""
    if not ws_ensure_bot():
        return 0
    sent = 0
    try:
        from watashipanel.models import AdminUser, AdminMode
        from watashipanel.panel.commercial.telegrambot import bot
        for admin in db.session.query(AdminUser).filter(
                AdminUser.mode == AdminMode.super_admin,
                AdminUser.telegram_id.isnot(None),
                AdminUser.telegram_id != 0).all():
            try:
                bot.send_message(admin.telegram_id, text)
                sent += 1
            except Exception as e:
                logger.error(f"watashi: an admin could not be reached on telegram ({e})")
    except Exception as e:
        logger.exception(f"watashi: the admin notification failed ({e})")
    return sent


def ws_usage_heartbeat_alarm(max_missed: int = 10) -> bool:
    """Report a frozen usage accounting instead of staying silent.

    v12.2.47 stamps ws:usage:last-run on every usage run. If that stamp is far
    older than the configured interval, nobody is being counted and nobody is
    being cut off, while people keep downloading.
    """
    try:
        from watashipanel.panel import usage as ws_usage
        from watashipanel.cache import redis_client
        raw = redis_client.get(ws_usage.WS_LAST_RUN_KEY)
        if not raw:
            return False
        last = float(raw.decode() if isinstance(raw, bytes) else raw)
        interval = ws_usage.ws_usage_interval()
        idle = datetime.datetime.now().timestamp() - last
        if idle > max(600, interval * max_missed):
            logger.error(f"watashi: the usage accounting has not run for {idle / 60:.0f} minute(s)")
            ws_notify_admins(
                "⚠️ واتاشی: محاسبهٔ مصرف به‌مدت "
                f"{idle / 60:.0f} دقیقه اجرا نشده است. لطفاً watashi-panel-background-tasks را بررسی کنید.")
            return True
    except Exception as e:
        logger.warning(f"watashi: the usage heartbeat could not be read ({e})")
    return False


def ws_send_test_notification(uuid: str = None) -> dict:
    """Send one test message, so the bot can be proved without waiting for 80%.

    Used by the "Send a test notification" button on the actions page and by
    `watashi-panel-cli test-notification`.
    """
    out = {"bot": False, "admins": 0, "user": None, "errors": []}
    if not hconfig(ConfigEnum.telegram_bot_token):
        out["errors"].append("توکن ربات تلگرام ذخیره نشده است")
        return out
    if not ws_ensure_bot():
        out["errors"].append("اتصال ربات با توکن ذخیره‌شده برقرار نشد")
        return out
    out["bot"] = True
    when = datetime.datetime.now().strftime("%Y-%m-%d %H:%M:%S")
    text = f"نوتیفیکیشن آزمایشی واتاشی\n{when}\nنوتیفیکیشن‌های تلگرام فعال هستند."
    if uuid:
        user = User.by_uuid(uuid)
        if not user:
            out["errors"].append("کاربری با این UUID یافت نشد")
        elif not user.telegram_id:
            out["errors"].append("این کاربر ربات را متصل نکرده است")
        else:
            try:
                from watashipanel.panel.commercial.telegrambot import bot
                bot.send_message(user.telegram_id, text + "\n\n" + ws_usage_block(user))
                out["user"] = user.name
            except Exception as e:
                out["errors"].append(str(e))
    out["admins"] = ws_notify_admins(text)
    if not out["admins"] and not out["user"]:
        out["errors"].append("هنوز کسی ربات را متصل نکرده است: ربات را باز کنید و روی Start بزنید")
    return out


# ---------------------------------------------------------------------------
# Admin status-change notifications (limited / expired / disabled / active)
# ---------------------------------------------------------------------------

WS_ADMIN_STATUS_KEY = "ws:admin-status-state"
_ADMIN_STATUS_HEADERS = {
    "limited": ("🪫 #حجم_تمام", "حجم مصرف تمام شد در"),
    "expired": ("⏳ #منقضی", "منقضی شد در"),
    "disabled": ("🚫 #مسدود", "مسدود شد در"),
    "active": ("✅ #فعال", "فعال شد در"),
}


def _ws_user_status_key(user) -> str:
    if not getattr(user, 'enable', True):
        return 'disabled'
    try:
        if user.remaining_days < 0:
            return 'expired'
    except Exception:
        pass
    if (getattr(user, 'current_usage', 0) or 0) >= (getattr(user, 'usage_limit', 0) or 0):
        return 'limited'
    # On-hold users (start_date is None) also report is_active, so without
    # this key the on_hold -> active transition never diffs and the
    # activation notification is lost. 'on_hold' has no header on purpose:
    # entering hold stays silent (and existing holds seeded as 'active'
    # convert silently), while activation to 'active' fires.
    if getattr(user, 'start_date', None) is None:
        return 'on_hold'
    return 'active' if getattr(user, 'is_active', False) else 'inactive'


def _admin_human_bytes(value):
    try:
        amount = float(value or 0)
    except (TypeError, ValueError):
        amount = 0.0
    for unit in ("B", "KB", "MB", "GB", "TB", "PB"):
        if amount < 1024.0 or unit == "PB":
            break
        amount /= 1024.0
    return f"{amount:.2f} {unit}"


def _admin_status_text(user, status_key, when=None):
    import html as _html
    title, event_label = _ADMIN_STATUS_HEADERS.get(
        status_key, (str(status_key).title(), "تغییر وضعیت در")
    )
    event_time = (when or datetime.datetime.now()).strftime("%Y-%m-%d %H:%M")
    name = getattr(user, 'name', None) or getattr(user, 'username', None) or 'ناشناس'
    try:
        limit_gb = float(getattr(user, 'usage_limit_GB', 0) or 0)
    except (TypeError, ValueError):
        limit_gb = 0.0
    limit_text = 'نامحدود' if limit_gb >= 1_000_000 else f"{limit_gb:.1f} GB"
    used_text = _admin_human_bytes(getattr(user, 'current_usage', 0))
    try:
        package_days = int(getattr(user, 'package_days', 0) or 0)
    except (TypeError, ValueError):
        package_days = 0
    if getattr(user, 'start_date', None) is None:
        expiry_text = '—'
    elif package_days >= 10000:
        expiry_text = 'هرگز'
    else:
        try:
            expiry_text = (user.start_date + datetime.timedelta(days=package_days)).strftime("%Y-%m-%d %H:%M")
        except Exception:
            expiry_text = '—'
    return (
        f"{title}\n"
        f"{'➖' * 10}\n"
        f"نام کاربری : <code>{_html.escape(str(name))}</code>\n"
        f"🕒 {event_label} : {event_time}\n"
        f"📶 سقف حجم : {limit_text}\n"
        f"📊 حجم مصرف‌شده : {used_text}\n"
        f"📅 تاریخ انقضا : {expiry_text}"
    )

def _admin_status_keyboard(user):
    try:
        from telebot import types
        return types.InlineKeyboardMarkup(keyboard=[[
            types.InlineKeyboardButton(
                text="👤 مشاهده کارت کاربر",
                callback_data=f"user_info {user.uuid} 1",
            )
        ]])
    except Exception:
        return None


def _notify_admins_status(user, status_key) -> int:
    if not ws_ensure_bot():
        return 0
    from watashipanel.models import AdminUser, AdminMode
    from watashipanel.panel.commercial.telegrambot import bot

    text = _admin_status_text(user, status_key)
    targets = []
    seen = set()
    try:
        admins = db.session.query(AdminUser).filter(
            AdminUser.mode == AdminMode.super_admin,
            AdminUser.telegram_id.isnot(None),
            AdminUser.telegram_id != 0).all()
        for admin in admins:
            chat_id = int(admin.telegram_id)
            if chat_id not in seen:
                seen.add(chat_id)
                targets.append(chat_id)
    except Exception:
        pass
    try:
        wanted = str(hconfig(ConfigEnum.telegram_admin_chat_id) or '').strip()
        if wanted.isdigit():
            chat_id = int(wanted)
            if chat_id not in seen:
                seen.add(chat_id)
                targets.append(chat_id)
    except Exception:
        pass
    sent = 0
    for chat_id in targets:
        try:
            bot.send_message(chat_id, text)
            sent += 1
        except Exception as e:
            logger.error(f"watashi: admin status notification failed ({e})")
    return sent


def check_admin_status_changes() -> dict:
    """Diff every user's status against the last tick (Redis-backed state,
    written under the usage task's lock) and notify admins when a user
    becomes limited/expired/disabled/active. The first run only seeds state."""
    from watashipanel.cache import redis_client

    result = {"seeded": False, "events": 0, "sent": 0}
    try:
        # Always compare fresh rows; calls from bot/web actions share a session
        # that may still hold objects loaded before the commit.
        db.session.expire_all()
    except Exception:
        pass
    users = db.session.query(User).all()
    current = {}
    for user in users:
        try:
            current[str(user.id)] = _ws_user_status_key(user)
        except Exception:
            continue

    try:
        raw = redis_client.get(WS_ADMIN_STATUS_KEY)
    except Exception as e:
        logger.warning(f"watashi: admin status state read failed ({e})")
        return result
    previous = {}
    if raw:
        try:
            previous = json.loads(raw.decode() if isinstance(raw, bytes) else raw)
        except Exception:
            previous = {}

    seeded_now = not previous
    events = []
    if seeded_now:
        result["seeded"] = True
        logger.info(f"watashi: admin status state seeded with {len(current)} users (no notifications)")
    else:
        for user in users:
            key = current.get(str(user.id))
            prev = previous.get(str(user.id))
            if key in _ADMIN_STATUS_HEADERS and prev is not None and prev != key:
                events.append((user, key))

    try:
        redis_client.set(WS_ADMIN_STATUS_KEY, json.dumps(current))
    except Exception as e:
        logger.warning(f"watashi: admin status state write failed ({e})")
        return result

    if seeded_now or not events:
        return result

    for user, key in events:
        result["events"] += 1
        try:
            result["sent"] += _notify_admins_status(user, key)
        except Exception as e:
            logger.error(f"watashi: admin status notification for {getattr(user, 'name', user.id)} failed ({e})")
    if result["events"]:
        logger.info(f"watashi: admin status notifications events={result['events']} sent={result['sent']}")
    return result
