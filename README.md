# zws875-grokbuild-weather

AnYang (河南省安阳市) Weather Alert Monitor - Deployed for 24/7 cloud operation.

## Features
- Monitors official Chinese weather sources for AnYang warnings (blue/yellow/orange/red).
- Blue alert triggers enhanced 30s interval monitoring for 24h (per user-uploaded rules).
- Only orange/red (and updates) trigger notifications.
- Dual channel: Gmail + Telegram (concurrent).
- Deduplication based on title+source (per uploaded rules).
- Supports --test-email, --dry-run, --once, --force, --loop (for Railway).

## Local Run
```bash
# One time
python weather/weather_monitor.py --once

# Test email + TG
python weather/weather_monitor.py --test-email

# Continuous (for testing)
python weather/weather_monitor.py --loop
```

## Railway Deployment (Recommended for always-on, no local PC needed)

1. This repo is set up for Railway.

2. Deploy:
   - Connect this repo to Railway (https://railway.app)
   - It will use the `Procfile` automatically.

3. Required Environment Variables (in Railway dashboard):
   - `GMAIL_USER` = your full gmail address
   - `GMAIL_APP_PASSWORD` = 16-char app password (generate at https://myaccount.google.com/apppasswords - enable 2FA first)
   - `GMAIL_TO` = recipient email (can be same)
   - `TELEGRAM_BOT_TOKEN` = your Telegram bot token
   - `TELEGRAM_CHAT_ID` = 1223715177 (or your chat id)

4. Persistent Volume (strongly recommended):
   - Add Volume in Railway service settings.
   - Mount path: `/app/.grok`
   - This persists `weather/state.json` (for dedup) across restarts/deploys.

5. The worker will run `python -u weather/weather_monitor.py --loop`
   - It checks every 30s internally.
   - Normal mode: effective hourly.
   - Enhanced (on blue alert): 30s until 24h clear.

## Files
- `weather/weather_monitor.py` - Main monitor (core logic).
- `weather_monitor.py` - Shim for compatibility.
- `telegram_push.py` - Used for TG notifications (supports env vars).
- `Procfile` - Defines the Railway worker.
- `requirements.txt` - Python deps.
- `com.user.weather-anyang-alert.plist` - Original local launchd template (for reference).

## Notes
- No local ~/.grok needed on Railway (env vars + local files).
- Logs go to Railway dashboard (and file if volume mounted).
- For local Mac, you can still use the original launchd plist pointing to this code.

This was adapted from the grok-telegram-bridge weather-alert task.
