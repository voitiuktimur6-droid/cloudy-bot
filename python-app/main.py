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

CURRENCY_KEYWORDS = {
    "USD": ["usd", "dollar", "доллар", "долар", "бакс", "$"],
    "EUR": ["eur", "euro", "evro", "евро", "эвро", "евр", "eвро", "євро", "€"],
    "UAH": ["uah", "гривн", "гривні", "гривен", "гривень", "грн", "₴"],
    "RUB": ["rub", "рубл", "руб", "₽"],
    "GBP": ["gbp", "фунт", "£"],
    "PLN": ["pln", "злот", "zł"],
}

PREPOSITIONS_TO = {"в", "у", "до", "to", "на"}

logging.basicConfig(level=logging.INFO)


def _normalize(token: str) -> str:
    return token.lower().strip(".,!?;:()[]{}\"'«»")


def detect_currency(token: str):
    t = _normalize(token)
    if not t:
        return None
    for code, keywords in CURRENCY_KEYWORDS.items():
        if t == code.lower():
            return code
        for kw in keywords:
            if t.startswith(kw):
                return code
    return None


def parse_request(text: str):
    """Parse free-form text into (amount, from_currency, to_currency_or_None)."""
    text = text.replace(",", ".")
    raw_tokens = text.split()
    lower_tokens = [_normalize(t) for t in raw_tokens]

    amount = None
    for tok in raw_tokens:
        try:
            amount = float(tok.strip(".,"))
            break
        except ValueError:
            continue

    consumed = set()
    to_cur = None
    for i, tok in enumerate(lower_tokens):
        if tok in PREPOSITIONS_TO:
            for j in range(i + 1, len(lower_tokens)):
                cand = detect_currency(lower_tokens[j])
                if cand:
                    to_cur = cand
                    consumed.add(i)
                    consumed.add(j)
                    break
            if to_cur:
                break

    from_cur = None
    for i, tok in enumerate(lower_tokens):
        if i in consumed:
            continue
        cand = detect_currency(tok)
        if cand:
            from_cur = cand
            break

    return amount, from_cur, to_cur


def message_mentions_bot(message, bot_username: str) -> bool:
    if not message or not message.text:
        return False
    entities = message.parse_entities(types=[MessageEntityType.MENTION])
    handle = f"@{bot_username}".lower()
    for value in entities.values():
        if value.lower() == handle:
            return True
    return False


def build_conversion_text(amount: float, from_cur: str, rates: dict, to_cur: str | None = None) -> str:
    if to_cur and to_cur in rates:
        converted = amount * rates[to_cur]
        return (
            f"💰 {amount} {from_cur} = {converted:.2f} {to_cur}\n"
            f"🕐 Курс реального времени"
        )
    lines = [f"💰 {amount} {from_cur} =", ""]
    for cur in CURRENCIES:
        if cur != from_cur and cur in rates:
            lines.append(f"  {cur}: {amount * rates[cur]:.2f}")
    lines.append("")
    lines.append("🕐 Курс реального времени")
    return "\n".join(lines)


def fetch_rates(from_cur: str):
    response = requests.get(f"https://open.er-api.com/v6/latest/{from_cur}", timeout=10)
    data = response.json()
    return data["rates"]


async def reply_with_conversion(message, amount: float, from_cur: str, to_cur: str | None):
    try:
        rates = fetch_rates(from_cur)
    except Exception:
        logging.exception("Failed to fetch rates")
        await message.reply_text("❌ Не удалось получить курс валют. Попробуй позже.")
        return
    await message.reply_text(build_conversion_text(amount, from_cur, rates, to_cur))


async def start(update: Update, context: ContextTypes.DEFAULT_TYPE):
    keyboard = [[InlineKeyboardButton(c, callback_data=f"from_{c}")] for c in CURRENCIES]
    await update.message.reply_text("💱 Выбери валюту:", reply_markup=InlineKeyboardMarkup(keyboard))


async def currency_selected(update: Update, context: ContextTypes.DEFAULT_TYPE):
    query = update.callback_query
    await query.answer()
    currency = query.data.replace("from_", "")
    context.user_data["from_currency"] = currency
    await query.edit_message_text(f"✅ Выбрано: {currency}\n\nВведи сумму:")


