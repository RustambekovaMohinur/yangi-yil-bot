import os, time
from datetime import datetime
from zoneinfo import ZoneInfo
import aiosqlite
from dotenv import load_dotenv

load_dotenv()
BOT_TOKEN = os.environ["BOT_TOKEN"]
ADMIN_ID = int(os.environ["ADMIN_ID"])
WEBAPP_URL = os.getenv("WEBAPP_URL", "http://localhost:8080").rstrip("/")
TZ = ZoneInfo(os.getenv("TZ_NAME", "Asia/Tashkent"))
HOST = os.getenv("HOST", "0.0.0.0")
PORT = int(os.getenv("PORT", "8080"))
DB_PATH = os.getenv("DB_PATH", "data.db")
RUN_WEBAPP = os.getenv("RUN_WEBAPP", "1") != "0"
DEV_MODE = os.getenv("DEV_MODE") == "1"

DEFAULTS = {
    "message": "Yangi 2027 yilingiz muborak bo‘lsin! Xonadoningizga tinchlik, sog‘liq va quvonch tilayman.",
    "signature": "Mohinur",
    "word": "Umid",
    "unlock": os.getenv("UNLOCK_DATETIME", "2026-12-31 23:59:59"),
    "force": "0",
}

async def query(sql, args=()):
    async with aiosqlite.connect(DB_PATH) as db:
        cur = await db.execute(sql, args)
        rows = await cur.fetchall()
        await db.commit()
        return rows, cur.rowcount

async def init():
    for sql in (
        "CREATE TABLE IF NOT EXISTS settings(key TEXT PRIMARY KEY, value TEXT)",
        "CREATE TABLE IF NOT EXISTS links(code TEXT PRIMARY KEY, name TEXT, wish TEXT)",
        "CREATE TABLE IF NOT EXISTS opens(user_id INTEGER, code TEXT, ts REAL)",
        "CREATE TABLE IF NOT EXISTS replies(user_id INTEGER, name TEXT, text TEXT, ts REAL)",
    ):
        await query(sql)

async def settings():
    rows, _ = await query("SELECT key, value FROM settings")
    return DEFAULTS | dict(rows)

async def set_setting(key, value):
    await query("INSERT OR REPLACE INTO settings VALUES(?,?)", (key, value))

def parse_time(value):
    return datetime.strptime(value, "%Y-%m-%d %H:%M:%S").replace(tzinfo=TZ)

def seconds_left(s):
    if s["force"] == "1":
        return 0
    return max(0, int(parse_time(s["unlock"]).timestamp() - time.time() + 0.999))

async def add_reply(user_id, name, text):
    """Atomic rate limit: one reply per 60 seconds per user."""
    now = time.time()
    _, count = await query(
        "INSERT INTO replies SELECT ?,?,?,? WHERE NOT EXISTS "
        "(SELECT 1 FROM replies WHERE user_id=? AND ts>?)",
        (user_id, name, text, now, user_id, now - 60))
    return count == 1
