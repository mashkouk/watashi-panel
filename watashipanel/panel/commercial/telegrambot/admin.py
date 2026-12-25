# watashi v12.3.40dev: the old project name was taken out of this file (names, paths and links only)
from flask_babel import force_locale
from flask_babel import gettext as _
from telebot import types
import datetime
import random
import re
import string
import threading

from watashipanel.database import db
from watashipanel.panel import watashi
from watashipanel.models import *
from watashipanel import hutils
from . import bot


def resolve_admin_sender(chat_id):
    admin_user = AdminUser.query.filter(AdminUser.telegram_id == chat_id).first()
    if not admin_user:
        configured = str(hconfig(ConfigEnum.telegram_admin_id) or "").strip()
        if configured.isdigit() and int(configured) == chat_id:
            admin_user = AdminUser.query.filter(AdminUser.mode == AdminMode.super_admin).order_by(AdminUser.id).first()
            if admin_user:
                admin_user.telegram_id = chat_id
                db.session.commit()
    return admin_user


@bot.message_handler(commands=['start'], func=lambda message: "admin" in message.text)
def send_welcome(message):
    text = message.text
    # print("dddd",text)
    uuid = text.split()[1].split("_")[1] if len(text.split()) > 1 else None
    if hutils.auth.is_uuid_valid(uuid):
        admin_user = AdminUser.by_uuid(uuid)
        if admin_user:
            admin_user.telegram_id = message.chat.id
            db.session.commit()
    else:
        admin_user = resolve_admin_sender(message.chat.id)

    if admin_user:
        with force_locale(admin_user.lang or hconfig(ConfigEnum.admin_lang)):
            start_admin(message)
        return
    bot.reply_to(message, "error")


def start_admin(message):

    bot.reply_to(message, _("bot.admin_welcome"), reply_markup=admin_keyboard_main())


def get_admin_by_tgid(message):

    tgid = message.chat.id
    return AdminUser.query.filter(AdminUser.telegram_id == tgid).first()


def admin_keyboard_main():

    return types.InlineKeyboardMarkup(keyboard=[
        [
            types.InlineKeyboardButton(
                text="🖥️ " + _("System info"),
                callback_data='adm:system'
            ),
            types.InlineKeyboardButton(
                text="⚙️ " + _("Apply changes"),
                callback_data='adm:apply'
            ),
        ],
        [
            types.InlineKeyboardButton(
                text="💾 " + _("Backup"),
                callback_data='adm:backup'
            ),
            types.InlineKeyboardButton(
                text="👥 " + _("Users"),
                callback_data='adm:users:1'
            ),
        ],
        [
            types.InlineKeyboardButton(
                text="🔍 " + _("Search user"),
                callback_data='adm:search'
            )
        ],
        [
            types.InlineKeyboardButton(
                text="➕ " + _("Create user"),
                callback_data='adm:create'
            ),
            types.InlineKeyboardButton(
                text="➕ " + _("Bulk create users"),
                callback_data='adm:create_bulk'
            ),
        ],
    ]
    )


def admin_keyboard_gig(old_action):
    def keyboard(gig):
        return types.InlineKeyboardButton(
            text=f"{gig} GB",
            callback_data=f"{old_action} {gig}"
        )
    return types.InlineKeyboardMarkup(keyboard=[
        [keyboard(i) for i in range(1, 5)],
        [keyboard(5 * i) for i in range(1, 5)],
        [keyboard(50 * i) for i in range(1, 5)]
    ]
    )


def admin_keyboard_days(old_action):
    def keyboard(days):
        return types.InlineKeyboardButton(
            text=f"{days}",
            callback_data=f"{old_action} {days}"
        )
    return types.InlineKeyboardMarkup(keyboard=[
        [keyboard(i) for i in range(1, 16, 3)],
        [keyboard(30 * i) for i in range(1, 5)]
    ]
    )


def admin_keyboard_count(old_action):
    def keyboard(count):
        return types.InlineKeyboardButton(
            text=f"{count}",
            callback_data=f"{old_action} {count}"
        )
    return types.InlineKeyboardMarkup(keyboard=[
        [keyboard(i) for i in range(1, 5)],
        [keyboard(i * 5) for i in range(1, 5)],
        [keyboard(i * 50) for i in range(1, 5)]
    ]
    )


def admin_keyboard_domain(old_action):
    def keyboard(domain):
        return types.InlineKeyboardButton(
            text=f"{domain.alias or domain.domain}",
            callback_data=f"{old_action} {domain.id}"
        )
    return types.InlineKeyboardMarkup(keyboard=[
        [keyboard(d)]
        for d in Domain.get_domains()
    ]
    )


@bot.callback_query_handler(func=lambda call: call.data.startswith(f'create_package'))
def create_package(call):  # <- passes a CallbackQuery type object to your function
    admin = get_admin_by_tgid(call.message)
    if not (admin):
        return
    with force_locale(admin.lang or hconfig(ConfigEnum.admin_lang)):
        try:
            splt = call.data.split(" ")
            if len(splt) == 1:
                new_text = _("package size?")
                bot.edit_message_text(new_text, call.message.chat.id, call.message.message_id, reply_markup=admin_keyboard_gig(call.data))
                bot.answer_callback_query(call.id, text=_("Ok"), show_alert=False, cache_time=1)
            elif len(splt) == 2:
                new_text = _("package days?")
                bot.edit_message_text(new_text, call.message.chat.id, call.message.message_id, reply_markup=admin_keyboard_days(call.data))
                bot.answer_callback_query(call.id, text=_("Ok"), show_alert=False, cache_time=1)
            elif len(splt) == 3:
                new_text = _("How many?")
                bot.edit_message_text(new_text, call.message.chat.id, call.message.message_id, reply_markup=admin_keyboard_count(call.data))
                bot.answer_callback_query(call.id, text=_("Ok"), show_alert=False, cache_time=1)
            elif len(splt) == 4:
                new_text = _("Domain?")
                bot.edit_message_text(new_text, call.message.chat.id, call.message.message_id, reply_markup=admin_keyboard_domain(call.data))
                bot.answer_callback_query(call.id, text=_("Ok"), show_alert=False, cache_time=1)
            elif len(splt) == 5:
                gig = int(splt[1])
                days = int(splt[2])
                count = int(splt[3])
                domain = int(splt[4])
                new_text = _("Please Wait")
                bot.edit_message_text(new_text, call.message.chat.id, call.message.message_id, reply_markup=None)
                domain = Domain.query.filter(Domain.id == domain).first()
                from . import Usage
                admin_id = admin.id
                admin_name = admin.name
                for i in range(1, count + 1):
                    new_text = _("Please Wait") + f' {i}/{count}'
                    bot.edit_message_text(new_text, call.message.chat.id, call.message.message_id, reply_markup=None)
                    user = User(package_days=days, usage_limit_GB=gig, name=f"{admin_name} auto {i}  {datetime.date.today()}", added_by=admin_id)
                    db.session.add(user)
                    db.session.commit()
                    # bot.send_message(call.message.chat.id,f"Days: {days}     Limit: {gig}GB
                    # #{i}\n\n
                    # https://{domain.domain}/{hconfig(ConfigEnum.proxy_path)}/{user.uuid}/",reply_markup=Usage.user_keyboard(user.uuid))
                    with force_locale(user.lang or hconfig(ConfigEnum.lang)):
                        bot.send_message(call.message.chat.id, Usage.get_usage_msg(user.uuid, domain), reply_markup=Usage.user_keyboard(user.uuid))

                # db.session.commit()
                new_text = _("Finished")
                bot.edit_message_text(new_text, call.message.chat.id, call.message.message_id, reply_markup=admin_keyboard_main())
                bot.answer_callback_query(call.id, text=_("Ok"), show_alert=False, cache_time=1)
                from watashipanel.panel import usage
                usage.update_local_usage()
                watashi.quick_apply_users()

        except Exception as e:
            print(e)
            # import traceback
            # traceback.print_stack()
            # new_text=f"Error {e}"
            # bot.edit_message_text(new_text, call.message.chat.id, call.message.message_id,reply_markup=admin_keyboard_main())
            # bot.answer_callback_query(call.id,cache_time =1)