async def handle_private_text(update: Update, context: ContextTypes.DEFAULT_TYPE):
    message = update.effective_message
    if message is None or not message.text:
        return

    amount, from_cur, to_cur = parse_request(message.text)

    if amount is not None and from_cur is not None:
        await reply_with_conversion(message, amount, from_cur, to_cur)
        return

    if amount is not None and "from_currency" in context.user_data:
        stored = context.user_data["from_currency"]
        await reply_with_conversion(message, amount, stored, to_cur)
        keyboard = [[InlineKeyboardButton(c, callback_data=f"from_{c}")] for c in CURRENCIES]
        await message.reply_text(
            "Конвертировать ещё?", reply_markup=InlineKeyboardMarkup(keyboard)
        )
        return

    if "from_currency" not in context.user_data:
        await message.reply_text("Сначала нажми /start или напиши, например: 20 евро в гривны")
        return

    await message.reply_text("❌ Введи число, например: 40")


async def handle_mention(update: Update, context: ContextTypes.DEFAULT_TYPE):
    message = update.effective_message
    if message is None or not message.text:
        return

    bot_username = context.bot.username
    if not message_mentions_bot(message, bot_username):
        return

    cleaned = message.text.replace(f"@{bot_username}", " ")
    amount, from_cur, to_cur = parse_request(cleaned)

    if amount is None or from_cur is None:
        await message.reply_text(
            f"❌ Формат: @{bot_username} 20 евро в гривны\n"
            f"Доступные валюты: {', '.join(CURRENCIES)}"
        )
        return

    await reply_with_conversion(message, amount, from_cur, to_cur)


async def handle_group_text(update: Update, context: ContextTypes.DEFAULT_TYPE):
    message = update.effective_message
    if message is None or not message.text:
        return

    bot_username = context.bot.username
    if message_mentions_bot(message, bot_username):
        return

    amount, from_cur, to_cur = parse_request(message.text)
    if amount is None or from_cur is None:
        return

    await reply_with_conversion(message, amount, from_cur, to_cur)


async def inline_query(update: Update, context: ContextTypes.DEFAULT_TYPE):
    query = update.inline_query.query.strip()
    if not query:
        await update.inline_query.answer(
            [
                InlineQueryResultArticle(
                    id=str(uuid4()),
                    title="Введи сумму и валюту",
                    description="Например: 20 евро или 100 UAH в евро",
                    input_message_content=InputTextMessageContent(
                        "Используй формат: 20 евро в гривны"
                    ),
                )
            ],
            cache_time=1,
        )
        return

    amount, from_cur, to_cur = parse_request(query)

    if amount is None or from_cur is None:
        await update.inline_query.answer(
            [
                InlineQueryResultArticle(
                    id=str(uuid4()),
                    title="❌ Неверный формат",
                    description="Введи сумму и валюту, например: 20 евро",
                    input_message_content=InputTextMessageContent(
                        "Используй формат: 20 евро в гривны"
                    ),
                )
            ],
            cache_time=1,
        )
        return

    try:
        rates = fetch_rates(from_cur)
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

    if to_cur and to_cur in rates:
        converted = amount * rates[to_cur]
        results.append(
            InlineQueryResultArticle(
                id=str(uuid4()),
                title=f"{converted:.2f} {to_cur}",
                description=f"{amount} {from_cur} → {to_cur}",
                input_message_content=InputTextMessageContent(
                    f"💰 {amount} {from_cur} = {converted:.2f} {to_cur}\n"
                    f"🕐 Курс реального времени"
                ),
            )
        )

    summary_lines = [f"💰 {amount} {from_cur} ="]
    for cur in CURRENCIES:
        if cur == from_cur or cur not in rates:
            continue
        converted = amount * rates[cur]
        summary_lines.append(f"  {cur}: {converted:.2f}")
        results.append(
            InlineQueryResultArticle(
                id=str(uuid4()),
                title=f"{converted:.2f} {cur}",
                description=f"{amount} {from_cur} → {cur}",
                input_message_content=InputTextMessageContent(
                    f"💰 {amount} {from_cur} = {converted:.2f} {cur}\n"
                    f"🕐 Курс реального времени"
                ),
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
            filters.TEXT & ~filters.COMMAND & filters.ChatType.GROUPS,
            handle_group_text,
        )
    )
    app.add_handler(
        MessageHandler(
            filters.TEXT & ~filters.COMMAND & filters.ChatType.PRIVATE,
            handle_private_text,
        )
    )
    app.run_polling()


if __name__ == "__main__":
    main()
