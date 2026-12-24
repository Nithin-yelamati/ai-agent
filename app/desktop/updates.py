"""Updating Jarvis (Jai Surya; master prompt phase 17): "check for updates", then "update Jarvis" after a yes.

Jarvis's folder is a git copy of its project. check() asks GitHub what is new (git fetch: nothing on the laptop
changes) and says how many changes are waiting and what they are. update() takes them only as a fast-forward
(git pull --ff-only): if this copy has changes of its own, or isn't on a branch that follows GitHub, it changes
nothing and says why. Then it installs what the new version needs and asks for a restart of Jarvis.
A folder that isn't a git copy (copied by hand) can't be updated here: get the new folder and run the installer.
"""

from __future__ import annotations

import asyncio
import shutil
import subprocess
import sys
from pathlib import Path

from app.agents.base import Tool, params

ROOT = Path(__file__).resolve().parents[2]
NEW_AT_MOST = 8


def _git(*args: str, run=subprocess.run, timeout: float = 60) -> subprocess.CompletedProcess:
    exe = shutil.which("git")
    if exe is None:
        raise FileNotFoundError("git")
    return run([exe, "-C", str(ROOT), *args], capture_output=True, text=True, timeout=timeout,  # noqa: S603
               creationflags=getattr(subprocess, "CREATE_NO_WINDOW", 0))


def check(run=subprocess.run) -> dict:
    if not (ROOT / ".git").exists():
        return {"error": "This Jarvis folder isn't a git copy, so I can't update it here: get the new folder and "
                         "run install_jarvis.bat."}
    try:
        branch = _git("rev-parse", "--abbrev-ref", "HEAD", run=run).stdout.strip()
        upstream = _git("rev-parse", "--abbrev-ref", "--symbolic-full-name", "@{u}", run=run)
        if upstream.returncode != 0:
            return {"error": f"This copy is on {branch!r}, which doesn't follow a branch on GitHub, so there's "
                             "nothing to compare with.", "branch": branch}
        fetched = _git("fetch", "--quiet", run=run, timeout=90)
        if fetched.returncode != 0:
            return {"error": "I couldn't reach GitHub (no internet?)."}
        counts = _git("rev-list", "--left-right", "--count", "HEAD...@{u}", run=run).stdout.split()
        ahead, behind = (int(counts[0]), int(counts[1])) if len(counts) == 2 else (0, 0)
        new = _git("log", "--format=%s", f"-{NEW_AT_MOST}", "HEAD..@{u}", run=run).stdout.splitlines() if behind else []
    except (FileNotFoundError, subprocess.SubprocessError, OSError):
        return {"error": "git isn't installed, so I can't check for updates."}
    out = {"branch": branch, "follows": upstream.stdout.strip(), "new_changes": behind, "own_changes": ahead,
           "whats_new": [line[:120] for line in new]}
    out["say"] = (f"{behind} update{'s' * (behind != 1)} waiting." if behind else "Jarvis is up to date.")
    if ahead:
        out["say"] += f" This copy also has {ahead} change{'s' * (ahead != 1)} of its own."
    return out


def update(run=subprocess.run, python: str = sys.executable, popen=subprocess.Popen) -> dict:
    found = check(run)
    if "error" in found:
        return found
    if not found["new_changes"]:
        return {"say": "Jarvis is already up to date.", "updated": False}
    status = _git("status", "--porcelain", "--untracked-files=no", run=run).stdout.strip()
    if found["own_changes"] or status:
        return {"error": "This copy has changes of its own, so I didn't update it (that could mix them up). "
                         "Ask the person who changed it, or update with git yourself.", "own_changes": True}
    pulled = _git("pull", "--ff-only", "--quiet", run=run, timeout=180)
    if pulled.returncode != 0:
        return {"error": "The update didn't go through: " + (pulled.stderr or pulled.stdout).strip()[:200]}
    req = ROOT / "requirements-desktop.txt"
    if req.exists():  # what the new version needs, in the background: it can take a few minutes
        popen([python, "-m", "pip", "install", "--disable-pip-version-check", "-q", "-r", str(req)],  # noqa: S603
              stdout=subprocess.DEVNULL, stderr=subprocess.DEVNULL,
              creationflags=getattr(subprocess, "CREATE_NO_WINDOW", 0))
    return {"updated": True, "changes": found["new_changes"], "whats_new": found["whats_new"],
            "say": f"Updated with {found['new_changes']} change{'s' * (found['new_changes'] != 1)}. In a minute or "
                   "two, restart Jarvis to use them: tray icon, Quit Jarvis, then start it from the Start menu."}


async def check_for_updates() -> dict:
    return await asyncio.to_thread(check)


async def update_jarvis() -> dict:
    return await asyncio.to_thread(update)


def get_tools() -> list[Tool]:
    return [
        Tool("check_for_updates", "Is there a newer Jarvis? What's new ('check for updates', 'any updates for "
             "you'). Only looks; changes nothing.", params(), check_for_updates, timeout=120),
        Tool("update_jarvis", "Take the newer Jarvis that check_for_updates found ('update yourself', 'install the "
             "update'). Refuses when this copy has changes of its own. Jarvis then needs a restart.",
             params(), update_jarvis, timeout=120, confirm="Update Jarvis now? It needs a restart afterwards."),
    ]
