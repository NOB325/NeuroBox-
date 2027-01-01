import asyncio
import html
import io
import logging
import os
from telebot.async_telebot import AsyncTeleBot
from telebot.types import ReplyKeyboardMarkup, KeyboardButton, InlineKeyboardMarkup, InlineKeyboardButton
from dotenv import load_dotenv

import database as db
from ai_service import ask_ai, generate_image, MODELS, IMAGE_COST

load_dotenv()
logging.basicConfig(level=logging.INFO)

bot = AsyncTeleBot(os.getenv("BOT_TOKEN"))
waiting_for_image = set()

def main_kb():
    kb = ReplyKeyboardMarkup(resize_keyboard=True)
    kb.row(KeyboardButton("🎨 Создать картинку"), KeyboardButton("⚙️ Выбрать режим ИИ"))
    kb.row(KeyboardButton("👤 Профиль и баланс"), KeyboardButton("💎 Пополнить энергию"))
    kb.row(KeyboardButton("👥 Пригласить друга"))
    return kb

@bot.message_handler(commands=["start"])
async def cmd_start(message):
    waiting_for_image.discard(message.from_user.id)
    args = message.text.split()
    ref_id = int(args[1]) if len(args) > 1 and args[1].isdigit() else None

    is_new = await db.add_user(message.from_user.id, message.from_user.username, ref_id)
    if is_new and ref_id and ref_id != message.from_user.id:
        try:
            await bot.send_message(ref_id, "🎉 По твоей ссылке зарегистрировался друг! Начислено <b>+30 ⚡</b>", parse_mode="HTML")
        except Exception:
            pass

    safe_name = html.escape(message.from_user.first_name or "друг")
    welcome_text = (
        f"Привет, <b>{safe_name}</b>! 👋\n\n"
        "Я твой персональный ИИ-комбайн. Напиши мне любой вопрос в чат или нажми <b>«🎨 Создать картинку»</b>!\n\n"
        "🎁 Твой стартовый бонус: <b>50 ⚡ Энергии</b>."
    )
    await bot.send_message(message.chat.id, welcome_text, reply_markup=main_kb(), parse_mode="HTML")

@bot.message_handler(func=lambda m: m.text == "🎨 Создать картинку")
async def ask_image_prompt(message):
    user = await db.get_user(message.from_user.id)
    if not user:
        await db.add_user(message.from_user.id, message.from_user.username)
        user = await db.get_user(message.from_user.id)

    if user["balance"] < IMAGE_COST:
        await bot.send_message(
            message.chat.id,
            f"❌ Для генерации картинки нужно <b>{IMAGE_COST} ⚡</b>, а у тебя <b>{user['balance']} ⚡</b>.\nПополни баланс или пригласи друга!",
            parse_mode="HTML"
        )
        return

    waiting_for_image.add(message.from_user.id)
    kb = InlineKeyboardMarkup()
    kb.add(InlineKeyboardButton("❌ Отмена", callback_data="cancel_image"))
    await bot.send_message(
        message.chat.id,
        f"🎨 <b>Генерация изображения ({IMAGE_COST} ⚡)</b>\n\nОпиши текстом, что нужно нарисовать:",
        reply_markup=kb,
        parse_mode="HTML"
    )

@bot.callback_query_handler(func=lambda call: call.data == "cancel_image")
async def cancel_image_mode(call):
    waiting_for_image.discard(call.from_user.id)
    await bot.edit_message_text(
        "❎ Генерация картинки отменена. Можешь просто писать вопросы в чат!",
        chat_id=call.message.chat.id,
        message_id=call.message.message_id
    )
    await bot.answer_callback_query(call.id)

@bot.message_handler(func=lambda m: m.text == "👤 Профиль и баланс")
async def show_profile(message):
    waiting_for_image.discard(message.from_user.id)
    user = await db.get_user(message.from_user.id)
    if not user:
        await db.add_user(message.from_user.id, message.from_user.username)
        user = await db.get_user(message.from_user.id)
    mode_info = MODELS[user["mode"]]
    text = (
        f"👤 <b>Твой профиль</b>\n\n"
        f"🆔 ID: <code>{user['user_id']}</code>\n"
        f"⚡ Баланс: <b>{user['balance']} ⚡</b>\n"
        f"🤖 Текущий режим текста: <b>{mode_info['name']}</b> ({mode_info['cost']} ⚡)\n"
        f"🎨 Генерация картинки: <b>{IMAGE_COST} ⚡</b>"
    )
    await bot.send_message(message.chat.id, text, parse_mode="HTML")

@bot.message_handler(func=lambda m: m.text == "⚙️ Выбрать режим ИИ")
async def choose_mode(message):
    waiting_for_image.discard(message.from_user.id)
    kb = InlineKeyboardMarkup()
    kb.add(InlineKeyboardButton("⚡ Быстрый — 2 ⚡ / запрос", callback_data="mode_fast"))
    kb.add(InlineKeyboardButton("🧠 Умный — 10 ⚡ / запрос", callback_data="mode_smart"))
    await bot.send_message(message.chat.id, "Выбери модель нейросети для текстовых ответов:", reply_markup=kb)

