import asyncio
import html
import io
import logging
import os
from collections import defaultdict
from telebot.async_telebot import AsyncTeleBot
from telebot.types import ReplyKeyboardMarkup, KeyboardButton, InlineKeyboardMarkup, InlineKeyboardButton
from dotenv import load_dotenv

import database as db
from ai_service import ask_ai, generate_image, transcribe_voice, MODELS, IMAGE_COST, VOICE_COST

load_dotenv()
logging.basicConfig(level=logging.INFO)

bot = AsyncTeleBot(os.getenv("BOT_TOKEN"))
ADMIN_ID = int(os.getenv("ADMIN_ID", "0"))

waiting_for_image = set()
waiting_for_grant = set()
chat_histories = defaultdict(list)
MAX_HISTORY = 6

admin_dry_run = False

def main_kb(user_id: int = 0):
    kb = ReplyKeyboardMarkup(resize_keyboard=True)
    kb.row(KeyboardButton("🎨 Создать картинку"), KeyboardButton("⚙️ Выбрать режим ИИ"))
    kb.row(KeyboardButton("🧹 Очистить контекст"), KeyboardButton("👤 Профиль и баланс"))
    kb.row(KeyboardButton("💎 Пополнить энергию"), KeyboardButton("👥 Пригласить друга"))
    if user_id == ADMIN_ID and ADMIN_ID != 0:
        kb.row(KeyboardButton("👑 Админ-панель"))
    return kb

@bot.message_handler(commands=["start"])
async def cmd_start(message):
    user_id = message.from_user.id
    waiting_for_image.discard(user_id)
    waiting_for_grant.discard(user_id)
    chat_histories[user_id].clear()

    args = message.text.split()
    ref_id = int(args[1]) if len(args) > 1 and args[1].isdigit() else None

    is_new = await db.add_user(user_id, message.from_user.username, ref_id)
    if is_new and ref_id and ref_id != user_id:
        try:
            await bot.send_message(ref_id, "🎉 По твоей ссылке зарегистрировался друг! Начислено <b>+30 ⚡</b>", parse_mode="HTML")
        except Exception:
            pass

    safe_name = html.escape(message.from_user.first_name or "друг")
    welcome_text = (
        f"Привет, <b>{safe_name}</b>! 👋 Добро пожаловать в <b>NeuroBox</b> — твой универсальный ИИ-комбайн.\n\n"
        "<b>Что я умею:</b>\n"
        "💬 <b>Умный чат с памятью</b> — пишу тексты, код, помогаю с учёбой и помню ход беседы.\n"
        "🎙️ <b>Голосовой ввод</b> — просто надиктуй вопрос голосовым, я пойму и отвечу.\n"
        "🎨 <b>Генерация картинок</b> — создаю иллюстрации, арты и логотипы по твоему описанию.\n\n"
        "🎁 Твой стартовый бонус: <b>50 ⚡ Энергии</b>.\n"
        "<i>Напиши текст, запиши голосовое или выбери действие ниже 👇</i>"
    )
    await bot.send_message(message.chat.id, welcome_text, reply_markup=main_kb(user_id), parse_mode="HTML")

@bot.message_handler(func=lambda m: m.text == "👑 Админ-панель" and m.from_user.id == ADMIN_ID)
async def admin_panel(message):
    total_users, total_balance = await db.get_stats()
    mode_status = "🟢 ВКЛ (0 ₽ расход API)" if admin_dry_run else "🔴 ВЫКЛ (реальный API)"
    kb = InlineKeyboardMarkup()
    kb.add(InlineKeyboardButton(f"🧪 Тест-режим: {mode_status}", callback_data="admin_toggle_dry"))
    kb.add(InlineKeyboardButton("⚡ Начислить себе +1 000 ⚡", callback_data="admin_self_1000"))
    kb.add(InlineKeyboardButton("🎁 Выдать энергию по ID", callback_data="admin_grant_user"))
    text = (
        f"👑 <b>Панель администратора</b>\n\n"
        f"👥 Всего пользователей: <b>{total_users}</b>\n"
        f"🔋 Суммарный баланс в боте: <b>{total_balance} ⚡</b>\n"
        f"🛡 Для админа энергия <b>⚡ не списывается</b> автоматически."
    )
    await bot.send_message(message.chat.id, text, reply_markup=kb, parse_mode="HTML")

@bot.callback_query_handler(func=lambda call: call.data == "admin_toggle_dry" and call.from_user.id == ADMIN_ID)
async def admin_toggle_dry_run(call):
    global admin_dry_run
    admin_dry_run = not admin_dry_run
    status = "ВКЛЮЧЁН — рубли на ProxyAPI не тратятся!" if admin_dry_run else "ВЫКЛЮЧЕН — идут реальные запросы к нейросети."
    await bot.answer_callback_query(call.id, f"🧪 Тест-режим: {status}", show_alert=True)
    await admin_panel(call.message)

