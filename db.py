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

OCCASIONS = ("new_year", "birthday", "eid", "custom")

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
            if pg_sql.lstrip().upper().startswith(("SELECT", "PRAGMA")):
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


async def _ensure_column(table: str, col: str, col_def: str):
    """Idempotently add a column on both PostgreSQL and SQLite."""
    if DATABASE_URL:
        await query(f"ALTER TABLE {table} ADD COLUMN IF NOT EXISTS {col} {col_def}")
        return
    rows, _ = await query(f"PRAGMA table_info({table})")
    existing = {r[1] for r in rows}
    if col not in existing:
        await query(f"ALTER TABLE {table} ADD COLUMN {col} {col_def}")


async def init():
    for sql in (
        "CREATE TABLE IF NOT EXISTS settings(key TEXT PRIMARY KEY, value TEXT)",
        "CREATE TABLE IF NOT EXISTS links(code TEXT PRIMARY KEY, name TEXT, wish TEXT)",
        "CREATE TABLE IF NOT EXISTS opens(user_id BIGINT, code TEXT, ts DOUBLE PRECISION)",
        "CREATE TABLE IF NOT EXISTS replies("
        "user_id BIGINT, name TEXT, text TEXT, ts DOUBLE PRECISION, mood TEXT DEFAULT '')",
        "CREATE TABLE IF NOT EXISTS admin_replies("
        "target_tg_id BIGINT, message TEXT, delivered INTEGER DEFAULT 1, "
        "error TEXT DEFAULT '', created_at DOUBLE PRECISION)",
        "CREATE TABLE IF NOT EXISTS user_wishes("
        "code TEXT PRIMARY KEY, sender_tg_id BIGINT, sender_name TEXT, "
        "recipient_name TEXT, recipient_username TEXT DEFAULT '', "
        "occasion TEXT DEFAULT 'new_year', sticker TEXT DEFAULT 'sparkle', "
        "message TEXT, is_secret INTEGER DEFAULT 0, max_views INTEGER, "
        "fortune_note TEXT DEFAULT '', created_at DOUBLE PRECISION, "
        "views_count INTEGER DEFAULT 0)",
    ):
        await query(sql)

    await _ensure_column("replies", "mood", "TEXT DEFAULT ''")
    await _ensure_column("user_wishes", "occasion", "TEXT DEFAULT 'new_year'")
    await _ensure_column("user_wishes", "recipient_username", "TEXT DEFAULT ''")
    await _ensure_column("user_wishes", "sticker", "TEXT DEFAULT 'sparkle'")
    await _ensure_column("user_wishes", "is_secret", "INTEGER DEFAULT 0")
    await _ensure_column("user_wishes", "max_views", "INTEGER")
    await _ensure_column("user_wishes", "fortune_note", "TEXT DEFAULT ''")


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


async def add_reply(user_id, name, text, mood=""):
    """Atomic rate limit: one reply per 60 seconds per user."""
    now = time.time()
    _, count = await query(
        "INSERT INTO replies(user_id, name, text, ts, mood) "
        "SELECT CAST(? AS BIGINT), CAST(? AS TEXT), CAST(? AS TEXT), "
        "CAST(? AS DOUBLE PRECISION), CAST(? AS TEXT) "
        "WHERE NOT EXISTS (SELECT 1 FROM replies WHERE user_id=? AND ts>?)",
        (user_id, name, text, now, mood, user_id, now - 60),
    )
    return count == 1


async def log_admin_reply(target_tg_id: int, message: str, delivered: bool, error: str = ""):
    await query(
        "INSERT INTO admin_replies(target_tg_id, message, delivered, error, created_at) "
        "VALUES(?, ?, ?, ?, ?)",
        (target_tg_id, message, 1 if delivered else 0, error[:300], time.time()),
    )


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
    occasion: str = "new_year",
    recipient_username: str = "",
    sticker: str = "sparkle",
    is_secret: bool = False,
    max_views: int | None = None,
    fortune_note: str = "",
):
    await query(
        "INSERT INTO user_wishes("
        "code, sender_tg_id, sender_name, recipient_name, recipient_username, "
        "occasion, sticker, message, is_secret, max_views, fortune_note, created_at, views_count"
        ") VALUES(?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, 0)",
        (
            code,
            sender_tg_id,
            sender_name,
            recipient_name,
            recipient_username,
            occasion,
            sticker,
            message,
            1 if is_secret else 0,
            max_views,
            fortune_note,
            time.time(),
        ),
    )


