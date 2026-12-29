import hashlib, hmac, json, logging, os, secrets, time
from pathlib import Path
from urllib.parse import parse_qsl
from aiohttp import web
import db

INDEX = Path(__file__).parent / "webapp" / "index.html"
BOT = web.AppKey("bot", object)
BOT_USERNAME = os.getenv("BOT_USERNAME", "FullStackGirl_bot").lstrip("@")
MOODS = ("", "🥰", "😊", "🥹", "🎉")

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
    local = (request.remote in ("127.0.0.1", "::1")
             and request.url.host in ("localhost", "127.0.0.1")
             and "X-Forwarded-For" not in request.headers)
    if not user and not raw and db.DEV_MODE and local:
        user = {"id": 0, "first_name": "Dev"}
    if not user:
        raise web.HTTPUnauthorized()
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
    if left and not preview:
        return web.json_response({"locked": True, "left": left, "admin": admin})
    code = request.query.get("code", "")
    if code.startswith("w_"):
        wish = await db.get_user_wish(code[2:])
        if wish:
            await db.increment_wish_views(wish["code"])
            if not admin:
                await db.query("INSERT INTO opens VALUES(?,?,?)", (user["id"], code, time.time()))
            return web.json_response({
                "locked": False,
                "is_user_wish": True,
                "sender_name": wish["sender_name"],
                "recipient_name": wish["recipient_name"],
                "name": wish["recipient_name"],
                "user_name": user.get("first_name", ""),
                "message": wish["message"],
                "word": s["word"],
                "signature": wish["sender_name"] or "Yaqiningiz",
                "views_count": wish["views_count"] + 1,
            })

    rows, _ = await db.query("SELECT name, wish FROM links WHERE code=?", (code,))
    name, wish = rows[0] if rows else ("", "")
    if not admin:
        await db.query("INSERT INTO opens VALUES(?,?,?)", (user["id"], code, time.time()))
    return web.json_response({
        "locked": False, "is_user_wish": False, "name": name, "user_name": user.get("first_name", ""),
        "message": wish or s["message"], "word": s["word"], "signature": s["signature"]})


async def create_wish(request):
    user = get_user(request)
    try:
        body = await request.json()
        message = str(body["message"]).strip()
        recipient_name = str(body.get("recipient_name", "")).strip()
        sender_name = str(body.get("sender_name", "")).strip()
    except (ValueError, KeyError, TypeError):
        raise web.HTTPBadRequest()
    if not 1 <= len(message) <= 1000 or len(recipient_name) > 60 or len(sender_name) > 60:
        raise web.HTTPBadRequest()
    if not sender_name:
        sender_name = user.get("first_name") or "Yaqiningiz"
    if await db.count_recent_user_wishes(user["id"], 60) >= 5:
        raise web.HTTPTooManyRequests()
    code = secrets.token_urlsafe(6)
    await db.create_user_wish(code, user["id"], sender_name, recipient_name, message)
    return web.json_response({
        "code": code,
        "share_url": f"https://t.me/{BOT_USERNAME}?start=w_{code}",
    })

async def reply(request):
    user = get_user(request)
    try:
        body = await request.json()
        text = str(body["text"]).strip()
        mood = str(body.get("mood", ""))
    except (ValueError, KeyError, TypeError):
        raise web.HTTPBadRequest()
    if not 1 <= len(text) <= 1000 or mood not in MOODS:
        raise web.HTTPBadRequest()
    if mood:
        text = f"Kayfiyat: {mood}\n{text}"
    name = " ".join(filter(None, [user.get("first_name"), user.get("last_name")]))
    if not await db.add_reply(user["id"], name, text):
        raise web.HTTPTooManyRequests()
    username = f"@{user['username']}" if user.get("username") else "username yo‘q"
    try:
        await request.app[BOT].send_message(
            db.ADMIN_ID, f"💌 Yangi xat\n{name} ({username})\nID: {user['id']}\n\n{text}")
    except Exception:
        logging.exception("Reply saved, but not delivered to admin")
    return web.json_response({"ok": True})

def make_app(bot):
    app = web.Application(client_max_size=16 * 1024)
    app[BOT] = bot
    app.add_routes([web.get("/", index), web.get("/health", health),
                    web.get("/api/greeting", greeting), web.post("/api/reply", reply),
                    web.post("/api/wishes", create_wish)])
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