@bot.callback_query_handler(func=lambda call: call.data == "admin_self_1000" and call.from_user.id == ADMIN_ID)
async def admin_add_self(call):
    await db.update_balance(ADMIN_ID, 1000)
    user = await db.get_user(ADMIN_ID)
    await bot.answer_callback_query(call.id, f"✅ Начислено +1 000 ⚡! Баланс: {user['balance']} ⚡", show_alert=True)

@bot.callback_query_handler(func=lambda call: call.data == "admin_grant_user" and call.from_user.id == ADMIN_ID)
async def admin_ask_grant(call):
    waiting_for_grant.add(ADMIN_ID)
    await bot.send_message(
        call.message.chat.id,
        "Введи через пробел <b>ID пользователя</b> и <b>количество энергии</b> (например: <code>123456789 500</code>):",
        parse_mode="HTML"
    )
    await bot.answer_callback_query(call.id)
@bot.message_handler(func=lambda m: m.text == "🧹 Очистить контекст")
async def clear_context(message):
    user_id = message.from_user.id
    waiting_for_image.discard(user_id)
    chat_histories[user_id].clear()
    await bot.send_message(
        message.chat.id,
        "🧹 <b>Память диалога очищена!</b>\nМожешь начать новую тему с чистого листа.",
        parse_mode="HTML"
    )

@bot.message_handler(func=lambda m: m.text == "🎨 Создать картинку")
async def ask_image_prompt(message):
    user_id = message.from_user.id
    user = await db.get_user(user_id)
    if not user:
        await db.add_user(user_id, message.from_user.username)
        user = await db.get_user(user_id)

    is_admin = (user_id == ADMIN_ID and ADMIN_ID != 0)
    if not is_admin and user["balance"] < IMAGE_COST:
        await bot.send_message(
            message.chat.id,
            f"❌ Для генерации картинки нужно <b>{IMAGE_COST} ⚡</b>, а у тебя <b>{user['balance']} ⚡</b>.\nПополни баланс или пригласи друга!",
            parse_mode="HTML"
        )
        return

    waiting_for_image.add(user_id)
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
        f"🤖 Режим текста: <b>{mode_info['name']}</b> ({mode_info['cost']} ⚡)\n"
        f"🎙️ Голосовой ввод: <b>+{VOICE_COST} ⚡</b> за расшифровку\n"
        f"🎨 Генерация картинки: <b>{IMAGE_COST} ⚡</b>"
    )
    await bot.send_message(message.chat.id, text, parse_mode="HTML")

@bot.message_handler(func=lambda m: m.text == "⚙️ Выбрать режим ИИ")
async def choose_mode(message):
    waiting_for_image.discard(message.from_user.id)
    kb = InlineKeyboardMarkup()
    kb.add(InlineKeyboardButton(f"⚡ Быстрый — {MODELS['fast']['cost']} ⚡ / запрос", callback_data="mode_fast"))
    kb.add(InlineKeyboardButton(f"🧠 Умный — {MODELS['smart']['cost']} ⚡ / запрос", callback_data="mode_smart"))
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
    kb.add(InlineKeyboardButton("Пакет Старт — 1 000 ⚡ (149 ₽)", callback_data="buy_start"))
    kb.add(InlineKeyboardButton("Пакет Оптимум — 3 000 ⚡ (349 ₽)", callback_data="buy_opt"))
    kb.add(InlineKeyboardButton("Пакет Профи — 8 000 ⚡ (799 ₽)", callback_data="buy_pro"))
    await bot.send_message(message.chat.id, "Выбери пакет пополнения баланса:", reply_markup=kb)

@bot.callback_query_handler(func=lambda call: call.data.startswith("buy_"))
async def process_buy_stub(call):
    await bot.answer_callback_query(call.id, "🚧 Оплата через ЮKassa скоро будет подключена!", show_alert=True)

@bot.message_handler(content_types=["voice"])
async def handle_voice(message):
    user_id = message.from_user.id
    is_admin = (user_id == ADMIN_ID and ADMIN_ID != 0)
    user = await db.get_user(user_id)
    if not user:
        await db.add_user(user_id, message.from_user.username)
        user = await db.get_user(user_id)

    mode = user["mode"]
    total_cost = VOICE_COST + MODELS[mode]["cost"]

    if not is_admin and user["balance"] < total_cost:
        await bot.send_message(
            message.chat.id,
            f"❌ Для голосового запроса нужно <b>{total_cost} ⚡</b> ({VOICE_COST} ⚡ голос + {MODELS[mode]['cost']} ⚡ ответ), а у тебя <b>{user['balance']} ⚡</b>.",
            parse_mode="HTML"
        )
        return

    if is_admin and admin_dry_run:
        await bot.send_message(
            message.chat.id,
            f"🧪 <b>[ТЕСТ-РЕЖИМ]</b> Голосовое сообщение принято (стоимость {total_cost} ⚡). Рубли на ProxyAPI не потрачены!",
            parse_mode="HTML"
        )
        return

    wait_msg = await bot.send_message(message.chat.id, "🎙️ <i>Слушаю голосовое и готовлю ответ...</i>", parse_mode="HTML")
    try:
        file_info = await bot.get_file(message.voice.file_id)
        audio_bytes = await bot.download_file(file_info.file_path)

        recognized_text = await transcribe_voice(audio_bytes)
        if not recognized_text.strip():
            await bot.edit_message_text("⚠️ Не удалось разобрать речь в голосовом.", chat_id=message.chat.id, message_id=wait_msg.message_id)
            return

        history = chat_histories[user_id]
        history.append({"role": "user", "content": recognized_text})
        if len(history) > MAX_HISTORY:
            history[:] = history[-MAX_HISTORY:]

        answer = await ask_ai(history, mode)
        history.append({"role": "assistant", "content": answer})

        if not is_admin:
            await db.update_balance(user_id, -total_cost)

        final_reply = f"🎙️ <i>Вы сказали: «{html.escape(recognized_text)}»</i>\n\n{html.escape(answer)}"
        await bot.edit_message_text(final_reply, chat_id=message.chat.id, message_id=wait_msg.message_id, parse_mode="HTML")
    except Exception as e:
        logging.error(e)
        await bot.edit_message_text(
            "⚠️ Ошибка при обработке голосового сообщения. Энергия не списана.",
            chat_id=message.chat.id,
            message_id=wait_msg.message_id
        )

