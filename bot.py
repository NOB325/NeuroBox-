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
    uid = message.from_user.id
    waiting_for_image.discard(uid)
    waiting_for_grant.discard(uid)
    chat_histories[uid].clear()

    args = message.text.split()
    ref_id = int(args[1]) if len(args) > 1 and args[1].isdigit() else None

    if await db.add_user(uid, message.from_user.username, ref_id) and ref_id and ref_id != uid:
        try:
            await bot.send_message(ref_id, "🎉 По твоей ссылке зарегистрировался друг! Начислено <b>+30 ⚡</b>", parse_mode="HTML")
        except Exception:
            pass

    name = html.escape(message.from_user.first_name or "друг")
    text = (
        f"Привет, <b>{name}</b>! 👋 Добро пожаловать в <b>NeuroBox</b> — твой универсальный ИИ-комбайн.\n\n"
        "💬 <b>Умный чат с памятью</b> — пишу тексты, код и помню ход беседы.\n"
        "🎙️ <b>Голосовой ввод</b> — просто надиктуй вопрос голосовым, я пойму и отвечу.\n"
        "🎨 <b>Генерация картинок</b> — создаю иллюстрации и арты по описанию.\n\n"
        "🎁 Твой стартовый бонус: <b>50 ⚡ Энергии</b>.\n"
        "<i>Напиши текст, запиши голосовое или выбери действие 👇</i>"
    )
    await bot.send_message(message.chat.id, text, reply_markup=main_kb(uid), parse_mode="HTML")

@bot.message_handler(func=lambda m: m.text == "👑 Админ-панель" and m.from_user.id == ADMIN_ID)
async def admin_panel(message):
    total_users, total_balance = await db.get_stats()
    st = "🟢 ВКЛ (0 ₽ API)" if admin_dry_run else "🔴 ВЫКЛ (реальный API)"
    kb = InlineKeyboardMarkup()
    kb.add(InlineKeyboardButton(f"🧪 Тест-режим: {st}", callback_data="admin_toggle_dry"))
    kb.add(InlineKeyboardButton("⚡ Начислить себе +1 000 ⚡", callback_data="admin_self_1000"))
    kb.add(InlineKeyboardButton("🎁 Выдать энергию по ID", callback_data="admin_grant_user"))
    await bot.send_message(
        message.chat.id,
        f"👑 <b>Админ-панель</b>\n\n👥 Юзеров: <b>{total_users}</b>\n🔋 Баланс: <b>{total_balance} ⚡</b>",
        reply_markup=kb,
        parse_mode="HTML"
    )

@bot.callback_query_handler(func=lambda c: c.data == "admin_toggle_dry" and c.from_user.id == ADMIN_ID)
async def admin_toggle_dry_run(call):
    global admin_dry_run
    admin_dry_run = not admin_dry_run
    await bot.answer_callback_query(call.id, f"🧪 Тест-режим: {'ВКЛ' if admin_dry_run else 'ВЫКЛ'}", show_alert=True)
    await admin_panel(call.message)

@bot.callback_query_handler(func=lambda c: c.data == "admin_self_1000" and c.from_user.id == ADMIN_ID)
async def admin_add_self(call):
    await db.update_balance(ADMIN_ID, 1000)
    u = await db.get_user(ADMIN_ID)
    await bot.answer_callback_query(call.id, f"✅ +1 000 ⚡! Баланс: {u['balance']} ⚡", show_alert=True)

@bot.callback_query_handler(func=lambda c: c.data == "admin_grant_user" and c.from_user.id == ADMIN_ID)
async def admin_ask_grant(call):
    waiting_for_grant.add(ADMIN_ID)
    await bot.send_message(call.message.chat.id, "Введи через пробел <b>ID</b> и <b>сумму</b> (например: <code>123456789 500</code>):", parse_mode="HTML")
    await bot.answer_callback_query(call.id)
