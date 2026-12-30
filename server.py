import hashlib
import hmac
import json
import logging
import os
import secrets
import time
from pathlib import Path
from urllib.parse import parse_qsl

from aiogram.types import InlineKeyboardButton as Btn, InlineKeyboardMarkup as Markup
from aiohttp import web

import db

INDEX = Path(__file__).parent / "webapp" / "index.html"
BOT = web.AppKey("bot", object)
BOT_USERNAME = os.getenv("BOT_USERNAME", "FullStackGirl_bot").lstrip("@")
MOODS = ("", "🥰", "😊", "🥹", "🎉")
STICKERS = ("sparkle", "gift", "cake", "moon", "flower", "fire")


def check_init_data(raw):
    try:
        data = dict(parse_qsl(raw, strict_parsing=True))
        received = data.pop("hash")
        check = "\n".join(f"{k}={v}" for k, v in sorted(data.items()))
        secret = hmac.new(b"WebAppData", db.BOT_TOKEN.encode(), hashlib.sha256).digest()
        expected = hmac.new(secret, check.encode(), hashlib.sha256).hexdigest()
        if not hmac.compare_digest(expected, received):
            return None
        if time.time() - int(data["auth_date"]) > 86400:
            return None
        return json.loads(data["user"])
    except (ValueError, KeyError):
        return None


def get_user(request):
    raw = request.headers.get("X-Init-Data", "")
    user = check_init_data(raw)
    local = (
        request.remote in ("127.0.0.1", "::1")
        and request.url.host in ("localhost", "127.0.0.1")
        and "X-Forwarded-For" not in request.headers
    )
    if not user and not raw and db.DEV_MODE and local:
        user = {"id": 0, "first_name": "Dev"}
    if not user:
        raise web.HTTPUnauthorized()
    return user


def require_admin(request):
    user = get_user(request)
    if user.get("id") != db.ADMIN_ID:
        raise web.HTTPForbidden()
    return user


async def health(request):
    return web.json_response({"ok": True})


async def index(request):
    return web.FileResponse(INDEX, headers={"Cache-Control": "no-cache"})


async def greeting(request):
    user = get_user(request)
    s = await db.settings()
    left = db.seconds_left(s)
    admin = user["id"] == db.ADMIN_ID
    preview = admin and request.query.get("preview") == "1"
    code = request.query.get("code", "")

    if code.startswith("w_"):
        wish = await db.get_user_wish(code[2:])
        if wish:
            if wish["occasion"] == "new_year" and left and not preview:
                return web.json_response({
                    "locked": True,
                    "left": left,
                    "admin": admin,
                    "occasion": "new_year",
                })
            if preview:
                consumed = {"expired": False, "views_count": wish["views_count"]}
            else:
                consumed = await db.consume_user_wish_view(wish["code"])
            if consumed["expired"]:
                return web.json_response({
                    "locked": False,
                    "is_user_wish": True,
                    "expired": True,
                    "occasion": wish["occasion"],
                    "user_name": user.get("first_name", ""),
                    "admin": admin,
                })
            if not admin:
                await db.query("INSERT INTO opens VALUES(?,?,?)", (user["id"], code, time.time()))
            return web.json_response({
                "locked": False,
                "is_user_wish": True,
                "expired": False,
                "occasion": wish["occasion"],
                "sender_name": wish["sender_name"],
                "recipient_name": wish["recipient_name"],
                "recipient_username": wish["recipient_username"],
                "sticker": wish["sticker"],
                "is_secret": wish["is_secret"],
                "max_views": wish["max_views"],
                "fortune_note": wish["fortune_note"],
                "name": wish["recipient_name"],
                "user_name": user.get("first_name", ""),
                "message": wish["message"],
                "word": s["word"],
                "signature": wish["sender_name"] or "Yaqiningiz",
                "views_count": consumed["views_count"],
                "admin": admin,
            })

    if left and not preview:
        return web.json_response({"locked": True, "left": left, "admin": admin, "occasion": "new_year"})

    rows, _ = await db.query("SELECT name, wish FROM links WHERE code=?", (code,))
    name, wish = rows[0] if rows else ("", "")
    if not admin:
        await db.query("INSERT INTO opens VALUES(?,?,?)", (user["id"], code, time.time()))
    return web.json_response({
        "locked": False,
        "is_user_wish": False,
        "expired": False,
        "occasion": "new_year",
        "sticker": "sparkle",
        "fortune_note": "",
        "name": name,
        "user_name": user.get("first_name", ""),
        "message": wish or s["message"],
        "word": s["word"],
        "signature": s["signature"],
        "admin": admin,
    })


