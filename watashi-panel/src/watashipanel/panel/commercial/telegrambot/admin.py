# watashi v12.3.40dev: the old project name was taken out of this file (names, paths and links only)
from flask_babel import force_locale
from flask_babel import gettext as _
from telebot import types
import datetime
import html as _html
import time as _time
import uuid as _uuid

from watashipanel.database import db
from watashipanel.panel import watashi
from watashipanel.models import *
from watashipanel import hutils
from . import bot
from . import sysinfo
from . import ssl_info
from . import tools_info


_DIGIT_MAP = str.maketrans("۰۱۲۳۴۵۶۷۸۹٠١٢٣٤٥٦٧٨٩", "01234567890123456789")


def _norm_digits(text):
    return str(text or "").translate(_DIGIT_MAP).strip()


def _parse_plain_number(text):
    cleaned = _norm_digits(text).replace(",", "").replace("٬", "").replace("٫", ".").replace(" ", "")
    try:
        return float(cleaned)
    except Exception:
        return None


def _parse_days_value(text):
    import re as _re
    cleaned = _norm_digits(text).replace(" ", "")
    m = _re.fullmatch(r"([0-9]{1,5})([DdMm]?)", cleaned)
    if not m:
        return None
    value = int(m.group(1))
    if (m.group(2) or "D").upper() == "M":
        value *= 30
    return value


@bot.message_handler(commands=['start'], func=lambda message: "admin" in message.text)
def send_welcome(message):
    text = message.text
    # print("dddd",text)
    _raw = text.split()[1] if len(text.split()) > 1 else ''
    uuid = _raw.split('_', 1)[1] if '_' in _raw else None
    if hutils.auth.is_uuid_valid(uuid):
        admin_user = AdminUser.by_uuid(uuid)
        if admin_user:
            admin_user.telegram_id = message.chat.id
            db.session.commit()
    else:
        admin_user = AdminUser.query.filter(AdminUser.telegram_id == message.chat.id).first()

    if admin_user:
        with force_locale('fa'):
            start_admin(message)
        return
    bot.reply_to(message, "❌ خطا رخ داد.")


def start_admin(message):
    _CREATE_STATE.pop(message.chat.id, None)
    _EDIT_STATE.pop(message.chat.id, None)
    bot.reply_to(message, 'به ربات ادمین خوش آمدید. عملیات مورد نظر را انتخاب کنید.', reply_markup=admin_keyboard_main())


def get_admin_by_tgid(message):

    tgid = message.chat.id
    return AdminUser.query.filter(AdminUser.telegram_id == tgid).first()


def admin_keyboard_main():

    return types.InlineKeyboardMarkup(keyboard=[
        [
            types.InlineKeyboardButton(text="📊 اطلاعات سیستم", callback_data=f'sysinfo'),
            types.InlineKeyboardButton(text="⚙️ تنظیمات پنل", callback_data=f'panel_settings'),
        ],
        [
            types.InlineKeyboardButton(text="🔍 جستجوی کاربر", callback_data=f'user_search'),
            types.InlineKeyboardButton(text="👥 کاربران", callback_data=f'users_list'),
        ],
        [
            types.InlineKeyboardButton(text="➕ ساخت گروهی", callback_data=f'user_bulk_create'),
            types.InlineKeyboardButton(text="➕ ساخت کاربر", callback_data=f'user_create'),
        ],
        [
            types.InlineKeyboardButton(text="🗂 پشتیبان‌گیری", callback_data=f'backup_list'),
        ],
    ]
    )


def admin_keyboard_settings():

    return types.InlineKeyboardMarkup(keyboard=[
        [
            types.InlineKeyboardButton(text="🔄 ری‌استارت سرویس‌ها", callback_data=f'panel_restart'),
            types.InlineKeyboardButton(text="✅ اعمال تغییرات پنل", callback_data=f'panel_apply'),
        ],
        [
            types.InlineKeyboardButton(text="🔐 SSL / گواهی‌ها", callback_data=f'ssl_menu'),
            types.InlineKeyboardButton(text="📊 وضعیت پنل", callback_data=f'panel_status'),
        ],
        [
            types.InlineKeyboardButton(text="🔙 بازگشت", callback_data=f'back_main'),
        ]
    ]
    )


def _two_col_buttons(buttons):
    return [buttons[i:i + 2] for i in range(0, len(buttons), 2)]


def admin_keyboard_gig(old_action):
    def keyboard(gig):
        return types.InlineKeyboardButton(
            text=f"{gig} GB",
            callback_data=f"{old_action} {gig}"
        )
    buttons = [keyboard(i) for i in range(1, 5)]
    buttons += [keyboard(5 * i) for i in range(1, 5)]
    buttons += [keyboard(50 * i) for i in range(1, 5)]
    return types.InlineKeyboardMarkup(keyboard=_two_col_buttons(buttons))


def admin_keyboard_days(old_action):
    def keyboard(days):
        return types.InlineKeyboardButton(
            text=f"{days}",
            callback_data=f"{old_action} {days}"
        )
    buttons = [keyboard(i) for i in range(1, 16, 3)]
    buttons += [keyboard(30 * i) for i in range(1, 5)]
    return types.InlineKeyboardMarkup(keyboard=_two_col_buttons(buttons))


def admin_keyboard_count(old_action):
    def keyboard(count):
        return types.InlineKeyboardButton(
            text=f"{count}",
            callback_data=f"{old_action} {count}"
        )
    buttons = [keyboard(i) for i in range(1, 5)]
    buttons += [keyboard(i * 5) for i in range(1, 5)]
    buttons += [keyboard(i * 50) for i in range(1, 5)]
    return types.InlineKeyboardMarkup(keyboard=_two_col_buttons(buttons))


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
    with force_locale('fa'):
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
                    with force_locale('fa'):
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


@bot.callback_query_handler(func=lambda call: call.data == 'sysinfo')
def sysinfo_callback(call):
    admin = get_admin_by_tgid(call.message)
    if not admin:
        return
    try:
        bot.edit_message_text(sysinfo.ws_sysinfo_text(), call.message.chat.id, call.message.message_id, reply_markup=admin_keyboard_main())
        bot.answer_callback_query(call.id, cache_time=1)
    except Exception:
        try:
            bot.answer_callback_query(call.id, cache_time=1)
        except BaseException:
            pass


@bot.callback_query_handler(func=lambda call: call.data == 'panel_settings')
def panel_settings_menu(call):
    admin = get_admin_by_tgid(call.message)
    if not admin:
        return
    try:
        bot.edit_message_text("⚙️ تنظیمات پنل", call.message.chat.id, call.message.message_id, reply_markup=admin_keyboard_settings())
        bot.answer_callback_query(call.id, cache_time=1)
    except Exception:
        pass


@bot.callback_query_handler(func=lambda call: call.data in ('panel_apply', 'panel_restart', 'panel_apply_do', 'panel_restart_do', 'back_main'))
def panel_action_callback(call):
    admin = get_admin_by_tgid(call.message)
    if not admin:
        return
    try:
        if call.data == 'back_main':
            _replace_with_text(call, 'به ربات ادمین خوش آمدید. عملیات مورد نظر را انتخاب کنید.', admin_keyboard_main())
            bot.answer_callback_query(call.id, cache_time=1)
            return
        if call.data in ('panel_apply', 'panel_restart'):
            # confirmation first: nothing runs until the admin taps confirm
            if call.data == 'panel_apply':
                text = "⚠️ آیا مطمئنی؟\n✅ اعمال تغییرات پنل انجام شود؟"
                do_data = 'panel_apply_do'
            else:
                text = "⚠️ آیا مطمئنی؟\n🔄 ری‌استارت سرویس‌های پنل انجام شود؟"
                do_data = 'panel_restart_do'
            _render_prompt_in_call(call, text, _action_confirm_kb(do_data, 'panel_settings'))
            bot.answer_callback_query(call.id, cache_time=1)
            return
        action = 'apply' if call.data == 'panel_apply_do' else 'restart-services'
        bot.edit_message_text("⏳ در حال انجام، لطفاً صبر کنید...", call.message.chat.id, call.message.message_id, reply_markup=None)
        bot.answer_callback_query(call.id, cache_time=1)
        import subprocess
        try:
            res = subprocess.run(
                ['sudo', '-n', '/opt/watashi-manager/common/commander.py', action],
                capture_output=True, text=True, timeout=90,
            )
            rc = res.returncode
        except Exception:
            rc = -1
        try:
            if rc == 0:
                bot.edit_message_text(
                    "✅ عملیات با موفقیت شروع شد (در پس‌زمینه ادامه دارد).\nچند لحظه بعد وضعیت پنل را بررسی کنید.",
                    call.message.chat.id, call.message.message_id, reply_markup=admin_keyboard_settings())
            else:
                bot.edit_message_text(
                    "❌ خطا در اجرای عملیات (کد {}).".format(rc),
                    call.message.chat.id, call.message.message_id, reply_markup=admin_keyboard_settings())
            bot.answer_callback_query(call.id, cache_time=1)
        except Exception:
            # the panel restarted and took this message with it
            try:
                bot.send_message(call.message.chat.id,
                                 "✅ عملیات شروع شد؛ پنل در حال اعمال/ری‌استارت است.")
            except BaseException:
                pass
    except Exception:
        pass

