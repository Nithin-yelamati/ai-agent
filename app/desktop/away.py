"""When the owner isn't at the laptop, what Jarvis announces also goes to their phone (Jai Surya).

A slow request ("find the cheapest flight to Goa") finishes in the background and is spoken when done; a
watcher (app/desktop/watchers.py) says "battery at 15%". If the laptop is locked, or nobody has touched the
keyboard or mouse for AWAY_AFTER seconds, nobody hears that: the same text is also sent to the owner's own
Telegram chat (app/tools/telegram.py; nothing happens if that isn't set up).
"""

from __future__ import annotations

import asyncio
import logging
from collections.abc import Callable

log = logging.getLogger(__name__)

# Phone messages being sent; holding them here stops asyncio from dropping them early.
_PENDING: set[asyncio.Task] = set()

AWAY_AFTER = 300.0  # seconds without keyboard or mouse: the owner has probably stepped away


def idle_seconds() -> float:
    """Seconds since the last keyboard or mouse input on this laptop (0 if unknown / not Windows)."""
    import sys

    if sys.platform != "win32":
        return 0.0
    import ctypes
    from ctypes import wintypes

    class LastInput(ctypes.Structure):
        _fields_ = [("cbSize", wintypes.UINT), ("dwTime", wintypes.DWORD)]

    info = LastInput(ctypes.sizeof(LastInput), 0)
    if not ctypes.windll.user32.GetLastInputInfo(ctypes.byref(info)):
        return 0.0
    now = ctypes.windll.kernel32.GetTickCount() & 0xFFFFFFFF
    return ((now - info.dwTime) & 0xFFFFFFFF) / 1000.0  # both wrap at 2^32 ms (~49 days)


def owner_away() -> bool:
    from app.tools._shell import session_locked

    try:
        return session_locked() or idle_seconds() >= AWAY_AFTER
    except Exception:
        log.debug("couldn't tell if the owner is away", exc_info=True)
        return False


async def _send(text: str, send) -> None:
    try:
        result = await send(text)
    except Exception:
        log.warning("couldn't send the announcement to the phone", exc_info=True)
        return
    if isinstance(result, dict) and result.get("sent_to_phone"):
        log.info("owner away: announcement also sent to the phone")


def also_to_phone(announce: Callable, away: Callable[[], bool] = owner_away, send=None) -> Callable:
    """announce, plus the owner's phone when they're away from the laptop."""
    if send is None:
        from app.tools.telegram import send_to_my_phone as send

    def wrapped(text: str, language: str | None = None):
        out = announce(text, language)
        if text.strip() and away():
            task = asyncio.ensure_future(_send(f"Jarvis: {text.strip()}", send))
            _PENDING.add(task)
            task.add_done_callback(_PENDING.discard)
        return out

    return wrapped
