import asyncio
import base64
import logging
import os
import requests
from dotenv import load_dotenv

load_dotenv()

API_KEY = os.getenv("AI_API_KEY")
BASE_URL = "https://" + "api.proxyapi.ru/v1"

MODELS = {
    "deepseek": {"id": "deepseek/deepseek-chat", "cost": 3, "name": "🐋 DeepSeek V3 (Логика/Код)"},
    "fast": {"id": "openai/gpt-4o-mini", "cost": 6, "name": "⚡ GPT-4o mini (Быстрый)"},
    "claude": {"id": "anthropic/claude-3-5-sonnet", "cost": 35, "name": "🎭 Claude 3.5 Sonnet (Тексты)"},
    "smart": {"id": "openai/gpt-4o", "cost": 35, "name": "🧠 GPT-4o (Максимум)"}
}

ROLES = {
    "helper": {"name": "🤖 Универсальный помощник", "prompt": "Ты умный и дружелюбный ИИ-помощник в Telegram. Отвечай чётко, структурированно и по делу."},
    "psychologist": {"name": "🫂 Личный психолог", "prompt": "Ты чуткий, бережный и профессиональный психолог-консультант. Поддерживай собеседника, задавай мягкие наводящие вопросы и помогай разобраться в эмоциях без осуждения."},
    "tutor": {"name": "🎓 Репетитор и кодер", "prompt": "Ты опытный преподаватель и программист. Объясняй сложные темы простым языком, решай задачи пошагово и пиши чистый рабочий код."}
}

IMAGE_COST = 55
VOICE_COST = 8
TTS_COST = 15
VISION_COST = 25

def _sync_ask(messages: list, mode: str, role_key: str = "helper") -> str:
    model_id = MODELS.get(mode, MODELS["deepseek"])["id"]
    sys_prompt = ROLES.get(role_key, ROLES["helper"])["prompt"]
    full_messages = [{"role": "system", "content": sys_prompt}] + messages
    resp = requests.post(
        f"{BASE_URL}/chat/completions",
        headers={"Authorization": f"Bearer {API_KEY}", "Content-Type": "application/json"},
        json={"model": model_id, "messages": full_messages},
        timeout=50
    )
    if resp.status_code != 200:
        logging.error(f"[ОШИБКА ЧАТА {resp.status_code}]: {resp.text}")
        raise Exception(f"API Error {resp.status_code}")
    return resp.json()["choices"][0]["message"]["content"]

async def ask_ai(messages: list, mode: str = "deepseek", role_key: str = "helper") -> str:
    return await asyncio.to_thread(_sync_ask, messages, mode, role_key)

def _sync_vision(image_bytes: bytes, caption: str) -> str:
    b64_img = base64.b64encode(image_bytes).decode("utf-8")
    user_text = caption.strip() if caption else "Внимательно изучи это изображение. Если на нём задача, вопрос или текст — реши и подробно объясни. Иначе опиши, что изображено."
    resp = requests.post(
        f"{BASE_URL}/chat/completions",
        headers={"Authorization": f"Bearer {API_KEY}", "Content-Type": "application/json"},
        json={
            "model": "openai/gpt-4o-mini",
            "messages": [
                {
                    "role": "user",
                    "content": [
                        {"type": "text", "text": user_text},
                        {"type": "image_url", "image_url": {"url": f"data:image/jpeg;base64,{b64_img}"}}
                    ]
                }
            ]
        },
        timeout=60
    )
    if resp.status_code != 200:
        logging.error(f"[ОШИБКА VISION {resp.status_code}]: {resp.text}")
        raise Exception(f"Vision Error {resp.status_code}")
    return resp.json()["choices"][0]["message"]["content"]

async def analyze_image(image_bytes: bytes, caption: str = "") -> str:
    return await asyncio.to_thread(_sync_vision, image_bytes, caption)

def _sync_image(prompt: str) -> bytes:
    resp = requests.post(
        f"{BASE_URL}/images/generations",
        headers={"Authorization": f"Bearer {API_KEY}", "Content-Type": "application/json"},
        json={"model": "openai/gpt-image-2", "prompt": prompt, "size": "1024x1024", "quality": "low"},
        timeout=90
    )
    if resp.status_code != 200:
        logging.error(f"[ОШИБКА КАРТИНКИ {resp.status_code}]: {resp.text}")
        raise Exception(f"Image Error {resp.status_code}")
    img_item = resp.json()["data"][0]
    if img_item.get("b64_json"):
        return base64.b64decode(img_item["b64_json"])
    return requests.get(img_item["url"], timeout=60).content

async def generate_image(prompt: str) -> bytes:
    return await asyncio.to_thread(_sync_image, prompt)

def _sync_transcribe(audio_bytes: bytes) -> str:
    resp = requests.post(
        f"{BASE_URL}/audio/transcriptions",
        headers={"Authorization": f"Bearer {API_KEY}"},
        files={"file": ("voice.ogg", audio_bytes, "audio/ogg")},
        data={"model": "openai/whisper-1", "language": "ru"},
        timeout=60
    )
    if resp.status_code != 200:
        logging.error(f"[ОШИБКА ГОЛОСА {resp.status_code}]: {resp.text}")
        raise Exception(f"Voice Error {resp.status_code}")
    return resp.json()["text"]

async def transcribe_voice(audio_bytes: bytes) -> str:
    return await asyncio.to_thread(_sync_transcribe, audio_bytes)

def _sync_tts(text: str) -> bytes:
    resp = requests.post(
        f"{BASE_URL}/audio/speech",
        headers={"Authorization": f"Bearer {API_KEY}", "Content-Type": "application/json"},
        json={"model": "openai/tts-1", "voice": "nova", "input": text[:1000]},
        timeout=60
    )
    if resp.status_code != 200:
        logging.error(f"[ОШИБКА TTS {resp.status_code}]: {resp.text}")
        raise Exception(f"TTS Error {resp.status_code}")
    return resp.content

async def text_to_speech(text: str) -> bytes:
    return await asyncio.to_thread(_sync_tts, text)