def _panel_status_text(out):
    import html as _h
    import re as _re

    def _field(key):
        m = _re.search(rf'"{key}"\s*:\s*"([^"]*)"', out or '')
        return m.group(1).strip() if m else ''

    country = _field('country')
    city = _field('city')
    org = _field('org')
    ip = _field('query')
    services = []
    in_services = False
    for raw in (out or '').splitlines():
        line = raw.strip()
        if 'Services Status' in line:
            in_services = True
            continue
        if in_services:
            m = _re.match(r'^([A-Za-z0-9_.\-]+)\s{2,}(\S+)\s*$', line)
            if m:
                services.append((m.group(1), m.group(2)))
    if not services and not ip:
        clean = (out or 'وضعیتی دریافت نشد').strip()[:3000]
        return "📊 وضعیت پنل\n" + "➖" * 10 + "\n" + _h.escape(clean)
    lines = ["📊 وضعیت پنل", "➖" * 10]
    if ip or country:
        lines.append("🌍 موقعیت و IP سرور:")
        if ip:
            lines.append(f"   🌐 IP: <code>{_h.escape(ip)}</code>")
        if country:
            lines.append(f"   🏳 کشور: {_h.escape(country)}")
        if city:
            lines.append(f"   🏙 شهر: {_h.escape(city)}")
        if org:
            lines.append(f"   🏢 اپراتور: {_h.escape(org)}")
        lines.append("")
    _st_map = {
        'active': ('✅', 'فعال'),
        'inactive': ('⚪', 'غیرفعال'),
        'failed': ('❌', 'ناموفق'),
        'activating': ('⏳', 'در حال راه‌اندازی'),
        'deactivating': ('⏳', 'در حال توقف'),
    }
    active_n = sum(1 for _n, st in services if str(st).lower() == 'active')
    lines.append("🧩 وضعیت سرویس‌ها:")
    for name, st in services:
        icon, label = _st_map.get(str(st).lower(), ('⚠️', str(st)))
        lines.append(f"{icon} <code>{_h.escape(name)}</code> — {label}")
    lines.append("")
    lines.append("➖" * 10)
    lines.append(f"📊 خلاصه: <code>{active_n}</code> از <code>{len(services)}</code> سرویس فعال است.")
    return "\n".join(lines)


@bot.callback_query_handler(func=lambda call: call.data == 'panel_status')
def panel_status_callback(call):
    admin = get_admin_by_tgid(call.message)
    if not admin:
        return
    try:
        import subprocess
        import re as _re
        res = subprocess.run(
            ['sudo', '-n', '/opt/watashi-manager/common/commander.py', 'status'],
            capture_output=True, text=True, timeout=60,
        )
        out = (res.stdout or res.stderr or '').strip()
        out = _re.sub(r'\x1b\[[0-9;]*m', '', out)
        text = _panel_status_text(out)
        if len(text) > 3000:
            text = text[:3000]
        bot.edit_message_text(text, call.message.chat.id, call.message.message_id, reply_markup=admin_keyboard_settings())
        bot.answer_callback_query(call.id, cache_time=1)
    except Exception:
        pass

def ssl_keyboard():

    return types.InlineKeyboardMarkup(keyboard=[
        [
            types.InlineKeyboardButton(text="🔙 بازگشت به تنظیمات", callback_data=f'panel_settings'),
            types.InlineKeyboardButton(text="🔄 تمدید SSL", callback_data=f'ssl_renew'),
        ]
    ]
    )


@bot.callback_query_handler(func=lambda call: call.data == 'ssl_menu')
def ssl_menu_callback(call):
    admin = get_admin_by_tgid(call.message)
    if not admin:
        return
    try:
        bot.edit_message_text(ssl_info.ws_ssl_text(), call.message.chat.id, call.message.message_id, reply_markup=ssl_keyboard())
        bot.answer_callback_query(call.id, cache_time=1)
    except Exception:
        pass


@bot.callback_query_handler(func=lambda call: call.data == 'ssl_renew')
def ssl_renew_callback(call):
    admin = get_admin_by_tgid(call.message)
    if not admin:
        return
    try:
        bot.edit_message_text("⏳ در حال ارسال درخواست تمدید SSL...", call.message.chat.id, call.message.message_id, reply_markup=None)
        bot.answer_callback_query(call.id, cache_time=1)
        import subprocess
        for name, state in ssl_info.ws_cert_rows():
            if state == 'no_cert':
                continue
            try:
                subprocess.run(
                    ['sudo', '-n', '/opt/watashi-manager/common/commander.py', 'get-cert', '-d', name, '--force'],
                    capture_output=True, timeout=90,
                )
            except Exception:
                pass
        try:
            bot.edit_message_text(
                "✅ درخواست تمدید گواهی‌ها ارسال شد (در پس‌زمینه ادامه دارد).\nچند دقیقه بعد وضعیت SSL را دوباره چک کنید.",
                call.message.chat.id, call.message.message_id, reply_markup=ssl_keyboard())
            bot.answer_callback_query(call.id, cache_time=1)
        except Exception:
            try:
                bot.send_message(call.message.chat.id, "✅ درخواست تمدید SSL ارسال شد؛ پنل در حال تمدید گواهی‌هاست.")
            except BaseException:
                pass
    except Exception:
        pass


_BACKUP_DONE = {}


@bot.callback_query_handler(func=lambda call: call.data == 'backup_list')
def backup_now_callback(call):
    admin = get_admin_by_tgid(call.message)
    if not admin:
        return
    import threading
    import time as _time
    key = call.message.message_id
    last = _BACKUP_DONE.get(key)
    if last and _time.time() - last < 120:
        try:
            bot.answer_callback_query(call.id, 'در حال انجام، صبر کنید', cache_time=1)
        except BaseException:
            pass
        return
    _BACKUP_DONE[key] = _time.time()
    try:
        bot.edit_message_text("⏳ در حال ساخت بکاپ...", call.message.chat.id, call.message.message_id, reply_markup=None)
        bot.answer_callback_query(call.id, cache_time=1)
    except Exception:
        pass

    def _job(call=call):
        try:
            import subprocess
            rows0 = tools_info.ws_backup_rows(1)
            before = (rows0[0][0], rows0[0][2]) if rows0 else None
            subprocess.run(['sudo', '-n', '/opt/watashi-manager/common/commander.py', 'backup'], capture_output=True, timeout=30)
            new = None
            deadline = _time.time() + 45
            while _time.time() < deadline:
                _time.sleep(2)
                rows = tools_info.ws_backup_rows(1)
                if rows and (rows[0][0], rows[0][2]) != before:
                    new = rows[0][0]
                    break
            if new:
                try:
                    bot.edit_message_text("✅ بکاپ ساخته شد؛ فایل آن از طرف پنل ارسال گردید.", call.message.chat.id, call.message.message_id, reply_markup=admin_keyboard_main())
                except Exception:
                    pass
            else:
                msg = "✅ بکاپ اخیراً گرفته شده؛ فایل آن از طرف پنل ارسال شده است."
                if not tools_info.ws_backup_rows(1):
                    msg = "❌ بکاپ ساخته نشد"
                try:
                    bot.edit_message_text(msg, call.message.chat.id, call.message.message_id, reply_markup=admin_keyboard_main())
                except Exception:
                    pass
        except Exception:
            try:
                bot.edit_message_text("❌ خطا در ساخت بکاپ", call.message.chat.id, call.message.message_id, reply_markup=admin_keyboard_main())
            except BaseException:
                pass
        finally:
            _BACKUP_DONE.pop(key, None)

    threading.Thread(target=_job, daemon=True).start()


