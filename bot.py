import asyncio, logging, secrets
from urllib.parse import urlencode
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
    status = "ochiq" if not db.seconds_left(s) else "yopiq"
    toggle = "⏱ Taymerga qaytarish" if s["force"] == "1" else "🔓 Hozir ochish"
    rows = [
        [("✏️ Tilak", "edit:message"), ("✍️ Imzo", "edit:signature")],
        [("🌟 2027 so‘zi", "edit:word"), ("🕛 Vaqt", "edit:unlock")],
        [(toggle, "toggle")],
        [("👤 Shaxsiy havola", "edit:link"), ("🔗 Umumiy havola", "share")],
        [("📊 Statistika", "stats")],
    ]
    kb = Markup(inline_keyboard=[[Btn(text=t, callback_data=d) for t, d in r] for r in rows])
    await m.answer(f"Admin panel\nHolat: {status}\nOchilish: {s['unlock']}\n"
                   f"So‘z: {s['word']}\nImzo: {s['signature']}\n\n{s['message']}", reply_markup=kb)

@router.message(Command("admin"), admin)
async def admin_cmd(m: Message, state: FSMContext):
    await state.clear()
    await panel(m)

@router.message(CommandStart())
async def start(m: Message, command: CommandObject, state: FSMContext):
    await state.clear()
    if m.from_user.id == db.ADMIN_ID and not command.args:
        return await panel(m)
    url = f"{db.WEBAPP_URL}/?{urlencode({'code': command.args or SHARED})}"
    kb = Markup(inline_keyboard=[[Btn(text="🎁 Tilakni ochish", web_app=WebAppInfo(url=url))]])
    await m.answer("Sizga Yangi yil tilagi bor! ✨", reply_markup=kb)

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
        await c.message.answer(f"Ochilgan: {total}\nOdamlar: {people}\nJavoblar: {replies}")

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
