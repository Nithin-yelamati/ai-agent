"""Telegram: reminders and messages to the owner's phone, free (Nithin, GAIA plan item 8).

Setup (once):
  1. In Telegram, open @BotFather, send /newbot, pick a name. It gives you a token.
  2. Put it in .env:  TELEGRAM_BOT_TOKEN=...
  3. Open your new bot in Telegram and press Start (a bot may only message people who did).
  4. Run:  python -m app.tools.telegram
     It finds your chat, saves it with the token in <data dir>/telegram.json and sends a test
     message. That file stays on this laptop; reminders read it (app/tools/notify.ps1).

Then every reminder and alarm also arrives on the phone, even when the assistant isn't running
(Windows Task Scheduler sends it), as long as the laptop is on or wakes up. And "send this to my
phone" works (send_to_my_phone).
"""

from __future__ import annotations

import logging
import os
import re

from app.agents.base import Tool, params
from app.tools._shell import JsonStore

log = logging.getLogger(__name__)

_TOKEN_IN_URL = re.compile(r"bot\d+:[A-Za-z0-9_-]+")


def hide_token(text: str) -> str:
    return _TOKEN_IN_URL.sub("bot<token>", str(text))


class HideToken(logging.Filter):
    """httpx logs every request URL, and Telegram's URLs contain the bot token: never let it reach a
    log file or a screenshot."""

    def filter(self, record: logging.LogRecord) -> bool:
        if "api.telegram.org" in str(record.msg) or any("api.telegram.org" in str(a) for a in record.args or ()):
            record.msg = hide_token(record.getMessage())
            record.args = ()
        return True


logging.getLogger("httpx").addFilter(HideToken())

CONFIG = JsonStore("telegram.json", {})
API = "https://api.telegram.org/bot{token}/{method}"
MAX_TEXT = 4000  # Telegram's limit is 4096 characters
MAX_PARTS = 5  # a very long text is sent as a few messages, never dozens

NOT_SET_UP = {"error": "Telegram isn't set up yet. It needs a one-time setup on the laptop: create a bot "
                       "with @BotFather, put TELEGRAM_BOT_TOKEN in .env, press Start in the bot, then run "
                       "python -m app.tools.telegram."}


def token() -> str:
    return (os.environ.get("TELEGRAM_BOT_TOKEN") or CONFIG.load().get("token") or "").strip()


def chat_id() -> str:
    return str(CONFIG.load().get("chat_id") or "").strip()


def private_chat(updates: dict) -> dict | None:
    """The newest private chat in a getUpdates reply: whoever last pressed Start / wrote to the bot."""
    for update in reversed(updates.get("result") or []):
        msg = update.get("message") or update.get("edited_message") or {}
        chat = msg.get("chat") or {}
        if chat.get("type") == "private" and chat.get("id"):
            return {"id": str(chat["id"]), "name": chat.get("first_name") or chat.get("username") or ""}
    return None


async def _call(method: str, tok: str, **data) -> dict:
    import httpx

    async with httpx.AsyncClient(timeout=15) as client:
        resp = await client.post(API.format(token=tok, method=method), json=data)
    try:
        body = resp.json()
    except ValueError:
        body = {}
    if resp.status_code != 200 or not body.get("ok"):
        raise RuntimeError(body.get("description") or f"Telegram HTTP {resp.status_code}")
    return body


def split_text(text: str, size: int = MAX_TEXT) -> list[str]:
    """Telegram-sized parts, cut at a line break (or a space) where possible, at most MAX_PARTS."""
    parts = []
    while text and len(parts) < MAX_PARTS:
        if len(text) <= size:
            parts.append(text)
            break
        cut = text.rfind("\n", 0, size)
        if cut < size // 2:
            cut = text.rfind(" ", 0, size)
        if cut < size // 2:
            cut = size
        parts.append(text[:cut].rstrip())
        text = text[cut:].lstrip()
    return parts