@bot.callback_query_handler(func=lambda call: call.data == 'users_list' or call.data.startswith('users_page '))
def users_list_callback(call):
    admin = get_admin_by_tgid(call.message)
    if not admin:
        return
    try:
        page = 1
        if call.data.startswith('users_page '):
            try:
                page = int(call.data.split(' ')[1])
            except Exception:
                page = 1
        page = max(1, page)
        items, total, pages = tools_info.ws_users_page(page, 20)
        if page > pages:
            page = pages
            items, total, pages = tools_info.ws_users_page(page, 20)
        rows = []
        for i in range(0, len(items), 2):
            row = []
            for name, uuid, usage, emoji, _st in items[i:i + 2]:
                row.append(types.InlineKeyboardButton(
                    text=f"{name[:22]} ({emoji})",
                    callback_data=f'user_info {uuid} {page}'))
            rows.append(row)
        nav = []
        if page > 1:
            nav.append(types.InlineKeyboardButton(text="◀️ قبلی", callback_data=f'users_page {page - 1}'))
        if page < pages:
            nav.append(types.InlineKeyboardButton(text="بعدی ▶️", callback_data=f'users_page {page + 1}'))
        if nav:
            rows.append(nav)
        rows.append([
            types.InlineKeyboardButton(text="🔙 منوی اصلی", callback_data='back_main'),
            types.InlineKeyboardButton(text="🔍 جستجوی کاربر", callback_data='user_search'),
        ])
        kb = types.InlineKeyboardMarkup(keyboard=rows)
        header = (f"👥 کاربران (صفحه {page}/{pages} · مجموع {total})\n"
                  f"🟢 فعال · ⚫ غیرفعال · 🔴 منقضی · 🟣 معلق")
        _replace_with_text(call, header, kb)
        bot.answer_callback_query(call.id, cache_time=1)
    except Exception:
        pass


@bot.callback_query_handler(func=lambda call: call.data == 'users_nav')
def users_nav_callback(call):
    try:
        bot.answer_callback_query(call.id, cache_time=1)
    except BaseException:
        pass


@bot.callback_query_handler(func=lambda call: call.data.startswith('user_info '))
def user_info_callback(call):
    admin = get_admin_by_tgid(call.message)
    if not admin:
        return
    try:
        parts = call.data.split()
        uuid = parts[1] if len(parts) > 1 else ''
        page = int(parts[2]) if len(parts) > 2 else 1
        try:
            bot.answer_callback_query(call.id, cache_time=1)
        except BaseException:
            pass
        try:
            bot.delete_message(call.message.chat.id, call.message.message_id)
        except Exception:
            pass
        send_user_card(call.message.chat.id, uuid, page)
    except Exception:
        pass


def user_card_keyboard(uuid=None, page=1):
    try:
        page = int(page or 1)
    except Exception:
        page = 1
    if not uuid:
        return types.InlineKeyboardMarkup(keyboard=[
            [
                types.InlineKeyboardButton(text="🔙 بازگشت", callback_data=f'users_page {page}'),
            ],
            [
                types.InlineKeyboardButton(text="🏠 منوی اصلی", callback_data='back_main'),
            ],
        ])
    enabled = tools_info.ws_user_enabled(uuid)
    toggle_text = "❌ غیرفعال" if enabled else "✅ فعال"
    return types.InlineKeyboardMarkup(keyboard=[
        [
            types.InlineKeyboardButton(text=toggle_text, callback_data=f'u_toggle {uuid} {page}'),
            types.InlineKeyboardButton(text="🗑 حذف", callback_data=f'u_del {uuid} {page}'),
        ],
        [
            types.InlineKeyboardButton(text="✏️ ویرایش", callback_data=f'u_edit {uuid} {page}'),
        ],
        [
            types.InlineKeyboardButton(text="🏠 پنل اصلی", callback_data='back_main'),
        ],
    ])

def send_user_card(chat_id, uuid, page=1):
    text = tools_info.ws_user_info_text(uuid)
    if text == 'کاربر یافت نشد':
        bot.send_message(chat_id, text, reply_markup=admin_keyboard_main())
        return False
    kb = user_card_keyboard(uuid, page)
    photo = None
    try:
        sub = tools_info.ws_user_sub_url(uuid)
        if sub:
            photo = tools_info.ws_qr_png(sub)
    except Exception:
        photo = None
    if photo is not None:
        for attempt in range(2):
            try:
                bot.send_photo(chat_id, photo, caption=text, reply_markup=kb)
                return True
            except Exception as exc:
                if "Too Many Requests" in str(exc) and attempt == 0:
                    try:
                        retry_after = int(exc.result_json["parameters"]["retry_after"])
                    except Exception:
                        retry_after = 1
                    _time.sleep(min(retry_after, 5) + 0.1)
                    try:
                        photo.seek(0)
                    except Exception:
                        pass
                    continue
                break
    bot.send_message(chat_id, text, reply_markup=kb)
    return True


def _parse_u_args(call):
    parts = call.data.split()
    uuid = parts[1] if len(parts) > 1 else ''
    try:
        page = int(parts[2]) if len(parts) > 2 else 1
    except Exception:
        page = 1
    return uuid, page


def _edit_photo_text(chat_id, mid, text, kb=None):
    for attempt in range(2):
        try:
            bot.edit_message_caption(caption=text, chat_id=chat_id, message_id=mid, reply_markup=kb)
            return
        except Exception as exc:
            msg = str(exc)
            if "message is not modified" in msg:
                return
            if "Too Many Requests" in msg and attempt == 0:
                try:
                    retry_after = int(exc.result_json["parameters"]["retry_after"])
                except Exception:
                    retry_after = 1
                _time.sleep(min(retry_after, 3) + 0.1)
                continue
            break
    for attempt in range(2):
        try:
            bot.edit_message_text(text, chat_id, mid, reply_markup=kb)
            return
        except Exception as exc:
            msg = str(exc)
            if "message is not modified" in msg:
                return
            if "Too Many Requests" in msg and attempt == 0:
                try:
                    retry_after = int(exc.result_json["parameters"]["retry_after"])
                except Exception:
                    retry_after = 1
                _time.sleep(min(retry_after, 3) + 0.1)
                continue
            break
    try:
        bot.send_message(chat_id, text, reply_markup=kb)
    except BaseException:
        pass


def _replace_with_text(call, text, kb=None):
    chat_id = call.message.chat.id
    mid = call.message.message_id
    msg = call.message
    is_media = any(getattr(msg, attr, None) for attr in (
        'photo', 'document', 'video', 'animation', 'audio', 'voice', 'sticker'))
    if is_media:
        try:
            bot.delete_message(chat_id, mid)
        except Exception:
            pass
        try:
            bot.send_message(chat_id, text, reply_markup=kb)
        except Exception:
            pass
        return
    try:
        bot.edit_message_text(text, chat_id, mid, reply_markup=kb)
        return
    except Exception:
        pass
    try:
        bot.delete_message(chat_id, mid)
    except Exception:
        pass
    try:
        bot.send_message(chat_id, text, reply_markup=kb)
    except Exception:
        pass


def _render_prompt_in_call(call, text, kb=None):
    _edit_photo_text(call.message.chat.id, call.message.message_id, text, kb)


def _render_card_in_call(call, uuid, page=1):
    text = tools_info.ws_user_info_text(uuid)
    if text == 'کاربر یافت نشد':
        try:
            bot.answer_callback_query(call.id, "کاربر یافت نشد", show_alert=True)
        except BaseException:
            pass
        return False
    kb = user_card_keyboard(uuid, page)
    try:
        _edit_photo_text(call.message.chat.id, call.message.message_id, text, kb)
    except Exception:
        pass
    return True


def _edit_card_photo(chat_id, mid, uuid, page):
    text = tools_info.ws_user_info_text(uuid)
    if text == 'کاربر یافت نشد':
        _edit_photo_text(chat_id, mid, "کاربر یافت نشد")
        return
    kb = user_card_keyboard(uuid, page)
    try:
        bot.edit_message_caption(caption=text, chat_id=chat_id, message_id=mid, reply_markup=kb)
    except Exception:
        try:
            bot.edit_message_text(text, chat_id, mid, reply_markup=kb)
        except Exception:
            try:
                bot.delete_message(chat_id, mid)
            except Exception:
                pass
            send_user_card(chat_id, uuid, page)


