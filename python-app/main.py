import logging
import os
import re
from datetime import datetime, timedelta
from io import BytesIO
from threading import Thread
from uuid import uuid4

from flask import Flask
import matplotlib

matplotlib.use("Agg")
import matplotlib.dates as mdates
import matplotlib.pyplot as plt
from telegram import (
    Update,
    InlineKeyboardButton,
    InlineKeyboardMarkup,
    InlineQueryResultArticle,
    InputTextMessageContent,
    KeyboardButton,
    ReplyKeyboardMarkup,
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

TOKEN = os.environ.get("TELEGRAM_BOT_TOKEN")
if not TOKEN:
    raise RuntimeError(
        "TELEGRAM_BOT_TOKEN is not set. Add it as a Replit Secret."
    )

CURRENCIES = ["USD", "EUR", "UAH", "RUB", "GBP", "PLN", "CNY", "KZT", "BYN"]

CURRENCY_KEYWORDS = {
    "USD": ["usd", "dollar", "доллар", "долар", "бакс", "$"],
    "EUR": ["eur", "euro", "evro", "евро", "эвро", "евр", "eвро", "євро", "€"],
    "UAH": ["uah", "гривн", "гривні", "гривен", "гривень", "грн", "₴"],
    "RUB": ["rub", "рубл", "руб", "₽"],
    "GBP": ["gbp", "фунт", "£"],
    "PLN": ["pln", "злот", "zł"],
    "CNY": ["cny", "yuan", "юан", "¥"],
    "KZT": ["kzt", "tenge", "тенге", "тенгe", "₸"],
    "BYN": ["byn", "br"],
}

MULTI_WORD_ALIASES = [
    (re.compile(r"\bбелорусск\w*\s+руб\w*", re.IGNORECASE), "BYN"),
    (re.compile(r"\bбел\s+руб\w*", re.IGNORECASE), "BYN"),
    (re.compile(r"\bbelarusian\s+rubles?\b", re.IGNORECASE), "BYN"),
    (re.compile(r"\bкитайск\w*\s+юан\w*", re.IGNORECASE), "CNY"),
    (re.compile(r"\bchinese\s+yuan\b", re.IGNORECASE), "CNY"),
    (re.compile(r"\bказахск\w*\s+тенг[еe]\b", re.IGNORECASE), "KZT"),
]

PREPOSITIONS_TO = {"в", "у", "до", "to", "на"}

FLAGS = {
    "USD": "🇺🇸",
    "EUR": "🇪🇺",
    "UAH": "🇺🇦",
    "RUB": "🇷🇺",
    "GBP": "🇬🇧",
    "PLN": "🇵🇱",
    "CNY": "🇨🇳",
    "KZT": "🇰🇿",
    "BYN": "🇧🇾",
}


def fmt_cur(code: str) -> str:
    return f"{FLAGS.get(code, '')}{code}"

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
    for pattern, code in MULTI_WORD_ALIASES:
        text = pattern.sub(f" {code} ", text)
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
            f"💰 {amount} {fmt_cur(from_cur)} = {converted:.2f} {fmt_cur(to_cur)}\n"
            f"🕐 Курс реального времени"
        )
    lines = [f"💰 {amount} {fmt_cur(from_cur)} =", ""]
    for cur in CURRENCIES:
        if cur != from_cur and cur in rates:
            lines.append(f"  {fmt_cur(cur)}: {amount * rates[cur]:.2f}")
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


CHART_SUPPORTED = ["USD", "EUR", "GBP", "PLN", "RUB", "CNY", "KZT", "BYN"]


def fetch_nbu_history(currency: str, days: int = 30):
    end = datetime.utcnow().date()
    start = end - timedelta(days=days)
    url = (
        "https://bank.gov.ua/NBU_Exchange/exchange_site"
        f"?start={start.strftime('%Y%m%d')}&end={end.strftime('%Y%m%d')}"
        f"&valcode={currency}&sort=exchangedate&order=asc&json"
    )
    response = requests.get(url, timeout=15)
    response.raise_for_status()
    rows = response.json()
    series = []
    for row in rows:
        try:
            day = datetime.strptime(row["exchangedate"], "%d.%m.%Y")
            rate = float(row["rate"])
        except (KeyError, ValueError):
            continue
        series.append((day, rate))
    series.sort(key=lambda item: item[0])
    return series


def render_chart(source: str, target: str, series):
    dates = [d for d, _ in series]
    rates = [r for _, r in series]

    fig, ax = plt.subplots(figsize=(10, 5))
    ax.plot(dates, rates, marker="o", linewidth=2, color="#2a6df4")
    ax.fill_between(dates, rates, min(rates), alpha=0.15, color="#2a6df4")
    ax.set_title(f"{source} → {target} за 30 дней", fontsize=14, fontweight="bold")
    ax.set_xlabel("Дата")
    ax.set_ylabel(f"1 {source} в {target}")
    ax.grid(True, alpha=0.3)
    ax.xaxis.set_major_formatter(mdates.DateFormatter("%d.%m"))
    fig.autofmt_xdate()
    fig.tight_layout()

    buf = BytesIO()
    fig.savefig(buf, format="png", dpi=120)
    plt.close(fig)
    buf.seek(0)
    return buf


