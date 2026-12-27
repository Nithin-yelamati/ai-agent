"""Server start/stop messages (Nithin): the phone hears when the always-on copy starts, stops, or came
back after a crash or reboot, so a silent outage doesn't go unnoticed.

A marker file in the data folder says "running". A clean stop removes it; if it's still there at the
next start, the last run ended without a clean stop (crash, power cut, VM reboot). SERVER_NOTIFY=off
turns the messages off.
"""

from __future__ import annotations

import os
import socket
import time
from pathlib import Path

from app.tools._shell import data_dir

MARKER = "server_running.txt"


def marker_path() -> Path:
    return data_dir() / MARKER


def wanted() -> bool:
    return os.environ.get("SERVER_NOTIFY", "on").strip().lower() not in {"off", "0", "false", "no"}


def started() -> str:
    """Mark the run as started; the message to send (it says if the last run didn't stop cleanly)."""
    path = marker_path()
    crashed = path.exists()
    since = ""
    if crashed:
        try:
            since = f" (it had been running since {path.read_text(encoding='utf-8').strip()})"
        except OSError:
            pass
    path.parent.mkdir(parents=True, exist_ok=True)
    path.write_text(time.strftime("%d %b %H:%M"), encoding="utf-8")
    host = socket.gethostname()
    if crashed:
        return f"⚠️ Jarvis server restarted on {host} after a crash or reboot{since}. Reminders and calls are back on."
    return f"🟢 Jarvis server started on {host}. Send /status any time."


def stopped() -> str:
    """Clean stop: remove the marker; the message to send."""
    marker_path().unlink(missing_ok=True)
    return "🔴 Jarvis server stopped. Telegram, reminders and calls are off until it starts again."
