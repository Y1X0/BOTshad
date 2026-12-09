import aiosqlite
from config import DATABASE_PATH

async def init_db():
    async with aiosqlite.connect(DATABASE_PATH) as db:
        await db.execute("""
            CREATE TABLE IF NOT EXISTS simulations (
                id INTEGER PRIMARY KEY AUTOINCREMENT,
                telegram_user_id INTEGER NOT NULL,
                username TEXT,
                target_url TEXT,
                message_url TEXT,
                report_type TEXT,
                template_name TEXT,
                route TEXT,
                sample_count INTEGER,
                created_at TEXT DEFAULT CURRENT_TIMESTAMP
            )
        """)
        await db.commit()

async def save_simulation(user_id, username, target_url, message_url,
                          report_type, template_name, route, sample_count):
    async with aiosqlite.connect(DATABASE_PATH) as db:
        cur = await db.execute(
            """INSERT INTO simulations
            (telegram_user_id, username, target_url, message_url,
             report_type, template_name, route, sample_count)
            VALUES (?, ?, ?, ?, ?, ?, ?, ?)""",
            (user_id, username, target_url, message_url, report_type,
             template_name, route, sample_count)
        )
        await db.commit()
        return cur.lastrowid

async def get_user_count():
    async with aiosqlite.connect(DATABASE_PATH) as db:
        cur = await db.execute(
            "SELECT COUNT(DISTINCT telegram_user_id) FROM simulations"
        )
        row = await cur.fetchone()
        return row[0] if row else 0