@bot.message_handler(func=lambda m: True, content_types=["text"])
async def handle_text(message):
    user_id = message.from_user.id
    is_admin = (user_id == ADMIN_ID and ADMIN_ID != 0)

    if is_admin and user_id in waiting_for_grant:
        waiting_for_grant.discard(user_id)
        parts = message.text.split()
        if len(parts) == 2 and parts[0].isdigit() and parts[1].lstrip("-").isdigit():
            target_id, amount = int(parts[0]), int(parts[1])
            await db.update_balance(target_id, amount)
            await bot.send_message(message.chat.id, f"✅ Пользователю <code>{target_id}</code> начислено <b>{amount} ⚡</b>.", parse_mode="HTML")
        else:
            await bot.send_message(message.chat.id, "❌ Неверный формат. Введи: <code>ID сумма</code>", parse_mode="HTML")
        return

    user = await db.get_user(user_id)
    if not user:
        await db.add_user(user_id, message.from_user.username)
        user = await db.get_user(user_id)

    if user_id in waiting_for_image:
        waiting_for_image.discard(user_id)
        if not is_admin and user["balance"] < IMAGE_COST:
            await bot.send_message(message.chat.id, f"❌ Недостаточно энергии! Нужно <b>{IMAGE_COST} ⚡</b>.", parse_mode="HTML")
            return

        if is_admin and admin_dry_run:
            await bot.send_message(
                message.chat.id,
                f"🧪 <b>[ТЕСТ-РЕЖИМ]</b> Картинка по запросу «<i>{html.escape(message.text)}</i>» успешно проверена. Рубли на ProxyAPI и <b>{IMAGE_COST} ⚡</b> не списаны!",
                parse_mode="HTML"
            )
            return

        wait_msg = await bot.send_message(message.chat.id, "🎨 <i>Рисую картинку (обычно занимает 10–20 секунд)...</i>", parse_mode="HTML")
        try:
            img_bytes = await generate_image(message.text)
            if not is_admin:
                await db.update_balance(user_id, -IMAGE_COST)
            await bot.delete_message(message.chat.id, wait_msg.message_id)
            photo_file = io.BytesIO(img_bytes)
            photo_file.name = "image.png"
            cost_note = "0 ⚡ (режим админа)" if is_admin else f"{IMAGE_COST} ⚡"
            await bot.send_photo(
                message.chat.id,
                photo_file,
                caption=f"✨ Готово! Списано <b>{cost_note}</b>",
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

    if not is_admin and user["balance"] < cost:
        await bot.send_message(
            message.chat.id,
            f"❌ Недостаточно энергии! Нужно <b>{cost} ⚡</b>, а у тебя <b>{user['balance']} ⚡</b>.\nПополни баланс или пригласи друга.",
            parse_mode="HTML"
        )
        return

    if is_admin and admin_dry_run:
        await bot.send_message(
            message.chat.id,
            f"🧪 <b>[ТЕСТ-РЕЖИМ]</b> Текстовый запрос принят в режиме <b>{MODELS[mode]['name']}</b>. Рубли на ProxyAPI не потрачены!",
            parse_mode="HTML"
        )
        return

    wait_msg = await bot.send_message(message.chat.id, "⏳ <i>Думаю над ответом...</i>", parse_mode="HTML")
    try:
        history = chat_histories[user_id]
        history.append({"role": "user", "content": message.text})
        if len(history) > MAX_HISTORY:
            history[:] = history[-MAX_HISTORY:]

        answer = await ask_ai(history, mode)
        history.append({"role": "assistant", "content": answer})

        if not is_admin:
            await db.update_balance(user_id, -cost)
        await bot.edit_message_text(answer, chat_id=message.chat.id, message_id=wait_msg.message_id)
    except Exception as e:
        logging.error(e)
        if chat_histories[user_id] and chat_histories[user_id][-1]["role"] == "user":
            chat_histories[user_id].pop()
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