def _action_confirm_kb(do_data, cancel_data):
    return types.InlineKeyboardMarkup(keyboard=[
        [
            types.InlineKeyboardButton(text="❌ لغو", callback_data=cancel_data),
            types.InlineKeyboardButton(text="✅ بله، تایید", callback_data=do_data),
        ],
    ])


@bot.callback_query_handler(func=lambda call: call.data.startswith('u_view '))
def user_view_callback(call):
    admin = get_admin_by_tgid(call.message)
    if not admin:
        return
    try:
        uuid, page = _parse_u_args(call)
        _EDIT_STATE.pop(call.message.chat.id, None)
        _render_card_in_call(call, uuid, page)
        bot.answer_callback_query(call.id, cache_time=1)
    except BaseException:
        pass


@bot.callback_query_handler(func=lambda call: call.data.startswith('u_toggle '))
def user_toggle_confirm_callback(call):
    admin = get_admin_by_tgid(call.message)
    if not admin:
        return
    try:
        uuid, page = _parse_u_args(call)
        enabled = tools_info.ws_user_enabled(uuid)
        if enabled is None:
            bot.answer_callback_query(call.id, "کاربر یافت نشد", show_alert=True)
            return
        name = tools_info.ws_user_name(uuid) or ''
        action_txt = "غیرفعال" if enabled else "فعال"
        text = f"⚠️ آیا مطمئنی؟\nکاربر «{_html.escape(name)}» {action_txt} شود؟"
        kb = _action_confirm_kb(f'u_toggle_do {uuid} {page}', f'u_view {uuid} {page}')
        _render_prompt_in_call(call, text, kb)
        bot.answer_callback_query(call.id, cache_time=1)
    except Exception:
        pass


@bot.callback_query_handler(func=lambda call: call.data.startswith('u_toggle_do '))
def user_toggle_do_callback(call):
    admin = get_admin_by_tgid(call.message)
    if not admin:
        return
    uuid, page = _parse_u_args(call)
    try:
        bot.answer_callback_query(call.id, "⏳ در حال انجام...", cache_time=1)
    except BaseException:
        pass
    try:
        tools_info.ws_toggle_user(uuid)
        _render_card_in_call(call, uuid, page)
    except Exception as e:
        try:
            bot.answer_callback_query(call.id, str(e)[:200], show_alert=True)
        except BaseException:
            pass


@bot.callback_query_handler(func=lambda call: call.data.startswith('u_reset '))
def user_reset_confirm_callback(call):
    admin = get_admin_by_tgid(call.message)
    if not admin:
        return
    try:
        uuid, page = _parse_u_args(call)
        name = tools_info.ws_user_name(uuid)
        if not name:
            bot.answer_callback_query(call.id, "کاربر یافت نشد", show_alert=True)
            return
        text = f"⚠️ آیا مطمئنی؟\nمصرف کاربر «{_html.escape(name)}» صفر شود؟"
        kb = _action_confirm_kb(f'u_reset_do {uuid} {page}', f'u_view {uuid} {page}')
        _render_prompt_in_call(call, text, kb)
        bot.answer_callback_query(call.id, cache_time=1)
    except Exception:
        pass


@bot.callback_query_handler(func=lambda call: call.data.startswith('u_reset_do '))
def user_reset_do_callback(call):
    admin = get_admin_by_tgid(call.message)
    if not admin:
        return
    uuid, page = _parse_u_args(call)
    try:
        bot.answer_callback_query(call.id, "⏳ در حال انجام...", cache_time=1)
    except BaseException:
        pass
    try:
        tools_info.ws_reset_user_usage(uuid)
        _render_card_in_call(call, uuid, page)
    except Exception as e:
        try:
            bot.answer_callback_query(call.id, str(e)[:200], show_alert=True)
        except BaseException:
            pass


@bot.callback_query_handler(func=lambda call: call.data.startswith('u_del '))
def user_delete_confirm_callback(call):
    admin = get_admin_by_tgid(call.message)
    if not admin:
        return
    try:
        uuid, page = _parse_u_args(call)
        name = tools_info.ws_user_name(uuid)
        if not name:
            bot.answer_callback_query(call.id, "کاربر یافت نشد", show_alert=True)
            return
        text = f"⚠️ هشدار!\nکاربر «{_html.escape(name)}» برای همیشه حذف شود؟"
        kb = _action_confirm_kb(f'u_del_do {uuid} {page}', f'u_view {uuid} {page}')
        _render_prompt_in_call(call, text, kb)
        bot.answer_callback_query(call.id, cache_time=1)
    except Exception:
        pass


@bot.callback_query_handler(func=lambda call: call.data.startswith('u_del_do '))
def user_delete_do_callback(call):
    admin = get_admin_by_tgid(call.message)
    if not admin:
        return
    uuid, page = _parse_u_args(call)
    name = tools_info.ws_user_name(uuid) or ''
    try:
        bot.answer_callback_query(call.id, "⏳ در حال حذف...", cache_time=1)
    except BaseException:
        pass
    try:
        tools_info.ws_delete_user(uuid)
        try:
            bot.delete_message(call.message.chat.id, call.message.message_id)
        except Exception:
            pass
        bot.send_message(call.message.chat.id, f"🗑 کاربر «{_html.escape(name)}» حذف شد.",
                         reply_markup=user_card_keyboard(None, page))
    except Exception as e:
        try:
            bot.answer_callback_query(call.id, str(e)[:200], show_alert=True)
        except BaseException:
            pass


_EDIT_STATE = {}


def _new_uuid():
    return str(_uuid.uuid4())


def _edit_limit_text(value):
    try:
        v = float(value or 0)
    except Exception:
        v = 0.0
    return 'نامحدود' if v >= 1_000_000 else f"{v:.1f} GB"


def _edit_user(uuid):
    from watashipanel.models import User
    return User.query.filter(User.uuid == str(uuid)).first()


def _edit_menu_text(u):
    name = _html.escape(getattr(u, 'name', '') or '')
    return (f"✏️ <b>ویرایش</b> — <code>{name}</code>\n\n"
            f"📅 <b>روزها:</b> <code>{u.remaining_days} ({u.package_days} روز)</code>\n"
            f"🔋 <b>حجم:</b> <code>{_edit_limit_text(u.usage_limit_GB)}</code>\n"
            f"📶 <b>مصرف‌شده:</b> <code>{float(u.current_usage_GB or 0):.2f} GB</code>")


def _edit_menu_keyboard(uuid, page):
    return types.InlineKeyboardMarkup(keyboard=[
        [
            types.InlineKeyboardButton(text="📅 ویرایش روزها", callback_data=f'u_edit_days {uuid} {page}'),
            types.InlineKeyboardButton(text="🔋 ویرایش حجم", callback_data=f'u_edit_limit {uuid} {page}'),
        ],
        [
            types.InlineKeyboardButton(text="🔄 ریست روزها", callback_data=f'u_hold {uuid} {page}'),
            types.InlineKeyboardButton(text="🔄 ریست مصرف", callback_data=f'u_rvol {uuid} {page}'),
        ],
        [
            types.InlineKeyboardButton(text="🔁 لینک اشتراک جدید", callback_data=f'u_renew {uuid} {page}'),
        ],
        [
            types.InlineKeyboardButton(text="✏️ نام", callback_data=f'u_edit_name {uuid} {page}'),
            types.InlineKeyboardButton(text="📝 یادداشت", callback_data=f'u_note {uuid} {page}'),
        ],
        [
            types.InlineKeyboardButton(text="🔙 بازگشت به کارت", callback_data=f'u_view {uuid} {page}'),
        ],
    ])


def _edit_confirm_kb(action, uuid, page):
    return types.InlineKeyboardMarkup(keyboard=[
        [
            types.InlineKeyboardButton(text="❌ لغو", callback_data=f'u_edit {uuid} {page}'),
            types.InlineKeyboardButton(text="✅ تایید", callback_data=f'u_edit_do {action} {uuid} {page}'),
        ],
    ])


def _edit_new_package_days(u, desired):
    elapsed = (datetime.date.today() - u.start_date).days if getattr(u, 'start_date', None) else 0
    return max(0, elapsed + int(desired))