def build_cross_series(source: str, target: str, days: int = 30):
    """Series of (date, source_in_target_units) using NBU UAH rates."""
    if source == target:
        return []
    if source == "UAH" and target == "UAH":
        return []
    if target == "UAH":
        return fetch_nbu_history(source, days=days)
    if source == "UAH":
        target_series = fetch_nbu_history(target, days=days)
        return [(d, 1.0 / r) for d, r in target_series if r > 0]
    source_series = dict(fetch_nbu_history(source, days=days))
    target_series = dict(fetch_nbu_history(target, days=days))
    common = sorted(set(source_series) & set(target_series))
    return [
        (d, source_series[d] / target_series[d])
        for d in common
        if target_series[d] > 0
    ]


def _resolve_chart_currency(arg: str) -> str:
    detected = detect_currency(arg)
    if detected:
        return detected
    return arg.upper()


async def chart_command(update: Update, context: ContextTypes.DEFAULT_TYPE):
    if not context.args:
        await update.message.reply_text(
            "Использование: /chart EUR  или  /chart EUR USD\n"
            f"Доступные валюты: {', '.join(CHART_SUPPORTED)}, UAH"
        )
        return

    source = _resolve_chart_currency(context.args[0])
    target = _resolve_chart_currency(context.args[1]) if len(context.args) >= 2 else "UAH"

    if source == target:
        await update.message.reply_text("❌ Валюты должны быть разными.")
        return

    allowed = set(CHART_SUPPORTED) | {"UAH"}
    for code in (source, target):
        if code not in allowed:
            await update.message.reply_text(
                f"❌ {code} не поддерживается для графика.\n"
                f"Доступные валюты: {', '.join(CHART_SUPPORTED)}, UAH"
            )
            return

    await update.message.chat.send_action("upload_photo")

    try:
        series = build_cross_series(source, target, days=30)
    except Exception:
        logging.exception("Failed to fetch NBU history")
        await update.message.reply_text("❌ Не удалось получить историю курсов.")
        return

    if not series:
        await update.message.reply_text("❌ Нет данных за этот период.")
        return

    buf = render_chart(source, target, series)
    rates = [r for _, r in series]
    caption = (
        f"📈 {fmt_cur(source)} → {fmt_cur(target)} (30 дней)\n"
        f"Текущий: {rates[-1]:.4f}\n"
        f"Мин: {min(rates):.4f}   Макс: {max(rates):.4f}\n"
        f"Источник: НБУ"
    )
    await update.message.reply_photo(photo=buf, caption=caption)


def _currency_keyboard():
    rows, row = [], []
    for c in CURRENCIES:
        row.append(InlineKeyboardButton(f"{FLAGS.get(c, '')} {c}", callback_data=f"from_{c}"))
        if len(row) == 3:
            rows.append(row)
            row = []
    if row:
        rows.append(row)
    return InlineKeyboardMarkup(rows)


MENU_CONVERT = "💱 Конвертировать"
MENU_CHART = "📈 График курса"
MENU_RATES = "💹 Все курсы"
MENU_HELP = "❓ Помощь"

WELCOME_PHOTO_URL = (
    "https://images.unsplash.com/photo-1580519542036-c47de6196ba5"
    "?w=1200&q=80&auto=format&fit=crop"
)


def _main_menu_keyboard():
    return ReplyKeyboardMarkup(
        [
            [KeyboardButton(MENU_CONVERT), KeyboardButton(MENU_CHART)],
            [KeyboardButton(MENU_RATES), KeyboardButton(MENU_HELP)],
        ],
        resize_keyboard=True,
    )


HELP_TEXT = (
    "❓ Помощь\n"
    "\n"
    "💡 Способы использования:\n"
    "• Напиши: «20 евро в гривны»\n"
    "• Напиши число — пересчитаю по выбранной валюте\n"
    "• /chart EUR — график EUR → UAH за 30 дней\n"
    "• /chart EUR USD — график пары EUR → USD\n"
    "• В группах: @clouddytestbot 100 USD\n"
    "• Inline в любом чате: @clouddytestbot 50 евро\n"
    "\n"
    f"Валюты: {' '.join(fmt_cur(c) for c in CURRENCIES)}"
)


