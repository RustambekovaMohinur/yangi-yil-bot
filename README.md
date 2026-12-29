# Yangi Yil 2027 — Telegram Bot & Mini App

Telegram Bot (`@FullStackGirl_bot`) + Mini App for New Year 2027 greetings with a time-lock countdown, candle lighting reveal animation, personalized links, and reply-to-owner form.

## Setup

```bash
python -m venv .venv
# Windows PowerShell:
.venv\Scripts\Activate.ps1
# Linux/macOS:
# source .venv/bin/activate

pip install -r requirements.txt
cp .env.example .env
```

Fill in `.env` with your real `BOT_TOKEN`, `ADMIN_ID`, and `WEBAPP_URL` (HTTPS domain for Telegram Mini App).

## Run

- **Single process (Bot + Mini App HTTP server, recommended for Render):**
  ```bash
  python bot.py
  ```
- **Separate processes (optional):**
  - Terminal 1 (Mini App HTTP server): `python server.py`
  - Terminal 2 (Bot polling only): `RUN_WEBAPP=0 python bot.py`

## Local Testing

1. Set `DEV_MODE=1` and a past `UNLOCK_DATETIME` (e.g. `2025-01-01 00:00:00`) in `.env` to test the unlocked reveal flow in a local browser at `http://localhost:8080`.
2. Set `UNLOCK_DATETIME=2026-12-31 23:59:59` and `DEV_MODE=0` before deploying to production.

## Production Checklist

1. Set BotFather `/setdomain` for `@FullStackGirl_bot` to your deployed HTTPS domain.
2. Rotate `BOT_TOKEN` if it was ever shared or exposed, and keep `.env` out of Git.
3. Configure environment variables (`BOT_TOKEN`, `ADMIN_ID`, `WEBAPP_URL`, `UNLOCK_DATETIME=2026-12-31 23:59:59`, `TZ_NAME=Asia/Tashkent`) in your hosting provider.