@bot.message_handler(func=lambda m: m.text == "🧹 Очистить контекст")
async def clear_context(message):
    waiting_for_image.discard(message.from_user.id)
    chat_histories[message.from_user.id].clear()
    await bot.send_message(message.chat.id, "🧹 <b>Память диалога очищена!</b>", parse_mode="HTML")

@bot.message_handler(func=lambda m: m.text == "🎨 Создать картинку")
async def ask_image_prompt(message):
    uid = message.from_user.id
    user = await db.get_user(uid)
    if not user:
        await db.add_user(uid, message.from_user.username)
        user = await db.get_user(uid)

    is_admin = (uid == ADMIN_ID and ADMIN_ID != 0)
    if not is_admin and user["balance"] < IMAGE_COST:
        await bot.send_message(message.chat.id, f"❌ Нужно <b>{IMAGE_COST} ⚡</b>, у тебя <b>{user['balance']} ⚡</b>.", parse_mode="HTML")
        return

    waiting_for_image.add(uid)
    kb = InlineKeyboardMarkup()
    kb.add(InlineKeyboardButton("❌ Отмена", callback_data="cancel_image"))
    await bot.send_message(message.chat.id, f"🎨 <b>Генерация изображения ({IMAGE_COST} ⚡)</b>\n\nОпиши, что нарисовать:", reply_markup=kb, parse_mode="HTML")

@bot.callback_query_handler(func=lambda c: c.data == "cancel_image")
async def cancel_image_mode(call):
    waiting_for_image.discard(call.from_user.id)
    await bot.edit_message_text("❎ Генерация отменена.", chat_id=call.message.chat.id, message_id=call.message.message_id)
    await bot.answer_callback_query(call.id)

@bot.message_handler(func=lambda m: m.text == "👤 Профиль и баланс")
async def show_profile(message):
    uid = message.from_user.id
    waiting_for_image.discard(uid)
    user = await db.get_user(uid)
    if not user:
        await db.add_user(uid, message.from_user.username)
        user = await db.get_user(uid)

    m_info = MODELS[user["mode"]]
    text = (
        f"👤 <b>Профиль</b>\n\n"
        f"🆔 ID: <code>{uid}</code>\n"
        f"⚡ Баланс: <b>{user['balance']} ⚡</b>\n"
        f"🤖 Текст: <b>{m_info['name']}</b> ({m_info['cost']} ⚡)\n"
        f"🎙️ Голос: <b>+{VOICE_COST} ⚡</b>\n"
        f"🎨 Картинка: <b>{IMAGE_COST} ⚡</b>"
    )
    await bot.send_message(message.chat.id, text, parse_mode="HTML")

@bot.message_handler(func=lambda m: m.text == "⚙️ Выбрать режим ИИ")
async def choose_mode(message):
    waiting_for_image.discard(message.from_user.id)
    kb = InlineKeyboardMarkup()
    kb.add(InlineKeyboardButton(f"⚡ Быстрый — {MODELS['fast']['cost']} ⚡", callback_data="mode_fast"))
    kb.add(InlineKeyboardButton(f"🧠 Умный — {MODELS['smart']['cost']} ⚡", callback_data="mode_smart"))
    await bot.send_message(message.chat.id, "Выбери модель:", reply_markup=kb)

@bot.callback_query_handler(func=lambda c: c.data.startswith("mode_"))
async def process_mode(call):
    mode = call.data.split("_")[1]
    await db.set_mode(call.from_user.id, mode)
    await bot.edit_message_text(f"✅ Режим: <b>{MODELS[mode]['name']}</b>", chat_id=call.message.chat.id, message_id=call.message.message_id, parse_mode="HTML")
    await bot.answer_callback_query(call.id)

