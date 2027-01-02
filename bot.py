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
from ai_service import (
    ask_ai, generate_image, transcribe_voice, analyze_image, text_to_speech,
    MODELS, ROLES, IMAGE_COST, VOICE_COST, TTS_COST, VISION_COST
)
from payment_service import (
    PACKAGES, is_yookassa_configured, create_yookassa_payment, check_yookassa_payment
)

load_dotenv()
logging.basicConfig(level=logging.INFO)

bot = AsyncTeleBot(os.getenv("BOT_TOKEN"))
ADMIN_ID = int(os.getenv("ADMIN_ID", "0"))
OFFER_URL = os.getenv("OFFER_URL", "https://telegra.ph").strip()
PRIVACY_URL = os.getenv("PRIVACY_URL", "https://telegra.ph").strip()

waiting_for_image = set()
waiting_for_tts = set()
waiting_for_grant = set()
waiting_for_review = set()
waiting_for_complaint = set()
active_users = set()
user_roles = defaultdict(lambda: "helper")
chat_histories = defaultdict(list)
MAX_HISTORY = 6
admin_dry_run = False

def main_kb(user_id: int = 0):
    kb = ReplyKeyboardMarkup(resize_keyboard=True)
    kb.row(KeyboardButton("🎨 Создать картинку"), KeyboardButton("🔊 Озвучить текст"))
    kb.row(KeyboardButton("⚙️ Нейросети"), KeyboardButton("🎭 Роль ИИ"))
    kb.row(KeyboardButton("🧹 Сброс диалога"), KeyboardButton("👤 Мой профиль"))
    kb.row(KeyboardButton("💎 Пополнить энергию"), KeyboardButton("👥 Пригласить друга"))
    kb.row(KeyboardButton("⭐ Отзывы и жалобы"), KeyboardButton("📄 Оферта и документы"))
    if user_id == ADMIN_ID and ADMIN_ID != 0:
        kb.row(KeyboardButton("👑 Админ-панель"))
    return kb

def reset_states(uid: int):
    waiting_for_image.discard(uid)
    waiting_for_tts.discard(uid)
    waiting_for_grant.discard(uid)
    waiting_for_review.discard(uid)
    waiting_for_complaint.discard(uid)
@bot.message_handler(commands=["start"])
async def cmd_start(message):
    uid = message.from_user.id
    reset_states(uid)
    chat_histories[uid].clear()

    args = message.text.split()
    ref_id = int(args[1]) if len(args) > 1 and args[1].isdigit() else None
    await db.add_user(uid, message.from_user.username, ref_id)

    name = html.escape(message.from_user.first_name or "друг")
    text = (
        f"❤️ <b>Привет, {name}!</b> Я — <b>NeuroBox</b>, твой главный ИИ-помощник в Telegram.\n\n"
        "↳ Отправь <b>голосовое сообщение</b> — я пойму и отвечу\n"
        "↳ Пришли <b>фотографию с заданием</b> — я решу и объясню\n"
        "↳ Напишу пост, сочинение, реферат или рабочий код\n"
        "↳ Нарисую <b>картину</b> по твоему описанию\n"
        "↳ Озвучу любой твой текст живым голосом\n"
        "↳ Побуду личным психологом или наставником\n\n"
        "<blockquote>🎁 Тебе начислено <b>25 ⚡ Энергии</b> для старта. Выбирай нейросеть или просто пиши вопрос прямо в чат!</blockquote>"
    )
    await bot.send_message(message.chat.id, text, reply_markup=main_kb(uid), parse_mode="HTML")

@bot.message_handler(func=lambda m: m.text == "⭐ Отзывы и жалобы")
async def feedback_menu(message):
    reset_states(message.from_user.id)
    kb = InlineKeyboardMarkup()
    kb.add(InlineKeyboardButton("📖 Читать отзывы пользователей", callback_data="fb_read"))
    kb.add(InlineKeyboardButton("✍️ Оставить отзыв (+15 ⚡ бонус)", callback_data="fb_write"))
    kb.add(InlineKeyboardButton("⚠️ Написать жалобу / Поддержка", callback_data="fb_complaint"))
    await bot.send_message(
        message.chat.id,
        "⭐ <b>Отзывы и поддержка NeuroBox</b>\n\nЗдесь можно почитать реальные впечатления других пользователей, поделиться своим мнением или обратиться в поддержку:",
        reply_markup=kb,
        parse_mode="HTML"
    )

