import asyncio
import base64
import logging
import os
import requests
from dotenv import load_dotenv

load_dotenv()

API_KEY = os.getenv("AI_API_KEY")
BASE_URL = "https://api.proxyapi.ru/v1"

MODELS = {
    "fast": {"id": "openai/gpt-4o-mini", "cost": 2, "name": "⚡ Быстрый (GPT-4o mini)"},
    "smart": {"id": "openai/gpt-4o", "cost": 10, "name": "🧠 Умный (GPT-4o)"}
}

IMAGE_COST = 25

def _sync_ask(prompt: str, mode: str) -> str:
    model_id = MODELS.get(mode, MODELS["fast"])["id"]
    resp = requests.post(
        f"{BASE_URL}/chat/completions",
        headers={"Authorization": f"Bearer {API_KEY}", "Content-Type": "application/json"},
        json={
            "model": model_id,
            "messages": [
                {"role": "system", "content": "Ты полезный и дружелюбный ИИ-помощник в Telegram. Отвечай чётко и по делу."},
                {"role": "user", "content": prompt}
            ]
        },
        timeout=45
    )
    if resp.status_code != 200:
        logging.error(f"[ОШИБКА ЧАТА {resp.status_code}]: {resp.text}")
        raise Exception(f"API Error {resp.status_code}")
    return resp.json()["choices"][0]["message"]["content"]

async def ask_ai(prompt: str, mode: str = "fast") -> str:
    return await asyncio.to_thread(_sync_ask, prompt, mode)

def _sync_image(prompt: str) -> bytes:
    resp = requests.post(
        f"{BASE_URL}/images/generations",
        headers={"Authorization": f"Bearer {API_KEY}", "Content-Type": "application/json"},
        json={
            "model": "openai/gpt-image-2",
            "prompt": prompt,
            "size": "1024x1024",
            "quality": "low"
        },
        timeout=90
    )
    if resp.status_code != 200:
        logging.error(f"[ОШИБКА КАРТИНКИ {resp.status_code}]: {resp.text}")
        raise Exception(f"Image Error {resp.status_code}")

    img_item = resp.json()["data"][0]
    if "b64_json" in img_item and img_item["b64_json"]:
        return base64.b64decode(img_item["b64_json"])
    return requests.get(img_item["url"], timeout=60).content

async def generate_image(prompt: str) -> bytes:
    return await asyncio.to_thread(_sync_image, prompt)
