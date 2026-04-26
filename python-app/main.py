import logging
from uuid import uuid4
from telegram import (
    Update,
    InlineKeyboardButton,
    InlineKeyboardMarkup,
    InlineQueryResultArticle,
    InputTextMessageContent,
)
from telegram.constants import MessageEntityType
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


def parse_amount_and_currency(text: str):
    amount = None
    from_cur = None
    for part in text.replace(",", ".").split():
        upper = part.upper()
        if upper in CURRENCIES:
            from_cur = upper
            continue
        try:
            amount = float(part)
        except ValueError:
            continue
    return amount, from_cur


def message_mentions_bot(message, bot_username: str) -> bool:
    if not message or not message.text:
        return False
    entities = message.parse_entities(types=[MessageEntityType.MENTION])
    handle = f"@{bot_username}".lower()
    for value in entities.values():
        if value.lower() == handle:
            return True
    return False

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

def build_conversion_text(amount: float, from_cur: str, rates: dict) -> str:
    lines = [f"💰 {amount} {from_cur} =", ""]
    for cur in CURRENCIES:
        if cur != from_cur and cur in rates:
            lines.append(f"  {cur}: {amount * rates[cur]:.2f}")
    lines.append("")
    lines.append("🕐 Курс реального времени")
    return "\n".join(lines)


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
    await update.message.reply_text(build_conversion_text(amount, from_cur, rates))
    keyboard = [[InlineKeyboardButton(c, callback_data=f"from_{c}")] for c in CURRENCIES]
    await update.message.reply_text("Конвертировать ещё?", reply_markup=InlineKeyboardMarkup(keyboard))


async def handle_mention(update: Update, context: ContextTypes.DEFAULT_TYPE):
    message = update.effective_message
    if message is None or not message.text:
        return

    bot_username = context.bot.username
    if not message_mentions_bot(message, bot_username):
        return

    cleaned = message.text.replace(f"@{bot_username}", " ")
    amount, from_cur = parse_amount_and_currency(cleaned)

    if amount is None or from_cur is None:
        await message.reply_text(
            "❌ Формат: @" + bot_username + " 20 EUR\n"
            "Доступные валюты: " + ", ".join(CURRENCIES)
        )
        return

    try:
        response = requests.get(
            f"https://open.er-api.com/v6/latest/{from_cur}", timeout=10
        )
        data = response.json()
        rates = data["rates"]
    except Exception:
        logging.exception("Failed to fetch rates")
        await message.reply_text("❌ Не удалось получить курс валют. Попробуй позже.")
        return

    await message.reply_text(build_conversion_text(amount, from_cur, rates))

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
    app.add_handler(
        MessageHandler(
            filters.TEXT & filters.Entity(MessageEntityType.MENTION),
            handle_mention,
        )
    )
    app.add_handler(
        MessageHandler(
            filters.TEXT & ~filters.COMMAND & filters.ChatType.PRIVATE,
            handle_amount,
        )
    )
    app.run_polling()

if __name__ == "__main__":
    main()