@bot.callback_query_handler(func=lambda c: c.data == "fb_read")
async def fb_read_reviews(call):
    reviews = await db.get_approved_reviews(10)
    if not reviews:
        await bot.answer_callback_query(call.id, "Пока нет опубликованных отзывов — стань первым и получи +15 ⚡!", show_alert=True)
        return
    lines = ["📖 <b>Последние отзывы пользователей:</b>\n"]
    for r in reviews:
        author = html.escape(r["author_name"] or "Пользователь")
        r_text = html.escape(r["text"])
        lines.append(f"👤 <b>{author}:</b>\n<blockquote>«{r_text}»</blockquote>")
    await bot.send_message(call.message.chat.id, "\n".join(lines), parse_mode="HTML")
    await bot.answer_callback_query(call.id)

@bot.callback_query_handler(func=lambda c: c.data == "fb_write")
async def fb_start_review(call):
    uid = call.from_user.id
    reset_states(uid)
    waiting_for_review.add(uid)
    kb = InlineKeyboardMarkup()
    kb.add(InlineKeyboardButton("❌ Отмена", callback_data="cancel_action"))
    await bot.send_message(
        call.message.chat.id,
        "✍️ <b>Напиши свой отзыв о боте</b> (от 10 до 500 символов).\nПосле проверки модератором он появится в общем списке, а тебе начислится <b>+15 ⚡</b>!",
        reply_markup=kb,
        parse_mode="HTML"
    )
    await bot.answer_callback_query(call.id)

@bot.callback_query_handler(func=lambda c: c.data == "fb_complaint")
async def fb_start_complaint(call):
    uid = call.from_user.id
    reset_states(uid)
    waiting_for_complaint.add(uid)
    kb = InlineKeyboardMarkup()
    kb.add(InlineKeyboardButton("❌ Отмена", callback_data="cancel_action"))
    await bot.send_message(
        call.message.chat.id,
        "⚠️ <b>Обращение в поддержку / Жалоба</b>\n\nОпиши проблему или свой вопрос одним сообщением — оно сразу попадёт администратору:",
        reply_markup=kb,
        parse_mode="HTML"
    )
    await bot.answer_callback_query(call.id)

@bot.callback_query_handler(func=lambda c: c.data.startswith("rev_ok_") and c.from_user.id == ADMIN_ID)
async def admin_approve_rev(call):
    rev_id = int(call.data.split("_")[2])
    approved = await db.approve_review(rev_id)
    if approved:
        await bot.edit_message_text(
            call.message.text + "\n\n✅ <b>ОПУБЛИКОВАНО (+15 ⚡ начислено автору)</b>",
            chat_id=call.message.chat.id,
            message_id=call.message.message_id,
            parse_mode="HTML"
        )
        try:
            await bot.send_message(approved["user_id"], "🎉 Твой отзыв прошёл модерацию и опубликован! Начислено <b>+15 ⚡</b>.", parse_mode="HTML")
        except Exception:
            pass
    else:
        await bot.answer_callback_query(call.id, "Уже обработано.")

@bot.callback_query_handler(func=lambda c: c.data == "rev_no" and c.from_user.id == ADMIN_ID)
async def admin_reject_rev(call):
    await bot.edit_message_text(
        call.message.text + "\n\n❌ <b>ОТКЛОНЕНО</b>",
        chat_id=call.message.chat.id,
        message_id=call.message.message_id,
        parse_mode="HTML"
    )