async def create_wish(request):
    user = get_user(request)
    try:
        body = await request.json()
        message = str(body["message"]).strip()
        recipient_name = str(body.get("recipient_name", "")).strip()
        recipient_username = str(body.get("recipient_username", "")).strip().lstrip("@")
        sender_name = str(body.get("sender_name", "")).strip()
        occasion = str(body.get("occasion", "new_year")).strip() or "new_year"
        sticker = str(body.get("sticker", "sparkle")).strip() or "sparkle"
        is_secret = bool(body.get("is_secret", False))
        one_time = bool(body.get("one_time", False))
        fortune_note = str(body.get("fortune_note", "")).strip()
    except (ValueError, KeyError, TypeError):
        raise web.HTTPBadRequest()

    if occasion not in db.OCCASIONS:
        raise web.HTTPBadRequest()
    if sticker not in STICKERS:
        sticker = "sparkle"
    if (
        not 1 <= len(message) <= 1000
        or len(recipient_name) > 60
        or len(recipient_username) > 64
        or len(sender_name) > 60
        or len(fortune_note) > 180
    ):
        raise web.HTTPBadRequest()
    if recipient_username and not all(c.isalnum() or c == "_" for c in recipient_username):
        raise web.HTTPBadRequest()
    if not sender_name:
        sender_name = user.get("first_name") or "Yaqiningiz"
    if await db.count_recent_user_wishes(user["id"], 60) >= 5:
        raise web.HTTPTooManyRequests()

    code = secrets.token_urlsafe(6)
    max_views = 1 if (one_time or is_secret) else None
    await db.create_user_wish(
        code=code,
        sender_tg_id=user["id"],
        sender_name=sender_name,
        recipient_name=recipient_name,
        message=message,
        occasion=occasion,
        recipient_username=recipient_username,
        sticker=sticker,
        is_secret=is_secret or one_time,
        max_views=max_views,
        fortune_note=fortune_note,
    )
    return web.json_response({
        "code": code,
        "share_url": f"https://t.me/{BOT_USERNAME}?start=w_{code}",
    })


async def reply(request):
    user = get_user(request)
    try:
        body = await request.json()
        raw_text = str(body["text"]).strip()
        mood = str(body.get("mood", ""))
    except (ValueError, KeyError, TypeError):
        raise web.HTTPBadRequest()
    if not 1 <= len(raw_text) <= 1000 or mood not in MOODS:
        raise web.HTTPBadRequest()
    text = f"Kayfiyat: {mood}\n{raw_text}" if mood else raw_text
    name = " ".join(filter(None, [user.get("first_name"), user.get("last_name")]))
    if not await db.add_reply(user["id"], name, raw_text, mood):
        raise web.HTTPTooManyRequests()
    username = f"@{user['username']}" if user.get("username") else "username yo‘q"
    kb = Markup(inline_keyboard=[[Btn(text="✉️ Javob berish", callback_data=f"reply_to:{user['id']}")]])
    try:
        await request.app[BOT].send_message(
            db.ADMIN_ID,
            f"💌 Yangi xat\n{name} ({username})\nID: {user['id']}\n\n{text}",
            reply_markup=kb,
        )
    except Exception:
        logging.exception("Reply saved, but not delivered to admin")
    return web.json_response({"ok": True})


async def admin_stats(request):
    require_admin(request)
    return web.json_response(await db.get_admin_stats())


async def admin_reply(request):
    require_admin(request)
    try:
        body = await request.json()
        target_tg_id = int(body["target_tg_id"])
        message = str(body["message"]).strip()
    except (ValueError, KeyError, TypeError):
        raise web.HTTPBadRequest()
    if not 1 <= len(message) <= 1500 or target_tg_id <= 0:
        raise web.HTTPBadRequest()
    try:
        await request.app[BOT].send_message(target_tg_id, f"💌 Mohinurdan javob:\n\n{message}")
        await db.log_admin_reply(target_tg_id, message, True)
        return web.json_response({"ok": True, "delivered": True})
    except Exception as exc:
        err = str(exc)
        logging.warning("Admin reply to %s failed: %s", target_tg_id, err)
        await db.log_admin_reply(target_tg_id, message, False, err)
        return web.json_response(
            {
                "ok": False,
                "delivered": False,
                "error": "Foydalanuvchiga yuborib bo‘lmadi (botni bloklagan yoki /start bosmagan bo‘lishi mumkin).",
            },
            status=400,
        )


def make_app(bot):
    app = web.Application(client_max_size=16 * 1024)
    app[BOT] = bot
    app.add_routes([
        web.get("/", index),
        web.get("/health", health),
        web.get("/api/greeting", greeting),
        web.post("/api/reply", reply),
        web.post("/api/wishes", create_wish),
        web.get("/api/admin/stats", admin_stats),
        web.post("/api/admin/reply", admin_reply),
    ])
    return app


async def run_server():
    import asyncio
    from aiogram import Bot

    logging.basicConfig(level=logging.INFO)
    logging.info(
        "Starting web server | WEBAPP_URL=%s | DB=%s | DEV_MODE=%s",
        db.WEBAPP_URL, db.db_mode(), db.DEV_MODE,
    )
    await db.init()
    bot = Bot(db.BOT_TOKEN)
    runner = web.AppRunner(make_app(bot))
    await runner.setup()
    await web.TCPSite(runner, db.HOST, db.PORT).start()
    logging.info("Web server listening on http://%s:%s", db.HOST, db.PORT)
    try:
        await asyncio.Event().wait()
    finally:
        await runner.cleanup()
        await bot.session.close()
        await db.close()


if __name__ == "__main__":
    import asyncio
    asyncio.run(run_server())