@bot.callback_query_handler(func=lambda call: call.data.startswith("mode_"))
async def process_mode(call):
    mode = call.data.split("_")[1]
    await db.set_mode(call.from_user.id, mode)
    await bot.edit_message_text(
        f"✅ Выбран режим: <b>{MODELS[mode]['name']}</b>",
        chat_id=call.message.chat.id,
        message_id=call.message.message_id,
        parse_mode="HTML"
    )
    await bot.answer_callback_query(call.id)

@bot.message_handler(func=lambda m: m.text == "👥 Пригласить друга")
async def referral_info(message):
    waiting_for_image.discard(message.from_user.id)
    bot_info = await bot.get_me()
    ref_link = f"https://t.me{bot_info.username}?start={message.from_user.id}"
    text = (
        "👥 <b>Партнёрская программа</b>\n\n"
        "Приглашай друзей и получай <b>+30 ⚡</b> за каждого нового пользователя!\n\n"
        f"Твоя ссылка:\n<code>{ref_link}</code>"
    )
    await bot.send_message(message.chat.id, text, parse_mode="HTML")

@bot.message_handler(func=lambda m: m.text == "💎 Пополнить энергию")
async def topup_menu(message):
    waiting_for_image.discard(message.from_user.id)
    kb = InlineKeyboardMarkup()
    kb.add(InlineKeyboardButton("Пакет Старт — 1 500 ⚡ (149 ₽)", callback_data="buy_start"))
    kb.add(InlineKeyboardButton("Пакет Оптимум — 4 000 ⚡ (349 ₽)", callback_data="buy_opt"))
    kb.add(InlineKeyboardButton("Пакет Профи — 10 000 ⚡ (799 ₽)", callback_data="buy_pro"))
    await bot.send_message(message.chat.id, "Выбери пакет пополнения баланса:", reply_markup=kb)

@bot.callback_query_handler(func=lambda call: call.data.startswith("buy_"))
async def process_buy_stub(call):
    await bot.answer_callback_query(call.id, "🚧 Оплата через ЮKassa скоро будет подключена!", show_alert=True)

@bot.message_handler(func=lambda m: True, content_types=["text"])
async def handle_text(message):
    user_id = message.from_user.id
    user = await db.get_user(user_id)
    if not user:
        await db.add_user(user_id, message.from_user.username)
        user = await db.get_user(user_id)

    if user_id in waiting_for_image:
        waiting_for_image.discard(user_id)
        if user["balance"] < IMAGE_COST:
            await bot.send_message(message.chat.id, f"❌ Недостаточно энергии! Нужно <b>{IMAGE_COST} ⚡</b>.", parse_mode="HTML")
            return

        wait_msg = await bot.send_message(message.chat.id, "🎨 <i>Рисую картинку (обычно занимает 10–20 секунд)...</i>", parse_mode="HTML")
        try:
            img_bytes = await generate_image(message.text)
            await db.update_balance(user_id, -IMAGE_COST)
            await bot.delete_message(message.chat.id, wait_msg.message_id)
            photo_file = io.BytesIO(img_bytes)
            photo_file.name = "image.png"
            await bot.send_photo(
                message.chat.id,
                photo_file,
                caption=f"✨ Готово! Списано <b>{IMAGE_COST} ⚡</b>",
                parse_mode="HTML"
            )
        except Exception as e:
            logging.error(e)
            await bot.edit_message_text(
                "⚠️ Не удалось сгенерировать картинку. Энергия не списана.",
                chat_id=message.chat.id,
                message_id=wait_msg.message_id
            )
        return

    mode = user["mode"]
    cost = MODELS[mode]["cost"]

    if user["balance"] < cost:
        await bot.send_message(
            message.chat.id,
            f"❌ Недостаточно энергии! Нужно <b>{cost} ⚡</b>, а у тебя <b>{user['balance']} ⚡</b>.\nПополни баланс или пригласи друга.",
            parse_mode="HTML"
        )
        return

    wait_msg = await bot.send_message(message.chat.id, "⏳ <i>Думаю над ответом...</i>", parse_mode="HTML")
    try:
        answer = await ask_ai(message.text, mode)
        await db.update_balance(user_id, -cost)
        await bot.edit_message_text(answer, chat_id=message.chat.id, message_id=wait_msg.message_id)
    except Exception as e:
        logging.error(e)
        await bot.edit_message_text(
            "⚠️ Произошла ошибка при обращении к нейросети. Энергия не списана.",
            chat_id=message.chat.id,
            message_id=wait_msg.message_id
        )

async def main():
    await db.init_db()
    print("Бот запущен и готов к работе!")
    while True:
        try:
            await bot.infinity_polling(skip_pending=True, timeout=15, request_timeout=20)
        except Exception as e:
            logging.warning(f"Переподключение: {e}")
            await asyncio.sleep(3)

if __name__ == "__main__":
    asyncio.run(main())
