# watashi v12.3.40dev: the old project name was taken out of this file (names, paths and links only)
from flask_babel import gettext as _
from flask_babel import force_locale

from watashipanel.panel.user.user import get_common_data
from watashipanel.models import User
from . import bot


def prepare_me_info(user):
    """
    Prepare response to the "me" command
    @param user: User instance
    @return: A text message
    """
    mode_key = str(getattr(user, 'mode', '') or '').split('.')[-1]
    mode_labels = {'daily': 'روزانه', 'weekly': 'هفتگی', 'monthly': 'ماهانه', 'no_reset': 'بدون ریست'}
    mode_text = mode_labels.get(mode_key, str(getattr(user, 'mode', '') or '—'))
    name = getattr(user, 'name', None) or 'کاربر'
    return (
        f"کاربر گرامی {name}\n\n"
        "اطلاعات حساب شما:\n"
        f"شناسه (UUID): {user.uuid}\n"
        f"آخرین آنلاین: {user.last_online}\n"
        f"روزهای باقی‌مانده: {user.remaining_days}\n"
        f"نوع بسته: {mode_text}\n"
    )

def prepare_help_message():
    """
    Prepare response to the "help" command
    @return: A text message
    """
    commands = {
        'hello': 'شروع کار با ربات',
        'help': 'نمایش اطلاعات دستورهای موجود',
        'info': 'نمایش اطلاعات مصرف شما',
        'me': 'نمایش اطلاعات حساب شما'
    }
    response = "دستورهای موجود:\n"
    for key in commands:
        response += "/" + key + ": "
        response += commands[key] + "\n"
    return response

def prepare_hello_message():
    """
    Prepare response to the "hello" command
    @return: A text message
    """

    response = _("bot.welcome")

    return response


@bot.message_handler(commands=['me'])
def command_me(message):
    """
    TelegramBot command "me"
    @param message:
    """

    text = message.text
    user_uuid = text.split()[1] if len(text.split()) > 1 else None
    if user_uuid:
        user = User.query.filter(User.uuid == f'{user_uuid}').first()

        bot.reply_to(message, prepare_me_info(user))
    else:
        bot.reply_to(message, "لطفاً شناسهٔ کاربر (UUID) را وارد کنید.")


@bot.message_handler(commands=['help'])
def command_help(message):
    """
    TelegramBot command "help"
    @param message:
    """

    bot.reply_to(message, prepare_help_message())


@bot.message_handler(commands=['hello'])
def command_hello(message):
    """
    TelegramBot command "hello"
    @param message:
    """

    with force_locale('fa'):
        bot.reply_to(message, prepare_hello_message())


@bot.message_handler(commands=['info'])
def command_info(message):
    """
    TelegramBot command "info"
    @param message:
    """
    print(message)
    text = message.text
    user_uuid = text.split()[1] if len(text.split()) > 1 else None
    print(user_uuid, text)
    if user_uuid:
        user = User.query.filter(User.uuid == f'{user_uuid}').first()
        information = get_common_data(user_uuid, 'multi')

        bot.reply_to(message,
                     _("اطلاعات نمونهٔ واتاشی شما \n" +
                       "دامنه: {} \n".format(information['domain']) +
                       "سقف حجم: {} گیگابایت\n".format(user.usage_limit_GB) +
                       "مصرف فعلی: {} گیگابایت\n".format(user.current_usage_GB) +
                       "انقضا: {} \n".format(information['expire_s']) +
                       "روزهای باقی‌مانده: {} \n".format(information['expire_days']) +
                       "\n\n موفق باشید 🎉 🎉 🎉 \n"
                       ))
    else:
        bot.reply_to(message, "لطفاً شناسهٔ کاربر (UUID) را وارد کنید.")
