# watashi v12.3.40dev: the old project name was taken out of this file (names, paths and links only)
from watashipanel.panel import watashi
from telebot import types
from flask_babel import gettext as _
from flask_babel import force_locale
from flask import current_app as app
from watashipanel.models import *
from . import bot
from watashipanel.panel.user.user import get_common_data
from watashipanel.database import db
from watashipanel import hutils


def _usage_plain_guard(message):
    text = message.text or ""
    if "admin" in text or text.startswith("/search"):
        return False
    try:
        sender_id = getattr(getattr(message, "from_user", None), "id", None)
        if sender_id is None:
            sender_id = message.chat.id
        return AdminUser.query.filter(AdminUser.telegram_id == sender_id).first() is None
    except Exception:
        return True


@bot.message_handler(func=_usage_plain_guard)
def send_usage(message):
    return send_welcome(message)


@bot.message_handler(commands=['start'], func=lambda message: "admin" not in message.text)
def send_welcome(message):
    if (message.text or "").startswith("/start"):
        from .admin import resolve_admin_sender, start_admin

        admin_user = resolve_admin_sender(message.chat.id)
        if admin_user:
            with force_locale(admin_user.lang or hconfig(ConfigEnum.admin_lang)):
                start_admin(message)
            return
    text = message.text
    uuid = text.split()[-1] if len(text.split()) > 0 else None
    if hutils.auth.is_uuid_valid(uuid):
        user = User.by_uuid(uuid)
        if user:
            user.telegram_id = message.chat.id
            db.session.commit()
    else:
        user = User.query.filter(User.telegram_id == message.chat.id).first()
    if user:
        with force_locale(user.lang or hconfig(ConfigEnum.lang)):
            bot.reply_to(message, get_usage_msg(user.uuid), reply_markup=user_keyboard(user.uuid))
    else:
        bot.reply_to(message, _("bot.welcome"))


def user_keyboard(uuid):
    return types.InlineKeyboardMarkup(
        keyboard=[
            [
                types.InlineKeyboardButton(
                    text="🔄 " + _("update"),
                    callback_data="update_usage " + uuid
                ),
                types.InlineKeyboardButton(
                    text="🌐 " + _("Language"),
                    callback_data=f"lang:menu:{uuid}"
                ),
            ]
        ]
    )


def _language_keyboard(uuid):
    return types.InlineKeyboardMarkup(
        keyboard=[
            [
                types.InlineKeyboardButton(text="🇮🇷 فارسی", callback_data=f"lang:set:fa:{uuid}"),
                types.InlineKeyboardButton(text="🇬🇧 English", callback_data=f"lang:set:en:{uuid}"),
            ],
            [
                types.InlineKeyboardButton(text="🇷🇺 Русский", callback_data=f"lang:set:ru:{uuid}"),
                types.InlineKeyboardButton(text="🇨🇳 中文", callback_data=f"lang:set:zh:{uuid}"),
            ],
        ]
    )


def _answer(call, **kwargs):
    try:
        bot.answer_callback_query(call.id, **kwargs)
    except Exception:
        pass


def _edit_quiet(chat_id, message_id, text, reply_markup=None):
    try:
        bot.edit_message_text(text, chat_id, message_id, reply_markup=reply_markup)
    except Exception as exc:
        if "message is not modified" not in str(exc):
            raise


def _traffic_bar(percent: float) -> str:
    filled = max(0, min(12, round(percent / 100 * 12)))
    return "█" * filled + "░" * (12 - filled)


def _status_key(user) -> str:
    if not user.enable:
        return "disabled"
    if user.remaining_days < 0:
        return "expired"
    if (user.current_usage or 0) >= (user.usage_limit or 0):
        return "limited"
    return "active" if user.is_active else "inactive"


