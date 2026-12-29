# watashi v12.3.40dev: the old project name was taken out of this file (names, paths and links only)
from flask_babel import force_locale
from flask_babel import gettext as _
from telebot import types
import datetime
import html as _html
import time as _time

from watashipanel.database import db
from watashipanel.panel import watashi
from watashipanel.models import *
from watashipanel import hutils
from . import bot
from . import sysinfo
from . import ssl_info
from . import tools_info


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
        admin_user = AdminUser.query.filter(AdminUser.telegram_id == message.chat.id).first()

    if admin_user:
        with force_locale(admin_user.lang or hconfig(ConfigEnum.admin_lang)):
            start_admin(message)
        return
    bot.reply_to(message, "error")


def start_admin(message):
    _CREATE_STATE.pop(message.chat.id, None)
    bot.reply_to(message, _("bot.admin_welcome"), reply_markup=admin_keyboard_main())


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
            types.InlineKeyboardButton(text="👥 کاربران", callback_data=f'users_list'),
            types.InlineKeyboardButton(text="🔍 جستجوی کاربر", callback_data=f'user_search'),
        ],
        [
            types.InlineKeyboardButton(text="➕ ساخت کاربر", callback_data=f'user_create'),
            types.InlineKeyboardButton(text="➕ ساخت گروهی", callback_data=f'user_bulk_create'),
        ],
        [
            types.InlineKeyboardButton(text="🗂 پشتیبان‌گیری", callback_data=f'backup_list'),
        ],
    ]
    )


