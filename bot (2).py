"""
TikTok Link Converter Bot
Converts  tiktokv.com/share/video/ID  →  tiktok.com/@user/video/ID?...
"""

import os
import re
import asyncio
import logging
import tempfile
from concurrent.futures import ThreadPoolExecutor

import httpx
import yt_dlp
from telegram import Update, Document
from telegram.ext import (
    Application,
    CommandHandler,
    MessageHandler,
    filters,
    ContextTypes,
)

# ── Logging ──────────────────────────────────────────────────────────────────
logging.basicConfig(
    format="%(asctime)s - %(name)s - %(levelname)s - %(message)s",
    level=logging.INFO,
)
logger = logging.getLogger(__name__)

# ── Constants ─────────────────────────────────────────────────────────────────
VIDEO_ID_RE  = re.compile(r"/video/(\d+)")
USERNAME_RE  = re.compile(r"tiktok\.com/@([^/?#\s]+)")
TIKTOKV_RE   = re.compile(r"https?://(?:www\.)?tiktokv\.com/share/video/\d+/?")
QUERY_SUFFIX = "?is_from_webapp=1&sender_device=pc&web_id=7630025318099519008"

BROWSER_HEADERS = {
    "User-Agent": (
        "Mozilla/5.0 (Windows NT 10.0; Win64; x64) "
        "AppleWebKit/537.36 (KHTML, like Gecko) "
        "Chrome/124.0.0.0 Safari/537.36"
    ),
    "Accept-Language": "en-US,en;q=0.9",
    "Accept": "text/html,application/xhtml+xml,application/xml;q=0.9,*/*;q=0.8",
}

YDL_OPTS = {
    "quiet": True,
    "no_warnings": True,
    "skip_download": True,
    "extract_flat": False,
    "noplaylist": True,
}

_EXECUTOR = ThreadPoolExecutor(max_workers=4)


# ── Resolvers ─────────────────────────────────────────────────────────────────

def _build_canonical(username: str, video_id: str) -> str:
    return f"https://www.tiktok.com/@{username}/video/{video_id}{QUERY_SUFFIX}"


def _resolve_via_ytdlp(url: str) -> str | None:
    """Blocking: use yt-dlp to extract the canonical TikTok URL."""
    try:
        with yt_dlp.YoutubeDL(YDL_OPTS) as ydl:
            info = ydl.extract_info(url, download=False)
            if not info:
                return None
            uploader_id = info.get("uploader_id") or info.get("channel_id")
            video_id    = info.get("id")
            webpage_url = info.get("webpage_url", "")

            um = USERNAME_RE.search(webpage_url)
            vm = VIDEO_ID_RE.search(webpage_url)
            if um and vm:
                return _build_canonical(um.group(1), vm.group(1))

            if uploader_id and video_id:
                return _build_canonical(uploader_id.lstrip("@"), video_id)
    except Exception as exc:
        logger.warning("yt-dlp failed for %s: %s", url, exc)
    return None


async def _resolve_via_redirect(url: str, client: httpx.AsyncClient) -> str | None:
    """Fast path: follow HTTP redirects."""
    try:
        resp = await client.get(url, headers=BROWSER_HEADERS, timeout=15)
        final = str(resp.url)
        um = USERNAME_RE.search(final)
        vm = VIDEO_ID_RE.search(final)
        if um and vm:
            return _build_canonical(um.group(1), vm.group(1))
    except Exception as exc:
        logger.warning("httpx redirect failed for %s: %s", url, exc)
    return None


async def resolve_tiktok_url(url: str, client: httpx.AsyncClient) -> str | None:
    # 1) Fast redirect path
    result = await _resolve_via_redirect(url, client)
    if result:
        logger.info("httpx: %s", result)
        return result
    # 2) yt-dlp fallback
    loop = asyncio.get_running_loop()
    result = await loop.run_in_executor(_EXECUTOR, _resolve_via_ytdlp, url)
    if result:
        logger.info("yt-dlp: %s", result)
    return result


# ── Helpers ───────────────────────────────────────────────────────────────────

def extract_links(text: str) -> list[str]:
    return TIKTOKV_RE.findall(text)


