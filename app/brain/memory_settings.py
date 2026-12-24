"""The owner's choices about Jarvis's memory: on or off, and how long a remembered fact is kept (Jai Surya).

    "stop remembering things"          -> off: nothing new is saved and nothing remembered is used
    "you can remember things again"    -> on
    "forget facts after 90 days"       -> keep_days = 90 (0 = keep until the owner says forget)

Kept in <data dir>/memory_settings.json. MEMORY=off in .env switches it off whatever the file says, and
MEMORY_KEEP_DAYS sets the default number of days. Contacts are an address book, not memory: they stay, and so do
notes and reminders. Passwords, PINs, OTPs and card or Aadhaar numbers are never saved either way (memory.py).
"""

from __future__ import annotations

import json
import os
from pathlib import Path

FILE = "memory_settings.json"


def _path() -> Path:
    from app.tools._shell import data_dir

    return data_dir() / FILE


def _read() -> dict:
    try:
        data = json.loads(_path().read_text(encoding="utf-8"))
        return data if isinstance(data, dict) else {}
    except (OSError, ValueError):
        return {}


def _write(data: dict) -> None:
    path = _path()
    tmp = path.with_suffix(".tmp")
    tmp.write_text(json.dumps(data, indent=1), encoding="utf-8")
    tmp.replace(path)


def is_on() -> bool:
    if os.environ.get("MEMORY", "on").strip().lower() in ("off", "0", "false", "no"):
        return False
    return bool(_read().get("on", True))


def keep_days() -> int:
    saved = _read().get("keep_days")
    if isinstance(saved, int) and saved >= 0:
        return saved
    env = os.environ.get("MEMORY_KEEP_DAYS", "").strip()
    return int(env) if env.isdigit() else 0


def set_choice(on: bool | None = None, days: int | None = None) -> dict:
    data = _read()
    if on is not None:
        data["on"] = bool(on)
    if days is not None:
        data["keep_days"] = max(0, int(days))
    _write(data)
    return {"memory_on": is_on(), "keep_days": keep_days()}
