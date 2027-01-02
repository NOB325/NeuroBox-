import asyncio
import logging
import os
import uuid
import requests
from requests.auth import HTTPBasicAuth

SHOP_ID = os.getenv("YOOKASSA_SHOP_ID", "").strip()
SECRET_KEY = os.getenv("YOOKASSA_SECRET_KEY", "").strip()
BOT_USERNAME = os.getenv("BOT_USERNAME", "NeuroBox_Ai_bot").strip().lstrip("@")

PACKAGES = {
    "start": {"title": "Пакет Старт (1 000 ⚡)", "rub": 149, "energy": 1000},
    "opt": {"title": "Пакет Оптимум (3 000 ⚡)", "rub": 349, "energy": 3000},
    "pro": {"title": "Пакет Профи (8 000 ⚡)", "rub": 799, "energy": 8000}
}

def is_yookassa_configured() -> bool:
    return bool(SHOP_ID and SECRET_KEY)

def _sync_create_payment(amount_rub: int, description: str, user_id: int) -> tuple[str, str]:
    idempotence_key = str(uuid.uuid4())
    url = "https://" + "api.yookassa.ru/v3/payments"
    payload = {
        "amount": {"value": f"{amount_rub}.00", "currency": "RUB"},
        "confirmation": {
            "type": "redirect",
            "return_url": "https://" + f"t.me/{BOT_USERNAME}"
        },
        "capture": True,
        "description": f"{description} (ID: {user_id})"
    }
    resp = requests.post(
        url,
        auth=HTTPBasicAuth(SHOP_ID, SECRET_KEY),
        headers={"Idempotence-Key": idempotence_key, "Content-Type": "application/json"},
        json=payload,
        timeout=30
    )
    if resp.status_code not in (200, 201):
        logging.error(f"[ОШИБКА ЮKASSA {resp.status_code}]: {resp.text}")
        raise Exception(f"YooKassa Error {resp.status_code}")
    data = resp.json()
    return data["id"], data["confirmation"]["confirmation_url"]

async def create_yookassa_payment(amount_rub: int, description: str, user_id: int) -> tuple[str, str]:
    return await asyncio.to_thread(_sync_create_payment, amount_rub, description, user_id)

def _sync_check_payment(payment_id: str) -> str:
    url = "https://" + f"api.yookassa.ru/v3/payments/{payment_id}"
    resp = requests.get(url, auth=HTTPBasicAuth(SHOP_ID, SECRET_KEY), timeout=30)
    if resp.status_code != 200:
        return "error"
    return resp.json().get("status", "pending")

async def check_yookassa_payment(payment_id: str) -> str:
    return await asyncio.to_thread(_sync_check_payment, payment_id)
