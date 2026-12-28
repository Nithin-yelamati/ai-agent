"""Telegram slash commands (Nithin): quick answers that don't need the brain.

    /status      which copy is answering (laptop or server), what's on, the next reminder
    /reminders   the upcoming reminders and alarms
    /version     which commit this copy runs (after an update)
    /help        what Jarvis can do, and these commands

They answer instantly and cost no AI calls, which matters on the server: "is it still alive?" should
never fail because the Gemini daily cap ran out. Other parts of Jarvis can add their own with
`register`.
"""

from __future__ import annotations

import platform
import socket
import subprocess
import time
from collections.abc import Awaitable, Callable
from pathlib import Path

Command = Callable[[], Awaitable[str]]
STARTED = time.monotonic()
COMMANDS: dict[str, tuple[str, Command]] = {}


def register(name: str, help_text: str, command: Command) -> None:
    COMMANDS[name.lstrip("/").lower()] = (help_text, command)


def command_name(text: str) -> str | None:
    """"/Status@JarvisBot please" -> "status"; None when it isn't a slash command."""
    if not text.startswith("/"):
        return None
    word = text[1:].split(maxsplit=1)[0] if len(text) > 1 else ""
    return word.split("@", 1)[0].lower() or None


async def run(text: str) -> str | None:
    """The reply to a slash command, or None to let the brain answer (not a known command)."""
    name = command_name(text)
    if name is None or name not in COMMANDS:
        return None
    try:
        return await COMMANDS[name][1]()
    except Exception as exc:
        return f"/{name} failed: {type(exc).__name__}"


def uptime(seconds: float) -> str:
    minutes = int(seconds // 60)
    days, rest = divmod(minutes, 24 * 60)
    hours, mins = divmod(rest, 60)
    if days:
        return f"{days} d {hours} h"
    if hours:
        return f"{hours} h {mins} min"
    return f"{mins} min"


# ---- built-in commands -------------------------------------------------------------------

async def reminders_text() -> str:
    from app.tools import reminders

    found = await reminders.list_reminders()
    if "error" in found:
        return found["error"]
    items = found.get("reminders") or []
    if not items:
        return "No reminders or alarms set."
    lines = [f"{r['number']}. {'⏰ ' if r['kind'] == 'alarm' else ''}{r['text']}: {r['when']}" for r in items]
    return "Upcoming:\n" + "\n".join(lines)


def collect_status() -> dict:
    """Facts for /status (no secrets: names and on/off only)."""
    from app.config import get_settings, server_mode
    from app.desktop import call_server

    settings = get_settings()
    info = {
        "role": "server" if server_mode() else "laptop",
        "host": socket.gethostname(),
        "system": f"{platform.system()} {platform.release()}".strip(),
        "uptime": uptime(time.monotonic() - STARTED),
        "calls": call_server.wanted(settings),
        "live_calls": getattr(settings, "call_engine", "") == "live",
        "firestore": settings.use_firestore,
    }
    try:
        from app.server import reminder_runner

        if reminder_runner.last_check is not None:
            info["last_check"] = reminder_runner.last_check
    except ImportError:
        pass
    return info


def status_text(info: dict, next_reminder: str = "") -> str:
    lines = [f"✅ Jarvis is running on the {info['role']} ({info['host']}, {info['system']}), "
             f"up {info['uptime']}."]
    calls = "on" if info["calls"] else "off"
    if info["calls"] and info.get("live_calls"):
        calls += " (Gemini Live)"
    lines.append(f"Calls: {calls}. Memory: {'Firestore (shared)' if info['firestore'] else 'this machine only'}.")
    if "last_check" in info:
        ago = max(0, int(time.monotonic() - info["last_check"]))
        lines.append(f"Reminders checked {ago} s ago.")
    lines.append(f"Next: {next_reminder}" if next_reminder else "No reminders set.")
    return "\n".join(lines)


async def status() -> str:
    from app.tools import reminders

    found = await reminders.list_reminders()
    items = found.get("reminders") or []
    nxt = f"{items[0]['text']} ({items[0]['when']})" if items else ""
    return status_text(collect_status(), nxt)


def code_version(folder: Path | None = None) -> str:
    """Which commit this copy runs, e.g. "a1b2c3d (27 Dec): Server: ..."; useful right after an update."""
    folder = folder or Path(__file__).resolve().parents[2]
    try:
        out = subprocess.run(["git", "log", "-1", "--format=%h (%cd): %s", "--date=format:%d %b"],
                             cwd=folder, capture_output=True, text=True, timeout=5)
    except (OSError, subprocess.SubprocessError):
        return "unknown (git not found)"
    line = out.stdout.strip()
    return line[:120] if out.returncode == 0 and line else "unknown (not a git folder)"


async def version() -> str:
    return f"Jarvis code: {code_version()}"


async def help_text() -> str:
    from app.tools.telegram_voice import HELLO

    lines = [HELLO, ""]
    lines += [f"/{name}: {text}" for name, (text, _) in sorted(COMMANDS.items())]
    return "\n".join(lines)


register("status", "is Jarvis running, where, and what's on", status)
register("reminders", "upcoming reminders and alarms", reminders_text)
register("version", "which version of the code is running", version)
async def _with_buttons() -> str:  # answered with buttons in telegram_voice before it gets here
    return "Type /files to open your folders, or /find and some words from a file's name."


register("files", "open your laptop's folders (tap to open, tap a file to get it)", _with_buttons)
register("find", "find a file by name, e.g. /find resume", _with_buttons)
register("help", "what I can do", help_text)
register("start", "what I can do", help_text)