def _admin_by_tgid(tgid):
    return AdminUser.query.filter(AdminUser.telegram_id == tgid).first()


def _answer(call, **kwargs):
    """Best-effort callback answer: an expired query must not kill the handler."""
    try:
        bot.answer_callback_query(call.id, **kwargs)
    except Exception:
        pass


def _edit_quiet(chat_id, message_id, text, reply_markup=None):
    try:
        bot.edit_message_text(text, chat_id, message_id, reply_markup=reply_markup)
        return
    except Exception as exc:
        if "message is not modified" in str(exc):
            return
        if "Too Many Requests" in str(exc):
            try:
                import time as _time

                retry_after = 1
                try:
                    retry_after = int(exc.result_json["parameters"]["retry_after"])
                except Exception:
                    pass
                _time.sleep(min(retry_after, 3) + 0.1)
                bot.edit_message_text(text, chat_id, message_id, reply_markup=reply_markup)
                return
            except Exception:
                pass
        try:
            bot.delete_message(chat_id, message_id)
        except Exception:
            pass
        bot.send_message(chat_id, text, reply_markup=reply_markup)


def _guard_admin_call(call):
    admin = _admin_by_tgid(call.from_user.id)
    if not admin:
        _answer(call, text="⛔", show_alert=True, cache_time=1)
        return None
    return admin


def _back_row():
    return [types.InlineKeyboardButton(text="🔙 " + _("Back"), callback_data="adm:menu")]


_sysinfo_cache = {}
_sysinfo_thread = None
_sysinfo_thread_lock = threading.Lock()


def _sysinfo_sampler_loop():
    import time as _time

    global _sysinfo_cache
    prev_total, prev_idle = _cpu_times()
    prev_rx, prev_tx = _net_totals()
    prev_t = _time.monotonic()
    while True:
        _time.sleep(1)
        cur_total, cur_idle = _cpu_times()
        cur_rx, cur_tx = _net_totals()
        now = _time.monotonic()
        elapsed = max(now - prev_t, 0.001)
        cpu_delta = cur_total - prev_total
        cpu_usage = _sysinfo_cache.get("cpu_usage", 0.0)
        if cpu_delta > 0:
            cpu_usage = max(0.0, min(100.0, (1 - (cur_idle - prev_idle) / cpu_delta) * 100))
        _sysinfo_cache = {
            "t": now, "cpu_total": cur_total, "cpu_idle": cur_idle,
            "rx": cur_rx, "tx": cur_tx, "cpu_usage": cpu_usage,
            "down_speed": max(0, cur_rx - prev_rx) / elapsed,
            "up_speed": max(0, cur_tx - prev_tx) / elapsed,
        }
        prev_total, prev_idle, prev_rx, prev_tx, prev_t = cur_total, cur_idle, cur_rx, cur_tx, now


def _ensure_sysinfo_sampler():
    global _sysinfo_thread
    if _sysinfo_thread is not None and _sysinfo_thread.is_alive():
        return
    with _sysinfo_thread_lock:
        if _sysinfo_thread is None or not _sysinfo_thread.is_alive():
            _sysinfo_thread = threading.Thread(target=_sysinfo_sampler_loop, daemon=True, name="sysinfo-sampler")
            _sysinfo_thread.start()


def _status_counts():
    from .Usage import _status_key

    counts = {"active": 0, "expired": 0, "disabled": 0, "limited": 0, "onhold": 0, "active_started": 0}
    for user in User.query.all():
        key = _status_key(user)
        if key in counts:
            counts[key] += 1
        would_be_active = (
            bool(user.enable)
            and user.remaining_days >= 0
            and (user.current_usage or 0) < (user.usage_limit or 0)
        )
        if user.start_date is None and would_be_active:
            counts["onhold"] += 1
        elif user.start_date is not None and key == "active":
            counts["active_started"] += 1
    counts["total"] = User.query.count()
    counts["disabled_expired"] = counts["total"] - counts["active_started"] - counts["onhold"]
    counts["online"] = User.query.filter(
        User.last_online >= datetime.datetime.now() - datetime.timedelta(minutes=1)
    ).count()
    return counts


def _fmt_bytes(value):
    n = float(value or 0)
    for unit in ("B", "KB", "MB", "GB", "TB", "PB"):
        if n < 1024 or unit == "PB":
            return f"{n:.0f} {unit}" if unit == "B" else f"{n:.2f} {unit}"
        n /= 1024
    return f"{n:.2f} PB"


def _cpu_times():
    try:
        with open("/proc/stat", encoding="utf-8") as fh:
            parts = fh.readline().split()
        values = [int(x) for x in parts[1:]]
        idle = values[3] + (values[4] if len(values) > 4 else 0)
        return sum(values), idle
    except Exception:
        return 0, 0


def _net_totals():
    rx = tx = 0
    try:
        with open("/proc/net/dev", encoding="utf-8") as fh:
            for line in fh:
                if ":" not in line:
                    continue
                iface, data = line.split(":", 1)
                if iface.strip() == "lo":
                    continue
                fields = data.split()
                if len(fields) >= 9:
                    rx += int(fields[0])
                    tx += int(fields[8])
    except Exception:
        pass
    return rx, tx


