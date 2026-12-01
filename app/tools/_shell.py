"""Small OS helpers shared by the laptop tools (Jai Surya).

Windows first: the owner's laptop runs Windows. On other systems the tools return a clear
error instead of crashing, and importing this module never needs Windows-only packages.
"""

from __future__ import annotations

import asyncio
import os
import subprocess
import sys
from pathlib import Path

NOT_WINDOWS = {"error": "This only works on Windows for now."}
_NO_WINDOW = getattr(subprocess, "CREATE_NO_WINDOW", 0)  # don't flash a console window


def is_windows() -> bool:
    return sys.platform == "win32"


async def run(args: list[str], *, env: dict[str, str] | None = None,
              timeout: float = 15) -> subprocess.CompletedProcess:
    """Run a command in a thread (never blocks the event loop) and capture its output."""
    full_env = {**os.environ, **env} if env else None
    return await asyncio.to_thread(
        subprocess.run, args, capture_output=True, text=True, timeout=timeout,
        env=full_env, creationflags=_NO_WINDOW,
    )


async def powershell(script: str, timeout: float = 15, **args: str) -> subprocess.CompletedProcess:
    """Run a PowerShell script. Values are passed as $env:ARG_<NAME>, never pasted into the
    script, so a name like "x'; Remove-Item ..." can't inject commands."""
    env = {f"ARG_{k.upper()}": str(v) for k, v in args.items()}
    return await run(["powershell", "-NoProfile", "-NonInteractive", "-Command", script],
                     env=env, timeout=timeout)


def home() -> Path:
    return Path.home()


# Folder names people say -> folders in the user's profile.
KNOWN_FOLDERS = ("desktop", "documents", "downloads", "pictures", "music", "videos")


def known_folder(name: str) -> Path | None:
    """'downloads', 'my documents', 'Desktop' -> the real folder, preferring OneDrive's copy
    when Windows keeps Desktop/Documents/Pictures there."""
    key = name.strip().lower().removeprefix("my ").strip()
    if key not in KNOWN_FOLDERS:
        return None
    for base in (home() / "OneDrive", home()):
        path = base / key.capitalize()
        if path.is_dir():
            return path
    return None
