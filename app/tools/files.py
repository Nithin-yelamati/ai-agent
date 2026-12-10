"""File tools (Jai Surya): find, open and move the owner's files.

Searches stay inside the user's own folders (Desktop, Documents, Downloads, ...), skip
hidden and build folders, and stop after a time budget so a voice reply never hangs.
"""

from __future__ import annotations

import asyncio
import logging
import os
import re
import shutil
import subprocess
import sys
import time
from datetime import datetime
from pathlib import Path

from app.agents.base import Tool, params
from app.tools import _pick
from app.tools._shell import KNOWN_FOLDERS, home, known_folder

log = logging.getLogger(__name__)

MAX_RESULTS = 10
_recent: dict = {"found": [], "last": None}  # the last find_file list, and the file opened last
SEARCH_SECONDS = 8.0
SKIP_DIRS = {"node_modules", "__pycache__", "site-packages", "venv", "AppData", "$RECYCLE.BIN"}
# Opening these would run a program: apps go through open_app instead.
RUNNABLE = {".exe", ".bat", ".cmd", ".com", ".ps1", ".vbs", ".vbe", ".js", ".jse", ".wsf", ".msi",
            ".scr", ".pif", ".reg", ".hta", ".cpl",
            ".lnk", ".url", ".appref-ms", ".jar", ".msc", ".psm1", ".application"}  # these start programs too


def search_roots(folder: str = "") -> list[Path]:
    if folder:
        named = known_folder(folder)
        if named:
            return [named]
        path = Path(folder).expanduser()
        return [path] if path.is_dir() else []
    roots = [known_folder(name) for name in KNOWN_FOLDERS]
    onedrive = home() / "OneDrive"
    if onedrive.is_dir():
        roots.append(onedrive)
    seen: list[Path] = []
    for r in roots:
        if r and not any(r == s or s in r.parents for s in seen):
            seen.append(r)
    return seen


# Words people say around a file name ("find my resume", "the file called budget"), never part of it.
FILLER = {"my", "the", "a", "an", "called", "named", "file", "files"}


def _words(text: str) -> list[str]:
    return re.sub(r"[_\-.]+", " ", text.lower()).split()


def _query_words(query: str) -> list[str]:
    """The words a file name must contain; filler words are dropped unless they're all there is."""
    words = _words(query)
    kept = [w for w in words if w not in FILLER]
    return kept or words


def _matches(name: str, words: list[str]) -> bool:
    plain = " ".join(_words(name))
    return all(w in plain for w in words)


def search(query: str, roots: list[Path], *, deadline: float) -> tuple[list[Path], bool]:
    """Files and folders whose name contains every word of `query`. Returns (hits, finished)."""
    words = _query_words(query)
    hits: list[Path] = []
    stack = list(reversed(roots))
    seen: set[Path] = set()
    while stack:
        if time.monotonic() > deadline:
            return hits, False
        folder = stack.pop()
        if folder in seen:
            continue
        seen.add(folder)
        try:
            entries = list(os.scandir(folder))
        except OSError:
            continue
        for entry in entries:
            if entry.name.startswith((".", "~$")):
                continue
            try:
                is_dir = entry.is_dir(follow_symlinks=False)
            except OSError:
                continue
            if words and _matches(entry.name, words):
                hits.append(Path(entry.path))
            if is_dir and entry.name not in SKIP_DIRS:
                stack.append(Path(entry.path))
    return hits, True


def _modified(path: Path) -> float:
    try:
        return path.stat().st_mtime
    except OSError:
        return 0.0


async def find_file(query: str, folder: str = "") -> dict:
    if not _words(query):
        return {"error": "Tell me some words from the file name."}
    roots = search_roots(folder)
    if not roots:
        return {"error": f"I couldn't find a folder called {folder!r}."}
    deadline = time.monotonic() + SEARCH_SECONDS
    hits, finished = await asyncio.to_thread(search, query, roots, deadline=deadline)
    hits.sort(key=_modified, reverse=True)  # newest first: usually the one they mean
    _recent["found"] = hits[:MAX_RESULTS]  # "open the second one" next
    out: dict = {"files": _listing(hits[:MAX_RESULTS]), "total_found": len(hits)}
    if not finished:
        out["note"] = "Search stopped early; there may be more. Try a folder or more specific words."
    return out


def _listing(paths: list[Path]) -> list[dict]:
    return [{"number": n, "name": p.name, "path": str(p), "folder": p.parent.name, "is_folder": p.is_dir(),
             "modified": datetime.fromtimestamp(_modified(p)).strftime("%Y-%m-%d")}
            for n, p in enumerate(paths, 1)]