def _system_info_text():
    import os
    import shutil
    import time

    mem = {}
    try:
        for line in open("/proc/meminfo", encoding="utf-8"):
            parts = line.split()
            if len(parts) >= 2 and parts[0].endswith(":"):
                try:
                    mem[parts[0][:-1]] = int(parts[1]) * 1024
                except ValueError:
                    pass
    except OSError:
        pass
    mem_total = mem.get("MemTotal", 0)
    mem_free = mem.get("MemFree", 0)
    if "MemAvailable" in mem and "Buffers" not in mem:
        mem_used = max(0, mem_total - mem["MemAvailable"])
    else:
        cached = mem.get("Cached", 0) + mem.get("SReclaimable", 0) - mem.get("Shmem", 0)
        mem_used = max(0, mem_total - mem_free - mem.get("Buffers", 0) - cached)

    # CPU%/speeds come from a background 1s sampler thread, cached by this
    # process and at most ~1s old, so taps are instant yet still based on
    # a real 1s window (like top/psutil). Only before the first background
    # sample lands does this call take its own fixed 1s sample.
    _ensure_sysinfo_sampler()
    rx1, tx1 = _net_totals()
    cached = _sysinfo_cache
    if cached and time.monotonic() - cached.get("t", 0) < 5:
        cpu_usage = cached["cpu_usage"]
        down_speed = cached["down_speed"]
        up_speed = cached["up_speed"]
    else:
        cpu_total0, cpu_idle0 = _cpu_times()
        rx0, tx0 = rx1, tx1
        started = time.monotonic()
        time.sleep(1)
        cpu_total1, cpu_idle1 = _cpu_times()
        rx1, tx1 = _net_totals()
        elapsed = max(time.monotonic() - started, 0.001)
        cpu_delta = cpu_total1 - cpu_total0
        cpu_usage = 0.0
        if cpu_delta > 0:
            cpu_usage = max(0.0, min(100.0, (1 - (cpu_idle1 - cpu_idle0) / cpu_delta) * 100))
        down_speed = max(0, rx1 - rx0) / elapsed
        up_speed = max(0, tx1 - tx0) / elapsed

    try:
        uptime_s = int(float(open("/proc/uptime", encoding="utf-8").read().split()[0]))
    except (OSError, ValueError, IndexError):
        uptime_s = 0
    disk = shutil.disk_usage("/")
    counts = _status_counts()
    sep = "➖" * 7
    gb = 1024 ** 3
    return "\n".join([
        "🖥️ <b>" + _("System info") + "</b>",
        "",
        f"🎛 {_('CPU cores')}: <code>{os.cpu_count() or '-'}</code>",
        f"🖥 {_('CPU usage')}: <code>{cpu_usage:.1f}%</code>",
        sep,
        f"📊 {_('Total memory')}: <code>{_fmt_bytes(mem_total)}</code>",
        f"📈 {_('Used memory')}: <code>{_fmt_bytes(mem_used)}</code>",
        f"📉 {_('Free memory')}: <code>{_fmt_bytes(mem_free)}</code>",
        sep,
        f"📦 <b>{_('Disk')}:</b> <code>{disk.used / gb:.1f} / {disk.total / gb:.1f} GB</code> ({disk.free / gb:.1f} GB {_('free')})",
        sep,
        f"⬇️ {_('Download traffic')}: <code>{_fmt_bytes(rx1)}</code>",
        f"⬆️ {_('Upload traffic')}: <code>{_fmt_bytes(tx1)}</code>",
        f"↕️ {_('Total traffic')}: <code>{_fmt_bytes(rx1 + tx1)}</code>",
        sep,
        f"👥 {_('Total users')}: <code>{counts['total']}</code>",
        f"🟢 {_('Active users')}: <code>{counts['active_started']}</code>",
        f"🟡 {_('Online users')}: <code>{counts['online']}</code>",
        f"🟣 {_('On hold')}: <code>{counts['onhold']}</code>",
        f"🔴 {_('Disabled/expired')}: <code>{counts['disabled_expired']}</code>",
        sep,
        f"⏫ {_('Upload speed')}: <code>{_fmt_bytes(up_speed)}/s</code>",
        f"⏬ {_('Download speed')}: <code>{_fmt_bytes(down_speed)}/s</code>",
        sep,
        f"⏱️ <b>{_('Uptime')}:</b> <code>{uptime_s // 86400}d {(uptime_s % 86400) // 3600}h</code>",
    ])

_STATUS_ICONS = {"active": "✅", "inactive": "⏸️", "expired": "⏳", "limited": "🔴", "disabled": "⛔"}


def _user_row_button(user):
    from .Usage import _status_key

    icon = _STATUS_ICONS.get(_status_key(user), "👤")
    limit = float(user.usage_limit_GB or 0)
    percent = (float(user.current_usage_GB or 0) / limit * 100) if limit > 0 else 0.0
    label = user.name or user.username or str(user.uuid)[:8]
    return types.InlineKeyboardButton(
        text=f"{icon} {label} • {percent:.0f}%",
        callback_data=f"adm:user:{user.id}",
    )


def _users_keyboard(users, page, total_pages):
    rows = [[_user_row_button(u)] for u in users]
    if total_pages > 1:
        nav = []
        if page > 1:
            nav.append(types.InlineKeyboardButton(text="◀️", callback_data=f"adm:users:{page - 1}"))
        nav.append(types.InlineKeyboardButton(text=f"{page} / {total_pages}", callback_data=f"adm:users:{page}"))
        if page < total_pages:
            nav.append(types.InlineKeyboardButton(text="▶️", callback_data=f"adm:users:{page + 1}"))
        rows.append(nav)
    rows.append(_back_row())
    return types.InlineKeyboardMarkup(keyboard=rows)


