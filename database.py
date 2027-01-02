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
                balance INTEGER DEFAULT 25,
                referrer_id INTEGER,
                mode TEXT DEFAULT 'fast'
            )
        """)
        await db.execute("""
            CREATE TABLE IF NOT EXISTS payments (
                payment_id TEXT PRIMARY KEY,
                user_id INTEGER,
                amount_rub INTEGER,
                energy INTEGER,
                status TEXT DEFAULT 'pending'
            )
        """)
        await db.execute("""
            CREATE TABLE IF NOT EXISTS reviews (
                id INTEGER PRIMARY KEY AUTOINCREMENT,
                user_id INTEGER,
                author_name TEXT,
                text TEXT,
                approved INTEGER DEFAULT 0
            )
        """)
        await db.commit()

async def add_user(user_id: int, username: str, referrer_id: int = None) -> bool:
    async with aiosqlite.connect(DB_NAME) as db:
        cursor = await db.execute("SELECT user_id FROM users WHERE user_id = ?", (user_id,))
        exists = await cursor.fetchone()
        if not exists:
            await db.execute(
                "INSERT INTO users (user_id, username, balance, referrer_id) VALUES (?, ?, 25, ?)",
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

async def create_payment_record(payment_id: str, user_id: int, amount_rub: int, energy: int):
    async with aiosqlite.connect(DB_NAME) as db:
        await db.execute(
            "INSERT INTO payments (payment_id, user_id, amount_rub, energy, status) VALUES (?, ?, ?, ?, 'pending')",
            (payment_id, user_id, amount_rub, energy)
        )
        await db.commit()

async def confirm_payment_record(payment_id: str):
    async with aiosqlite.connect(DB_NAME) as db:
        db.row_factory = aiosqlite.Row
        cursor = await db.execute("SELECT * FROM payments WHERE payment_id = ?", (payment_id,))
        row = await cursor.fetchone()
        if row and row["status"] == "pending":
            await db.execute("UPDATE payments SET status = 'succeeded' WHERE payment_id = ?", (payment_id,))
            await db.execute("UPDATE users SET balance = balance + ? WHERE user_id = ?", (row["energy"], row["user_id"]))
            await db.commit()
            return dict(row)
        return None

async def add_review(user_id: int, author_name: str, text: str) -> int:
    async with aiosqlite.connect(DB_NAME) as db:
        cursor = await db.execute(
            "INSERT INTO reviews (user_id, author_name, text, approved) VALUES (?, ?, ?, 0)",
            (user_id, author_name, text)
        )
        await db.commit()
        return cursor.lastrowid

async def approve_review(review_id: int):
    async with aiosqlite.connect(DB_NAME) as db:
        db.row_factory = aiosqlite.Row
        cursor = await db.execute("SELECT * FROM reviews WHERE id = ?", (review_id,))
        row = await cursor.fetchone()
        if row and row["approved"] == 0:
            await db.execute("UPDATE reviews SET approved = 1 WHERE id = ?", (review_id,))
            await db.execute("UPDATE users SET balance = balance + 15 WHERE user_id = ?", (row["user_id"],))
            await db.commit()
            return dict(row)
        return None

async def get_approved_reviews(limit: int = 10):
    async with aiosqlite.connect(DB_NAME) as db:
        db.row_factory = aiosqlite.Row
        cursor = await db.execute(
            "SELECT author_name, text FROM reviews WHERE approved = 1 ORDER BY id DESC LIMIT ?",
            (limit,)
        )
        return await cursor.fetchall()