async def _process_links(links: list[str]) -> tuple[list[str], list[str]]:
    async with httpx.AsyncClient(follow_redirects=True) as client:
        results = await asyncio.gather(
            *[resolve_tiktok_url(u, client) for u in links]
        )
    converted, failed = [], []
    for orig, conv in zip(links, results):
        (converted if conv else failed).append(conv or orig)
    return converted, failed


# ── Handlers ──────────────────────────────────────────────────────────────────

async def start(update: Update, context: ContextTypes.DEFAULT_TYPE) -> None:
    await update.message.reply_text(
        "👋 *TikTok Link Converter Bot*\n\n"
        "Send me a `.txt` file with `tiktokv.com` share links "
        "and I'll return a `.txt` with the full `@username` format.\n\n"
        "You can also *paste links directly* into the chat.\n\n"
        "*Input:*\n"
        "`https://www.tiktokv.com/share/video/7520665561064393997/`\n\n"
        "*Output:*\n"
        "`https://www.tiktok.com/@user/video/7520665561064393997"
        "?is_from_webapp=1&sender_device=pc&web_id=...`",
        parse_mode="Markdown",
    )


async def handle_document(update: Update, context: ContextTypes.DEFAULT_TYPE) -> None:
    doc: Document = update.message.document
    if not (doc.file_name or "").endswith(".txt"):
        await update.message.reply_text("⚠️  Please send a `.txt` file.")
        return

    status = await update.message.reply_text("📥 Downloading your file…")

    tg_file = await doc.get_file()
    with tempfile.NamedTemporaryFile(delete=False, suffix=".txt") as tmp:
        await tg_file.download_to_drive(tmp.name)
        tmp_path = tmp.name

    with open(tmp_path, "r", encoding="utf-8", errors="ignore") as f:
        raw_text = f.read()
    os.unlink(tmp_path)

    links = extract_links(raw_text)
    if not links:
        await status.edit_text("❌ No `tiktokv.com/share/video/...` links found.")
        return

    await status.edit_text(
        f"🔗 Found *{len(links)}* link(s). Resolving… _(may take a moment)_",
        parse_mode="Markdown",
    )

    converted, failed = await _process_links(links)

    lines = list(converted)
    if failed:
        lines += ["", "# ── Could not resolve ──"] + [f"# {u}" for u in failed]

    with tempfile.NamedTemporaryFile(
        delete=False, suffix=".txt", mode="w", encoding="utf-8"
    ) as out_tmp:
        out_tmp.write("\n".join(lines))
        out_path = out_tmp.name

    await status.edit_text(
        f"✅ *Done!*  •  Converted: *{len(converted)}*  •  Failed: *{len(failed)}*",
        parse_mode="Markdown",
    )
    with open(out_path, "rb") as f:
        await update.message.reply_document(
            document=f,
            filename="converted_tiktok_links.txt",
            caption="Here are your converted TikTok links 🎵",
        )
    os.unlink(out_path)


async def handle_text(update: Update, context: ContextTypes.DEFAULT_TYPE) -> None:
    links = extract_links(update.message.text)
    if not links:
        await update.message.reply_text(
            "No `tiktokv.com/share/video/...` links found.\n"
            "Send a `.txt` file or paste the links directly."
        )
        return

    status = await update.message.reply_text(
        f"🔗 Found *{len(links)}* link(s). Resolving…", parse_mode="Markdown"
    )
    converted, failed = await _process_links(links)
    lines = list(converted)
    if failed:
        lines += ["", "# Failed:"] + [f"# {u}" for u in failed]
    await status.edit_text("\n".join(lines) or "No results.")


# ── Entry point ───────────────────────────────────────────────────────────────

def main() -> None:
    token = os.environ.get("TELEGRAM_BOT_TOKEN")
    if not token:
        raise RuntimeError(
            "\nTELEGRAM_BOT_TOKEN is not set!\n"
            "Run:  export TELEGRAM_BOT_TOKEN='your_token_here'"
        )
    app = Application.builder().token(token).build()
    app.add_handler(CommandHandler("start", start))
    app.add_handler(CommandHandler("help",  start))
    app.add_handler(MessageHandler(filters.Document.TXT,             handle_document))
    app.add_handler(MessageHandler(filters.TEXT & ~filters.COMMAND,  handle_text))

    logger.info("🤖 Bot started. Press Ctrl+C to stop.")
    app.run_polling(allowed_updates=Update.ALL_TYPES)


if __name__ == "__main__":
    main()