def _edit_preview_text(u, action, value=None):
    name = _html.escape(getattr(u, 'name', '') or '')
    if action == 'days':
        new_package = _edit_new_package_days(u, value)
        return (f"📅 <b>ویرایش روزها</b>\n\n"
                f"👤 نام: <code>{name}</code>\n"
                f"⏳ باقی‌مانده: <code>{u.remaining_days} → {value}</code>\n"
                f"📅 روزها: <code>{u.package_days} → {new_package}</code>")
    if action == 'volume':
        new_text = 'نامحدود' if value is None else _edit_limit_text(value)
        return (f"🔋 <b>ویرایش حجم</b>\n\n"
                f"👤 نام: <code>{name}</code>\n"
                f"🔋 حجم: <code>{_edit_limit_text(u.usage_limit_GB)} → {new_text}</code>")
    if action == 'rday':
        return (f"🔄 <b>ریست روزها</b>\n\n"
                f"👤 نام: <code>{name}</code>\n"
                f"📅 روزها: <code>→ {u.package_days} روز (در انتظار)</code>")
    if action == 'rvol':
        return (f"🔄 <b>ریست مصرف</b>\n\n"
                f"👤 نام: <code>{name}</code>\n"
                f"📶 مصرف‌شده: <code>{float(u.current_usage_GB or 0):.2f} GB → 0</code>")
    if action == 'renewlink':
        return (f"🔁 <b>لینک اشتراک جدید</b>\n\n"
                f"👤 نام: <code>{name}</code>\n"
                f"UUID قبلی: <code>{u.uuid}</code>\n"
                f"UUID جدید: <code>{value}</code>\n\n"
                f"⚠️ لینک قبلی دیگر کار نمی‌کند.")
    return '<b>ویرایش</b>'


def _edit_prompt_for(action, uuid):
    u = _edit_user(uuid)
    if not u:
        return 'کاربر یافت نشد'
    name = _html.escape(getattr(u, 'name', '') or '')
    if action == 'name':
        return f"✏️ نام جدید کاربر «{name}» را بفرست:"
    if action == 'volume':
        return (f"🔋 <b>ویرایش حجم</b>\n"
                f"👤 نام: <code>{name}</code>\n"
                f"🔋 حجم فعلی: <code>{_edit_limit_text(u.usage_limit_GB)}</code>\n"
                f"عدد به GB بفرست · <code>0</code> یا «نامحدود» = نامحدود")
    if action == 'days':
        return (f"📅 <b>ویرایش روزها</b>\n"
                f"👤 نام: <code>{name}</code>\n"
                f"⏳ باقی‌مانده فعلی: <code>{u.remaining_days} روز</code>\n"
                f"عدد <code>0-36500</code> بفرست (مثلاً 30 یا 30D یا 2M)")
    if action == 'note':
        return f"📝 یادداشت جدید برای «{name}» را بفرست (حداکثر ۵۰۰ کاراکتر):"
    return "✏️ مقدار جدید را بفرست:"


def _edit_cancel_kb(uuid, page):
    return types.InlineKeyboardMarkup(keyboard=[
        [types.InlineKeyboardButton(text="🔙 بازگشت", callback_data=f'u_view {uuid} {page}')],
    ])


@bot.callback_query_handler(func=lambda call: call.data.startswith(('u_hold ', 'u_rvol ', 'u_renew ')))
def user_edit_action_preview_callback(call):
    admin = get_admin_by_tgid(call.message)
    if not admin:
        return
    try:
        uuid, page = _parse_u_args(call)
        u = _edit_user(uuid)
        if not u:
            bot.answer_callback_query(call.id, "کاربر یافت نشد", show_alert=True)
            return
        prefix = call.data.split(' ', 1)[0]
        if prefix == 'u_hold':
            action, value = 'rday', None
        elif prefix == 'u_rvol':
            action, value = 'rvol', None
        else:
            action, value = 'renewlink', str(_new_uuid())
        _EDIT_STATE[call.message.chat.id] = {
            'action': action,
            'uuid': uuid,
            'page': page,
            'value': value,
            'step': 'confirm',
            'message_id': call.message.message_id,
            'ts': _time.time(),
        }
        _render_prompt_in_call(call, _edit_preview_text(u, action, value),
                               _edit_confirm_kb(action, uuid, page))
        bot.answer_callback_query(call.id, cache_time=1)
    except Exception:
        pass


@bot.callback_query_handler(func=lambda call: call.data.startswith('u_edit_do '))
def user_edit_confirm_callback(call):
    admin = get_admin_by_tgid(call.message)
    if not admin:
        return
    parts = call.data.split()
    action = parts[1] if len(parts) > 1 else ''
    uuid = parts[2] if len(parts) > 2 else ''
    try:
        page = int(parts[3]) if len(parts) > 3 else 1
    except Exception:
        page = 1
    chat_id = call.message.chat.id
    state = _EDIT_STATE.get(chat_id)
    if not state or state.get('action') != action or state.get('uuid') != uuid or state.get('step') != 'confirm':
        try:
            bot.answer_callback_query(call.id, "منقضی شده؛ دوباره تلاش کن", show_alert=True)
        except BaseException:
            pass
        return
    value = state.get('value')
    try:
        if action == 'days':
            tools_info.ws_update_user_days(uuid, int(value))
            new_uuid = uuid
        elif action == 'volume':
            tools_info.ws_update_user_limit(uuid, value)
            new_uuid = uuid
        elif action == 'rday':
            tools_info.ws_set_user_on_hold(uuid)
            new_uuid = uuid
        elif action == 'rvol':
            tools_info.ws_reset_user_usage(uuid)
            new_uuid = uuid
        elif action == 'renewlink':
            u = tools_info.ws_renew_user_uuid(uuid, new_uuid=value)
            new_uuid = u.uuid
        else:
            raise ValueError('عملیات نامعتبر')
        _EDIT_STATE.pop(chat_id, None)
        _u_after = _edit_user(new_uuid)
        if _u_after is not None:
            _render_prompt_in_call(call, _edit_menu_text(_u_after), _edit_menu_keyboard(new_uuid, page))
        else:
            _render_card_in_call(call, new_uuid, page)
        try:
            bot.answer_callback_query(call.id, "✅ انجام شد", cache_time=1)
        except BaseException:
            pass
    except Exception as e:
        try:
            bot.answer_callback_query(call.id, str(e)[:200], show_alert=True)
        except BaseException:
            pass


@bot.callback_query_handler(func=lambda call: call.data.startswith('u_edit '))
def user_edit_menu_callback(call):
    admin = get_admin_by_tgid(call.message)
    if not admin:
        return
    try:
        uuid, page = _parse_u_args(call)
        u = _edit_user(uuid)
        if not u:
            bot.answer_callback_query(call.id, "کاربر یافت نشد", show_alert=True)
            return
        _EDIT_STATE.pop(call.message.chat.id, None)
        _render_prompt_in_call(call, _edit_menu_text(u), _edit_menu_keyboard(uuid, page))
        bot.answer_callback_query(call.id, cache_time=1)
    except Exception:
        pass


@bot.callback_query_handler(func=lambda call: call.data.startswith(('u_edit_name ', 'u_edit_limit ', 'u_edit_days ', 'u_note ')))
def user_edit_field_callback(call):
    admin = get_admin_by_tgid(call.message)
    if not admin:
        return
    try:
        action = {'u_edit_name': 'name', 'u_edit_limit': 'volume',
                  'u_edit_days': 'days', 'u_note': 'note'}.get(call.data.split(' ', 1)[0])
        uuid, page = _parse_u_args(call)
        if not _edit_user(uuid):
            bot.answer_callback_query(call.id, "کاربر یافت نشد", show_alert=True)
            return
        _CREATE_STATE.pop(call.message.chat.id, None)
        _EDIT_STATE[call.message.chat.id] = {
            'action': action,
            'uuid': uuid,
            'page': page,
            'step': 'input',
            'message_id': call.message.message_id,
            'ts': _time.time(),
        }
        _render_prompt_in_call(call, _edit_prompt_for(action, uuid), _edit_cancel_kb(uuid, page))
        bot.answer_callback_query(call.id, cache_time=1)
    except Exception:
        pass