@bot.message_handler(func=lambda m: m.text == "📄 Оферта и документы")
async def show_docs(message):
    reset_states(message.from_user.id)
    kb = InlineKeyboardMarkup()
    kb.add(InlineKeyboardButton("📜 Публичная оферта", url=OFFER_URL))
    kb.add(InlineKeyboardButton("🔒 Политика конфиденциальности", url=PRIVACY_URL))
    text = (
        "📄 <b>Юридическая информация и документы</b>\n\n"
        "Оплачивая услуги в боте <b>NeuroBox</b>, вы соглашаетесь с условиями Публичной оферты и Политикой обработки персональных данных.\n\n"
        "💳 Приём платежей осуществляется официально через сервис <b>ЮKassa</b> с выдачей чека."
    )
    await bot.send_message(message.chat.id, text, reply_markup=kb, parse_mode="HTML")

@bot.message_handler(func=lambda m: m.text == "👑 Админ-панель" and m.from_user.id == ADMIN_ID)
async def admin_panel(message):
    total_users, total_balance = await db.get_stats()
    st = "🟢 ВКЛ (0 ₽ API)" if admin_dry_run else "🔴 ВЫКЛ (реальный API)"
    yk = "🟢 Подключена" if is_yookassa_configured() else "🟡 Ожидает ключи"
    kb = InlineKeyboardMarkup()
    kb.add(InlineKeyboardButton(f"🧪 Тест-режим: {st}", callback_data="admin_toggle_dry"))
    kb.add(InlineKeyboardButton("⚡ Начислить себе +1 000 ⚡", callback_data="admin_self_1000"))
    kb.add(InlineKeyboardButton("🎁 Выдать энергию по ID", callback_data="admin_grant_user"))
    await bot.send_message(
        message.chat.id,
        f"👑 <b>Админ-панель</b>\n\n👥 Юзеров: <b>{total_users}</b>\n🔋 Баланс: <b>{total_balance} ⚡</b>\n💳 ЮKassa: <b>{yk}</b>",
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

@bot.message_handler(func=lambda m: m.text == "🧹 Сброс диалога")
async def clear_context(message):
    reset_states(message.from_user.id)
    chat_histories[message.from_user.id].clear()
    await bot.send_message(message.chat.id, "🧹 <b>История диалога очищена!</b> Можешь начать новую тему.", parse_mode="HTML")

@bot.message_handler(func=lambda m: m.text == "🎭 Роль ИИ")
async def choose_role(message):
    reset_states(message.from_user.id)
    kb = InlineKeyboardMarkup()
    for k, v in ROLES.items():
        kb.add(InlineKeyboardButton(v["name"], callback_data=f"role_{k}"))
    await bot.send_message(message.chat.id, "Выбери характер общения нейросети:", reply_markup=kb)

@bot.callback_query_handler(func=lambda c: c.data.startswith("role_"))
async def process_role(call):
    rk = call.data.split("_")[1]
    user_roles[call.from_user.id] = rk
    chat_histories[call.from_user.id].clear()
    await bot.edit_message_text(f"✅ Установлена роль: <b>{ROLES[rk]['name']}</b>", chat_id=call.message.chat.id, message_id=call.message.message_id, parse_mode="HTML")
    await bot.answer_callback_query(call.id)

@bot.message_handler(func=lambda m: m.text == "⚙️ Нейросети")
async def choose_mode(message):
    reset_states(message.from_user.id)
    kb = InlineKeyboardMarkup()
    for k, v in MODELS.items():
        kb.add(InlineKeyboardButton(f"{v['name']} — {v['cost']} ⚡", callback_data=f"mode_{k}"))
    await bot.send_message(message.chat.id, "Выбери модель нейросети для ответов:", reply_markup=kb)

@bot.callback_query_handler(func=lambda c: c.data.startswith("mode_"))
async def process_mode(call):
    mode = call.data.split("_")[1]
    await db.set_mode(call.from_user.id, mode)
    await bot.edit_message_text(f"✅ Выбрана модель: <b>{MODELS[mode]['name']}</b>", chat_id=call.message.chat.id, message_id=call.message.message_id, parse_mode="HTML")
    await bot.answer_callback_query(call.id)
@bot.message_handler(func=lambda m: m.text == "🎨 Создать картинку")
async def ask_image_prompt(message):
    uid = message.from_user.id
    reset_states(uid)
    user = await db.get_user(uid) or (await db.add_user(uid, message.from_user.username) and await db.get_user(uid))
    is_admin = (uid == ADMIN_ID and ADMIN_ID != 0)
    if not is_admin and user["balance"] < IMAGE_COST:
        await bot.send_message(message.chat.id, f"❌ Нужно <b>{IMAGE_COST} ⚡</b>, у тебя <b>{user['balance']} ⚡</b>.", parse_mode="HTML")
        return
    waiting_for_image.add(uid)
    kb = InlineKeyboardMarkup()
    kb.add(InlineKeyboardButton("❌ Отмена", callback_data="cancel_action"))
    await bot.send_message(message.chat.id, f"🎨 <b>Генерация картинки ({IMAGE_COST} ⚡)</b>\n\nОпиши текстом, что нужно нарисовать:", reply_markup=kb, parse_mode="HTML")

@bot.message_handler(func=lambda m: m.text == "🔊 Озвучить текст")
async def ask_tts_prompt(message):
    uid = message.from_user.id
    reset_states(uid)
    user = await db.get_user(uid) or (await db.add_user(uid, message.from_user.username) and await db.get_user(uid))
    is_admin = (uid == ADMIN_ID and ADMIN_ID != 0)
    if not is_admin and user["balance"] < TTS_COST:
        await bot.send_message(message.chat.id, f"❌ Для озвучки нужно <b>{TTS_COST} ⚡</b>, у тебя <b>{user['balance']} ⚡</b>.", parse_mode="HTML")
        return
    waiting_for_tts.add(uid)
    kb = InlineKeyboardMarkup()
    kb.add(InlineKeyboardButton("❌ Отмена", callback_data="cancel_action"))
    await bot.send_message(message.chat.id, f"🔊 <b>Озвучка текста ({TTS_COST} ⚡)</b>\n\nОтправь текст (до 1 000 символов), и я пришлю голосовое:", reply_markup=kb, parse_mode="HTML")

@bot.callback_query_handler(func=lambda c: c.data == "cancel_action")
async def cancel_action(call):
    reset_states(call.from_user.id)
    await bot.edit_message_text("❎ Действие отменено.", chat_id=call.message.chat.id, message_id=call.message.message_id)
    await bot.answer_callback_query(call.id)

@bot.message_handler(func=lambda m: m.text == "👤 Мой профиль")
async def show_profile(message):
    uid = message.from_user.id
    reset_states(uid)
    user = await db.get_user(uid) or (await db.add_user(uid, message.from_user.username) and await db.get_user(uid))
    m_info = MODELS.get(user["mode"], MODELS["fast"])
    r_info = ROLES[user_roles[uid]]
    text = (
        f"👤 <b>Мой профиль</b>\n\n"
        f"🆔 ID: <code>{uid}</code>\n"
        f"⚡ Баланс: <b>{user['balance']} ⚡</b>\n"
        f"🤖 Модель: <b>{m_info['name']}</b> ({m_info['cost']} ⚡)\n"
        f"🎭 Роль: <b>{r_info['name']}</b>\n\n"
        f"<b>Тарифы функций:</b>\n"
        f"↳ 📸 Разбор фото: <b>{VISION_COST} ⚡</b>\n"
        f"↳ 🎨 Картинка: <b>{IMAGE_COST} ⚡</b>\n"
        f"↳ 🔊 Озвучка: <b>{TTS_COST} ⚡</b> | 🎙️ Голос: <b>+{VOICE_COST} ⚡</b>"
    )
    await bot.send_message(message.chat.id, text, parse_mode="HTML")

@bot.message_handler(func=lambda m: m.text == "👥 Пригласить друга")
async def referral_info(message):
    reset_states(message.from_user.id)
    b = await bot.get_me()
    ref_link = "https://" + f"t.me/{b.username}?start={message.from_user.id}"
    text = (
        "👥 <b>Партнёрская программа</b>\n\n"
        "Приглашай друзей и получай <b>+15 ⚡</b> после того, как друг задаст боту свой первый вопрос (до 5 начислений в сутки)!\n\n"
        f"Твоя ссылка:\n<code>{ref_link}</code>"
    )
    await bot.send_message(message.chat.id, text, parse_mode="HTML")

@bot.message_handler(func=lambda m: m.text == "💎 Пополнить энергию")
async def topup_menu(message):
    reset_states(message.from_user.id)
    kb = InlineKeyboardMarkup()
    for key, pkg in PACKAGES.items():
        kb.add(InlineKeyboardButton(f"{pkg['title']} — {pkg['rub']} ₽", callback_data=f"buy_{key}"))
    text = (
        "💎 <b>Пополнение энергии</b>\n\n"
        "Выбери подходящий пакет. Оплата по СБП или банковской картой (РФ) с выдачей официального чека.\n\n"
        f"<i>Нажимая кнопку оплаты, вы принимаете условия <a href='{OFFER_URL}'>Публичной оферты</a>.</i>"
    )
    await bot.send_message(message.chat.id, text, reply_markup=kb, parse_mode="HTML", disable_web_page_preview=True)

@bot.callback_query_handler(func=lambda c: c.data.startswith("buy_"))
async def process_buy(call):
    pkg_key = call.data.split("_")[1]
    pkg = PACKAGES.get(pkg_key)
    if not pkg:
        await bot.answer_callback_query(call.id, "Пакет не найден.")
        return
    if not is_yookassa_configured():
        await bot.answer_callback_query(call.id, "⏳ Платёжный шлюз ЮKassa подключается (ожидаем активацию). Скоро оплата будет доступна!", show_alert=True)
        return
    await bot.answer_callback_query(call.id, "Создаю ссылку на оплату...")
    try:
        pay_id, pay_url = await create_yookassa_payment(pkg["rub"], pkg["title"], call.from_user.id)
        await db.create_payment_record(pay_id, call.from_user.id, pkg["rub"], pkg["energy"])
        kb = InlineKeyboardMarkup()
        kb.add(InlineKeyboardButton(f"💳 Оплатить {pkg['rub']} ₽ (СБП / Карта)", url=pay_url))
        kb.add(InlineKeyboardButton("🔄 Проверить оплату", callback_data=f"chkpay_{pay_id}"))
        await bot.edit_message_text(
            f"🧾 <b>Счёт сформирован</b>\n\n📦 Товар: <b>{pkg['title']}</b>\n💰 К оплате: <b>{pkg['rub']} ₽</b>\n\n"
            "1. Нажми <b>«Оплатить»</b> и проведи платёж.\n2. Нажми <b>«Проверить оплату»</b> — энергия зачислится мгновенно!",
            chat_id=call.message.chat.id,
            message_id=call.message.message_id,
            reply_markup=kb,
            parse_mode="HTML"
        )
    except Exception as e:
        logging.error(e)
        await bot.send_message(call.message.chat.id, "⚠️ Не удалось создать платёж в ЮKassa. Попробуй позже.")

@bot.callback_query_handler(func=lambda c: c.data.startswith("chkpay_"))
async def process_check_payment(call):
    pay_id = call.data.split("_", 1)[1]
    status = await check_yookassa_payment(pay_id)
    if status == "succeeded":
        confirmed = await db.confirm_payment_record(pay_id)
        if confirmed:
            await bot.edit_message_text(
                f"✅ <b>Оплата прошла успешно!</b>\n\nЗачислено <b>+{confirmed['energy']} ⚡</b>.",
                chat_id=call.message.chat.id,
                message_id=call.message.message_id,
                parse_mode="HTML"
            )
        else:
            await bot.answer_callback_query(call.id, "✅ Этот платёж уже был зачислен ранее!", show_alert=True)
    elif status == "pending":
        await bot.answer_callback_query(call.id, "⏳ Оплата ещё не поступила. Заверши платёж и нажми снова!", show_alert=True)
    else:
        await bot.answer_callback_query(call.id, "❌ Платёж отменён или истёк.", show_alert=True)
@bot.message_handler(content_types=["photo"])
async def handle_photo(message):
    uid = message.from_user.id
    if uid in active_users:
        await bot.send_message(message.chat.id, "⏳ Дождись завершения прошлого запроса.")
        return
    is_admin = (uid == ADMIN_ID and ADMIN_ID != 0)
    user = await db.get_user(uid) or (await db.add_user(uid, message.from_user.username) and await db.get_user(uid))
    if not is_admin and user["balance"] < VISION_COST:
        await bot.send_message(message.chat.id, f"❌ Для разбора фото нужно <b>{VISION_COST} ⚡</b>, у тебя <b>{user['balance']} ⚡</b>.", parse_mode="HTML")
        return
    if is_admin and admin_dry_run:
        await bot.send_message(message.chat.id, f"🧪 <b>[ТЕСТ]</b> Фото принято ({VISION_COST} ⚡). API не тратился!", parse_mode="HTML")
        return

    active_users.add(uid)
    wait_msg = await bot.send_message(message.chat.id, "📸 <i>Изучаю изображение...</i>", parse_mode="HTML")
    try:
        file_info = await bot.get_file(message.photo[-1].file_id)
        img_bytes = await bot.download_file(file_info.file_path)
        ans = await analyze_image(img_bytes, message.caption or "")
        if not is_admin:
            await db.update_balance(uid, -VISION_COST)
            ref_id = await db.check_and_reward_referral(uid)
            if ref_id:
                try:
                    await bot.send_message(ref_id, "🎉 Твой приглашённый друг задал первый вопрос! Начислено <b>+15 ⚡</b>.", parse_mode="HTML")
                except Exception:
                    pass
        await bot.edit_message_text(ans, chat_id=message.chat.id, message_id=wait_msg.message_id)
    except Exception as e:
        logging.error(e)
        await bot.edit_message_text("⚠️ Не удалось распознать фото. Энергия не списана.", chat_id=message.chat.id, message_id=wait_msg.message_id)
    finally:
        active_users.discard(uid)

@bot.message_handler(content_types=["voice"])
async def handle_voice(message):
    uid = message.from_user.id
    if uid in active_users:
        await bot.send_message(message.chat.id, "⏳ Дождись завершения прошлого запроса.")
        return
    if message.voice.duration > 60:
        await bot.send_message(message.chat.id, "⚠️ Максимальная длительность голосового — <b>60 секунд</b>.", parse_mode="HTML")
        return

    is_admin = (uid == ADMIN_ID and ADMIN_ID != 0)
    user = await db.get_user(uid) or (await db.add_user(uid, message.from_user.username) and await db.get_user(uid))
    mode = user["mode"] if user["mode"] in MODELS else "fast"
    total_cost = VOICE_COST + MODELS[mode]["cost"]
    if not is_admin and user["balance"] < total_cost:
        await bot.send_message(message.chat.id, f"❌ Нужно <b>{total_cost} ⚡</b>, у тебя <b>{user['balance']} ⚡</b>.", parse_mode="HTML")
        return
    if is_admin and admin_dry_run:
        await bot.send_message(message.chat.id, f"🧪 <b>[ТЕСТ]</b> Голос принят ({total_cost} ⚡). API не тратился!", parse_mode="HTML")
        return

    active_users.add(uid)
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
        ans = await ask_ai(hist, mode, user_roles[uid])
        hist.append({"role": "assistant", "content": ans})
        if not is_admin:
            await db.update_balance(uid, -total_cost)
            ref_id = await db.check_and_reward_referral(uid)
            if ref_id:
                try:
                    await bot.send_message(ref_id, "🎉 Твой приглашённый друг задал первый вопрос! Начислено <b>+15 ⚡</b>.", parse_mode="HTML")
                except Exception:
                    pass
        await bot.edit_message_text(f"🎙️ <i>«{html.escape(rec_text)}»</i>\n\n{html.escape(ans)}", chat_id=message.chat.id, message_id=wait_msg.message_id, parse_mode="HTML")
    except Exception as e:
        logging.error(e)
        await bot.edit_message_text("⚠️ Ошибка обработки голоса. Энергия не списана.", chat_id=message.chat.id, message_id=wait_msg.message_id)
    finally:
        active_users.discard(uid)
@bot.message_handler(func=lambda m: True, content_types=["text"])
async def handle_text(message):
    uid = message.from_user.id
    is_admin = (uid == ADMIN_ID and ADMIN_ID != 0)

    if uid in waiting_for_review:
        waiting_for_review.discard(uid)
        if len(message.text.strip()) < 10 or len(message.text) > 500:
            await bot.send_message(message.chat.id, "⚠️ Отзыв должен быть от <b>10 до 500 символов</b>.", parse_mode="HTML")
            return
        author = message.from_user.first_name or "Пользователь"
        rev_id = await db.add_review(uid, author, message.text.strip())
        await bot.send_message(message.chat.id, "✅ Спасибо! Твой отзыв отправлен на модерацию. После публикации ты получишь <b>+15 ⚡</b>!", parse_mode="HTML")
        if ADMIN_ID != 0:
            kb = InlineKeyboardMarkup()
            kb.add(InlineKeyboardButton("✅ Опубликовать (+15 ⚡)", callback_data=f"rev_ok_{rev_id}"), InlineKeyboardButton("❌ Отклонить", callback_data="rev_no"))
            await bot.send_message(ADMIN_ID, f"⭐ <b>Новый отзыв от {html.escape(author)}</b> (ID: <code>{uid}</code>):\n\n{html.escape(message.text)}", reply_markup=kb, parse_mode="HTML")
        return

    if uid in waiting_for_complaint:
        waiting_for_complaint.discard(uid)
        await bot.send_message(message.chat.id, "✅ Ваше обращение передано администратору. Мы рассмотрим его в ближайшее время!")
        if ADMIN_ID != 0:
            uname = f"@{message.from_user.username}" if message.from_user.username else "нет юзернейма"
            await bot.send_message(ADMIN_ID, f"⚠️ <b>Жалоба / Поддержка</b>\nОт: {html.escape(message.from_user.first_name or '')} ({uname}, ID: <code>{uid}</code>)\n\n{html.escape(message.text)}", parse_mode="HTML")
        return

    if is_admin and uid in waiting_for_grant:
        waiting_for_grant.discard(uid)
        parts = message.text.split()
        if len(parts) == 2 and parts[0].isdigit() and parts[1].lstrip("-").isdigit():
            await db.update_balance(int(parts[0]), int(parts[1]))
            await bot.send_message(message.chat.id, f"✅ Начислено <b>{parts[1]} ⚡</b> юзеру <code>{parts[0]}</code>.", parse_mode="HTML")
        else:
            await bot.send_message(message.chat.id, "❌ Формат: <code>ID сумма</code>", parse_mode="HTML")
        return

    if len(message.text) > 3000:
        await bot.send_message(message.chat.id, "⚠️ Сообщение слишком длинное (максимум <b>3 000 символов</b> за раз).", parse_mode="HTML")
        return
    if uid in active_users:
        await bot.send_message(message.chat.id, "⏳ Дождись ответа на предыдущий запрос.")
        return

    user = await db.get_user(uid) or (await db.add_user(uid, message.from_user.username) and await db.get_user(uid))

    if uid in waiting_for_tts:
        waiting_for_tts.discard(uid)
        if not is_admin and user["balance"] < TTS_COST:
            await bot.send_message(message.chat.id, f"❌ Нужно <b>{TTS_COST} ⚡</b>.", parse_mode="HTML")
            return
        if is_admin and admin_dry_run:
            await bot.send_message(message.chat.id, f"🧪 <b>[ТЕСТ]</b> Озвучка проверена (0 ₽).", parse_mode="HTML")
            return
        active_users.add(uid)
        wait_msg = await bot.send_message(message.chat.id, "🔊 <i>Записываю голосовое...</i>", parse_mode="HTML")
        try:
            voice_bytes = await text_to_speech(message.text)
            if not is_admin:
                await db.update_balance(uid, -TTS_COST)
            await bot.delete_message(message.chat.id, wait_msg.message_id)
            vf = io.BytesIO(voice_bytes)
            vf.name = "speech.ogg"
            await bot.send_voice(message.chat.id, vf, caption=f"🔊 Готово! Списано <b>{'0 ⚡ (админ)' if is_admin else f'{TTS_COST} ⚡'}</b>", parse_mode="HTML")
        except Exception as e:
            logging.error(e)
            await bot.edit_message_text("⚠️ Ошибка озвучки текста. Энергия не списана.", chat_id=message.chat.id, message_id=wait_msg.message_id)
        finally:
            active_users.discard(uid)
        return

    if uid in waiting_for_image:
        waiting_for_image.discard(uid)
        if not is_admin and user["balance"] < IMAGE_COST:
            await bot.send_message(message.chat.id, f"❌ Нужно <b>{IMAGE_COST} ⚡</b>.", parse_mode="HTML")
            return
        if is_admin and admin_dry_run:
            await bot.send_message(message.chat.id, f"🧪 <b>[ТЕСТ]</b> Картинка «<i>{html.escape(message.text)}</i>» проверена (0 ₽).", parse_mode="HTML")
            return
        active_users.add(uid)
        wait_msg = await bot.send_message(message.chat.id, "🎨 <i>Рисую картинку (10–20 сек)...</i>", parse_mode="HTML")
        try:
            img_bytes = await generate_image(message.text)
            if not is_admin:
                await db.update_balance(uid, -IMAGE_COST)
            await bot.delete_message(message.chat.id, wait_msg.message_id)
            pf = io.BytesIO(img_bytes)
            pf.name = "image.png"
            await bot.send_photo(message.chat.id, pf, caption=f"✨ Готово! Списано <b>{'0 ⚡ (админ)' if is_admin else f'{IMAGE_COST} ⚡'}</b>", parse_mode="HTML")
        except Exception as e:
            logging.error(e)
            await bot.edit_message_text("⚠️ Ошибка генерации картинки. Энергия не списана.", chat_id=message.chat.id, message_id=wait_msg.message_id)
        finally:
            active_users.discard(uid)
        return

    mode = user["mode"] if user["mode"] in MODELS else "fast"
    cost = MODELS[mode]["cost"]
    if not is_admin and user["balance"] < cost:
        await bot.send_message(message.chat.id, f"❌ Нужно <b>{cost} ⚡</b>, у тебя <b>{user['balance']} ⚡</b>.", parse_mode="HTML")
        return
    if is_admin and admin_dry_run:
        await bot.send_message(message.chat.id, f"🧪 <b>[ТЕСТ]</b> Запрос принят ({MODELS[mode]['name']}). 0 ₽.", parse_mode="HTML")
        return

    active_users.add(uid)
    wait_msg = await bot.send_message(message.chat.id, "⏳ <i>Думаю...</i>", parse_mode="HTML")
    try:
        hist = chat_histories[uid]
        hist.append({"role": "user", "content": message.text})
        if len(hist) > MAX_HISTORY:
            hist[:] = hist[-MAX_HISTORY:]
        ans = await ask_ai(hist, mode, user_roles[uid])
        hist.append({"role": "assistant", "content": ans})
        if not is_admin:
            await db.update_balance(uid, -cost)
            ref_id = await db.check_and_reward_referral(uid)
            if ref_id:
                try:
                    await bot.send_message(ref_id, "🎉 Твой приглашённый друг задал первый вопрос! Начислено <b>+15 ⚡</b>.", parse_mode="HTML")
                except Exception:
                    pass
        await bot.edit_message_text(ans, chat_id=message.chat.id, message_id=wait_msg.message_id)
    except Exception as e:
        logging.error(e)
        if chat_histories[uid] and chat_histories[uid][-1]["role"] == "user":
            chat_histories[uid].pop()
        await bot.edit_message_text("⚠️ Ошибка нейросети. Энергия не списана.", chat_id=message.chat.id, message_id=wait_msg.message_id)
    finally:
        active_users.discard(uid)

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