def get_usage_msg(uuid, domain=None):
    user_data = get_common_data(uuid, 'multi')
    with app.app_context():

        user = user_data['user']
        expire_rel = user_data['expire_rel']
        reset_day = user_data['reset_day']

        # watashi v12.3.63dev: this builds the share link, so sub-link-only
        # domains belong here (get_domains hides them since 49)
        domain = domain or Domain.get_domains(include_sub_link_only=True)[0]
        user_link = watashi.get_account_panel_link(user, domain.domain)
        with force_locale(user.lang or hconfig(ConfigEnum.lang)):
            status_icon, status_label = {
                "active": ("✅", _("Active")),
                "inactive": ("⏸️", _("Inactive")),
                "expired": ("⏳", _("Expired")),
                "limited": ("🔴", _("Usage finished")),
                "disabled": ("⛔", _("Disabled")),
            }[_status_key(user)]

            limit_gb = float(user.usage_limit_GB or 0)
            current_gb = float(user.current_usage_GB or 0)
            percent = (current_gb / limit_gb * 100) if limit_gb > 0 else 0.0

            msg = f"""{_('<a href="%(user_link)s"> %(user)s</a>',user_link=user_link ,user=user.name if user.name != "default" else "")}\n"""
            msg += f"""{status_icon} <b>{_('Status:')}</b> {status_label}\n\n"""

            msg += f"""<b>{_('user.home.usage.title')}</b> {round(current_gb, 3)}GB <b>{_('user.home.usage.from')}</b> {limit_gb}GB  {_('user.home.usage.monthly') if user.monthly else ''}\n"""
            msg += f"""<code>{_traffic_bar(percent)}</code> {percent:.1f}%\n"""
            msg += f"""<b>{_('user.home.usage.expire')}</b> {expire_rel}"""
            if user.remaining_days >= 0:
                msg += f""" ({user.remaining_days} {_('days')})"""

            if reset_day < 500:
                msg += f"""\n<b>{_('Reset Usage Time:')}</b> {reset_day} {_('days')}"""

            if getattr(user, 'last_online', None) is not None and user.last_online.year > 1:
                msg += f"""\n🕒 <b>{_('Last online:')}</b> {user.last_online}"""

            msg += f"""\n\n <a href="{user_link}">{_("Home Link")}</a>  -  <a href="https://t.me/{bot.username}?start={user.uuid}">{_("Telegram Bot Link")}</a>"""
    return msg


@bot.callback_query_handler(func=lambda call: call.data.startswith("update_usage"))
def update_usage_callback(call):  # <- passes a CallbackQuery type object to your function
    text = call.data
    uuid = text.split()[1] if len(text.split()) > 1 else None

    if uuid:
        user = User.by_uuid(uuid)
        if not user or user.telegram_id != call.from_user.id:
            _answer(call, text="⛔", show_alert=True, cache_time=1)
            return
        try:
            with force_locale(f'{user.lang or hconfig(ConfigEnum.lang)}'):
                new_text = get_usage_msg(uuid)
                _edit_quiet(call.message.chat.id, call.message.message_id, new_text, reply_markup=user_keyboard(uuid))
                _answer(call, text='Updated', show_alert=False, cache_time=1)
        except Exception as e:
            print(e)
            _answer(call, cache_time=1)


@bot.callback_query_handler(func=lambda call: bool(call.data) and call.data.startswith("lang:menu:"))
def _language_menu_callback(call):
    uuid = call.data.rsplit(":", 1)[-1]
    user = User.by_uuid(uuid) if uuid else None
    if not user or user.telegram_id != call.from_user.id:
        _answer(call, text="⛔", show_alert=True, cache_time=1)
        return
    _answer(call, cache_time=1)
    _edit_quiet(
        call.message.chat.id, call.message.message_id,
        "🌐 زبان را انتخاب کن / Choose your language:",
        reply_markup=_language_keyboard(uuid),
    )


@bot.callback_query_handler(func=lambda call: bool(call.data) and call.data.startswith("lang:set:"))
def _language_set_callback(call):
    parts = call.data.split(":")
    if len(parts) != 4 or parts[2] not in ("fa", "en", "ru", "zh"):
        _answer(call, text="⛔", show_alert=True, cache_time=1)
        return
    code, uuid = parts[2], parts[3]
    user = User.by_uuid(uuid)
    if not user or user.telegram_id != call.from_user.id:
        _answer(call, text="⛔", show_alert=True, cache_time=1)
        return
    from watashipanel.models.config_enum import Lang

    user.lang = Lang(code)
    db.session.commit()
    _answer(call, cache_time=1)
    _edit_quiet(
        call.message.chat.id, call.message.message_id,
        get_usage_msg(uuid),
        reply_markup=user_keyboard(uuid),
    )