async def recent_files(folder: str = "downloads", count: int = 5) -> dict:
    """The newest files in one folder ("my latest download", "what did I save to the desktop today")."""
    root = known_folder(folder or "downloads") or Path(folder).expanduser()
    if not root.is_dir():
        return {"error": f"I couldn't find a folder called {folder!r}."}

    def newest() -> list[Path]:
        files = [p for p in root.iterdir() if p.is_file() and not p.name.startswith(("~$", "."))
                 and p.suffix.lower() not in {".crdownload", ".part", ".tmp"}]  # not half-downloaded
        return sorted(files, key=_modified, reverse=True)[:max(1, min(int(count), MAX_RESULTS))]

    found = await asyncio.to_thread(newest)
    _recent["found"] = found  # "open the first one" next
    if not found:
        return {"files": [], "note": f"{root.name} has no files."}
    return {"folder": root.name, "files": _listing(found)}


def _open(path: Path) -> None:
    if sys.platform == "win32":
        os.startfile(path)
    else:
        subprocess.Popen(["open" if sys.platform == "darwin" else "xdg-open", str(path)])


def _from_recent(said: str) -> Path | None:
    """'the second one' / '2' -> from the last find_file list; 'it' / 'that one' -> the one just used,
    or the only one found."""
    found = _recent["found"]
    if _pick.is_this_one(said):
        return _recent["last"] or (found[0] if len(found) == 1 else None)
    n = _pick.which_number(said, len(found))
    return found[n - 1] if n else None


def _target(path: str) -> Path:
    return known_folder(path) or _from_recent(path) or Path(path).expanduser()


NO_APP_FOR_FILE = 1155  # WinError: no app is set to open this kind of file


def _why_not_opened(target: Path, exc: OSError) -> str:
    if getattr(exc, "winerror", None) == NO_APP_FOR_FILE:
        kind = f"{target.suffix} files" if target.suffix else "files like this"
        return f"no app on this laptop opens {kind}."
    return str(exc.strerror or exc)


async def open_file(path: str) -> dict:
    target = _target(path)
    if not target.exists():
        found = _recent["found"]
        if found and (_pick.is_this_one(path) or _pick.position(path) is not None):  # unclear: ask
            return {"error": "Which one? Ask the owner.", "found": [f"{n}. {p.name}" for n, p in
                                                                    enumerate(found, 1)]}
        return {"error": f"There's no file at {path}. Use find_file first."}
    if target.is_file() and target.suffix.lower() in RUNNABLE:
        return {"error": f"{target.name} is a program or script; I only open documents and folders."}
    try:
        await asyncio.to_thread(_open, target)
    except OSError as exc:
        log.warning("couldn't open %s", target, exc_info=True)
        return {"error": f"I couldn't open {target.name}: {_why_not_opened(target, exc)}"}
    _recent["last"] = target
    return {"opened": target.name}


async def move_file(path: str, to_folder: str) -> dict:
    source = Path(path).expanduser()  # a real path: the owner was asked about exactly this one
    if not source.exists():
        return {"error": f"There's no file at {path}."}
    dest_dir = known_folder(to_folder) or Path(to_folder).expanduser()
    if not dest_dir.is_dir():
        return {"error": f"There's no folder called {to_folder}."}
    dest = dest_dir / source.name
    if dest.exists():
        return {"error": f"{dest_dir.name} already has a {source.name}; I didn't overwrite it."}
    try:
        await asyncio.to_thread(shutil.move, str(source), str(dest))
    except PermissionError:  # usually: it's open in Word, Excel, a player...
        return {"error": f"I couldn't move {source.name}: it's open in an app, or Windows won't allow it. "
                         "Close it and try again."}
    except OSError as exc:  # disk full, drive gone...
        log.warning("couldn't move %s to %s", source, dest_dir, exc_info=True)
        return {"error": f"I couldn't move {source.name}: {exc.strerror or exc}"}
    return {"moved": source.name, "to": str(dest_dir)}


def get_tools() -> list[Tool]:
    folder_hint = "optional: 'downloads', 'documents', 'desktop', 'pictures', 'music', 'videos', or a path"
    return [
        Tool("find_file",
             "Search the owner's folders for files or folders by name, e.g. query 'resume pdf' or "
             "'project report'. Returns up to 10 matches, newest first, with their full paths.",
             params(["query"],
                    query={"type": "string", "description": "a few words from the file name"},
                    folder={"type": "string", "description": folder_hint}),
             find_file, timeout=20),
        Tool("recent_files",
             "The newest files in a folder, newest first: 'my latest download', 'what did I just save on "
             "the desktop'. Then open_file takes 'the first one', 'the second one'.",
             params([], folder={"type": "string", "description": "default 'downloads'"},
                    count={"type": "integer", "description": "how many, default 5"}),
             recent_files),
        Tool("open_file",
             "Open a file or folder with its usual app, e.g. a PDF, photo, document, or 'downloads'. "
             "Use a full path from find_file.",
             params(["path"], path={"type": "string"}), open_file),
        Tool("move_file",
             "Move a file or folder into another folder, e.g. into 'documents'. Use a full path from find_file.",
             params(["path", "to_folder"], path={"type": "string"},
                    to_folder={"type": "string", "description": folder_hint}),
             move_file, confirm="Move {path} to {to_folder}?"),
    ]
