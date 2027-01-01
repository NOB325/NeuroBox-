import os
import aiosqlite

DATA_DIR = os.getenv("DATA_DIR", "/app/data")
os.makedirs(DATA_DIR, exist_ok=True)
DB_NAME = os.path.join(DATA_DIR, "bot.db")

async def init_db():
    async with aiosqlite.connect(DB_NAME) as db:
        await db.execute("""
            CREATE TABLE IF NOT EXISTS users (
                user_id INTEGER PRIMARY KEY,
                username TEXT,
                balance INTEGER DEFAULT 50,
                referrer_id INTEGER,
                mode TEXT DEFAULT 'fast'
            )
        """)
        await db.commit()

async def add_user(user_id: int, username: str, referrer_id: int = None) -> bool:
    async with aiosqlite.connect(DB_NAME) as db:
        cursor = await db.execute("SELECT user_id FROM users WHERE user_id = ?", (user_id,))
        exists = await cursor.fetchone()
        if not exists:
            await db.execute(
                "INSERT INTO users (user_id, username, balance, referrer_id) VALUES (?, ?, 50, ?)",
                (user_id, username, referrer_id)
            )
            if referrer_id and referrer_id != user_id:
                await db.execute(
                    "UPDATE users SET balance = balance + 30 WHERE user_id = ?",
                    (referrer_id,)
                )
            await db.commit()
            return True
        return False

async def get_user(user_id: int):
    async with aiosqlite.connect(DB_NAME) as db:
        db.row_factory = aiosqlite.Row
        cursor = await db.execute("SELECT * FROM users WHERE user_id = ?", (user_id,))
        return await cursor.fetchone()

async def update_balance(user_id: int, amount: int):
    async with aiosqlite.connect(DB_NAME) as db:
        await db.execute("UPDATE users SET balance = balance + ? WHERE user_id = ?", (amount, user_id))
        await db.commit()

async def set_mode(user_id: int, mode: str):
    async with aiosqlite.connect(DB_NAME) as db:
        await db.execute("UPDATE users SET mode = ? WHERE user_id = ?", (mode, user_id))
        await db.commit()

async def get_stats():
    async with aiosqlite.connect(DB_NAME) as db:
        cursor = await db.execute("SELECT COUNT(*), COALESCE(SUM(balance), 0) FROM users")
        return await cursor.fetchone()