async def get_user_wish(code: str):
    rows, _ = await query(
        "SELECT code, sender_tg_id, sender_name, recipient_name, "
        "COALESCE(recipient_username, ''), COALESCE(occasion, 'new_year'), "
        "COALESCE(sticker, 'sparkle'), message, COALESCE(is_secret, 0), "
        "max_views, COALESCE(fortune_note, ''), created_at, COALESCE(views_count, 0) "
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
        "recipient_username": r[4],
        "occasion": r[5],
        "sticker": r[6],
        "message": r[7],
        "is_secret": bool(r[8]),
        "max_views": r[9],
        "fortune_note": r[10],
        "created_at": r[11],
        "views_count": int(r[12] or 0),
    }


async def consume_user_wish_view(code: str):
    """Atomically increment wish views and enforce max_views (e.g. one-time secret wish)."""
    wish = await get_user_wish(code)
    if not wish:
        return None
    max_views = wish["max_views"]
    if max_views is not None:
        _, updated = await query(
            "UPDATE user_wishes SET views_count = COALESCE(views_count, 0) + 1 "
            "WHERE code=? AND COALESCE(views_count, 0) < ?",
            (code, int(max_views)),
        )
        if updated == 0:
            return {"expired": True, "views_count": wish["views_count"]}
        return {"expired": False, "views_count": wish["views_count"] + 1}

    await query(
        "UPDATE user_wishes SET views_count = COALESCE(views_count, 0) + 1 WHERE code=?",
        (code,),
    )
    return {"expired": False, "views_count": wish["views_count"] + 1}


async def get_admin_stats():
    rows, _ = await query(
        "SELECT "
        "(SELECT COUNT(*) FROM user_wishes), "
        "(SELECT COALESCE(SUM(views_count), 0) FROM user_wishes), "
        "(SELECT COUNT(*) FROM replies), "
        "(SELECT COUNT(*) FROM opens), "
        "(SELECT COUNT(DISTINCT user_id) FROM opens)"
    )
    t = rows[0] if rows else (0, 0, 0, 0, 0)
    occ_rows, _ = await query(
        "SELECT COALESCE(occasion, 'new_year'), COUNT(*) "
        "FROM user_wishes GROUP BY COALESCE(occasion, 'new_year')"
    )
    reply_rows, _ = await query(
        "SELECT user_id, name, text, ts, COALESCE(mood, '') "
        "FROM replies ORDER BY ts DESC LIMIT 15"
    )
    wish_rows, _ = await query(
        "SELECT code, sender_name, recipient_name, COALESCE(occasion, 'new_year'), "
        "COALESCE(views_count, 0), COALESCE(is_secret, 0), max_views, created_at "
        "FROM user_wishes ORDER BY created_at DESC LIMIT 15"
    )
    return {
        "totals": {
            "wishes": int(t[0] or 0),
            "views": int(t[1] or 0),
            "replies": int(t[2] or 0),
            "opens": int(t[3] or 0),
            "unique_people": int(t[4] or 0),
        },
        "by_occasion": {str(r[0]): int(r[1]) for r in occ_rows},
        "recent_replies": [
            {
                "sender_tg_id": r[0],
                "sender_name": r[1] or "Foydalanuvchi",
                "message": r[2],
                "created_at": r[3],
                "mood": r[4],
            }
            for r in reply_rows
        ],
        "recent_wishes": [
            {
                "code": r[0],
                "sender_name": r[1],
                "recipient_name": r[2],
                "occasion": r[3],
                "views_count": int(r[4] or 0),
                "is_secret": bool(r[5]),
                "max_views": r[6],
                "created_at": r[7],
            }
            for r in wish_rows
        ],
    }