def _handle_edit_step(message, admin, state):
    chat_id = message.chat.id
    mid = state.get('message_id')
    action = state.get('action')
    uuid = state.get('uuid')
    page = state.get('page', 1)
    text = (message.text or '').strip()
    _delete_msg(chat_id, message.message_id)
    if not text or _norm_digits(text) in ('لغو', '/cancel', 'cancel', '❌ لغو'):
        _EDIT_STATE.pop(chat_id, None)
        _edit_card_photo(chat_id, mid, uuid, page)
        return
    state['ts'] = _time.time()
    u = _edit_user(uuid)
    if not u:
        _EDIT_STATE.pop(chat_id, None)
        _edit_photo_text(chat_id, mid, "کاربر یافت نشد", user_card_keyboard(None, page))
        return
    try:
        if action in ('days', 'volume'):
            if action == 'days':
                parsed = _parse_days_value(text)
                if parsed is None:
                    raise ValueError('مدت نامعتبر است؛ مثلاً 30 یا 30D یا 2M')
                if parsed < 0 or parsed > 36500:
                    raise ValueError('مدت باید بین ۰ تا ۳۶۵۰۰ روز باشد')
                value = parsed
            else:
                clean = _norm_digits(text).replace(' ', '')
                if clean in ('نامحدود', 'بی‌نهایت', 'بینهایت', 'unlimited', '∞', '-') or clean in ('0', '0.0'):
                    value = None
                else:
                    num = _parse_plain_number(text)
                    if num is None:
                        raise ValueError('حجم نامعتبر است')
                    if num < 0 or num > 1_000_000:
                        raise ValueError('حجم باید بین ۰ تا ۱۰۰۰۰۰۰ باشد (۰ = نامحدود)')
                    value = None if num == 0 else num
            state['value'] = value
            state['step'] = 'confirm'
            _edit_photo_text(chat_id, mid, _edit_preview_text(u, action, value),
                             _edit_confirm_kb(action, uuid, page))
            return
        if action == 'name':
            tools_info.ws_update_user_name(uuid, text)
        elif action == 'note':
            tools_info.ws_update_user_note(uuid, text)
        else:
            raise ValueError('عملیات نامعتبر')
        _EDIT_STATE.pop(chat_id, None)
        _edit_card_photo(chat_id, mid, uuid, page)
    except Exception as e:
        _edit_photo_text(chat_id, mid,
                         "❌ " + _html.escape(str(e)[:200]) + "\n" + _edit_prompt_for(action, uuid),
                         _edit_cancel_kb(uuid, page))


@bot.callback_query_handler(func=lambda call: call.data == 'user_search')
def user_search_callback(call):
    admin = get_admin_by_tgid(call.message)
    if not admin:
        return
    _CREATE_STATE.pop(call.message.chat.id, None)
    _EDIT_STATE.pop(call.message.chat.id, None)
    try:
        kb = types.InlineKeyboardMarkup(keyboard=[
            [
                types.InlineKeyboardButton(text="🔙 منوی اصلی", callback_data='back_main'),
            ],
        ])
        bot.edit_message_text("🔍 نام کاربر یا UUID را ارسال کنید:", call.message.chat.id, call.message.message_id, reply_markup=kb)
        bot.answer_callback_query(call.id, cache_time=1)
    except Exception:
        pass


def _search_results_keyboard(items):
    rows = []
    for i in range(0, len(items), 2):
        row = []
        for name, uuid, usage, emoji, _st in items[i:i + 2]:
            row.append(types.InlineKeyboardButton(
                text=f"{name[:22]} ({emoji})",
                callback_data=f'user_info {uuid} 1'))
        rows.append(row)
    rows.append([
        types.InlineKeyboardButton(text="🔙 منوی اصلی", callback_data='back_main'),
        types.InlineKeyboardButton(text="🔍 جستجوی دیگر", callback_data='user_search'),
    ])
    return types.InlineKeyboardMarkup(keyboard=rows)


_CREATE_STATE = {}


def _cancel_kb():
    return types.InlineKeyboardMarkup(keyboard=[
        [types.InlineKeyboardButton(text="🔙 لغو", callback_data='uc_cancel')],
    ])


def _name_kb():
    return types.InlineKeyboardMarkup(keyboard=[
        [
            types.InlineKeyboardButton(text="🔡 نام رندوم", callback_data='uc_random'),
        ],
        [
            types.InlineKeyboardButton(text="🔙 لغو", callback_data='uc_cancel'),
        ],
    ])


def _limit_kb():
    return types.InlineKeyboardMarkup(keyboard=[
        [
            types.InlineKeyboardButton(text="10 گیگ", callback_data='uc_lim_10'),
            types.InlineKeyboardButton(text="20 گیگ", callback_data='uc_lim_20'),
        ],
        [
            types.InlineKeyboardButton(text="30 گیگ", callback_data='uc_lim_30'),
            types.InlineKeyboardButton(text="40 گیگ", callback_data='uc_lim_40'),
        ],
        [
            types.InlineKeyboardButton(text="50 گیگ", callback_data='uc_lim_50'),
        ],
        [
            types.InlineKeyboardButton(text="🔙 لغو", callback_data='uc_cancel'),
        ],
    ])


def _days_kb():
    return types.InlineKeyboardMarkup(keyboard=[
        [
            types.InlineKeyboardButton(text="30 روز", callback_data='uc_days_30'),
            types.InlineKeyboardButton(text="60 روز", callback_data='uc_days_60'),
        ],
        [
            types.InlineKeyboardButton(text="90 روز", callback_data='uc_days_90'),
        ],
        [
            types.InlineKeyboardButton(text="🔙 لغو", callback_data='uc_cancel'),
        ],
    ])


def _status_kb():
    return types.InlineKeyboardMarkup(keyboard=[
        [
            types.InlineKeyboardButton(text="🟢 فعال", callback_data='uc_status_active'),
            types.InlineKeyboardButton(text="🟣 در انتظار", callback_data='uc_status_hold'),
        ],
        [
            types.InlineKeyboardButton(text="🔙 لغو", callback_data='uc_cancel'),
        ],
    ])

def _step_kb(state):
    step = state.get('step')
    if step == 'name':
        return _name_kb()
    if step == 'limit':
        return _limit_kb()
    if step == 'days':
        return _days_kb()
    if step == 'status':
        return _status_kb()
    return _cancel_kb()


def _random_username():
    import random as _random
    import string as _string
    for _ in range(20):
        name = _random.choice(_string.ascii_letters) + ''.join(
            _random.choices(_string.ascii_letters + _string.digits, k=7))
        if not tools_info.ws_names_taken([name]):
            return name
    return 'user' + str(_random.randint(100000, 999999))


def _confirm_kb():
    return types.InlineKeyboardMarkup(keyboard=[
        [
            types.InlineKeyboardButton(text="✅ تایید و ساخت", callback_data='uc_confirm'),
            types.InlineKeyboardButton(text="❌ لغو", callback_data='uc_cancel'),
        ],
    ])

def _delete_msg(chat_id, mid):
    try:
        bot.delete_message(chat_id, mid)
    except Exception:
        pass


def _edit_prompt(chat_id, mid, text, kb=None):
    try:
        bot.edit_message_text(text, chat_id, mid, reply_markup=kb)
    except Exception:
        try:
            bot.send_message(chat_id, text, reply_markup=kb)
        except BaseException:
            pass


def _create_show_prompt(chat_id, state, text=None, kb=None):
    if text is None:
        text = _create_prompt_text(state)
    if kb is None:
        kb = _step_kb(state)
    old_mid = state.get('message_id')
    try:
        msg = bot.send_message(chat_id, text, reply_markup=kb)
        new_mid = getattr(msg, 'message_id', old_mid)
        state['message_id'] = new_mid
        state['ts'] = _time.time()
        if old_mid and new_mid != old_mid:
            _delete_msg(chat_id, old_mid)
        return True
    except Exception:
        _edit_prompt(chat_id, old_mid, text, kb)
        return False


def _create_summary_lines(state, final=False):
    d = state.get('data', {})
    mode = state.get('mode')
    lines = [f"📋 خلاصهٔ ساخت{' گروهی' if mode == 'bulk' else ''}:", '➖' * 10]
    if mode == 'bulk':
        names = tools_info.ws_bulk_names(d.get('name', ''), d.get('count', 1))
        preview = ", ".join(_html.escape(n) for n in names[:5]) + (" ..." if len(names) > 5 else "")
        lines.append(f"👤 <b>نام‌ها:</b> {preview}")
        lines.append(f"🔢 <b>تعداد:</b> <code>{d.get('count')}</code>")
    else:
        lines.append(f"👤 <b>نام کاربری:</b> <code>{_html.escape(str(d.get('name', '')))}</code>")
    if d.get('limit') is not None:
        lines.append(f"🔋 <b>سقف حجم:</b> <code>{d.get('limit'):g} گیگ</code>")
    if d.get('days') is not None:
        if final:
            if d.get('active'):
                try:
                    expiry = (datetime.date.today() + datetime.timedelta(days=int(d.get('days') or 0))).strftime("%Y-%m-%d")
                except Exception:
                    expiry = '—'
                lines.append(f"📅 <b>تاریخ انقضا:</b> <code>{expiry}</code>")
            else:
                lines.append(f"📅 <b>تاریخ انقضا:</b> <code>از اولین اتصال</code>")
        else:
            lines.append(f"📅 <b>مدت:</b> <code>{d.get('days')} روز</code>")
    if final:
        lines.append(f"⚡ <b>وضعیت:</b> <code>{'فعال' if d.get('active') else 'در انتظار'}</code>")
    return lines


