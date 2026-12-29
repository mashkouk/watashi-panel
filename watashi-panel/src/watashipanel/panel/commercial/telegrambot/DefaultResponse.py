from . import bot


@bot.message_handler(func=lambda message: True)
def not_handled(message):
    bot.reply_to(message, "متوجه درخواست شما نشدم.")


@bot.callback_query_handler(func=lambda call: True)
def update_usage_callback(call):  # <- passes a CallbackQuery type object to your function
    bot.answer_callback_query(call.id, "درخواست نامعتبر است", cache_time=1)