@bot.message_handler(func=lambda m: m.text == "👥 Пригласить друга")
async def referral_info(message):
    waiting_for_image.discard(message.from_user.id)
    b = await bot.get_me()
    ref_link = "https://" + f"t.me/{b.username}?start={message.from_user.id}"
    await bot.send_message(message.chat.id, f"👥 <b>Партнёрка (+30 ⚡ за друга)</b>\n\nТвоя ссылка:\n<code>{ref_link}</code>", parse_mode="HTML")

@bot.message_handler(func=lambda m: m.text == "💎 Пополнить энергию")
async def topup_menu(message):
    waiting_for_image.discard(message.from_user.id)
    kb = InlineKeyboardMarkup()
    kb.add(InlineKeyboardButton("Старт — 1 000 ⚡ (149 ₽)", callback_data="buy_start"))
    kb.add(InlineKeyboardButton("Оптимум — 3 000 ⚡ (349 ₽)", callback_data="buy_opt"))
    kb.add(InlineKeyboardButton("Профи — 8 000 ⚡ (799 ₽)", callback_data="buy_pro"))
    await bot.send_message(message.chat.id, "Выбери пакет:", reply_markup=kb)

@bot.callback_query_handler(func=lambda c: c.data.startswith("buy_"))
async def process_buy_stub(call):
    await bot.answer_callback_query(call.id, "🚧 Оплата через ЮKassa скоро будет подключена!", show_alert=True)
@bot.message_handler(content_types=["voice"])
async def handle_voice(message):
    uid = message.from_user.id
    is_admin = (uid == ADMIN_ID and ADMIN_ID != 0)
    user = await db.get_user(uid)
    if not user:
        await db.add_user(uid, message.from_user.username)
        user = await db.get_user(uid)

    mode = user["mode"]
    total_cost = VOICE_COST + MODELS[mode]["cost"]
    if not is_admin and user["balance"] < total_cost:
        await bot.send_message(message.chat.id, f"❌ Нужно <b>{total_cost} ⚡</b>, у тебя <b>{user['balance']} ⚡</b>.", parse_mode="HTML")
        return

    if is_admin and admin_dry_run:
        await bot.send_message(message.chat.id, f"🧪 <b>[ТЕСТ]</b> Голос принят ({total_cost} ⚡). API не тратился!", parse_mode="HTML")
        return

    wait_msg = await bot.send_message(message.chat.id, "🎙️ <i>Слушаю и думаю...</i>", parse_mode="HTML")
    try:
        f_info = await bot.get_file(message.voice.file_id)
        audio_bytes = await bot.download_file(f_info.file_path)
        rec_text = await transcribe_voice(audio_bytes)
        if not rec_text.strip():
            await bot.edit_message_text("⚠️ Не удалось разобрать речь.", chat_id=message.chat.id, message_id=wait_msg.message_id)
            return

        hist = chat_histories[uid]
        hist.append({"role": "user", "content": rec_text})
        if len(hist) > MAX_HISTORY:
            hist[:] = hist[-MAX_HISTORY:]

        ans = await ask_ai(hist, mode)
        hist.append({"role": "assistant", "content": ans})
        if not is_admin:
            await db.update_balance(uid, -total_cost)

        await bot.edit_message_text(
            f"🎙️ <i>«{html.escape(rec_text)}»</i>\n\n{html.escape(ans)}",
            chat_id=message.chat.id,
            message_id=wait_msg.message_id,
            parse_mode="HTML"
        )
    except Exception as e:
        logging.error(e)
        await bot.edit_message_text("⚠️ Ошибка обработки голоса. Энергия не списана.", chat_id=message.chat.id, message_id=wait_msg.message_id)