def _users_page(page: int):
    total = User.query.count()
    total_pages = max(1, (total + 9) // 10)
    page = max(1, min(page, total_pages))
    users = User.query.order_by(User.id.desc()).offset((page - 1) * 10).limit(10).all()
    text = f"👥 <b>{_('Users')}</b> — {_('Page')} {page} / {total_pages}"
    return text, _users_keyboard(users, page, total_pages)


def _send_search_results(chat_id, query_text):
    q = (query_text or "").strip()
    conditions = [
        User.name.ilike(f"%{q}%"),
        User.username.ilike(f"%{q}%"),
        User.uuid.ilike(f"%{q}%"),
    ]
    if q.lstrip("-").isdigit():
        conditions.append(User.telegram_id == int(q))
    results = User.query.filter(db.or_(*conditions)).order_by(User.id.desc()).limit(10).all()
    if not results:
        bot.send_message(chat_id, _("No user found"))
        return
    rows = [[_user_row_button(u)] for u in results]
    rows.append(_back_row())
    bot.send_message(
        chat_id,
        f"🔍 <b>{_('Search results')}</b> ({len(results)}):",
        reply_markup=types.InlineKeyboardMarkup(keyboard=rows),
    )


def _search_step(message):
    admin = _admin_by_tgid(message.from_user.id)
    if not admin:
        return
    with force_locale(admin.lang or hconfig(ConfigEnum.admin_lang)):
        _send_search_results(message.chat.id, message.text or "")


@bot.callback_query_handler(func=lambda call: bool(call.data) and call.data == "adm:menu")
def _admin_menu_callback(call):
    admin = _guard_admin_call(call)
    if not admin:
        return
    with force_locale(admin.lang or hconfig(ConfigEnum.admin_lang)):
        _edit_quiet(call.message.chat.id, call.message.message_id, _("bot.admin_welcome"), reply_markup=admin_keyboard_main())
    _answer(call, cache_time=1)


@bot.callback_query_handler(func=lambda call: bool(call.data) and call.data == "adm:system")
def _admin_system_callback(call):
    admin = _guard_admin_call(call)
    if not admin:
        return
    # Answer first: the info text samples CPU/network over a short window,
    # and the button spinner should not wait for that plus the edit roundtrip.
    _answer(call, cache_time=1)
    with force_locale(admin.lang or hconfig(ConfigEnum.admin_lang)):
        keyboard = types.InlineKeyboardMarkup(keyboard=[
            [types.InlineKeyboardButton(text="🔄 " + _("Refresh"), callback_data="adm:system")],
            _back_row(),
        ])
        _edit_quiet(call.message.chat.id, call.message.message_id, _system_info_text(), reply_markup=keyboard)


def _backup_thread_main(app_obj, chat_id):
    import os

    with app_obj.app_context():
        result = {}
        try:
            from watashipanel.panel.cli import backup_task

            result = backup_task(force=True) or {}
        except Exception:
            result = {"status": "failed"}
        try:
            admin = AdminUser.query.filter(AdminUser.telegram_id == chat_id).first()
            if result.get("status") == "ok" and result.get("file"):
                if result.get("reused") or not admin or admin.mode != AdminMode.super_admin:
                    with open(result["file"], "rb") as document:
                        bot.send_document(chat_id, document, visible_file_name=os.path.basename(result["file"]), caption="Backup")
            elif result.get("status") == "failed":
                with force_locale((admin.lang if admin else None) or hconfig(ConfigEnum.admin_lang)):
                    bot.send_message(chat_id, "❌ " + _("Backup failed"))
        except Exception:
            pass


@bot.callback_query_handler(func=lambda call: bool(call.data) and call.data == "adm:backup")
def _admin_backup_callback(call):
    admin = _guard_admin_call(call)
    if not admin:
        return
    from flask import current_app

    _answer(call, cache_time=1)
    with force_locale(admin.lang or hconfig(ConfigEnum.admin_lang)):
        bot.send_message(call.message.chat.id, "💾 " + _("Creating backup..."))
    import threading

    threading.Thread(
        target=_backup_thread_main,
        args=(current_app._get_current_object(), call.message.chat.id),
        daemon=True,
    ).start()


@bot.callback_query_handler(func=lambda call: bool(call.data) and call.data == "adm:apply")
def _admin_apply_callback(call):
    admin = _guard_admin_call(call)
    if not admin:
        return
    from watashipanel.panel.run_commander import Command, commander

    try:
        commander(Command.apply)
    except Exception:
        _answer(call, text="⛔", show_alert=True, cache_time=1)
        return
    _answer(call, cache_time=1)
    with force_locale(admin.lang or hconfig(ConfigEnum.admin_lang)):
        bot.send_message(call.message.chat.id, "⚙️ " + _("Applying..."))


@bot.callback_query_handler(func=lambda call: bool(call.data) and call.data.startswith("adm:users:"))
def _admin_users_callback(call):
    admin = _guard_admin_call(call)
    if not admin:
        return
    try:
        page = int(call.data.rsplit(":", 1)[-1])
    except ValueError:
        page = 1
    with force_locale(admin.lang or hconfig(ConfigEnum.admin_lang)):
        text, keyboard = _users_page(page)
        _edit_quiet(call.message.chat.id, call.message.message_id, text, reply_markup=keyboard)
    _answer(call, cache_time=1)


@bot.callback_query_handler(func=lambda call: bool(call.data) and call.data.startswith("adm:user:"))
def _admin_user_detail_callback(call):
    admin = _guard_admin_call(call)
    if not admin:
        return
    try:
        bot.clear_step_handler_by_chat_id(call.message.chat.id)
    except Exception:
        pass
    try:
        user_id = int(call.data.rsplit(":", 1)[-1])
    except ValueError:
        _answer(call, text="⛔", show_alert=True, cache_time=1)
        return
    user = User.by_id(user_id)
    if not user:
        _answer(call, text="⛔", show_alert=True, cache_time=1)
        return
    with force_locale(admin.lang or hconfig(ConfigEnum.admin_lang)):
        if getattr(call.message, "photo", None):
            caption, link = _created_user_text_and_link(user, detail=True)
            keyboard = _created_card_keyboard(user, link, detail=True)
            try:
                bot.edit_message_caption(caption, call.message.chat.id, call.message.message_id, reply_markup=keyboard)
            except Exception as exc:
                if "message is not modified" not in str(exc):
                    raise
        else:
            _send_created_user(call.message.chat.id, user, detail=True)
            try:
                bot.delete_message(call.message.chat.id, call.message.message_id)
            except Exception:
                pass
    _answer(call, cache_time=1)


# --- user edit (days / volume, separately or reset) ---
_uedit_state = {}


def _uedit_limit_text(user):
    limit_gb = float(user.usage_limit_GB or 0)
    return _("Unlimited") if limit_gb >= 1_000_000 else f"{limit_gb:.1f} GB"


def _uedit_menu_text(user):
    return (
        f"✏️ <b>{_('Edit')}</b> — <code>{user.username}</code>\n\n"
        f"📅 <b>{_('days')}:</b> <code>{user.remaining_days} ({user.package_days} {_('days')})</code>\n"
        f"🔋 <b>{_('Data limit:')}</b> <code>{_uedit_limit_text(user)}</code>\n"
        f"📶 <b>{_('Used traffic:')}</b> <code>{float(user.current_usage_GB or 0):.2f} GB</code>"
    )


def _uedit_menu_keyboard(user):
    uid = user.id
    return types.InlineKeyboardMarkup(keyboard=[
        [
            types.InlineKeyboardButton(text="📅 " + _("Edit") + " " + _("days"), callback_data=f"adm:uedit:days:{uid}"),
            types.InlineKeyboardButton(text="🔋 " + _("Edit") + " " + _("Data limit:").rstrip(":"), callback_data=f"adm:uedit:volume:{uid}"),
        ],
        [
            types.InlineKeyboardButton(text="🔄 " + _("Reset") + " " + _("days"), callback_data=f"adm:uedit:rday:{uid}"),
            types.InlineKeyboardButton(text="🔄 " + _("Reset") + " " + _("Usage"), callback_data=f"adm:uedit:rvol:{uid}"),
        ],
        [types.InlineKeyboardButton(text="🔙 " + _("Back"), callback_data=f"adm:user:{uid}")],
    ])


def _uedit_confirm_keyboard(action, uid):
    return types.InlineKeyboardMarkup(keyboard=[[
        types.InlineKeyboardButton(text="✅ " + _("Confirm"), callback_data=f"adm:uedit:confirm:{action}:{uid}"),
        types.InlineKeyboardButton(text="✖️ " + _("Cancel"), callback_data=f"adm:uedit:menu:{uid}"),
    ]])


def _uedit_back_keyboard(uid):
    return types.InlineKeyboardMarkup(keyboard=[[
        types.InlineKeyboardButton(text="🔙 " + _("Back"), callback_data=f"adm:user:{uid}"),
    ]])


def _uedit_package_for_remaining(user, desired):
    elapsed = (datetime.date.today() - user.start_date).days if user.start_date else 0
    return max(0, elapsed + int(desired))


def _uedit_mutate(user, action, value):
    if action == "days":
        user.package_days = _uedit_package_for_remaining(user, value)
    elif action == "volume":
        user.usage_limit_GB = 1_000_000 if value is None else float(value)
    elif action == "rday":
        user.start_date = None
    elif action == "rvol":
        user.reset_usage(commit=False)


def _uedit_apply(user):
    db.session.commit()
    try:
        from watashipanel.drivers import user_driver

        if user.is_active:
            user_driver.add_client(user)
        else:
            user_driver.remove_client(user)
    except Exception:
        pass


def _uedit_preview(chat_id, user, action, value=None):
    if action == "days":
        new_package = _uedit_package_for_remaining(user, value)
        text = (
            f"📅 <b>{_('Edit')} {_('days')}</b>\n\n"
            f"{_('Remaining')}: <code>{user.remaining_days} → {value}</code>\n"
            f"{_('days')}: <code>{user.package_days} → {new_package}</code>"
        )
    elif action == "volume":
        new_text = _("Unlimited") if value is None else f"{float(value):.1f} GB"
        text = (
            f"🔋 <b>{_('Edit')} {_('Data limit:')}</b>\n\n"
            f"{_('Data limit:')} <code>{_uedit_limit_text(user)} → {new_text}</code>"
        )
    elif action == "rday":
        text = (
            f"🔄 <b>{_('Reset')} {_('days')}</b>\n\n"
            f"<code>{user.username}</code>\n"
            f"{_('days')}: <code>→ {user.package_days} {_('days')} ({_('On hold')})</code>"
        )
    else:
        text = (
            f"🔄 <b>{_('Reset')} {_('Usage')}</b>\n\n"
            f"{_('Used traffic:')} <code>{float(user.current_usage_GB or 0):.2f} GB → 0</code>"
        )
    bot.send_message(chat_id, text, reply_markup=_uedit_confirm_keyboard(action, user.id))


def _uedit_norm_digits(text):
    trans = str.maketrans("۰۱۲۳۴۵۶۷۸۹٠١٢٣٤٥٦٧٨٩", "01234567890123456789")
    return (text or "").translate(trans).strip()


def _uedit_days_step(message, uid):
    admin = _create_guard(message)
    if not admin:
        return
    user = User.by_id(uid)
    if not user:
        return
    text = _uedit_norm_digits(message.text or "").replace(",", "").replace("٬", "")
    with force_locale(admin.lang or hconfig(ConfigEnum.admin_lang)):
        if text in ("لغو", "cancel", "/cancel"):
            bot.send_message(message.chat.id, _uedit_menu_text(user), reply_markup=_uedit_menu_keyboard(user))
            return
        try:
            value = int(text)
        except ValueError:
            value = -1
        if not 0 <= value <= 36500:
            sent = bot.send_message(message.chat.id, "⛔ " + _("days") + ": <code>0-36500</code>")
            bot.register_next_step_handler(sent, _uedit_days_step, uid)
            return
        _uedit_state[message.chat.id] = {"uid": uid, "action": "days", "value": value}
        _uedit_preview(message.chat.id, user, "days", value)


def _uedit_volume_step(message, uid):
    admin = _create_guard(message)
    if not admin:
        return
    user = User.by_id(uid)
    if not user:
        return
    raw = (message.text or "").strip()
    text = _uedit_norm_digits(raw).replace(",", "").replace("٬", "")
    with force_locale(admin.lang or hconfig(ConfigEnum.admin_lang)):
        if text in ("لغو", "cancel", "/cancel"):
            bot.send_message(message.chat.id, _uedit_menu_text(user), reply_markup=_uedit_menu_keyboard(user))
            return
        if raw in ("نامحدود", "بی‌نهایت", "بینهایت", "unlimited", "∞", "-") or text == "0":
            value = None
        else:
            try:
                value = float(text)
            except ValueError:
                value = -1
            if not (0 < value <= 1_000_000):
                sent = bot.send_message(message.chat.id, "⛔ " + _("Data limit:").rstrip(":") + ": <code>GB</code>")
                bot.register_next_step_handler(sent, _uedit_volume_step, uid)
                return
        _uedit_state[message.chat.id] = {"uid": uid, "action": "volume", "value": value}
        _uedit_preview(message.chat.id, user, "volume", value)


@bot.callback_query_handler(func=lambda call: bool(call.data) and call.data.startswith("adm:uedit:"))
def _admin_uedit_callback(call):
    admin = _guard_admin_call(call)
    if not admin:
        return
    parts = call.data.split(":")
    action = parts[2] if len(parts) > 2 else ""
    try:
        uid = int(parts[-1])
    except ValueError:
        _answer(call, text="⛔", show_alert=True, cache_time=1)
        return
    user = User.by_id(uid)
    if not user:
        _answer(call, text="⛔", show_alert=True, cache_time=1)
        return
    chat_id = call.message.chat.id
    with force_locale(admin.lang or hconfig(ConfigEnum.admin_lang)):
        if action == "menu":
            _uedit_state.pop(chat_id, None)
            try:
                bot.clear_step_handler_by_chat_id(chat_id)
            except Exception:
                pass
            _edit_quiet(chat_id, call.message.message_id, _uedit_menu_text(user), reply_markup=_uedit_menu_keyboard(user))
        elif action in ("days", "volume"):
            if action == "days":
                prompt_text = (
                    f"📅 <b>{_('Edit')} {_('days')}</b>\n"
                    f"{_('Remaining')}: <code>{user.remaining_days}</code>\n<code>0-36500</code>"
                )
                step = _uedit_days_step
            else:
                prompt_text = (
                    f"🔋 <b>{_('Edit')} {_('Data limit:')}</b>\n"
                    f"{_('Data limit:')} <code>{_uedit_limit_text(user)}</code>\n"
                    f"<code>GB · 0 = {_('Unlimited')}</code>"
                )
                step = _uedit_volume_step
            sent = bot.send_message(chat_id, prompt_text, reply_markup=_uedit_back_keyboard(uid))
            bot.register_next_step_handler(sent, step, uid)
        elif action in ("rday", "rvol"):
            _uedit_state[chat_id] = {"uid": uid, "action": action, "value": None}
            _uedit_preview(chat_id, user, action)
        elif action == "confirm":
            sub = parts[3] if len(parts) > 3 else ""
            state = _uedit_state.get(chat_id)
            if not state or state.get("uid") != uid or state.get("action") != sub:
                _answer(call, text="⛔", show_alert=True, cache_time=1)
                return
            _uedit_mutate(user, sub, state.get("value"))
            _uedit_apply(user)
            _uedit_state.pop(chat_id, None)
            _send_created_user(chat_id, user, detail=True)
            try:
                bot.delete_message(chat_id, call.message.message_id)
            except Exception:
                pass
        else:
            _answer(call, text="⛔", show_alert=True, cache_time=1)
            return
    _answer(call, cache_time=1)


@bot.callback_query_handler(func=lambda call: bool(call.data) and call.data == "adm:search")
def _admin_search_callback(call):
    admin = _guard_admin_call(call)
    if not admin:
        return
    _answer(call, cache_time=1)
    with force_locale(admin.lang or hconfig(ConfigEnum.admin_lang)):
        prompt = bot.send_message(
            call.message.chat.id,
            "🔍 " + _("Search user") + ":\n" + _("Send a name, username, UUID or Telegram ID."),
            reply_markup=types.InlineKeyboardMarkup(keyboard=[_back_row()]),
        )
    bot.register_next_step_handler(prompt, _search_step)


@bot.message_handler(commands=['search'])
def _admin_search_command(message):
    admin = _admin_by_tgid(message.from_user.id)
    if not admin:
        bot.reply_to(message, "⛔")
        return
    parts = (message.text or "").split(maxsplit=1)
    with force_locale(admin.lang or hconfig(ConfigEnum.admin_lang)):
        if len(parts) > 1 and parts[1].strip():
            _send_search_results(message.chat.id, parts[1])
        else:
            prompt = bot.reply_to(message, "🔍 " + _("Search user") + ":\n" + _("Send a name, username, UUID or Telegram ID."))
            bot.register_next_step_handler(prompt, _search_step)


# --- plain-text user name from an admin -> that user's card ---


def _find_user_by_exact_name(query_text):
    q = (query_text or "").strip()
    if not q:
        return None
    if hutils.auth.is_uuid_valid(q):
        user = User.by_uuid(q)
        if user:
            return user
    user = User.query.filter(User.username == q).first()
    if user:
        return user
    if q.lstrip("-").isdigit():
        user = User.query.filter(User.telegram_id == int(q)).first()
        if user:
            return user
    matches = User.query.filter(User.name == q).all()
    return matches[0] if len(matches) == 1 else None


def _admin_name_lookup(query_text):
    user = _find_user_by_exact_name(query_text)
    if user:
        return user, True
    q = (query_text or "").strip()
    conditions = [
        User.name.ilike(f"%{q}%"),
        User.username.ilike(f"%{q}%"),
        User.uuid.ilike(f"%{q}%"),
    ]
    if q.lstrip("-").isdigit():
        conditions.append(User.telegram_id == int(q))
    return None, User.query.filter(db.or_(*conditions)).first() is not None


def _admin_plain_text(message):
    try:
        text = (getattr(message, "text", None) or "").strip()
        if not text or text.startswith("/"):
            return False
        sender_id = getattr(getattr(message, "from_user", None), "id", None)
        if sender_id is None:
            sender_id = message.chat.id
        return _admin_by_tgid(sender_id) is not None
    except Exception:
        return False


@bot.message_handler(func=_admin_plain_text)
def _admin_plain_name(message):
    sender_id = getattr(getattr(message, "from_user", None), "id", None)
    if sender_id is None:
        sender_id = message.chat.id
    admin = _admin_by_tgid(sender_id)
    if not admin:
        return
    query_text = (message.text or "").strip()
    user, has_match = _admin_name_lookup(query_text)
    if user:
        with force_locale(admin.lang or hconfig(ConfigEnum.admin_lang)):
            _send_created_user(message.chat.id, user, detail=True)
    elif has_match:
        with force_locale(admin.lang or hconfig(ConfigEnum.admin_lang)):
            _send_search_results(message.chat.id, query_text)
    else:
        from .Usage import send_welcome

        send_welcome(message)


# --- user creation wizard (ported from the Marzban fork bot flow) ---
_create_state = {}


def _create_cancel_keyboard():
    return types.InlineKeyboardMarkup(keyboard=[[
        types.InlineKeyboardButton(text="✖️ " + _("Cancel"), callback_data="adm:create:cancel")
    ]])


def _create_username_keyboard():
    return types.InlineKeyboardMarkup(keyboard=[
        [types.InlineKeyboardButton(text="🎲 " + _("Random username"), callback_data="adm:create:random")],
        [types.InlineKeyboardButton(text="✖️ " + _("Cancel"), callback_data="adm:create:cancel")],
    ])


def _create_ask(chat_id, text, next_step, state, reply_markup=None):
    sent = bot.send_message(chat_id, text, reply_markup=reply_markup or _create_cancel_keyboard())
    bot.register_next_step_handler(sent, next_step, state)
    return sent


def _random_username() -> str:
    alphabet = string.ascii_letters + string.digits
    for _ in range(100):
        username = random.choice(string.ascii_letters) + "".join(random.choices(alphabet, k=7))
        if not User.query.filter_by(username=username).first():
            return username
    return username


def _create_after_username(chat_id, admin, state):
    with force_locale(admin.lang or hconfig(ConfigEnum.admin_lang)):
        if state.get("bulk"):
            _create_ask(chat_id, "🔢 " + _("How many users?"), _create_count_step, state)
        else:
            _create_ask(chat_id, "⬆️ " + _("Data limit in GB (0 for unlimited):"), _create_data_step, state)


def _create_guard(message):
    admin = _admin_by_tgid(message.from_user.id)
    if not admin:
        bot.reply_to(message, "⛔")
        return None
    return admin


def _begin_create(call, bulk: bool):
    admin = _guard_admin_call(call)
    if not admin:
        return
    _answer(call, cache_time=1)
    state = {"admin_id": admin.id, "bulk": bulk, "count": 1}
    _create_state[call.message.chat.id] = state
    with force_locale(admin.lang or hconfig(ConfigEnum.admin_lang)):
        _create_ask(
            call.message.chat.id,
            "👤 " + _("Enter username:") + "\n" + _("Username must be 3-32 characters: a-z, A-Z, 0-9, underscore, dot, dash."),
            _create_username_step, state,
            reply_markup=_create_username_keyboard(),
        )


@bot.callback_query_handler(func=lambda call: bool(call.data) and call.data in ("adm:create", "adm:create_bulk"))
def _create_start_callback(call):
    _begin_create(call, bulk=call.data == "adm:create_bulk")


@bot.callback_query_handler(func=lambda call: bool(call.data) and call.data == "adm:create:random")
def _create_random_callback(call):
    admin = _guard_admin_call(call)
    if not admin:
        return
    state = _create_state.get(call.message.chat.id)
    if not state or state.get("username"):
        _answer(call, cache_time=1)
        return
    try:
        bot.clear_step_handler_by_chat_id(call.message.chat.id)
    except Exception:
        pass
    username = _random_username()
    state["username"] = username
    _answer(call, cache_time=1)
    with force_locale(admin.lang or hconfig(ConfigEnum.admin_lang)):
        try:
            bot.edit_message_text(
                f"🎲 {_('Username')}: <code>{username}</code>",
                call.message.chat.id, call.message.message_id,
            )
        except Exception:
            pass
    _create_after_username(call.message.chat.id, admin, state)


@bot.callback_query_handler(func=lambda call: bool(call.data) and call.data == "adm:create:cancel")
def _create_cancel_callback(call):
    admin = _guard_admin_call(call)
    if not admin:
        return
    _create_state.pop(call.message.chat.id, None)
    _answer(call, cache_time=1)
    with force_locale(admin.lang or hconfig(ConfigEnum.admin_lang)):
        _edit_quiet(call.message.chat.id, call.message.message_id, _("bot.admin_welcome"), reply_markup=admin_keyboard_main())


def _create_username_step(message, state):
    admin = _create_guard(message)
    if not admin or _create_state.get(message.chat.id) is not state:
        return
    username = (message.text or "").strip()
    import re as _re

    if not _re.fullmatch(r"[A-Za-z0-9_.-]{3,32}", username):
        with force_locale(admin.lang or hconfig(ConfigEnum.admin_lang)):
            _create_ask(message.chat.id, "❌ " + _("Username must be 3-32 characters: a-z, A-Z, 0-9, underscore, dot, dash."), _create_username_step, state, reply_markup=_create_username_keyboard())
        return
    if User.query.filter_by(username=username).first():
        with force_locale(admin.lang or hconfig(ConfigEnum.admin_lang)):
            _create_ask(message.chat.id, "❌ " + _("This username already exists."), _create_username_step, state, reply_markup=_create_username_keyboard())
        return
    state["username"] = username
    _create_after_username(message.chat.id, admin, state)


def _parse_plain_number(text: str) -> float | None:
    cleaned = (text or "").strip().translate(str.maketrans("۰۱۲۳۴۵۶۷۸۹", "0123456789")).replace(",", "").replace("٫", ".")
    try:
        return float(cleaned)
    except ValueError:
        return None


def _create_count_step(message, state):
    admin = _create_guard(message)
    if not admin or _create_state.get(message.chat.id) is not state:
        return
    count = _parse_plain_number(message.text or "")
    with force_locale(admin.lang or hconfig(ConfigEnum.admin_lang)):
        if count is None or count != int(count):
            _create_ask(message.chat.id, "❌ " + _("Count must be a number."), _create_count_step, state)
            return
        if int(count) < 1 or int(count) > 50:
            _create_ask(message.chat.id, "❌ " + _("Count must be between 1 and 50."), _create_count_step, state)
            return
        state["count"] = int(count)
        _create_ask(message.chat.id, "⬆️ " + _("Data limit in GB (0 for unlimited):"), _create_data_step, state)


def _create_data_step(message, state):
    admin = _create_guard(message)
    if not admin or _create_state.get(message.chat.id) is not state:
        return
    value = _parse_plain_number(message.text or "")
    with force_locale(admin.lang or hconfig(ConfigEnum.admin_lang)):
        if value is None:
            _create_ask(message.chat.id, "❌ " + _("Value must be a number."), _create_data_step, state)
            return
        if value < 0:
            _create_ask(message.chat.id, "❌ " + _("Value must be greater than or equal to 0."), _create_data_step, state)
            return
        state["gig"] = value
        keyboard = types.InlineKeyboardMarkup(keyboard=[[
            types.InlineKeyboardButton(text="✅ " + _("Active"), callback_data="adm:create:status:active"),
            types.InlineKeyboardButton(text="⏳ " + _("On hold"), callback_data="adm:create:status:onhold"),
        ], _create_cancel_keyboard().keyboard[0]])
        bot.send_message(
            message.chat.id,
            "⚡ " + _("Choose user status:") + "\n" + _("Active: expiry starts now") + "\n" + _("On hold: expiry starts after first connection"),
            reply_markup=keyboard,
        )


@bot.callback_query_handler(func=lambda call: bool(call.data) and call.data.startswith("adm:create:status:"))
def _create_status_callback(call):
    admin = _guard_admin_call(call)
    if not admin:
        return
    state = _create_state.get(call.message.chat.id)
    status = call.data.rsplit(":", 1)[-1]
    if not state or status not in ("active", "onhold"):
        _answer(call, text="⛔", show_alert=True, cache_time=1)
        return
    state["status"] = status
    _answer(call, cache_time=1)
    with force_locale(admin.lang or hconfig(ConfigEnum.admin_lang)):
        if status == "onhold":
            prompt = "⏳ " + _("On-hold timeout days (e.g. 30D):")
        else:
            prompt = "📅 " + _("Expire days (e.g. 30, 30D, 2M; 0 = never):")
        _create_ask(call.message.chat.id, prompt, _create_expire_step, state)


def _parse_expire_days(text: str) -> int | None:
    cleaned = (text or "").strip().translate(str.maketrans("۰۱۲۳۴۵۶۷۸۹", "0123456789"))
    if cleaned == "0":
        return 0
    match = re.fullmatch(r"([0-9]{1,4})([MmDd])?", cleaned)
    if not match:
        return None
    number = int(match.group(1))
    return number * 30 if (match.group(2) or "D").upper() == "M" else number


def _create_expire_step(message, state):
    admin = _create_guard(message)
    if not admin or _create_state.get(message.chat.id) is not state:
        return
    days = _parse_expire_days(message.text or "")
    with force_locale(admin.lang or hconfig(ConfigEnum.admin_lang)):
        if days is None or (state.get("status") == "onhold" and days <= 0):
            _create_ask(message.chat.id, "❌ " + _("Invalid expire value. Use a days number, 30D or 30M."), _create_expire_step, state)
            return
        state["days"] = days
        limit_text = _("Unlimited") if not state.get("gig") else f"{state['gig']:g} GB"
        expire_text = _("Never") if days == 0 else f"{days} {_('days')}"
        status_text = _("Active") if state.get("status") == "active" else _("On hold")
        text = "\n".join([
            "✅ <b>" + _("Confirm creation?") + "</b>",
            "",
            f"👤 {_('Username')}: <code>{state['username']}</code>",
            f"🔢 {_('Count')}: <code>{state.get('count', 1)}</code>",
            f"⬆️ {_('Data limit')}: <code>{limit_text}</code>",
            f"⚡ {_('Status')}: <code>{status_text}</code>",
            f"📅 {_('Expires')}: <code>{expire_text}</code>",
        ])
        keyboard = types.InlineKeyboardMarkup(keyboard=[[
            types.InlineKeyboardButton(text="✅ " + _("Create"), callback_data="adm:create:confirm"),
            types.InlineKeyboardButton(text="✖️ " + _("Cancel"), callback_data="adm:create:cancel"),
        ]])
        bot.send_message(message.chat.id, text, reply_markup=keyboard)


def _bulk_username(base: str, index: int) -> str:
    match = re.search(r"(\d+)$", base)
    if match:
        return base[:match.start(1)] + str(int(match.group(1)) + index)
    return base + (str(index + 1) if index > 0 else "")


def _created_user_text_and_link(user, detail: bool = False):
    from .Usage import _status_key

    domain = Domain.get_domains(include_sub_link_only=True)[0]
    link = watashi.get_account_panel_link(user, domain.domain)

    if user.start_date is None:
        status_icon, status_label = "⏳", _("On hold")
        expiry_text = f"⏰ <b>{_('On hold')}:</b> <code>{user.package_days} {_('days')}</code>"
    else:
        status_icon, status_label = {
            "active": ("✅", _("Active")),
            "inactive": ("⏸️", _("Inactive")),
            "expired": ("⏳", _("Expired")),
            "limited": ("🔴", _("Usage finished")),
            "disabled": ("⛔", _("Disabled")),
        }[_status_key(user)]
        if user.package_days and user.package_days >= 10000:
            expiry_text = f"📅 <b>{_('Expiry date:')}</b> <code>{_('Never')}</code>"
        else:
            expire_date = user.start_date + datetime.timedelta(days=user.package_days or 0)
            expiry_text = f"📅 <b>{_('Expiry date:')}</b> <code>{expire_date}</code> ({user.remaining_days} {_('days')})"

    limit_gb = float(user.usage_limit_GB or 0)
    unlimited = limit_gb >= 1_000_000
    limit_text = _("Unlimited") if unlimited else f"{limit_gb:.1f} GB"
    used_gb = float(user.current_usage_GB or 0)
    used_text = "-" if used_gb == 0 else f"{used_gb:.2f} GB"
    remaining_text = "-" if unlimited else f"{max(limit_gb - used_gb, 0):.1f} GB"

    text = (
        f"{status_icon} <b>{_('Status:')}</b> <code>{status_label}</code>\n\n"
        f"🔤 <b>{_('Username:')}</b> <code>{user.username}</code>\n\n"
        f"🔋 <b>{_('Data limit:')}</b> <code>{limit_text}</code>\n"
        f"📶 <b>{_('Used traffic:')}</b> <code>{used_text}</code> (<code>{remaining_text}</code> {_('remaining')})\n"
        f"{expiry_text}\n"
        f'🚀 <b><a href="{link}">{_("Subscription")}</a>:</b> <code>{link}</code>'
    )
    return text, link


def _created_card_keyboard(user, link, detail: bool = False):
    rows = []
    if detail:
        rows.append([types.InlineKeyboardButton(text="✏️ " + _("Edit"), callback_data=f"adm:uedit:menu:{user.id}")])
        rows.append([types.InlineKeyboardButton(text="🔄 " + _("Refresh"), callback_data=f"adm:user:{user.id}")])
    rows.append([types.InlineKeyboardButton(text="🚀 " + _("Subscription page"), url=link)])
    rows.append(_back_row())
    return types.InlineKeyboardMarkup(keyboard=rows)


def _send_created_user(chat_id, user, detail: bool = False):
    text, link = _created_user_text_and_link(user, detail=detail)
    keyboard = _created_card_keyboard(user, link, detail=detail)
    photo = None
    try:
        import io
        import subprocess

        result = subprocess.run(
            ["qrencode", "-o", "-", "-s", "10", "-m", "2", "-l", "M", link],
            capture_output=True, timeout=15, check=True,
        )
        photo = io.BytesIO(result.stdout)
    except Exception:
        photo = None
    if photo is not None:
        bot.send_photo(chat_id, photo=photo, caption=text, reply_markup=keyboard)
    else:
        bot.send_message(chat_id, text, reply_markup=keyboard)


@bot.callback_query_handler(func=lambda call: bool(call.data) and call.data == "adm:create:confirm")
def _create_confirm_callback(call):
    admin = _guard_admin_call(call)
    if not admin:
        return
    state = _create_state.pop(call.message.chat.id, None)
    if not state:
        _answer(call, text="⛔", show_alert=True, cache_time=1)
        return
    _answer(call, cache_time=1)

    from watashipanel.drivers import user_driver

    count = int(state.get("count", 1))
    gig = 1024 * 1024 if not state.get("gig") else float(state["gig"])
    created = []
    failed = 0
    with force_locale(admin.lang or hconfig(ConfigEnum.admin_lang)):
        for i in range(count):
            username = _bulk_username(state["username"], i) if count > 1 else state["username"]
            if User.query.filter_by(username=username).first():
                failed += 1
                continue
            user = User(
                username=username,
                name=username,
                usage_limit_GB=gig,
                package_days=int(state["days"]) if state["days"] else 36500,
                start_date=datetime.date.today() if state.get("status") == "active" else None,
                added_by=admin.id,
            )
            db.session.add(user)
            try:
                db.session.commit()
            except Exception as exc:  # noqa: BLE001
                db.session.rollback()
                failed += 1
                print(f"bulk create failed for {username}: {exc}")
                continue
            created.append(user)
            # live-add to the running cores first (same as the panel create API):
            # the quick apply below re-renders configs and reloads the cores
            # without a live user API, but xray only learns users via add_client.
            user_driver.add_client(user)
            _send_created_user(call.message.chat.id, user)

        summary = f"✅ {_('Users created:')} <code>{len(created)}</code>"
        if failed:
            summary += f"\n❌ {_('Creation failed:')} <code>{failed}</code>"
        _edit_quiet(call.message.chat.id, call.message.message_id, summary, reply_markup=admin_keyboard_main())

        if created:
            watashi.quick_apply_users()
