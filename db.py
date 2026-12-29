import os
import time
from datetime import datetime
from urllib.parse import parse_qsl, urlencode, urlparse, urlunparse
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
DATABASE_URL = os.getenv("DATABASE_URL", "").strip()
RUN_WEBAPP = os.getenv("RUN_WEBAPP", "1") != "0"
DEV_MODE = os.getenv("DEV_MODE") == "1"

DEFAULTS = {
    "message": "Yangi 2027 yilingiz muborak bo‘lsin! Xonadoningizga tinchlik, sog‘liq va quvonch tilayman.",
    "signature": "Mohinur",
    "word": "Umid",
    "unlock": os.getenv("UNLOCK_DATETIME", "2026-12-31 23:59:59"),
    "force": "0",
}

_pool = None


def db_mode() -> str:
    return "PostgreSQL (DATABASE_URL)" if DATABASE_URL else f"SQLite ({DB_PATH})"


def _pg_dsn_and_ssl(url: str):
    """Normalize Postgres URL and extract SSL mode for asyncpg (Neon-compatible)."""
    parsed = urlparse(url)
    scheme = "postgresql" if parsed.scheme == "postgres" else parsed.scheme
    qs = dict(parse_qsl(parsed.query))
    sslmode = qs.pop("sslmode", "")
    qs.pop("channel_binding", None)
    clean_url = urlunparse(parsed._replace(scheme=scheme, query=urlencode(qs)))
    host = parsed.hostname or ""
    use_ssl = sslmode in ("require", "verify-ca", "verify-full") or (
        sslmode != "disable" and host not in ("localhost", "127.0.0.1", "::1")
    )
    return clean_url, ("require" if use_ssl else False)


async def _get_pool():
    global _pool
    if _pool is None:
        import asyncpg

        dsn, ssl_opt = _pg_dsn_and_ssl(DATABASE_URL)
        _pool = await asyncpg.create_pool(dsn=dsn, ssl=ssl_opt, min_size=1, max_size=5)
    return _pool


async def close():
    global _pool
    if _pool is not None:
        await _pool.close()
        _pool = None


def _to_pg_placeholders(sql: str) -> str:
    """Convert SQLite '?' placeholders to PostgreSQL '$1, $2, ...'."""
    parts = sql.split("?")
    if len(parts) == 1:
        return sql
    out = [parts[0]]
    for i, part in enumerate(parts[1:], start=1):
        out.append(f"${i}{part}")
    return "".join(out)


async def query(sql, args=()):
    if DATABASE_URL:
        pool = await _get_pool()
        pg_sql = _to_pg_placeholders(sql)
        async with pool.acquire() as conn:
            if pg_sql.lstrip().upper().startswith("SELECT"):
                rows = await conn.fetch(pg_sql, *args)
                return [tuple(r.values()) for r in rows], len(rows)
            status = await conn.execute(pg_sql, *args)
            last = status.split()[-1] if status else ""
            return [], (int(last) if last.isdigit() else 0)

    async with aiosqlite.connect(DB_PATH) as db:
        cur = await db.execute(sql, args)
        rows = await cur.fetchall()
        await db.commit()
        return rows, cur.rowcount


async def init():
    for sql in (
        "CREATE TABLE IF NOT EXISTS settings(key TEXT PRIMARY KEY, value TEXT)",
        "CREATE TABLE IF NOT EXISTS links(code TEXT PRIMARY KEY, name TEXT, wish TEXT)",
        "CREATE TABLE IF NOT EXISTS opens(user_id BIGINT, code TEXT, ts DOUBLE PRECISION)",
        "CREATE TABLE IF NOT EXISTS replies(user_id BIGINT, name TEXT, text TEXT, ts DOUBLE PRECISION)",
        "CREATE TABLE IF NOT EXISTS user_wishes("
        "code TEXT PRIMARY KEY, sender_tg_id BIGINT, sender_name TEXT, "
        "recipient_name TEXT, message TEXT, created_at DOUBLE PRECISION, "
        "views_count INTEGER DEFAULT 0)",
    ):
        await query(sql)


async def settings():
    rows, _ = await query("SELECT key, value FROM settings")
    return DEFAULTS | dict(rows)


async def set_setting(key, value):
    await query(
        "INSERT INTO settings(key, value) VALUES(?, ?) "
        "ON CONFLICT (key) DO UPDATE SET value = EXCLUDED.value",
        (key, value),
    )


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
        "INSERT INTO replies(user_id, name, text, ts) "
        "SELECT CAST(? AS BIGINT), CAST(? AS TEXT), CAST(? AS TEXT), CAST(? AS DOUBLE PRECISION) "
        "WHERE NOT EXISTS (SELECT 1 FROM replies WHERE user_id=? AND ts>?)",
        (user_id, name, text, now, user_id, now - 60),
    )
    return count == 1


async def count_recent_user_wishes(sender_tg_id: int, window_seconds: int = 60) -> int:
    rows, _ = await query(
        "SELECT COUNT(*) FROM user_wishes WHERE sender_tg_id=? AND created_at>?",
        (sender_tg_id, time.time() - window_seconds),
    )
    return int(rows[0][0]) if rows else 0


async def create_user_wish(
    code: str,
    sender_tg_id: int,
    sender_name: str,
    recipient_name: str,
    message: str,
):
    await query(
        "INSERT INTO user_wishes(code, sender_tg_id, sender_name, recipient_name, message, created_at, views_count) "
        "VALUES(?, ?, ?, ?, ?, ?, 0)",
        (code, sender_tg_id, sender_name, recipient_name, message, time.time()),
    )


async def get_user_wish(code: str):
    rows, _ = await query(
        "SELECT code, sender_tg_id, sender_name, recipient_name, message, created_at, views_count "
        "FROM user_wishes WHERE code=?",
        (code,),
    )
    if not rows:
        return None
    r = rows[0]
    return {
        "code": r[0],
        "sender_tg_id": r[1],
        "sender_name": r[2],
        "recipient_name": r[3],
        "message": r[4],
        "created_at": r[5],
        "views_count": int(r[6] or 0),
    }


async def increment_wish_views(code: str):
    await query(
        "UPDATE user_wishes SET views_count = COALESCE(views_count, 0) + 1 WHERE code=?",
        (code,),
    )