def _create_prompt_text(state):
    mode = state.get('mode')
    step = state.get('step')
    if step == 'name':
        if mode == 'bulk':
            return "➕ ساخت گروهی کاربر\n👤 نام/پیشوند کاربر را وارد کنید:\n⚠️ پیشوند باید حداکثر ۵۰ کاراکتر باشد؛ برای هر کاربر نامی جداگانه ساخته می‌شود و نام‌های تکراری پیش از ساخت بررسی و اعلام می‌شوند."
        return "➕ ساخت کاربر\n👤 نام کاربر را وارد کنید:\n⚠️ نام کاربر باید حداکثر ۶۴ کاراکتر باشد، قبلاً استفاده نشده باشد و در صورت نیاز بعداً از بخش ویرایش کاربر قابل تغییر است."
    if step == 'count':
        return "🔢 چند کاربر ساخته شود؟\n⚠️ عددی بین ۱ تا ۵۰ وارد کنید."
    if step == 'limit':
        if mode == 'bulk':
            return "⬆️ حجم مصرف هر کاربر را انتخاب کنید یا وارد کنید:\n⚠️ عدد را به گیگابایت بفرستید یا از کلیدهای پیشنهادی انتخاب کنید."
        return "⬆️ حجم مصرف را انتخاب کنید یا وارد کنید:\n⚠️ عدد را به گیگابایت بفرستید یا از کلیدهای پیشنهادی انتخاب کنید."
    if step == 'days':
        return "⬆️ مدت اعتبار را انتخاب کنید یا وارد کنید:\n⚠️ روز را بفرستید (مثلاً 30 یا 30D یا 2M) یا از کلیدهای پیشنهادی انتخاب کنید."
    if step == 'status':
        return ("\n".join(_create_summary_lines(state, final=False)) +
                "\n\n⚡ وضعیت کاربر را انتخاب کنید:\n🟢 فعال: شروع اعتبار از امروز\n🟣 در انتظار: شروع اعتبار از اولین اتصال")
    if step == 'confirm':
        return "\n".join(_create_summary_lines(state, final=True))
    return "..."

def _handle_create_step(message, admin, state):
    chat_id = message.chat.id
    mid = state.get('message_id')
    text = (message.text or '').strip()
    step = state.get('step')
    mode = state.get('mode')
    _delete_msg(chat_id, message.message_id)
    _btn = text.replace('\ufe0f', '')
    if not text or _btn in ('لغو', '/cancel', 'cancel', '❌ لغو', '🔙 لغو'):
        _CREATE_STATE.pop(chat_id, None)
        if mid:
            _delete_msg(chat_id, mid)
        try:
            bot.send_message(chat_id, "🏠 منوی اصلی", reply_markup=admin_keyboard_main())
        except BaseException:
            pass
        return
    d = state.setdefault('data', {})
    state['ts'] = _time.time()

    def _show(txt=None, kb=None):
        return _create_show_prompt(chat_id, state, txt, kb)

    # Reply-keyboard buttons (Marzban style, full-width rows)
    if _btn == '🔡 نام رندوم':
        if step != 'name':
            _show("❌ ابتدا نام کاربر را مشخص کنید.\n" + _create_prompt_text(state))
            return
        d['name'] = _random_username()
        state['step'] = 'count' if mode == 'bulk' else 'limit'
        _show()
        return
    _limit_presets = {'10 گیگ': 10, '20 گیگ': 20, '30 گیگ': 30, '40 گیگ': 40, '50 گیگ': 50}
    if step == 'limit' and _btn in _limit_presets:
        d['limit'] = float(_limit_presets[_btn])
        state['step'] = 'days'
        _show()
        return
    _days_presets = {'30 روز': 30, '60 روز': 60, '90 روز': 90}
    if step == 'days' and _btn in _days_presets:
        d['days'] = _days_presets[_btn]
        state['step'] = 'status'
        _show()
        return
    if step == 'status' and _btn in ('🟢 فعال', '🟣 در انتظار'):
        d['active'] = _btn.startswith('🟢')
        state['step'] = 'confirm'
        _show(kb=_confirm_kb())
        return
    if step == 'confirm' and _btn == '✅ تایید و ساخت':
        _do_create_confirm(chat_id, mid, state, admin)
        return

    if step == 'status':
        _show("⚠️ لطفاً یکی از دکمه‌های وضعیت را انتخاب کنید.\n" + _create_prompt_text(state), _status_kb())
        return
    if step == 'name':
        if len(text) > 64:
            _show("❌ نام حداکثر ۶۴ کاراکتر باشد.\n" + _create_prompt_text(state))
            return
        if mode == 'single':
            if tools_info.ws_names_taken([text]):
                _show("❌ این نام قبلاً وجود دارد. نام دیگری بفرستید:\n" + _create_prompt_text(state))
                return
            d['name'] = text
            state['step'] = 'limit'
        else:
            if len(text) > 50:
                _show("❌ پیشوند حداکثر ۵۰ کاراکتر باشد.\n" + _create_prompt_text(state))
                return
            d['name'] = text
            state['step'] = 'count'
        _show()
        return
    if step == 'count':
        raw_count = _parse_plain_number(text)
        count = int(raw_count) if raw_count is not None and raw_count == int(raw_count) else 0
        if count < 1 or count > 50:
            _show("❌ تعداد باید عددی بین ۱ تا ۵۰ باشد.\n" + _create_prompt_text(state), _cancel_kb())
            return
        d['count'] = count
        names = tools_info.ws_bulk_names(d.get('name', ''), count)
        taken = tools_info.ws_names_taken(names)
        if taken:
            state['step'] = 'name'
            _show("❌ این نام‌ها قبلاً وجود دارند: " + _html.escape(', '.join(taken[:5])) + "\nپیشوند یا نام رندوم دیگری بفرستید:")
            return
        state['step'] = 'limit'
        _show()
        return
    if step == 'limit':
        raw_lim = _parse_plain_number(text)
        lim = raw_lim if raw_lim is not None else -1
        if lim <= 0 or lim > 100000:
            _show("❌ حجم مصرف باید عددی بزرگ‌تر از ۰ باشد.\n" + _create_prompt_text(state))
            return
        d['limit'] = lim
        state['step'] = 'days'
        _show()
        return
    if step == 'days':
        days_val = _parse_days_value(text)
        days = days_val if days_val is not None else 0
        if days < 1 or days > 10000:
            _show("❌ مدت اعتبار باید بین ۱ تا ۱۰۰۰۰ روز باشد (مثلاً 30 یا 30D یا 2M).\n" + _create_prompt_text(state))
            return
        d['days'] = days
        state['step'] = 'status'
        _show()
        return

@bot.callback_query_handler(func=lambda call: call.data in ('user_create', 'user_bulk_create'))
def user_create_start_callback(call):
    admin = get_admin_by_tgid(call.message)
    if not admin:
        return
    _EDIT_STATE.pop(call.message.chat.id, None)
    _CREATE_STATE[call.message.chat.id] = {
        'mode': 'single' if call.data == 'user_create' else 'bulk',
        'step': 'name',
        'data': {},
        'message_id': call.message.message_id,
        'ts': _time.time(),
    }
    state = _CREATE_STATE[call.message.chat.id]
    _create_show_prompt(call.message.chat.id, state)
    try:
        bot.answer_callback_query(call.id, cache_time=1)
    except BaseException:
        pass


@bot.callback_query_handler(func=lambda call: call.data == 'uc_random')
def user_create_random_callback(call):
    admin = get_admin_by_tgid(call.message)
    if not admin:
        return
    state = _CREATE_STATE.get(call.message.chat.id)
    if not state or state.get('step') != 'name':
        try:
            bot.answer_callback_query(call.id, "ابتدا دکمهٔ ساخت کاربر را بزنید", show_alert=True)
        except BaseException:
            pass
        return
    state['ts'] = _time.time()
    state['message_id'] = call.message.message_id
    name = _random_username()
    d = state.setdefault('data', {})
    d['name'] = name
    state['step'] = 'count' if state.get('mode') == 'bulk' else 'limit'
    _create_show_prompt(call.message.chat.id, state)
    try:
        bot.answer_callback_query(call.id, "🔡 نام رندوم: " + name, cache_time=1)
    except BaseException:
        pass


