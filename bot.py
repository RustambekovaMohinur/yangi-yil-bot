import asyncio
import logging
import re
import secrets
from urllib.parse import quote, urlencode

from aiohttp import web
from aiogram import Bot, Dispatcher, F, Router
from aiogram.exceptions import TelegramBadRequest, TelegramForbiddenError
from aiogram.filters import Command, CommandObject, CommandStart
from aiogram.fsm.context import FSMContext
from aiogram.fsm.state import State, StatesGroup
from aiogram.types import CallbackQuery, InlineKeyboardButton as Btn, InlineKeyboardMarkup as Markup, Message, WebAppInfo

import db
from server import make_app

SHARED = "newyear2027"
OCCASION_UZ = {
    "new_year": "Yangi yil",
    "birthday": "Tug‘ilgan kun",
    "eid": "Hayit",
    "custom": "Bayram",
}

router = Router()
router.message.filter(F.chat.type == "private")
admin = F.from_user.id == db.ADMIN_ID


class Edit(StatesGroup):
    value = State()


class ReplyTo(StatesGroup):
    text = State()


PROMPTS = {
    "message": "Yangi umumiy tilak matnini yuboring (1500 belgigacha).",
    "signature": "Yangi imzoni yuboring.",
    "word": "2027 yil so‘zini yuboring.",
    "unlock": "Vaqtni yuboring: 2026-12-31 23:59:59",
    "link": "Shunday yuboring: Ism | shaxsiy tilak (tilak ixtiyoriy)",
}


async def deliver_admin_reply(bot: Bot, target_tg_id: int, text: str) -> tuple[bool, str]:
    try:
        await bot.send_message(target_tg_id, f"💌 Mohinurdan javob:\n\n{text}")
        await db.log_admin_reply(target_tg_id, text, True)
        return True, "Javob muvaffaqiyatli yuborildi ✅"
    except TelegramForbiddenError as exc:
        await db.log_admin_reply(target_tg_id, text, False, str(exc))
        return False, "Yuborib bo‘lmadi: foydalanuvchi botni bloklagan."
    except TelegramBadRequest as exc:
        await db.log_admin_reply(target_tg_id, text, False, str(exc))
        return False, "Yuborib bo‘lmadi: foydalanuvchi topilmadi yoki botga /start bosmagan."
    except Exception as exc:
        logging.exception("Admin reply delivery failed")
        await db.log_admin_reply(target_tg_id, text, False, str(exc))
        return False, "Yuborishda kutilmagan xatolik yuz berdi."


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
        f"So‘z: {s['word']}\nImzo: {s['signature']}\n\n{s['message']}\n\n"
        f"💬 Javob berish: xabarga Reply qiling, «✉️ Javob berish» tugmasini bosing "
        f"yoki /reply <user_id> <matn> yuboring.",
        reply_markup=kb,
    )


@router.message(Command("admin"), admin)
async def admin_cmd(m: Message, state: FSMContext):
    await state.clear()
    await panel(m)


@router.message(Command("reply"), admin)
async def reply_cmd(m: Message, command: CommandObject, state: FSMContext, bot: Bot):
    await state.clear()
    raw = (command.args or "").strip()
    parts = raw.split(maxsplit=1)
    if len(parts) < 2 or not parts[0].lstrip("-").isdigit():
        return await m.answer("Foydalanish: /reply <user_id> <matn>")
    target_id = int(parts[0])
    text = parts[1].strip()
    if not text:
        return await m.answer("Javob matni bo‘sh bo‘lmasin.")
    _, msg = await deliver_admin_reply(bot, target_id, text)
    await m.answer(msg)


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
        wish = await db.get_user_wish(code[2:])
        if wish:
            occ = OCCASION_UZ.get(wish["occasion"], "Bayram")
            sender = wish["sender_name"] or "Yaqiningiz"
            text = (
                f"Salom, {name}! 💌\n"
                f"{sender} sizga {occ} munosabati bilan samimiy tilak yubordi. "
                f"Pastdagi tugma orqali ochib ko‘ring ✨"
            )
        else:
            text = (
                f"Salom, {name}! 💌\n"
                f"Do‘stingiz sizga 2027-yil uchun shaxsiy tilak yubordi! "
                f"Pastdagi tugma orqali ochib ko‘ring ✨"
            )
    else:
        text = (
            f"Salom, {name}! ✨\n"
            f"Sizga 2027-yil uchun iliq Yangi yil tilagi tayyorlangan. "
            f"Pastdagi tugma orqali ochib ko‘ring:"
        )
    await m.answer(text, reply_markup=kb)
    if m.from_user.id == db.ADMIN_ID and not command.args:
        await panel(m)


@router.callback_query(admin)
async def buttons(c: CallbackQuery, state: FSMContext, bot: Bot):
    await c.answer()
    await state.clear()
    if c.data.startswith("reply_to:"):
        target_id = int(c.data.split(":", 1)[1])
        await state.set_state(ReplyTo.text)
        await state.update_data(target_tg_id=target_id)
        await c.message.answer(f"ID {target_id} uchun javob matnini yozing.\nBekor qilish: /admin")
        return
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
        st = await db.get_admin_stats()
        t = st["totals"]
        await c.message.answer(
            f"📊 Statistika\n"
            f"Tilaklar: {t['wishes']}\n"
            f"Tilak ko‘rishlar: {t['views']}\n"
            f"Ochilgan: {t['opens']} ({t['unique_people']} kishi)\n"
            f"Javoblar: {t['replies']}"
        )
    elif c.data == "replies":
        rows, _ = await db.query("SELECT user_id, name, text FROM replies ORDER BY ts DESC LIMIT 5")
        if not rows:
            await c.message.answer("Hozircha xatlar yo‘q.")
        else:
            body = "\n\n".join(f"👤 {r[1] or 'Foydalanuvchi'} (ID: {r[0]}):\n{r[2]}" for r in rows)
            await c.message.answer(f"💌 So‘nggi xatlar:\n\n{body}")


@router.message(ReplyTo.text, admin, F.text)
async def send_pending_reply(m: Message, state: FSMContext, bot: Bot):
    target_id = (await state.get_data())["target_tg_id"]
    text = m.text.strip()
    if not text:
        return await m.answer("Javob matni bo‘sh bo‘lmasin.")
    _, msg = await deliver_admin_reply(bot, target_id, text)
    await state.clear()
    await m.answer(msg)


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


@router.message(admin, F.reply_to_message, F.text)
async def reply_to_forwarded(m: Message, bot: Bot):
    src = m.reply_to_message.text or m.reply_to_message.caption or ""
    match = re.search(r"ID:\s*(-?\d+)", src)
    if not match:
        return
    target_id = int(match.group(1))
    text = m.text.strip()
    if not text:
        return
    _, msg = await deliver_admin_reply(bot, target_id, text)
    await m.answer(msg)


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
