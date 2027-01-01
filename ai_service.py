import asyncio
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
        print(f"[ОШИБКА ЧАТА {resp.status_code}]: {resp.text}")
        raise Exception(f"API Error {resp.status_code}")
    return resp.json()["choices"][0]["message"]["content"]

async def ask_ai(prompt: str, mode: str = "fast") -> str:
    return await asyncio.to_thread(_sync_ask, prompt, mode)

def _sync_image(prompt: str) -> bytes:
    resp = requests.post(
        f"{BASE_URL}/images/generations",
        headers={"Authorization": f"Bearer {API_KEY}", "Content-Type": "application/json"},
        json={"model": "openai/dall-e-3", "prompt": prompt, "n": 1, "size": "1024x1024"},
        timeout=90
    )
    if resp.status_code != 200:
        print(f"[ОШИБКА КАРТИНКИ {resp.status_code}]: {resp.text}")
        raise Exception(f"Image Error {resp.status_code}")
    img_url = resp.json()["data"][0]["url"]
    return requests.get(img_url, timeout=60).content

async def generate_image(prompt: str) -> bytes:
    return await asyncio.to_thread(_sync_image, prompt)
