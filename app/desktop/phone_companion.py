"""Jarvis's laptop, seen from the phone (Jai Surya): Telegram commands that answer at once, with no AI call.

    /laptop   what is happening on the laptop now: the window in front, battery, how busy it is, the last request
    /last     the last things Jarvis did, with what worked and what didn't
    /today    today in a few sentences: how many requests, what went wrong, what was slow
    /stop     stop whatever Jarvis is doing or saying on the laptop (like Ctrl+Alt+Q)

Added to Nithin's slash commands (app/tools/telegram_commands.py) when the laptop runs Jarvis; the server copy has
no laptop, so it never has them. The answers go only to the owner's own Telegram chat.
"""

from __future__ import annotations

import asyncio
import logging
import threading
from datetime import date, datetime, timedelta

log = logging.getLogger(__name__)

LAST_SHOWN = 10
TITLE_CHARS = 70
STOP: dict = {"event": None}  # Jarvis mode sets it to the tray's emergency stop (controls.stop_now)


def _front() -> str:
    from app.tools._shell import foreground_exe, foreground_title, is_windows

    if not is_windows():
        return ""
    title = (foreground_title() or "").strip()
    app = (foreground_exe() or "").removesuffix(".exe")
    if not title and not app:
        return ""
    return f"{title[:TITLE_CHARS]}{'…' if len(title) > TITLE_CHARS else ''} ({app})" if title else app


def _busy() -> str:
    try:
        import psutil
    except ImportError:
        return ""
    try:
        cpu = psutil.cpu_percent(interval=0.3)
        memory = psutil.virtual_memory().percent
        return f"processor {cpu:.0f}%, memory {memory:.0f}% used"
    except Exception:
        return ""


def _power(out: dict) -> str:
    if out.get("error") or not out.get("battery"):
        return ""
    state = "charging" if out.get("charging") else "plugged in" if out.get("plugged_in") else "on battery"
    left = f", {out['time_left']} left" if out.get("time_left") else ""
    return f"battery {out['percent']}% ({state}{left})"


def _when(at: datetime) -> str:
    return at.strftime("%H:%M")


def _stamp(when: str) -> str:
    """'2026-12-26 22:13' -> '22:13' today, '26 Dec 22:13' on another day."""
    try:
        at = datetime.fromisoformat(when)
    except ValueError:
        return when
    return _when(at) if at.date() == date.today() else f"{at.day} {at:%b} {_when(at)}"


async def laptop() -> str:
    from app.desktop import day_report
    from app.tools import system

    front, busy, power, day = await asyncio.gather(
        asyncio.to_thread(_front), asyncio.to_thread(_busy), system.battery_status(),
        asyncio.to_thread(day_report.read_day, date.today()), return_exceptions=True)
    lines = ["💻 On the laptop now"]
    if isinstance(front, str) and front:
        lines.append(f"In front: {front}")
    facts = [x for x in (_power(power) if isinstance(power, dict) else "", busy if isinstance(busy, str) else "") if x]
    if facts:
        lines.append(", ".join(facts).capitalize())
    if not isinstance(day, Exception) and day.turns:
        turn = day.turns[-1]
        answer = f" → {turn.reply[:80]}" if turn.reply else " (no answer)"
        lines.append(f"Last request, {_when(turn.at)}: \"{turn.said[:80]}\"{answer}")
    else:
        lines.append("Nothing asked yet today.")
    return "\n".join(lines)


async def last() -> str:
    from app.agents import activity

    found = await activity.recent_activity(hours=24 * 7)  # the last ones, even after a day or two off
    items = found.get("activity") or []
    if not items:
        return "Nothing done in the last 7 days."
    lines = [f"🕑 The last {min(len(items), LAST_SHOWN)} things I did:"]
    for item in items[:LAST_SHOWN]:
        details = ", ".join(str(v) for v in (item.get("details") or {}).values())[:50]
        mark = "✅" if item.get("worked", True) else "❌"
        problem = f": {item['problem'][:60]}" if item.get("problem") else ""
        lines.append(f"{mark} {_stamp(item['when'])} {item['tool'].replace('_', ' ')}"
                     f"{f' ({details})' if details else ''}{problem}")
    return "\n".join(lines)


async def today() -> str:
    from app.desktop import day_report

    day = await asyncio.to_thread(day_report.read_day, date.today())
    text = day_report.summary(day)
    if day.turns:
        first, latest = day.turns[0].at, day.turns[-1].at
        if latest - first > timedelta(minutes=1):
            text += f" (from {_when(first)} to {_when(latest)})"
    return f"📅 {text}"


async def stop() -> str:
    event = STOP["event"]
    if event is None:
        return "Jarvis isn't running on the laptop right now, so there's nothing to stop."
    event.set()
    return "⏹ Stopped: Jarvis has stopped what it was doing or saying on the laptop."


def register(stop_event: threading.Event | None = None) -> None:
    """Add the laptop commands to the Telegram bot. Called once when Jarvis starts on the laptop."""
    from app.tools import telegram_commands

    STOP["event"] = stop_event
    telegram_commands.register("laptop", "what's happening on the laptop now", laptop)
    telegram_commands.register("last", "the last things Jarvis did", last)
    telegram_commands.register("today", "today in a few sentences", today)
    telegram_commands.register("stop", "stop what Jarvis is doing on the laptop", stop)
