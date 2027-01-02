import asyncio
import logging
import os
import uuid
import requests

TON_WALLET = os.getenv("TON_WALLET", "").strip()

PACKAGES = {
    "start": {"title": "Пакет Старт (800 ⚡)", "energy": 800, "stars": 90, "ton": 0.35},
    "opt": {"title": "Пакет Оптимум (3 000 ⚡)", "energy": 3000, "stars": 220, "ton": 0.85},
    "pro": {"title": "Пакет Профи (8 000 ⚡)", "energy": 8000, "stars": 500, "ton": 1.9}
}

def is_ton_configured() -> bool:
    return bool(TON_WALLET)

def create_ton_link(ton_amount: float, user_id: int) -> tuple[str, str]:
    comment = f"nb_{user_id}_{uuid.uuid4().hex[:8]}"
    nanotons = int(round(ton_amount * 1_000_000_000))
    pay_url = "https://" + f"https://tonkeeper.com{TON_WALLET}?amount={nanotons}&text={comment}"
    return comment, pay_url

def _sync_check_ton(comment: str, expected_ton: float) -> bool:
    if not TON_WALLET:
        return False
    expected_nano = int(round(expected_ton * 1_000_000_000))
    url = "https://" + f"https://toncenter.com{TON_WALLET}&limit=25"
    try:
        resp = requests.get(url, timeout=20)
        if resp.status_code != 200:
            logging.error(f"[ОШИБКА TON API {resp.status_code}]: {resp.text}")
            return False
        txs = resp.json().get("result", [])
        for tx in txs:
            in_msg = tx.get("in_msg") or {}
            msg_text = (in_msg.get("message") or "").strip()
            val = int(in_msg.get("value") or 0)
            if msg_text == comment and val >= int(expected_nano * 0.99):
                return True
    except Exception as e:
        logging.error(f"[ОШИБКА ПРОВЕРКИ TON]: {e}")
    return False

async def check_ton_payment(comment: str, expected_ton: float) -> bool:
    return await asyncio.to_thread(_sync_check_ton, comment, expected_ton)