@bot.message_handler(func=lambda m: True, content_types=["text"])
async def handle_text(message):
    uid = message.from_user.id
    is_admin = (uid == ADMIN_ID and ADMIN_ID != 0)
    if is_admin and uid in waiting_for_grant:
        waiting_for_grant.discard(uid)
        parts = message.text.split()
        if len(parts) == 2 and parts[0].isdigit() and parts[1].lstrip("-").isdigit():
            await db.update_balance(int(parts[0]), int(parts[1]))
            await bot.send_message(message.chat.id, f"✅ Начислено <b>{parts[1]} ⚡</b> юзеру <code>{parts[0]}</code>.", parse_mode="HTML")
        else:
            await bot.send_message(message.chat.id, "❌ Формат: <code>ID сумма</code>", parse_mode="HTML")
        return

    user = await db.get_user(uid)
    if not user:
        await db.add_user(uid, message.from_user.username)
        user = await db.get_user(uid)

    if uid in waiting_for_image:
        waiting_for_image.discard(uid)
        if not is_admin and user["balance"] < IMAGE_COST:
            await bot.send_message(message.chat.id, f"❌ Нужно <b>{IMAGE_COST} ⚡</b>.", parse_mode="HTML")
            return
        if is_admin and admin_dry_run:
            await bot.send_message(message.chat.id, f"🧪 <b>[ТЕСТ]</b> Картинка «<i>{html.escape(message.text)}</i>» проверена (0 ₽).", parse_mode="HTML")
            return

        wait_msg = await bot.send_message(message.chat.id, "🎨 <i>Рисую картинку (10–20 сек)...</i>", parse_mode="HTML")
        try:
            img_bytes = await generate_image(message.text)
            if not is_admin:
                await db.update_balance(uid, -IMAGE_COST)
            await bot.delete_message(message.chat.id, wait_msg.message_id)
            pf = io.BytesIO(img_bytes)
            pf.name = "image.png"
            cost_str = "0 ⚡ (админ)" if is_admin else f"{IMAGE_COST} ⚡"
            await bot.send_photo(message.chat.id, pf, caption=f"✨ Готово! Списано <b>{cost_str}</b>", parse_mode="HTML")
        except Exception as e:
            logging.error(e)
            await bot.edit_message_text("⚠️ Ошибка генерации картинки. Энергия не списана.", chat_id=message.chat.id, message_id=wait_msg.message_id)
        return

    mode = user["mode"]
    cost = MODELS[mode]["cost"]
    if not is_admin and user["balance"] < cost:
        await bot.send_message(message.chat.id, f"❌ Нужно <b>{cost} ⚡</b>, у тебя <b>{user['balance']} ⚡</b>.", parse_mode="HTML")
        return
    if is_admin and admin_dry_run:
        await bot.send_message(message.chat.id, f"🧪 <b>[ТЕСТ]</b> Запрос принят ({MODELS[mode]['name']}). 0 ₽.", parse_mode="HTML")
        return

    wait_msg = await bot.send_message(message.chat.id, "⏳ <i>Думаю...</i>", parse_mode="HTML")
    try:
        hist = chat_histories[uid]
        hist.append({"role": "user", "content": message.text})
        if len(hist) > MAX_HISTORY:
            hist[:] = hist[-MAX_HISTORY:]
        ans = await ask_ai(hist, mode)
        hist.append({"role": "assistant", "content": ans})
        if not is_admin:
            await db.update_balance(uid, -cost)
        await bot.edit_message_text(ans, chat_id=message.chat.id, message_id=wait_msg.message_id)
    except Exception as e:
        logging.error(e)
        if chat_histories[uid] and chat_histories[uid][-1]["role"] == "user":
            chat_histories[uid].pop()
        await bot.edit_message_text("⚠️ Ошибка нейросети. Энергия не списана.", chat_id=message.chat.id, message_id=wait_msg.message_id)

async def main():
    await db.init_db()
    print("Бот запущен!")
    while True:
        try:
            await bot.infinity_polling(skip_pending=True, timeout=15, request_timeout=20)
        except Exception as e:
            logging.warning(f"Переподключение: {e}")
            await asyncio.sleep(3)

if __name__ == "__main__":
    asyncio.run(main())