async def _send_all_rates(message):
    try:
        rates = fetch_rates("UAH")
    except Exception:
        logging.exception("Failed to fetch rates")
        await message.reply_text("❌ Не удалось получить курсы. Попробуй позже.")
        return
    lines = ["💹 Курсы к гривне (1 единица → UAH):", ""]
    for cur in CURRENCIES:
        if cur == "UAH" or cur not in rates or rates[cur] == 0:
            continue
        lines.append(f"  {fmt_cur(cur)}: {1 / rates[cur]:.4f} 🇺🇦UAH")
    lines.append("")
    lines.append("🕐 Курс реального времени")
    await message.reply_text("\n".join(lines))


async def start(update: Update, context: ContextTypes.DEFAULT_TYPE):
    user = update.effective_user
    first_name = user.first_name if user and user.first_name else "друг"
    supported = " ".join(fmt_cur(c) for c in CURRENCIES)

    photo_caption = f"💱 Cloudy Bot — твой валютный помощник\n\nПоддерживаю: {supported}"
    try:
        await update.message.reply_photo(photo=WELCOME_PHOTO_URL, caption=photo_caption)
    except Exception:
        logging.exception("Failed to send welcome photo")

    welcome = (
        f"👋 Привет, {first_name}! Я Cloudy Bot 💱\n"
        "Конвертирую валюты в реальном времени!\n"
        "\n"
        "Выбери что хочешь сделать:"
    )
    await update.message.reply_text(welcome, reply_markup=_main_menu_keyboard())


async def currency_selected(update: Update, context: ContextTypes.DEFAULT_TYPE):
    query = update.callback_query
    await query.answer()
    currency = query.data.replace("from_", "")
    context.user_data["from_currency"] = currency
    await query.edit_message_text(f"✅ Выбрано: {fmt_cur(currency)}\n\nВведи сумму:")


async def handle_private_text(update: Update, context: ContextTypes.DEFAULT_TYPE):
    message = update.effective_message
    if message is None or not message.text:
        return

    text = message.text.strip()

    if text == MENU_CONVERT:
        await message.reply_text(
            "💱 Выбери исходную валюту:", reply_markup=_currency_keyboard()
        )
        return
    if text == MENU_CHART:
        await message.reply_text(
            "📈 Используй команду:\n"
            "• /chart EUR — график EUR → UAH за 30 дней\n"
            "• /chart EUR USD — график пары EUR → USD\n"
            f"\nДоступные валюты: {' '.join(fmt_cur(c) for c in CHART_SUPPORTED)} 🇺🇦UAH"
        )
        return
    if text == MENU_RATES:
        await _send_all_rates(message)
        return
    if text == MENU_HELP:
        await message.reply_text(HELP_TEXT)
        return

    amount, from_cur, to_cur = parse_request(text)

    if amount is not None and from_cur is not None:
        await reply_with_conversion(message, amount, from_cur, to_cur)
        return

    if amount is not None and "from_currency" in context.user_data:
        stored = context.user_data["from_currency"]
        await reply_with_conversion(message, amount, stored, to_cur)
        await message.reply_text(
            "Конвертировать ещё?", reply_markup=_currency_keyboard()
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
            f"Доступные валюты: {' '.join(fmt_cur(c) for c in CURRENCIES)}"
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
                title=f"{converted:.2f} {fmt_cur(to_cur)}",
                description=f"{amount} {fmt_cur(from_cur)} → {fmt_cur(to_cur)}",
                input_message_content=InputTextMessageContent(
                    f"💰 {amount} {fmt_cur(from_cur)} = {converted:.2f} {fmt_cur(to_cur)}\n"
                    f"🕐 Курс реального времени"
                ),
            )
        )

    summary_lines = [f"💰 {amount} {fmt_cur(from_cur)} ="]
    for cur in CURRENCIES:
        if cur == from_cur or cur not in rates:
            continue
        converted = amount * rates[cur]
        summary_lines.append(f"  {fmt_cur(cur)}: {converted:.2f}")
        results.append(
            InlineQueryResultArticle(
                id=str(uuid4()),
                title=f"{converted:.2f} {fmt_cur(cur)}",
                description=f"{amount} {fmt_cur(from_cur)} → {fmt_cur(cur)}",
                input_message_content=InputTextMessageContent(
                    f"💰 {amount} {fmt_cur(from_cur)} = {converted:.2f} {fmt_cur(cur)}\n"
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


keep_alive_app = Flask(__name__)


@keep_alive_app.route("/")
def keep_alive_root():
    return "Cloudy Bot is alive 💱", 200


@keep_alive_app.route("/health")
def keep_alive_health():
    return {"status": "ok", "bot": "@clouddytestbot"}, 200


def run_keep_alive():
    port = int(os.environ.get("PORT", "5000"))
    keep_alive_app.run(host="0.0.0.0", port=port, debug=False, use_reloader=False)


def keep_alive():
    thread = Thread(target=run_keep_alive, daemon=True, name="keep-alive")
    thread.start()


def main():
    keep_alive()
    app = Application.builder().token(TOKEN).build()
    app.add_handler(CommandHandler("start", start))
    app.add_handler(CommandHandler("chart", chart_command))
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
