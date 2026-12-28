"""The laptop's folders from Telegram, with buttons (Jai Surya, 28 Dec).

    /files          the folders to start from: Desktop, Downloads, Documents, Pictures, Videos, projects, C:, D:
    /find <words>   files whose name has those words, newest first, each a button that sends it

Tap a folder to open it (in the same message, page by page), tap a file to get it. Files up to 50 MB come inside
Telegram; bigger ones come as a link that opens only on the owner's own devices, through Tailscale
(app/desktop/tailnet_files.py). Only the owner's chat is answered.

Never shown: Windows, the installed programs, ProgramData, AppData, Jarvis's data, hidden folders, and files that hold
keys or passwords (.env, private keys, saved logins). Nothing is changed on the laptop: this only reads and sends.
"""

from __future__ import annotations

import asyncio
import logging
import os
import re
from collections import OrderedDict
from datetime import datetime
from pathlib import Path

log = logging.getLogger(__name__)

PAGE = 8  # entries per page
NAME_CHARS = 40
KEEP_IDS = 5000  # buttons remembered (callback data may only be 64 bytes, so it carries a short id)
SKIP_DIRS = {"node_modules", "__pycache__", ".git", ".venv", "venv", ".idea", ".vs", "$recycle.bin",
             "system volume information", "windowsapps", "recovery", "config.msi", "msocache"}
SECRET_NAME = re.compile(
    r"^\.env|\.(?:pem|key|pfx|p12|kdbx|ppk|ovpn)$|^id_(?:rsa|dsa|ecdsa|ed25519)|^(?:credentials|token|secrets?|"
    r"client_secret[\w-]*)\.json$|^login data|^cookies$|^web data$", re.I)

_ids: OrderedDict[str, str] = OrderedDict()  # short id -> path
_by_path: dict[str, str] = {}
_count = {"n": 0}


# ---- what may be shown ------------------------------------------------------------------------------------------

def _hidden_roots() -> list[Path]:
    """Windows, programs, ProgramData, AppData and Jarvis's own data (its code is the owner's project: shown, minus
    its keys file)."""
    from app.tools import files

    roots = [Path(v) for k in ("SystemRoot", "ProgramFiles", "ProgramFiles(x86)", "ProgramW6432", "ProgramData")
             if (v := os.environ.get(k))]
    roots += [files.home() / "AppData", Path(os.environ.get("AGENT_DATA_DIR") or files.home() / ".ai-agent")]
    return [files._real(r) for r in roots]


def may_show(path: Path) -> bool:
    """May this be listed or sent? Read-only either way."""
    from app.tools import files

    real = files._real(path)
    name = real.name.lower()
    if SECRET_NAME.search(real.name) or name in SKIP_DIRS:
        return False
    parts = [p.lower() for p in real.parts]
    if SKIP_DIRS & set(parts[1:]) or any(p.startswith(".") for p in parts[1:]):
        return False
    if files._in_temp(real):  # Windows' temp folder: throwaway files (and AppData, around it, stays hidden)
        return True
    return not any(real == r or r in real.parents for r in _hidden_roots())


def project_folders() -> list[Path]:
    """FILES_PROJECTS in .env: the owner's project folders, split by ';' (none until they're named)."""
    said = [Path(p.strip()) for p in os.environ.get("FILES_PROJECTS", "").split(";") if p.strip()]
    return [p for p in said if p.is_dir()]


def start_folders() -> list[tuple[str, Path]]:
    from app.tools import files

    out = []
    for name in ("desktop", "downloads", "documents", "pictures", "videos"):
        if (folder := files.known_folder(name)) and folder.is_dir():
            out.append((f"{_ICONS.get(name, '📁')} {name.title()}", folder))
    out += [(f"💼 {p.name}", p) for p in project_folders()]
    out += [(f"💽 {d.drive or str(d).rstrip(chr(92) + '/') or d}", d) for d in files.fixed_drives()]  # C: (not C:\\)
    return out


_ICONS = {"desktop": "🖥", "downloads": "📥", "documents": "📄", "pictures": "🖼", "videos": "🎬"}


# ---- buttons ------------------------------------------------------------------------------------------------------

def remember(path: Path) -> str:
    key = str(path)
    if key in _by_path and _by_path[key] in _ids:
        _ids.move_to_end(_by_path[key])
        return _by_path[key]
    _count["n"] += 1
    short = format(_count["n"], "x")
    _ids[short] = key
    _by_path[key] = short
    while len(_ids) > KEEP_IDS:
        old, gone = _ids.popitem(last=False)
        _by_path.pop(gone, None)
    return short


def recall(short: str) -> Path | None:
    key = _ids.get(short)
    return Path(key) if key else None


def size_text(size: int) -> str:
    for unit in ("B", "KB", "MB", "GB"):
        if size < 1024 or unit == "GB":
            return f"{size:.0f} {unit}" if unit == "B" else f"{size:.1f} {unit}".replace(".0 ", " ")
        size /= 1024
    return ""