@bot.callback_query_handler(func=lambda call: call.data.startswith(('uc_lim_', 'uc_days_')))
def user_create_preset_callback(call):
    admin = get_admin_by_tgid(call.message)
    if not admin:
        return
    state = _CREATE_STATE.get(call.message.chat.id)
    try:
        if call.data.startswith('uc_lim_'):
            if not state or state.get('step') != 'limit':
                bot.answer_callback_query(call.id, "این مرحله منقضی شده؛ دوباره شروع کن", show_alert=True)
                return
            value = int(call.data.rsplit('_', 1)[1])
            state.setdefault('data', {})['limit'] = float(value)
            state['step'] = 'days'
            msg = f"✅ حجم {value} گیگ انتخاب شد"
        else:
            if not state or state.get('step') != 'days':
                bot.answer_callback_query(call.id, "این مرحله منقضی شده؛ دوباره شروع کن", show_alert=True)
                return
            value = int(call.data.rsplit('_', 1)[1])
            state.setdefault('data', {})['days'] = value
            state['step'] = 'status'
            msg = f"✅ مدت {value} روز انتخاب شد"
        state['ts'] = _time.time()
        state['message_id'] = call.message.message_id
        _create_show_prompt(call.message.chat.id, state)
        bot.answer_callback_query(call.id, msg, cache_time=1)
    except Exception:
        pass


@bot.callback_query_handler(func=lambda call: call.data in ('uc_status_active', 'uc_status_hold'))
def user_create_status_callback(call):
    admin = get_admin_by_tgid(call.message)
    if not admin:
        return
    state = _CREATE_STATE.get(call.message.chat.id)
    if not state or state.get('step') != 'status':
        try:
            bot.answer_callback_query(call.id, "ابتدا مراحل ساخت را کامل کن", show_alert=True)
        except BaseException:
            pass
        return
    state.setdefault('data', {})['active'] = call.data == 'uc_status_active'
    state['step'] = 'confirm'
    state['ts'] = _time.time()
    state['message_id'] = call.message.message_id
    _create_show_prompt(call.message.chat.id, state, kb=_confirm_kb())
    try:
        bot.answer_callback_query(call.id, cache_time=1)
    except BaseException:
        pass


@bot.callback_query_handler(func=lambda call: call.data == 'uc_cancel')
def user_create_cancel_callback(call):
    admin = get_admin_by_tgid(call.message)
    if not admin:
        return
    _CREATE_STATE.pop(call.message.chat.id, None)
    _edit_prompt(call.message.chat.id, call.message.message_id, "🏠 منوی اصلی", admin_keyboard_main())
    try:
        bot.answer_callback_query(call.id, cache_time=1)
    except BaseException:
        pass


def _do_create_confirm(chat_id, mid, state, admin):
    mode = state.get('mode')
    d = state.get('data', {})
    _CREATE_STATE.pop(chat_id, None)
    start_date = datetime.date.today() if d.get('active') else None
    if mode == 'single':
        try:
            u = tools_info.ws_create_user(d['name'], d['limit'], d['days'], admin.id, start_date=start_date)
            _delete_msg(chat_id, mid)
            send_user_card(chat_id, u.uuid)
        except Exception as e:
            _edit_prompt(chat_id, mid, "❌ خطا در ساخت کاربر: " + _html.escape(str(e)[:200]), admin_keyboard_main())
        return

    import threading
    names = tools_info.ws_bulk_names(d.get('name', ''), d.get('count', 1))
    _edit_prompt(chat_id, mid, f"⏳ در حال ساخت {len(names)} کاربر...", None)
    try:
        from flask import current_app
        app_obj = current_app._get_current_object()
    except Exception:
        app_obj = None

    def _job_body():
        try:
            created = tools_info.ws_bulk_create_users(names, d['limit'], d['days'], admin.id, start_date=start_date)
            _delete_msg(chat_id, mid)
            for u in created:
                try:
                    send_user_card(chat_id, u.uuid)
                except Exception:
                    pass
                _time.sleep(0.15)
            bot.send_message(chat_id, f"✅ {len(created)} کاربر ساخته شد:", reply_markup=admin_keyboard_main())
        except Exception as e:
            try:
                bot.edit_message_text("❌ خطا در ساخت گروهی: " + _html.escape(str(e)[:200]),
                                      chat_id, mid, reply_markup=admin_keyboard_main())
            except Exception:
                try:
                    bot.send_message(chat_id, "❌ خطا در ساخت گروهی: " + _html.escape(str(e)[:200]),
                                     reply_markup=admin_keyboard_main())
                except Exception:
                    pass

    def _job():
        if app_obj is not None:
            with app_obj.app_context():
                _job_body()
        else:
            _job_body()

    threading.Thread(target=_job, daemon=True).start()


@bot.callback_query_handler(func=lambda call: call.data == 'uc_confirm')
def user_create_confirm_callback(call):
    admin = get_admin_by_tgid(call.message)
    if not admin:
        return
    state = _CREATE_STATE.get(call.message.chat.id)
    if not state or state.get('step') != 'confirm':
        try:
            bot.answer_callback_query(call.id, "منقضی شده؛ دوباره شروع کنید", show_alert=True)
        except BaseException:
            pass
        return
    try:
        bot.answer_callback_query(call.id, cache_time=1)
    except BaseException:
        pass
    _do_create_confirm(call.message.chat.id, call.message.message_id, state, admin)

@bot.message_handler(commands=['cancel'])
def admin_cancel_command(message):
    admin = get_admin_by_tgid(message)
    if not admin:
        return
    _CREATE_STATE.pop(message.chat.id, None)
    _EDIT_STATE.pop(message.chat.id, None)
    bot.reply_to(message, "🏠 منوی اصلی", reply_markup=admin_keyboard_main())


@bot.message_handler(commands=['user'])
def admin_user_command(message):
    admin = get_admin_by_tgid(message)
    if not admin:
        return
    try:
        parts = (message.text or '').split(maxsplit=1)
        if len(parts) < 2 or not parts[1].strip():
            bot.reply_to(message, "❌ نام کاربر یا UUID را وارد کن.\nمثال: <code>/user name</code>")
            return
        for q in parts[1].split():
            items = tools_info.ws_search_users(q)
            if not items:
                bot.reply_to(message, "❌ کاربر «" + _html.escape(q) + "» یافت نشد.")
            elif len(items) == 1:
                send_user_card(message.chat.id, items[0][1], 1)
            else:
                bot.reply_to(
                    message,
                    f"🔍 نتایج جستجو برای «{_html.escape(q)}» ({len(items)}):",
                    reply_markup=_search_results_keyboard(items),
                )
    except Exception:
        pass


@bot.message_handler(func=lambda message: True)
def admin_search_text_handler(message):
    admin = get_admin_by_tgid(message)
    if not admin:
        return
    try:
        text = (message.text or '').strip()
        if not text or text.startswith('/'):
            return
        estate = _EDIT_STATE.get(message.chat.id)
        if estate:
            if _time.time() - float(estate.get('ts', 0) or 0) > 1800:
                _EDIT_STATE.pop(message.chat.id, None)
            else:
                _handle_edit_step(message, admin, estate)
                return
        state = _CREATE_STATE.get(message.chat.id)
        if state:
            if _time.time() - float(state.get('ts', 0) or 0) > 1800:
                _CREATE_STATE.pop(message.chat.id, None)
            else:
                _handle_create_step(message, admin, state)
                return
        items = tools_info.ws_search_users(text)
        if not items:
            bot.reply_to(message, "❌ کاربری با این نام یا UUID پیدا نشد.", reply_markup=admin_keyboard_main())
            return
        if len(items) == 1:
            send_user_card(message.chat.id, items[0][1], 1)
            return
        bot.reply_to(
            message,
            f"🔍 نتایج جستجو برای «{_html.escape(text)}» ({len(items)}):",
            reply_markup=_search_results_keyboard(items),
        )
    except Exception:
        try:
            bot.reply_to(message, "❌ خطا در جستجو")
        except BaseException:
            pass
