import logging
from uuid import uuid4
from telegram import (
    Update,
    InlineKeyboardButton,
    InlineKeyboardMarkup,
    InlineQueryResultArticle,
    InputTextMessageContent,
)
from telegram.ext import (
    Application,
    CommandHandler,
    CallbackQueryHandler,
    MessageHandler,
    InlineQueryHandler,
    filters,
    ContextTypes,
)
import requests

TOKEN = "8734230638:AAGpRR72RnT5PxTHKBpJOnXhOmjHQ6Ix7gY"

CURRENCIES = ["USD", "EUR", "UAH", "RUB", "GBP", "PLN"]

logging.basicConfig(level=logging.INFO)

async def start(update: Update, context: ContextTypes.DEFAULT_TYPE):
    keyboard = [[InlineKeyboardButton(c, callback_data=f"from_{c}")] for c in CURRENCIES]
    await update.message.reply_text("💱 Выбери валюту:", reply_markup=InlineKeyboardMarkup(keyboard))

async def currency_selected(update: Update, context: ContextTypes.DEFAULT_TYPE):
    query = update.callback_query
    await query.answer()
    currency = query.data.replace("from_", "")
    context.user_data["from_currency"] = currency
    await query.edit_message_text(f"✅ Выбрано: {currency}\n\nВведи сумму:")

async def handle_amount(update: Update, context: ContextTypes.DEFAULT_TYPE):
    if "from_currency" not in context.user_data:
        await update.message.reply_text("Сначала нажми /start")
        return
    try:
        amount = float(update.message.text.replace(",", "."))
    except ValueError:
        await update.message.reply_text("❌ Введи число, например: 40")
        return
    from_cur = context.user_data["from_currency"]
    response = requests.get(f"https://open.er-api.com/v6/latest/{from_cur}")
    data = response.json()
    rates = data["rates"]
    result = f"💰 {amount} {from_cur} =\n\n"
    for cur in CURRENCIES:
        if cur != from_cur:
            converted = amount * rates[cur]
            result += f"  {cur}: {converted:.2f}\n"
    result += "\n🕐 Курс реального времени"
    await update.message.reply_text(result)
    keyboard = [[InlineKeyboardButton(c, callback_data=f"from_{c}")] for c in CURRENCIES]
    await update.message.reply_text("Конвертировать ещё?", reply_markup=InlineKeyboardMarkup(keyboard))

async def inline_query(update: Update, context: ContextTypes.DEFAULT_TYPE):
    query = update.inline_query.query.strip()
    if not query:
        await update.inline_query.answer(
            [
                InlineQueryResultArticle(
                    id=str(uuid4()),
                    title="Введи сумму и валюту",
                    description="Например: 20 EUR или 100 UAH",
                    input_message_content=InputTextMessageContent(
                        "Используй формат: 20 EUR"
                    ),
                )
            ],
            cache_time=1,
        )
        return

    parts = query.replace(",", ".").split()
    amount = None
    from_cur = None
    for part in parts:
        upper = part.upper()
        if upper in CURRENCIES:
            from_cur = upper
        else:
            try:
                amount = float(part)
            except ValueError:
                continue

    if amount is None or from_cur is None:
        await update.inline_query.answer(
            [
                InlineQueryResultArticle(
                    id=str(uuid4()),
                    title="❌ Неверный формат",
                    description="Введи сумму и валюту, например: 20 EUR",
                    input_message_content=InputTextMessageContent(
                        "Используй формат: 20 EUR"
                    ),
                )
            ],
            cache_time=1,
        )
        return

    try:
        response = requests.get(f"https://open.er-api.com/v6/latest/{from_cur}", timeout=10)
        data = response.json()
        rates = data["rates"]
    except Exception as e:
        logging.exception("Failed to fetch rates")
        await update.inline_query.answer(
            [
                InlineQueryResultArticle(
                    id=str(uuid4()),
                    title="❌ Ошибка получения курса",
                    description=str(e),
                    input_message_content=InputTextMessageContent(
                        "Не удалось получить курс валют. Попробуй позже."
                    ),
                )
            ],
            cache_time=1,
        )
        return

    results = []
    summary_lines = [f"💰 {amount} {from_cur} ="]
    for cur in CURRENCIES:
        if cur == from_cur or cur not in rates:
            continue
        converted = amount * rates[cur]
        summary_lines.append(f"  {cur}: {converted:.2f}")
        message_text = (
            f"💰 {amount} {from_cur} = {converted:.2f} {cur}\n"
            f"🕐 Курс реального времени"
        )
        results.append(
            InlineQueryResultArticle(
                id=str(uuid4()),
                title=f"{converted:.2f} {cur}",
                description=f"{amount} {from_cur} → {cur}",
                input_message_content=InputTextMessageContent(message_text),
            )
        )

    summary_lines.append("\n🕐 Курс реального времени")
    summary_text = "\n".join(summary_lines)
    results.insert(
        0,
        InlineQueryResultArticle(
            id=str(uuid4()),
            title=f"Все валюты для {amount} {from_cur}",
            description="Отправить полный список конвертаций",
            input_message_content=InputTextMessageContent(summary_text),
        ),
    )

    await update.inline_query.answer(results, cache_time=1)

def main():
    app = Application.builder().token(TOKEN).build()
    app.add_handler(CommandHandler("start", start))
    app.add_handler(CallbackQueryHandler(currency_selected))
    app.add_handler(InlineQueryHandler(inline_query))
    app.add_handler(MessageHandler(filters.TEXT & ~filters.COMMAND, handle_amount))
    app.run_polling()

if __name__ == "__main__":
    main()