def _short_name(name: str) -> str:
    return name if len(name) <= NAME_CHARS else name[:NAME_CHARS - 1] + "…"


def _button(text: str, data: str) -> dict:
    return {"text": text, "callback_data": data[:64]}


def start_view() -> tuple[str, dict]:
    rows = [[_button(label, f"o:{remember(path)}:0")] for label, path in start_folders()]
    return "📁 Your laptop's folders. Tap one to open it.", {"inline_keyboard": rows}


def _name_ok(e: os.DirEntry) -> bool:
    """Inside a folder that may be shown: the names alone decide (fast)."""
    if e.name.startswith(".") or e.name.lower() in SKIP_DIRS or SECRET_NAME.search(e.name):
        return False
    try:
        return not e.is_dir() or may_show(Path(e.path))  # a folder may be Windows' own (C:\Windows): checked whole
    except OSError:
        return False


def _entries(folder: Path) -> list[os.DirEntry]:
    try:
        with os.scandir(folder) as it:
            items = [e for e in it if _name_ok(e)]
    except OSError:
        return []

    def key(e: os.DirEntry):
        try:
            return (not e.is_dir(), e.name.lower())
        except OSError:
            return (True, e.name.lower())
    return sorted(items, key=key)


def folder_view(folder: Path, page: int = 0) -> tuple[str, dict]:
    if not folder.is_dir() or not may_show(folder):
        return "That folder isn't there any more, or it's one I don't show.", start_view()[1]
    items = _entries(folder)
    pages = max(1, -(-len(items) // PAGE))
    page = min(max(page, 0), pages - 1)
    rows = []
    for e in items[page * PAGE:(page + 1) * PAGE]:
        path = Path(e.path)
        try:
            if e.is_dir():
                rows.append([_button(f"📁 {_short_name(e.name)}", f"o:{remember(path)}:0")])
            else:
                st = e.stat()
                rows.append([_button(f"{_kind(path)} {_short_name(e.name)} · {size_text(st.st_size)}",
                                     f"s:{remember(path)}")])
        except OSError:
            continue
    nav = []
    here = remember(folder)
    if page > 0:
        nav.append(_button("⬅ Back", f"o:{here}:{page - 1}"))
    if page < pages - 1:
        nav.append(_button("More ➡", f"o:{here}:{page + 1}"))
    parent = folder.parent
    up = [_button("⬆ Up", f"o:{remember(parent)}:0")] if parent != folder and may_show(parent) else []
    rows.append([*nav, *up, _button("🏠 Start", "r")])
    dirs = sum(1 for e in items if _is_dir(e))
    text = f"📁 {folder}\n{dirs} folder{'s' * (dirs != 1)}, {len(items) - dirs} file{'s' * (len(items) - dirs != 1)}"
    if pages > 1:
        text += f" · page {page + 1} of {pages}"
    return text, {"inline_keyboard": rows}


def _is_dir(e: os.DirEntry) -> bool:
    try:
        return e.is_dir()
    except OSError:
        return False


_KINDS = {"🖼": {".jpg", ".jpeg", ".png", ".gif", ".webp", ".heic", ".bmp"},
          "🎬": {".mp4", ".mkv", ".mov", ".avi", ".webm"}, "🎵": {".mp3", ".wav", ".m4a", ".flac"},
          "📕": {".pdf"}, "📝": {".doc", ".docx", ".txt", ".md", ".rtf"}, "📊": {".xls", ".xlsx", ".csv"},
          "📽": {".ppt", ".pptx"}, "🗜": {".zip", ".rar", ".7z"}}


def _kind(path: Path) -> str:
    ext = path.suffix.lower()
    return next((icon for icon, exts in _KINDS.items() if ext in exts), "📄")


async def find_view(words: str) -> tuple[str, dict | None]:
    from app.tools import files

    if not words.strip():
        return "What should I look for? For example: /find resume", None
    found = await files.find_file(words)
    if found.get("error"):
        return found["error"], None
    hits = [Path(f["path"]) for f in found.get("files", []) if may_show(Path(f["path"]))]
    if not hits:
        return f"I found no file with \"{words}\" in its name.", None
    rows = []
    for path in hits:
        if path.is_dir():
            rows.append([_button(f"📁 {_short_name(path.name)}", f"o:{remember(path)}:0")])
        else:
            when = datetime.fromtimestamp(path.stat().st_mtime).strftime("%d %b")
            rows.append([_button(f"{_kind(path)} {_short_name(path.name)} · {when}", f"s:{remember(path)}")])
    return f"🔎 \"{words}\": {len(hits)} found, newest first. Tap one to get it.", {"inline_keyboard": rows}


# ---- sending --------------------------------------------------------------------------------------------------------

async def send_file(path: Path, caption: str = "") -> dict:
    """The file inside Telegram (up to 50 MB), else a link that opens only through Tailscale."""
    from app.tools import telegram

    if not path.is_file() or not may_show(path):
        return {"error": "That file isn't there any more, or it's one I don't send."}
    tok, chat = telegram.token(), telegram.chat_id()
    if not tok or not chat:
        return telegram.NOT_SET_UP
    size = path.stat().st_size
    caption = (caption or f"{_kind(path)} {path.name} · {size_text(size)}")[:1000]
    if size > telegram.MAX_FILE_BYTES:
        return await send_link(path, caption)
    photo = path.suffix.lower() in telegram.PHOTO_TYPES and size <= telegram.MAX_PHOTO_BYTES
    method, field = ("sendPhoto", "photo") if photo else ("sendDocument", "document")
    import httpx

    try:
        async with httpx.AsyncClient(timeout=httpx.Timeout(30.0, write=300.0)) as client:
            with path.open("rb") as fh:
                resp = await client.post(telegram.API.format(token=tok, method=method),
                                         data={"chat_id": chat, "caption": caption},
                                         files={field: (path.name, fh)})
        resp.raise_for_status()
    except Exception as exc:
        log.warning("telegram file send failed: %s", telegram.hide_token(exc))
        return {"error": f"Telegram didn't take it: {telegram.hide_token(exc)}"}
    from app.agents import activity

    activity.record("telegram", "send_file_to_my_phone", {"path": path.name}, {"sent": path.name})
    return {"sent": path.name}


async def send_link(path: Path, caption: str) -> dict:
    from app.desktop import tailnet_files
    from app.tools import telegram

    link = tailnet_files.link_for(path)
    if link is None:
        text = (f"{caption}\nToo big for Telegram (over 50 MB). Turn on Tailscale on the laptop to get a link, or "
                f"open it at {path}")
    else:
        text = (f"{caption}\nToo big for Telegram, so here's a link. It opens only on your own devices, with "
                f"Tailscale on (works for 7 days):\n{link}")
    out = await telegram.send_text(text)
    return out if out.get("error") else {"sent_link": path.name}


# ---- Telegram updates ---------------------------------------------------------------------------------------------

def _owner(chat_id) -> bool:
    from app.tools import telegram

    owner = telegram.chat_id()
    return bool(owner) and str(chat_id) == str(owner)


async def on_text(text: str) -> tuple[str, dict | None] | None:
    """/files and /find from the owner: (text, buttons). None: not one of these."""
    m = re.match(r"^/(files|folders|find|search)(?:@\w+)?(?:\s+(.*))?$", text.strip(), re.I | re.S)
    if not m:
        return None
    if m[1].lower() in ("files", "folders"):
        return await asyncio.to_thread(start_view)
    return await find_view(m[2] or "")


async def on_button(query: dict) -> str | None:
    """A tapped button: open a folder (in the same message), or send a file. Returns what was done, for the log."""
    from app.tools import telegram

    message = query.get("message") or {}
    chat = (message.get("chat") or {}).get("id")
    tok = telegram.token()
    if not tok or not _owner(chat) or not _owner((query.get("from") or {}).get("id")):
        return None  # not the owner: nothing at all, not even an answer
    data = query.get("data") or ""
    note = ""
    try:
        if data == "r":
            text, markup = await asyncio.to_thread(start_view)
            await _edit(tok, chat, message, text, markup)
        elif data.startswith("o:"):
            _, short, page = (data.split(":") + ["0"])[:3]
            folder = recall(short)
            if folder is None:
                text, markup = "That list is old (Jarvis restarted). Here are the folders again.", start_view()[1]
            else:
                text, markup = await asyncio.to_thread(folder_view, folder, int(page or 0))
            await _edit(tok, chat, message, text, markup)
        elif data.startswith("s:"):
            path = recall(data[2:])
            out = await send_file(path) if path else {"error": "That list is old (Jarvis restarted): open it again."}
            note = out.get("error") or ""
    finally:
        try:
            await telegram._call("answerCallbackQuery", tok, callback_query_id=query.get("id"),
                                 text=note[:190] or "")
        except Exception:
            log.debug("couldn't answer the button", exc_info=True)
    return data


async def _edit(tok: str, chat, message: dict, text: str, markup: dict | None) -> None:
    from app.tools import telegram

    try:
        await telegram._call("editMessageText", tok, chat_id=chat, message_id=message.get("message_id"),
                             text=text[:telegram.MAX_TEXT], reply_markup=markup or {"inline_keyboard": []})
    except RuntimeError as exc:
        if "not modified" not in str(exc).lower():
            raise


async def reply(text: str, markup: dict | None) -> None:
    from app.tools import telegram

    tok, chat = telegram.token(), telegram.chat_id()
    data = {"chat_id": chat, "text": text[:telegram.MAX_TEXT]}
    if markup:
        data["reply_markup"] = markup
    await telegram._call("sendMessage", tok, **data)
