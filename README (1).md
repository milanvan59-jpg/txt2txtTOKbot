# TikTok Link Converter Bot 🎵

A Telegram bot that converts `tiktokv.com` share links into full
`tiktok.com/@username/video/...` links by following the HTTP redirect chain.

## Input format (your .txt file)
```
https://www.tiktokv.com/share/video/7520665561064393997/
https://www.tiktokv.com/share/video/7519123456789012345/
```

## Output format
```
https://www.tiktok.com/@sepuls3/video/7520665561064393997?is_from_webapp=1&sender_device=pc&web_id=7630025318099519008
https://www.tiktok.com/@someuser/video/7519123456789012345?is_from_webapp=1&sender_device=pc&web_id=7630025318099519008
```

---

## Setup

### 1. Create a Telegram bot
1. Open Telegram and message **@BotFather**
2. Send `/newbot` and follow the prompts
3. Copy the **API token** you receive (looks like `123456789:ABCdef...`)

### 2. Install dependencies
```bash
cd tiktok_bot
pip install -r requirements.txt
```

### 3. Set your token and run
```bash
export TELEGRAM_BOT_TOKEN="YOUR_TOKEN_HERE"
python bot.py
```

---

## Usage
- Send `/start` or `/help` for instructions
- **Send a `.txt` file** → bot returns a converted `.txt` file
- **Paste links directly** → bot replies with converted links inline

## How it works
TikTok share links (`tiktokv.com/share/video/ID`) are short redirects.
The bot follows the HTTP 301/302 redirect chain with browser-like headers
to land on the canonical `tiktok.com/@username/video/ID` URL, then
appends the standard web query parameters.

All links are resolved concurrently for speed.