def admin_keyboard_settings():

    return types.InlineKeyboardMarkup(keyboard=[
        [
            types.InlineKeyboardButton(text="✅ اعمال تغییرات پنل", callback_data=f'panel_apply'),
            types.InlineKeyboardButton(text="🔄 ری‌استارت سرویس‌ها", callback_data=f'panel_restart'),
        ],
        [
            types.InlineKeyboardButton(text="📊 وضعیت پنل", callback_data=f'panel_status'),
            types.InlineKeyboardButton(text="🔐 SSL / گواهی‌ها", callback_data=f'ssl_menu'),
        ],
        [
            types.InlineKeyboardButton(text="🔙 بازگشت", callback_data=f'back_main'),
        ]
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


@bot.callback_query_handler(func=lambda call: call.data in ('panel_apply', 'panel_restart', 'back_main'))
def panel_action_callback(call):
    admin = get_admin_by_tgid(call.message)
    if not admin:
        return
    try:
        if call.data == 'back_main':
            bot.edit_message_text(_("bot.admin_welcome"), call.message.chat.id, call.message.message_id, reply_markup=admin_keyboard_main())
            bot.answer_callback_query(call.id, cache_time=1)
            return
        action = 'apply' if call.data == 'panel_apply' else 'restart-services'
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
        if not out:
            out = 'وضعیتی دریافت نشد'
        if len(out) > 3000:
            out = out[:3000]
        bot.edit_message_text(out, call.message.chat.id, call.message.message_id, reply_markup=admin_keyboard_settings())
        bot.answer_callback_query(call.id, cache_time=1)
    except Exception:
        pass


def ssl_keyboard():

    return types.InlineKeyboardMarkup(keyboard=[
        [
            types.InlineKeyboardButton(text="🔄 تمدید SSL", callback_data=f'ssl_renew'),
            types.InlineKeyboardButton(text="🔙 بازگشت به تنظیمات", callback_data=f'panel_settings'),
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
        items, total, pages = tools_info.ws_users_page(page, 20)
        if page < 1:
            page = 1
        kb = types.InlineKeyboardMarkup(keyboard=[
            [types.InlineKeyboardButton(text=f"{name} · {usage:.1f}GB {emoji}", callback_data=f'user_info {uuid}')]
            for name, uuid, usage, emoji, _st in items
        ])
        nav = []
        if page > 1:
            nav.append(types.InlineKeyboardButton(text="◀️ قبلی", callback_data=f'users_page {page - 1}'))
        nav.append(types.InlineKeyboardButton(text=f"📄 {page}/{pages}", callback_data='users_nav'))
        if page < pages:
            nav.append(types.InlineKeyboardButton(text="بعدی ▶️", callback_data=f'users_page {page + 1}'))
        kb.keyboard.append(nav)
        kb.keyboard.append([types.InlineKeyboardButton(text="🔙 منوی اصلی", callback_data='back_main')])
        bot.edit_message_text(f"👥 کاربران (صفحه {page}/{pages} · مجموع {total}):", call.message.chat.id, call.message.message_id, reply_markup=kb)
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
        uuid = call.data.split(' ', 1)[1]
        try:
            bot.answer_callback_query(call.id, cache_time=1)
        except BaseException:
            pass
        try:
            bot.delete_message(call.message.chat.id, call.message.message_id)
        except Exception:
            pass
        send_user_card(call.message.chat.id, uuid)
    except Exception:
        pass


def user_card_keyboard():
    return types.InlineKeyboardMarkup(keyboard=[
        [
            types.InlineKeyboardButton(text="👥 کاربران", callback_data='users_list'),
            types.InlineKeyboardButton(text="🔍 جستجو", callback_data='user_search'),
        ],
        [
            types.InlineKeyboardButton(text="🔙 منوی اصلی", callback_data='back_main'),
        ],
    ])


def send_user_card(chat_id, uuid):
    text = tools_info.ws_user_info_text(uuid)
    if text == 'کاربر یافت نشد':
        bot.send_message(chat_id, text, reply_markup=admin_keyboard_main())
        return False
    kb = user_card_keyboard()
    photo = None
    try:
        sub = tools_info.ws_user_sub_url(uuid)
        if sub:
            photo = tools_info.ws_qr_png(sub)
    except Exception:
        photo = None
    if photo is not None:
        try:
            bot.send_photo(chat_id, photo, caption=text, reply_markup=kb)
            return True
        except Exception:
            pass
    bot.send_message(chat_id, text, reply_markup=kb)
    return True


@bot.callback_query_handler(func=lambda call: call.data == 'user_search')
def user_search_callback(call):
    admin = get_admin_by_tgid(call.message)
    if not admin:
        return
    _CREATE_STATE.pop(call.message.chat.id, None)
    try:
        kb = types.InlineKeyboardMarkup(keyboard=[
            [types.InlineKeyboardButton(text="🔙 منوی اصلی", callback_data='back_main')],
        ])
        bot.edit_message_text("🔍 نام کاربر یا UUID را ارسال کنید:", call.message.chat.id, call.message.message_id, reply_markup=kb)
        bot.answer_callback_query(call.id, cache_time=1)
    except Exception:
        pass


def _search_results_keyboard(items):
    rows = [[types.InlineKeyboardButton(text=f"{name} · {usage:.1f}GB {emoji}", callback_data=f'user_info {uuid}')]
            for name, uuid, usage, emoji, _st in items]
    rows.append([
        types.InlineKeyboardButton(text="🔍 جستجوی دیگر", callback_data='user_search'),
        types.InlineKeyboardButton(text="🔙 منوی اصلی", callback_data='back_main'),
    ])
    return types.InlineKeyboardMarkup(keyboard=rows)


_CREATE_STATE = {}


def _cancel_kb():
    return types.InlineKeyboardMarkup(keyboard=[
        [types.InlineKeyboardButton(text="❌ لغو", callback_data='uc_cancel')],
    ])


def _name_kb():
    return types.InlineKeyboardMarkup(keyboard=[
        [
            types.InlineKeyboardButton(text="🔡 نام رندوم", callback_data='uc_random'),
            types.InlineKeyboardButton(text="❌ لغو", callback_data='uc_cancel'),
        ],
    ])


def _step_kb(state):
    if state.get('step') == 'name':
        return _name_kb()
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


def _edit_prompt(chat_id, mid, text, kb=None):
    try:
        bot.edit_message_text(text, chat_id, mid, reply_markup=kb)
    except Exception:
        try:
            bot.send_message(chat_id, text, reply_markup=kb)
        except BaseException:
            pass


def _create_prompt_text(state):
    d = state.get('data', {})
    mode = state.get('mode')
    step = state.get('step')
    if step == 'name':
        if mode == 'bulk':
            return "➕ ساخت گروهی کاربر\n👤 نام/پیشوند کاربر را وارد کنید (مثلاً user):"
        return "➕ ساخت کاربر\n👤 نام کاربر را وارد کنید:"
    if step == 'count':
        return "🔢 تعداد کاربران را وارد کنید (۱ تا ۵۰):"
    name_line = ""
    if d.get('name'):
        name_line = "👤 نام: " + _html.escape(str(d.get('name'))) + "\n"
    if step == 'limit':
        if mode == 'bulk':
            return name_line + "📊 حجم مصرف هر کاربر (GB) را وارد کنید (مثلاً 30):"
        return name_line + "📊 حجم مصرف (GB) را وارد کنید (مثلاً 30):"
    if step == 'days':
        return name_line + "📅 مدت اعتبار (روز) را وارد کنید (مثلاً 30):"
    if step == 'confirm':
        if mode == 'bulk':
            names = tools_info.ws_bulk_names(d.get('name', ''), d.get('count', 1))
            preview = ", ".join(_html.escape(n) for n in names[:5]) + (" ..." if len(names) > 5 else "")
            return (f"📋 خلاصه ساخت گروهی:\n"
                    f"👤 نام‌ها: {preview}\n"
                    f"🔢 تعداد: {d.get('count')}\n"
                    f"📊 حجم هر کاربر: {d.get('limit'):g} GB\n"
                    f"📅 مدت: {d.get('days')} روز")
        return (f"📋 خلاصه ساخت کاربر:\n"
                f"👤 نام: {_html.escape(str(d.get('name', '')))}\n"
                f"📊 حجم: {d.get('limit'):g} GB\n"
                f"📅 مدت: {d.get('days')} روز")
    return "..."


def _handle_create_step(message, admin, state):
    chat_id = message.chat.id
    mid = state.get('message_id')
    text = (message.text or '').strip()
    step = state.get('step')
    mode = state.get('mode')
    if not text or text in ('لغو', '/cancel', 'cancel', '❌ لغو'):
        _CREATE_STATE.pop(chat_id, None)
        _edit_prompt(chat_id, mid, "❌ عملیات لغو شد.", admin_keyboard_main())
        return
    d = state.setdefault('data', {})
    state['ts'] = _time.time()
    if step == 'name':
        if len(text) > 64:
            _edit_prompt(chat_id, mid, "❌ نام حداکثر ۶۴ کاراکتر باشد.\n" + _create_prompt_text(state), _step_kb(state))
            return
        if mode == 'single':
            if tools_info.ws_names_taken([text]):
                _edit_prompt(chat_id, mid, "❌ این نام قبلاً وجود دارد. نام دیگری بفرستید:\n" + _create_prompt_text(state), _step_kb(state))
                return
            d['name'] = text
            state['step'] = 'limit'
        else:
            if len(text) > 50:
                _edit_prompt(chat_id, mid, "❌ پیشوند حداکثر ۵۰ کاراکتر باشد.\n" + _create_prompt_text(state), _step_kb(state))
                return
            d['name'] = text
            state['step'] = 'count'
        _edit_prompt(chat_id, mid, _create_prompt_text(state), _step_kb(state))
        return
    if step == 'count':
        try:
            count = int(text)
        except Exception:
            count = 0
        if count < 1 or count > 50:
            _edit_prompt(chat_id, mid, "❌ تعداد باید عددی بین ۱ تا ۵۰ باشد.\n" + _create_prompt_text(state), _cancel_kb())
            return
        d['count'] = count
        names = tools_info.ws_bulk_names(d.get('name', ''), count)
        taken = tools_info.ws_names_taken(names)
        if taken:
            state['step'] = 'name'
            _edit_prompt(chat_id, mid, "❌ این نام‌ها قبلاً وجود دارند: " + _html.escape(', '.join(taken[:5])) + "\nپیشوند یا نام رندوم دیگری بفرستید:", _step_kb(state))
            return
        state['step'] = 'limit'
        _edit_prompt(chat_id, mid, _create_prompt_text(state), _step_kb(state))
        return
    if step == 'limit':
        try:
            lim = float(text.replace(',', ''))
        except Exception:
            lim = -1
        if lim <= 0 or lim > 100000:
            _edit_prompt(chat_id, mid, "❌ حجم مصرف باید عددی بزرگ‌تر از ۰ باشد.\n" + _create_prompt_text(state), _cancel_kb())
            return
        d['limit'] = lim
        state['step'] = 'days'
        _edit_prompt(chat_id, mid, _create_prompt_text(state), _step_kb(state))
        return
    if step == 'days':
        try:
            days = int(text)
        except Exception:
            days = 0
        if days < 1 or days > 10000:
            _edit_prompt(chat_id, mid, "❌ مدت اعتبار باید عددی بین ۱ تا ۱۰۰۰۰ روز باشد.\n" + _create_prompt_text(state), _cancel_kb())
            return
        d['days'] = days
        state['step'] = 'confirm'
        _edit_prompt(chat_id, mid, _create_prompt_text(state), _confirm_kb())
        return


@bot.callback_query_handler(func=lambda call: call.data in ('user_create', 'user_bulk_create'))
def user_create_start_callback(call):
    admin = get_admin_by_tgid(call.message)
    if not admin:
        return
    _CREATE_STATE[call.message.chat.id] = {
        'mode': 'single' if call.data == 'user_create' else 'bulk',
        'step': 'name',
        'data': {},
        'message_id': call.message.message_id,
        'ts': _time.time(),
    }
    state = _CREATE_STATE[call.message.chat.id]
    _edit_prompt(call.message.chat.id, call.message.message_id, _create_prompt_text(state), _step_kb(state))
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
    _edit_prompt(call.message.chat.id, call.message.message_id, _create_prompt_text(state), _step_kb(state))
    try:
        bot.answer_callback_query(call.id, "🔡 نام رندوم: " + name, cache_time=1)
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
    mode = state.get('mode')
    d = state.get('data', {})
    _CREATE_STATE.pop(call.message.chat.id, None)
    try:
        bot.answer_callback_query(call.id, cache_time=1)
    except BaseException:
        pass
    chat_id = call.message.chat.id
    mid = call.message.message_id
    if mode == 'single':
        try:
            u = tools_info.ws_create_user(d['name'], d['limit'], d['days'], admin.id)
            _edit_prompt(chat_id, mid, "✅ کاربر ساخته شد.", admin_keyboard_main())
            send_user_card(chat_id, u.uuid)
        except Exception as e:
            _edit_prompt(chat_id, mid, "❌ خطا در ساخت کاربر: " + _html.escape(str(e)[:200]), admin_keyboard_main())
        return

    import threading
    names = tools_info.ws_bulk_names(d.get('name', ''), d.get('count', 1))
    _edit_prompt(chat_id, mid, f"⏳ در حال ساخت {len(names)} کاربر...", None)

    def _job():
        try:
            created = tools_info.ws_bulk_create_users(names, d['limit'], d['days'], admin.id)
            try:
                bot.edit_message_text(f"✅ {len(created)} کاربر ساخته شد.", chat_id, mid, reply_markup=admin_keyboard_main())
            except Exception:
                pass
            rows = [[types.InlineKeyboardButton(
                text=f"{getattr(u, 'name', '')[:30]} · {float(getattr(u, 'current_usage_GB', 0) or 0):.1f}GB",
                callback_data=f'user_info {u.uuid}')] for u in created]
            rows.append([
                types.InlineKeyboardButton(text="👥 کاربران", callback_data='users_list'),
                types.InlineKeyboardButton(text="🔙 منوی اصلی", callback_data='back_main'),
            ])
            bot.send_message(chat_id, f"👥 کاربران ساخته‌شده ({len(created)}):",
                             reply_markup=types.InlineKeyboardMarkup(keyboard=rows))
        except Exception as e:
            try:
                bot.edit_message_text("❌ خطا در ساخت گروهی: " + _html.escape(str(e)[:200]),
                                      chat_id, mid, reply_markup=admin_keyboard_main())
            except Exception:
                pass

    threading.Thread(target=_job, daemon=True).start()


@bot.message_handler(func=lambda message: True)
def admin_search_text_handler(message):
    admin = get_admin_by_tgid(message)
    if not admin:
        return
    try:
        text = (message.text or '').strip()
        if not text or text.startswith('/'):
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
            send_user_card(message.chat.id, items[0][1])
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
