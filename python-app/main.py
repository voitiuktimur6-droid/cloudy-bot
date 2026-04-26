import logging
from telegram import Update, InlineKeyboardButton, InlineKeyboardMarkup
from telegram.ext import Application, CommandHandler, CallbackQueryHandler, MessageHandler, filters, ContextTypes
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

def main():
    app = Application.builder().token(TOKEN).build()
    app.add_handler(CommandHandler("start", start))
    app.add_handler(CallbackQueryHandler(currency_selected))
    app.add_handler(MessageHandler(filters.TEXT & ~filters.COMMAND, handle_amount))
    app.run_polling()

if __name__ == "__main__":
    main()
