"""Things Jarvis notices on its own and says without being asked (Jai Surya).

- Battery: "Battery at 18% and not charging. Plug in the charger soon." once at 20%, again at 10%, and again
  only after it has been charged.
- Downloads: "Download finished: report.pdf." for a new file in Downloads once it stops growing (any
  browser's, not only Jarvis's own; files still downloading, .crdownload / .part / .tmp, are skipped).

Each goes through the same announce as background results: spoken at the laptop, and also sent to the
phone when the owner is away (app/desktop/away.py). WATCHERS=off in .env switches them off.
"""

from __future__ import annotations

import asyncio
import logging
import os
from collections.abc import Callable
from pathlib import Path

log = logging.getLogger(__name__)

EVERY = 60.0  # seconds between looks
BATTERY_WARN_AT = (20, 10)  # percent: one warning at each, per discharge
UNFINISHED = (".crdownload", ".part", ".partial", ".tmp", ".download", ".opdownload")


def enabled() -> bool:
    return os.environ.get("WATCHERS", "on").strip().lower() not in ("off", "0", "false", "no")


class BatteryWatch:
    def __init__(self, read=None) -> None:
        self.read = read or _read_battery
        self._warned: set[int] = set()

    def check(self) -> str | None:
        status = self.read()
        if not status or not status.get("battery"):
            return None
        percent, charging = int(status["percent"]), bool(status.get("plugged_in") or status.get("charging"))
        if charging:
            self._warned.clear()  # charged again: warn again next time it runs low
            return None
        due = [level for level in BATTERY_WARN_AT if percent <= level and level not in self._warned]
        if not due:
            return None
        self._warned.update(level for level in BATTERY_WARN_AT if percent <= level)
        left = f", about {status['time_left']} left" if status.get("time_left") else ""
        return f"Battery at {percent}% and not charging{left}. Plug in the charger soon."


def _read_battery() -> dict | None:
    import sys

    if sys.platform != "win32":
        return None
    from app.tools.system import _power_status, describe_power

    try:
        return describe_power(*_power_status())
    except OSError:
        return None


class DownloadsWatch:
    """New files in Downloads, announced once they've stopped growing (one look later, same size)."""

    def __init__(self, folder: Path | None = None) -> None:
        if folder is None:
            from app.tools.downloads import downloads_folder

            folder = downloads_folder()
        self.folder = folder
        self._known = set(self._names())  # what was there when Jarvis started: never announced
        self._growing: dict[str, int] = {}

    def _names(self) -> list[str]:
        try:
            return [p.name for p in self.folder.iterdir() if p.is_file()]
        except OSError:
            return []

    def check(self) -> list[str]:
        done = []
        for name in self._names():
            if name in self._known or name.lower().endswith(UNFINISHED) or name.startswith((".", "~$")):
                continue
            try:
                size = (self.folder / name).stat().st_size
            except OSError:
                continue
            if self._growing.get(name) == size and size > 0:
                self._known.add(name)
                self._growing.pop(name, None)
                done.append(name)
            else:
                self._growing[name] = size
        return [f"Download finished: {name}." for name in done]


async def watch(announce: Callable, battery: BatteryWatch | None = None, downloads: DownloadsWatch | None = None,
                every: float = EVERY) -> None:
    """Runs until cancelled: looks every `every` seconds and announces what it noticed."""
    battery = battery or BatteryWatch()
    downloads = downloads or await asyncio.to_thread(DownloadsWatch)
    log.info("watching: battery, downloads")
    while True:
        await asyncio.sleep(every)
        try:
            said = [await asyncio.to_thread(battery.check)] + await asyncio.to_thread(downloads.check)
        except Exception:
            log.debug("a watcher failed", exc_info=True)
            continue
        for text in said:
            if text:
                log.info("noticed: %s", text)
                announce(text, "en-IN")
