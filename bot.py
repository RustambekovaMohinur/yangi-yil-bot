import asyncio, logging, secrets
from urllib.parse import quote, urlencode
from aiohttp import web
from aiogram import Bot, Dispatcher, F, Router
from aiogram.filters import Command, CommandObject, CommandStart
from aiogram.fsm.context import FSMContext
from aiogram.fsm.state import State, StatesGroup
from aiogram.types import CallbackQuery, InlineKeyboardButton as Btn, InlineKeyboardMarkup as Markup, Message, WebAppInfo
import db
from server import make_app

SHARED = "newyear2027"
router = Router()
router.message.filter(F.chat.type == "private")
admin = F.from_user.id == db.ADMIN_ID

class Edit(StatesGroup):
    value = State()

PROMPTS = {
    "message": "Yangi umumiy tilak matnini yuboring (1500 belgigacha).",
    "signature": "Yangi imzoni yuboring.",
    "word": "2027 yil so‘zini yuboring.",
    "unlock": "Vaqtni yuboring: 2026-12-31 23:59:59",
    "link": "Shunday yuboring: Ism | shaxsiy tilak (tilak ixtiyoriy)",
}

async def panel(m: Message):
    s = await db.settings()
    status = "ochiq 🔓" if not db.seconds_left(s) else "yopiq 🔒"
    toggle = "⏱ Taymerga qaytarish" if s["force"] == "1" else "🔓 Hozir ochish"
    preview_url = f"{db.WEBAPP_URL}/?{urlencode({'code': SHARED, 'preview': '1'})}"
    rows = [
        [Btn(text="🎁 Mini App (Preview)", web_app=WebAppInfo(url=preview_url))],
        [Btn(text="✏️ Tilak", callback_data="edit:message"), Btn(text="✍️ Imzo", callback_data="edit:signature")],
        [Btn(text="🌟 2027 so‘zi", callback_data="edit:word"), Btn(text="🕛 Vaqt", callback_data="edit:unlock")],
        [Btn(text=toggle, callback_data="toggle")],
        [Btn(text="👤 Shaxsiy havola", callback_data="edit:link"), Btn(text="🔗 Umumiy havola", callback_data="share")],
        [Btn(text="📊 Statistika", callback_data="stats"), Btn(text="💌 So‘nggi xatlar", callback_data="replies")],
    ]
    kb = Markup(inline_keyboard=rows)
    await m.answer(
        f"⚙️ Admin panel\nHolat: {status}\nOchilish: {s['unlock']}\n"
        f"So‘z: {s['word']}\nImzo: {s['signature']}\n\n{s['message']}",
        reply_markup=kb,
    )

@router.message(Command("admin"), admin)
async def admin_cmd(m: Message, state: FSMContext):
    await state.clear()
    await panel(m)

@router.message(CommandStart())
async def start(m: Message, command: CommandObject, state: FSMContext, bot: Bot):
    await state.clear()
    code = (command.args or SHARED).strip()
    url = f"{db.WEBAPP_URL}/?{urlencode({'code': code})}"
    username = (await bot.me()).username
    share_link = f"https://t.me/{username}?start={SHARED}"
    share_url = f"https://t.me/share/url?url={quote(share_link)}&text={quote('Sizga 2027 Yangi yil tilagi bor! ✨')}"
    kb = Markup(inline_keyboard=[
        [Btn(text="🎁 Tilakni ochish", web_app=WebAppInfo(url=url))],
        [Btn(text="🔗 Do‘stga ulashish", url=share_url)],
    ])
    name = m.from_user.first_name or "Yaqinim"
    if code.startswith("w_"):
        text = (
            f"Salom, {name}! 💌\nDo‘stingiz sizga 2027-yil uchun shaxsiy Yangi yil tilagi yubordi! "
            f"Pastdagi tugma orqali ochib ko‘ring ✨"
        )
    else:
        text = (
            f"Salom, {name}! ✨\nSizga 2027-yil uchun iliq Yangi yil tilagi tayyorlangan. "
            f"Pastdagi tugma orqali ochib ko‘ring:"
        )
    await m.answer(text, reply_markup=kb)
    if m.from_user.id == db.ADMIN_ID and not command.args:
        await panel(m)

@router.callback_query(admin)
async def buttons(c: CallbackQuery, state: FSMContext, bot: Bot):
    await c.answer()
    await state.clear()
    if c.data.startswith("edit:"):
        key = c.data.split(":")[1]
        await state.set_state(Edit.value)
        await state.update_data(key=key)
        await c.message.answer(PROMPTS[key] + "\nBekor qilish: /admin")
    elif c.data == "toggle":
        s = await db.settings()
        await db.set_setting("force", "0" if s["force"] == "1" else "1")
        await panel(c.message)
    elif c.data == "share":
        username = (await bot.me()).username
        await c.message.answer(f"https://t.me/{username}?start={SHARED}")
    elif c.data == "stats":
        rows, _ = await db.query(
            "SELECT (SELECT COUNT(*) FROM opens), (SELECT COUNT(DISTINCT user_id) FROM opens), "
            "(SELECT COUNT(*) FROM replies)")
        total, people, replies = rows[0]
        await c.message.answer(f"📊 Statistika\nOchilgan: {total}\nOdamlar: {people}\nJavoblar: {replies}")
    elif c.data == "replies":
        rows, _ = await db.query("SELECT name, text FROM replies ORDER BY ts DESC LIMIT 5")
        if not rows:
            await c.message.answer("Hozircha xatlar yo‘q.")
        else:
            body = "\n\n".join(f"👤 {r[0] or 'Foydalanuvchi'}:\n{r[1]}" for r in rows)
            await c.message.answer(f"💌 So‘nggi xatlar:\n\n{body}")

@router.message(Edit.value, admin, F.text)
async def save(m: Message, state: FSMContext, bot: Bot):
    key, value = (await state.get_data())["key"], m.text.strip()
    if len(value) > (1500 if key in ("message", "link") else 60):
        return await m.answer("Matn juda uzun, qisqaroq yuboring.")
    if key == "unlock":
        try:
            db.parse_time(value)
        except ValueError:
            return await m.answer("Format: 2026-12-31 23:59:59")
        await db.set_setting("force", "0")
    if key == "link":
        name, _, wish = value.partition("|")
        if not 1 <= len(name.strip()) <= 60:
            return await m.answer("Ism 1–60 belgi bo‘lsin.")
        code = "p_" + secrets.token_urlsafe(9)
        await db.query("INSERT INTO links VALUES(?,?,?)", (code, name.strip(), wish.strip()))
        username = (await bot.me()).username
        await m.answer(f"https://t.me/{username}?start={code}")
    else:
        await db.set_setting(key, value)
    await state.clear()
    await panel(m)

async def main():
    logging.basicConfig(level=logging.INFO)
    logging.info(
        "Starting bot | WEBAPP_URL=%s | RUN_WEBAPP=%s | DB=%s | DEV_MODE=%s",
        db.WEBAPP_URL, db.RUN_WEBAPP, db.db_mode(), db.DEV_MODE,
    )
    await db.init()
    bot, dp = Bot(db.BOT_TOKEN), Dispatcher()
    dp.include_router(router)
    runner = None
    if db.RUN_WEBAPP:
        runner = web.AppRunner(make_app(bot))
        await runner.setup()
        await web.TCPSite(runner, db.HOST, db.PORT).start()
    try:
        await bot.delete_webhook()
        await dp.start_polling(bot)
    finally:
        if runner:
            await runner.cleanup()
        await bot.session.close()
        await db.close()

if __name__ == "__main__":
    asyncio.run(main())
