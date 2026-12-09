"""File tools (Jai Surya): find, open and move the owner's files.

Searches stay inside the user's own folders (Desktop, Documents, Downloads, ...), skip
hidden and build folders, and stop after a time budget so a voice reply never hangs.
"""

from __future__ import annotations

import asyncio
import os
import re
import shutil
import subprocess
import sys
import time
from datetime import datetime
from pathlib import Path

from app.agents.base import Tool, params
from app.tools._shell import KNOWN_FOLDERS, home, known_folder

MAX_RESULTS = 10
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
    out: dict = {
        "files": [
            {"name": p.name, "path": str(p), "folder": p.parent.name, "is_folder": p.is_dir(),
             "modified": datetime.fromtimestamp(_modified(p)).strftime("%Y-%m-%d")}
            for p in hits[:MAX_RESULTS]
        ],
        "total_found": len(hits),
    }
    if not finished:
        out["note"] = "Search stopped early; there may be more. Try a folder or more specific words."
    return out


def _open(path: Path) -> None:
    if sys.platform == "win32":
        os.startfile(path)
    else:
        subprocess.Popen(["open" if sys.platform == "darwin" else "xdg-open", str(path)])


async def open_file(path: str) -> dict:
    target = known_folder(path) or Path(path).expanduser()
    if not target.exists():
        return {"error": f"There's no file at {path}. Use find_file first."}
    if target.is_file() and target.suffix.lower() in RUNNABLE:
        return {"error": f"{target.name} is a program or script; I only open documents and folders."}
    await asyncio.to_thread(_open, target)
    return {"opened": target.name}


async def move_file(path: str, to_folder: str) -> dict:
    source = Path(path).expanduser()
    if not source.exists():
        return {"error": f"There's no file at {path}."}
    dest_dir = known_folder(to_folder) or Path(to_folder).expanduser()
    if not dest_dir.is_dir():
        return {"error": f"There's no folder called {to_folder}."}
    dest = dest_dir / source.name
    if dest.exists():
        return {"error": f"{dest_dir.name} already has a {source.name}; I didn't overwrite it."}
    await asyncio.to_thread(shutil.move, str(source), str(dest))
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
