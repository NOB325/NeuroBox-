import asyncio
import logging
import os
import uuid
import requests

TON_WALLET = os.getenv("TON_WALLET", "").strip()

PACKAGES = {
    "start": {"title": "Пакет Старт (800 ⚡)", "energy": 800, "stars": 90, "rub": 149},
    "opt": {"title": "Пакет Оптимум (3 000 ⚡)", "energy": 3000, "stars": 220, "rub": 349},
    "pro": {"title": "Пакет Профи (8 000 ⚡)", "energy": 8000, "stars": 500, "rub": 799}
}

def is_ton_configured() -> bool:
    return bool(TON_WALLET)

def _build_url(host: str, path: str) -> str:
    clean_host = host.replace("https://", "").replace("http://", "").strip("/")
    return "https:" + "//" + clean_host + "/" + path.lstrip("/")

def _sync_get_ton_rub_rate() -> float:
    try:
        r = requests.get(
            _build_url("https://coingecko.com", "api/v3/simple/price"),
            params={"ids": "the-open-network", "vs_currencies": "rub"},
            timeout=10
        )
        if r.status_code == 200:
            rate = float(r.json()["the-open-network"]["rub"])
            if rate > 1:
                return rate
    except Exception:
        pass

    try:
        r = requests.get(
            _build_url("tonapi.io", "v2/rates"),
            params={"tokens": "ton", "currencies": "rub"},
            timeout=10
        )
        if r.status_code == 200:
            rate = float(r.json()["rates"]["TON"]["prices"]["RUB"])
            if rate > 1:
                return rate
    except Exception:
        pass

    return 60.0

async def calculate_ton_amount(rub_amount: int) -> float:
    rate = await asyncio.to_thread(_sync_get_ton_rub_rate)
    ton_val = (rub_amount / rate) * 1.05
    return round(ton_val, 2)

def create_ton_link(ton_amount: float, user_id: int) -> tuple[str, str]:
    comment = f"nb_{user_id}_{uuid.uuid4().hex[:8]}"
    nanotons = int(round(ton_amount * 1_000_000_000))
    base = _build_url("https://tonkeeper.com", f"transfer/{TON_WALLET}")
    pay_url = f"{base}?amount={nanotons}&text={comment}"
    return comment, pay_url

def _sync_check_ton(comment: str, expected_ton: float) -> bool:
    if not TON_WALLET:
        return False
    expected_nano = int(round(expected_ton * 1_000_000_000))
    url = _build_url("toncenter.com", "api/v2/getTransactions")
    try:
        resp = requests.get(url, params={"address": TON_WALLET, "limit": 25}, timeout=20)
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
