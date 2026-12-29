# Yangi Yil 2027 — Telegram Bot & Mini App

Telegram Bot (`@FullStackGirl_bot`) + Mini App for New Year 2027 greetings with a time-lock countdown, candle lighting reveal animation, personalized links, and reply-to-owner form.

## Local Setup (SQLite)

```bash
python -m venv .venv
# Windows PowerShell:
.venv\Scripts\Activate.ps1
# Linux/macOS:
# source .venv/bin/activate

pip install -r requirements.txt
cp .env.example .env
```

Leave `DATABASE_URL` empty in `.env` to use local SQLite (`data.db`).

### Local Testing
1. Set `DEV_MODE=1` and a past `UNLOCK_DATETIME` (e.g. `2025-01-01 00:00:00`) in `.env` to test the unlocked reveal flow in a local browser at `http://localhost:8080`.
2. Run `python bot.py` (single process) or `python server.py` (web server only).
3. Reset `UNLOCK_DATETIME=2026-12-31 23:59:59` and `DEV_MODE=0` before production.

## Deploy on Render + Neon PostgreSQL

1. **Create a Neon database** at [neon.tech](https://neon.tech) and copy the `postgresql://...` connection string (with `?sslmode=require`).
2. **Deploy on Render** using `render.yaml` (Blueprint) or create a **Web Service**:
   - **Build Command:** `pip install -r requirements.txt`
   - **Start Command:** `python bot.py`
   - **Health Check Path:** `/health`
3. **Set Environment Variables** in Render:
   - `BOT_TOKEN`: Your `@FullStackGirl_bot` token from `@BotFather`
   - `ADMIN_ID`: Your Telegram numeric user ID
   - `WEBAPP_URL`: Your Render service HTTPS URL (e.g. `https://yangi-yil-bot.onrender.com`)
   - `DATABASE_URL`: Your Neon PostgreSQL connection string
   - `UNLOCK_DATETIME`: `2026-12-31 23:59:59`
   - `TZ_NAME`: `Asia/Tashkent`
   - `RUN_WEBAPP`: `1`
   - `DEV_MODE`: `0`
4. **BotFather `/setdomain`**: In `@BotFather`, run `/setdomain` for `@FullStackGirl_bot` and set it to your Render HTTPS domain.
5. **Token rotation**: If your bot token was ever shared or exposed, run `/revoke` in `@BotFather` and update `BOT_TOKEN` in Render.