async def send_text(text: str) -> dict:
    tok, chat = token(), chat_id()
    if not tok or not chat:
        return NOT_SET_UP
    text = text.strip()
    if not text:
        return {"error": "What should I send?"}
    try:
        for part in split_text(text):
            await _call("sendMessage", tok, chat_id=chat, text=part, disable_web_page_preview=False)
    except Exception as exc:  # no internet, token revoked, bot blocked...
        log.warning("telegram send failed: %s", hide_token(exc))
        return {"error": f"Telegram didn't take it: {hide_token(exc)}"}
    return {"sent_to_phone": True}


async def send_to_my_phone(text: str) -> dict:
    return await send_text(text)


MAX_FILE_BYTES = 50 * 1024 * 1024  # what a Telegram bot may upload
PHOTO_TYPES = {".jpg", ".jpeg", ".png", ".webp"}
MAX_PHOTO_BYTES = 10 * 1024 * 1024


async def send_file_to_my_phone(path: str = "it") -> dict:
    """Send a file from the laptop to the owner's own Telegram chat ("send it to my phone" after a
    screenshot, a download or a find_file)."""
    from pathlib import Path

    from app.tools import files

    tok, chat = token(), chat_id()
    if not tok or not chat:
        return NOT_SET_UP
    target = files._target(path or "it")
    if not isinstance(target, Path) or not target.is_file():
        return {"error": f"There's no file like {path!r}. Use find_file first, or say which one."}
    size = target.stat().st_size
    if size > MAX_FILE_BYTES:
        return {"error": f"{target.name} is {size // (1024 * 1024)} MB; Telegram bots can send up to 50 MB."}
    photo = target.suffix.lower() in PHOTO_TYPES and size <= MAX_PHOTO_BYTES
    method, field = ("sendPhoto", "photo") if photo else ("sendDocument", "document")
    import httpx

    try:
        async with httpx.AsyncClient(timeout=httpx.Timeout(30.0, write=100.0)) as client:
            with target.open("rb") as fh:
                resp = await client.post(API.format(token=tok, method=method),
                                         data={"chat_id": chat, "caption": target.name[:200]},
                                         files={field: (target.name, fh)})
        resp.raise_for_status()
    except Exception as exc:  # no internet, token revoked, bot blocked...
        log.warning("telegram file send failed: %s", hide_token(exc))
        return {"error": f"Telegram didn't take it: {hide_token(exc)}"}
    return {"sent_to_phone": target.name}


async def setup() -> dict:
    tok = token()
    if not tok:
        return {"error": "Put TELEGRAM_BOT_TOKEN=... in .env first (from @BotFather)."}
    try:
        me = await _call("getMe", tok)
        updates = await _call("getUpdates", tok)
    except Exception as exc:
        return {"error": f"Telegram didn't accept the token: {hide_token(exc)}"}
    chat = private_chat(updates)
    bot = (me.get("result") or {}).get("username", "your bot")
    if chat is None:
        return {"error": f"Open @{bot} in Telegram, press Start (or send it 'hi'), then run this again."}
    CONFIG.save({"token": tok, "chat_id": chat["id"], "bot": bot})
    try:
        CONFIG.path.chmod(0o600)  # owner-only where the OS supports it
    except OSError:
        pass
    sent = await send_text("Jarvis is connected. Reminders will come here, sir.")
    if "error" in sent:
        return sent
    return {"connected": True, "bot": bot, "to": chat["name"]}


def get_tools() -> list[Tool]:
    return [
        Tool("send_to_my_phone",
             "Send a message to the owner's own phone (Telegram): a note, a link, a list, something to "
             "remember on the go. Only to the owner, never to anyone else.",
             params(["text"], text={"type": "string"}), send_to_my_phone),
        Tool("send_file_to_my_phone",
             "Send a file from the laptop to the owner's own phone (Telegram): a screenshot just taken, a download, "
             "a PDF found with find_file. path: a full path, or 'it' for the file just made, opened or found. Only "
             "to the owner, never to anyone else. Up to 50 MB.",
             params([], path={"type": "string"}), send_file_to_my_phone, timeout=120),
    ]


if __name__ == "__main__":  # pragma: no cover
    import asyncio

    try:
        from dotenv import load_dotenv

        load_dotenv()
    except ImportError:
        pass
    result = asyncio.run(setup())
    if "error" in result:
        raise SystemExit(result["error"])
    print(f"Telegram connected: @{result['bot']} will message {result['to'] or 'you'}. Check your phone.")
