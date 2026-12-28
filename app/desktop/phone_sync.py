"""A file saved on the laptop shows up on the phone at once, in Telegram (Jai Surya, 28 Dec).

Watched: Desktop, Downloads, Pictures and Videos (PHONE_SYNC_FOLDERS in .env to change, e.g.
"desktop;downloads;D:\\Photos"). A new or changed file is sent once it has stopped growing:

    📥 Saved in Desktop: Resume_Dec.pdf · 240 KB      (the file itself, up to 50 MB)
    🎬 Saved in Videos: trip.mp4 · 380 MB              (a Tailscale link: too big for Telegram)

Saves close together come as one batch (more than MAX_FILES at once: one list instead of every file). Skipped:
temporary and half-downloaded files, hidden and system files, project build folders, and a file sent in the last
SAME_FILE_AGAIN seconds (saving a document again and again sends it once). What was there when Jarvis started
is never sent. PHONE_SYNC=off turns it off. Only the owner's chat gets anything.
"""

from __future__ import annotations

import asyncio
import logging
import os
import time
from pathlib import Path

log = logging.getLogger(__name__)

EVERY = 10.0  # seconds between looks
GROUP = 30.0  # saves within this time come together
SAME_FILE_AGAIN = 600.0
MAX_FILES = 5  # more at once: a list, not every file
MAX_LISTED = 15
DEPTH = 3  # folders inside a watched folder that are looked into
MAX_ENTRIES = 30000  # per watched folder, per look
TEMP = (".tmp", ".crdownload", ".part", ".partial", ".download", ".opdownload", ".!ut", ".lock", "~")
DEFAULT_FOLDERS = "desktop;downloads;pictures;videos"


def enabled() -> bool:
    return os.environ.get("PHONE_SYNC", "on").strip().lower() not in {"off", "false", "0", "no"}


def folders() -> list[tuple[str, Path]]:
    from app.tools import files

    out = []
    for said in os.environ.get("PHONE_SYNC_FOLDERS", DEFAULT_FOLDERS).split(";"):
        said = said.strip()
        if not said:
            continue
        folder = files.known_folder(said) if ":" not in said and "\\" not in said and "/" not in said else Path(said)
        if folder and folder.is_dir():
            out.append((folder.name, folder))
    return out


def temporary(name: str) -> bool:
    low = name.lower()
    return low.startswith(("~$", ".", "~")) or low.endswith(TEMP) or low in {"desktop.ini", "thumbs.db"}


def scan(folder: Path, depth: int = DEPTH, limit: int = MAX_ENTRIES) -> dict[str, tuple[int, float]]:
    """{path: (size, modified)} of the files that may be sent, a few folders deep."""
    from app.tools.telegram_files import SECRET_NAME, SKIP_DIRS, may_show

    if not may_show(folder):  # checked once for the folder; inside it, names only (6 s -> well under 1 s a look)
        return {}
    found: dict[str, tuple[int, float]] = {}
    todo = [(folder, 0)]
    while todo and len(found) < limit:
        here, level = todo.pop()
        try:
            with os.scandir(here) as it:
                for e in it:
                    if e.name.startswith(".") or e.name.lower() in SKIP_DIRS or SECRET_NAME.search(e.name):
                        continue
                    try:
                        if e.is_dir(follow_symlinks=False):
                            if level + 1 <= depth:
                                todo.append((Path(e.path), level + 1))
                        elif e.is_file(follow_symlinks=False) and not temporary(e.name):
                            st = e.stat()
                            found[e.path] = (st.st_size, st.st_mtime)
                    except OSError:
                        continue
        except OSError:
            continue
    return found


class SaveWatch:
    """What changed since the last look, once each file has stopped growing."""

    def __init__(self, watched: list[tuple[str, Path]], clock=time.monotonic) -> None:
        self.watched, self.clock = watched, clock
        self.known = {str(f): scan(f) for _, f in watched}  # what was there at the start: never sent
        self.growing: dict[str, tuple[int, float]] = {}
        self.sent: dict[str, float] = {}
        self.batch: list[tuple[str, Path]] = []
        self.batch_since: float | None = None

    def look(self) -> list[tuple[str, Path]]:
        """One look; returns a batch when it's ready to send (else [])."""
        now = self.clock()
        for label, folder in self.watched:
            seen = scan(folder)
            before = self.known.get(str(folder), {})
            for path, state in seen.items():
                if before.get(path) == state:
                    continue
                if self.growing.get(path) != state:  # still being written: one more look
                    self.growing[path] = state
                    continue
                self.growing.pop(path, None)
                before[path] = state
                if state[0] == 0 or now - self.sent.get(path, float("-inf")) < SAME_FILE_AGAIN:
                    continue
                self.sent[path] = now
                self.batch.append((label, Path(path)))
                self.batch_since = self.batch_since or now
            for path in [p for p in before if p not in seen]:
                before.pop(path)  # deleted or moved: forgotten
            self.known[str(folder)] = before
        if self.batch and now - (self.batch_since or now) >= GROUP:
            ready, self.batch, self.batch_since = self.batch, [], None
            return ready
        return []


async def send(batch: list[tuple[str, Path]]) -> None:
    from app.tools import telegram, telegram_files

    if len(batch) <= MAX_FILES:
        for label, path in batch:
            size = path.stat().st_size if path.exists() else 0
            caption = f"📥 Saved in {label}: {path.name} · {telegram_files.size_text(size)}"
            out = await telegram_files.send_file(path, caption)
            if out.get("error"):
                log.info("phone sync: %s not sent: %s", path.name, out["error"][:80])
        return
    names = [f"• {path.name} ({label})" for label, path in batch[:MAX_LISTED]]
    more = f"\n…and {len(batch) - MAX_LISTED} more" if len(batch) > MAX_LISTED else ""
    await telegram.send_text(f"📥 {len(batch)} files saved on the laptop:\n" + "\n".join(names) + more
                             + "\nUse /files to open their folders.")


async def watch(every: float = EVERY) -> None:
    """Runs until cancelled. Does nothing when it's off or Telegram isn't set up."""
    from app.tools import telegram

    if not enabled() or not (telegram.token() and telegram.chat_id()):
        return
    watched = await asyncio.to_thread(folders)
    if not watched:
        return
    watch = await asyncio.to_thread(SaveWatch, watched)
    log.info("phone sync: new files in %s go to Telegram", ", ".join(label for label, _ in watched))
    while True:
        await asyncio.sleep(every)
        try:
            batch = await asyncio.to_thread(watch.look)
            if batch:
                log.info("phone sync: sending %d file(s)", len(batch))
                await send(batch)
        except asyncio.CancelledError:
            raise
        except Exception:
            log.warning("phone sync: a look failed", exc_info=True)
