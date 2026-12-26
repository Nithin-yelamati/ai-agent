"""Jarvis about itself (Jai Surya): open its log, what went wrong today, stop listening for a while, quit.

Asked by voice in any language ("Jarvis మీ లాగ్ ఓపెన్ చేయండి", "mute yourself", "quit Jarvis"), Gemini used to answer
"I can't do that" (18 Dec log): these are the tools for it.
"""

from __future__ import annotations

import asyncio

from app.agents.base import Tool, params

QUIT_HOOK: dict = {"quit": None}  # Jarvis mode sets it to the tray's Quit


async def open_jarvis_log() -> dict:
    from app.desktop.background import _open_file, log_path

    path = log_path()
    if not path.exists():
        return {"error": "There's no log yet."}
    await asyncio.to_thread(_open_file, path)
    return {"opened": str(path)}


async def what_went_wrong(day: str = "", show: bool = False) -> dict:
    """Today's (or another day's) requests that failed, were slow or got no answer, from the log. The full report
    is saved in the reports folder next to the log; `show` opens it."""
    from datetime import date, timedelta

    from app.desktop import day_report
    from app.desktop.background import _open_file

    said = (day or "today").strip().lower()
    try:
        when = (date.today() - timedelta(days=1) if said == "yesterday"
                else date.today() if said in {"today", "now"} else date.fromisoformat(said))
    except ValueError:
        return {"error": "Which day? Say today, yesterday, or a date like 2026-12-18."}
    d = await asyncio.to_thread(day_report.read_day, when)
    path = await asyncio.to_thread(day_report.save, d)
    if show:
        await asyncio.to_thread(_open_file, path)
    return {"summary": day_report.summary(d) if when == date.today() else
            day_report.summary(d).replace("Today you", f"On {when:%d %B} you"),
            "requests": len(d.turns), "went_wrong": len(d.failed) + len(d.unanswered), "slow": len(d.slow),
            "report": str(path), "opened": show}


async def stop_listening(minutes: int = 10) -> dict:
    """Not listening for the wake word for `minutes` (the tray's Unmute ends it sooner)."""
    from app.desktop import offline

    minutes = min(max(int(minutes or offline.PAUSE_DEFAULT), 1), offline.PAUSE_MAX)
    offline._pause["minutes"] = minutes
    return {"not_listening_for_minutes": minutes}


async def quit_jarvis() -> dict:
    quit_now = QUIT_HOOK["quit"]
    if quit_now is None:
        return {"error": "Here I can only be closed from the tray icon (Quit Jarvis)."}
    asyncio.get_running_loop().call_later(3, quit_now)  # after saying goodbye
    return {"quitting": True}


RESTART_HOOK: dict = {"start": None}  # Jarvis mode sets it: starts a new copy that waits for this one to close


def start_again() -> None:
    """A new Jarvis, started on its own, that waits until this one has closed (app/desktop/__main__.py)."""
    import subprocess
    import sys
    from pathlib import Path

    flags = getattr(subprocess, "DETACHED_PROCESS", 0) | getattr(subprocess, "CREATE_NEW_PROCESS_GROUP", 0)
    again = [a for a in sys.argv[1:] if a != "--after-restart"]
    subprocess.Popen([sys.executable, "-m", "app.desktop", *again, "--after-restart"],
                     cwd=str(Path(__file__).resolve().parents[2]), creationflags=flags, close_fds=True,
                     stdin=subprocess.DEVNULL, stdout=subprocess.DEVNULL, stderr=subprocess.DEVNULL)


async def restart_jarvis() -> dict:
    """24 Dec: "Restart Jarvis" while "Restart the laptop?" waited was taken for half-heard words, the laptop
    question came again, and the next "yes" restarted the laptop. Now Jarvis restarts itself."""
    quit_now, start = QUIT_HOOK["quit"], RESTART_HOOK["start"]
    if quit_now is None or start is None:
        return {"error": "Here I can't restart myself: close me from the tray icon and start me again."}
    try:
        await asyncio.to_thread(start)
    except OSError as exc:
        return {"error": f"I couldn't start a new copy of myself ({exc})."}
    asyncio.get_running_loop().call_later(3, quit_now)  # after saying so
    return {"restarting": True}


def get_tools() -> list[Tool]:
    from app.agents import ai_usage
    from app.desktop import panel
    from app.voice.free_voice import choose_voice

    return [
        Tool("choose_voice", "Jarvis's own voice: the fast one made on the laptop (starts at once) or the normal one from the "  # noqa: E501
             "internet ('use the fast voice', 'speak in your normal voice').",
             params(["fast"], fast={"type": "boolean"}), choose_voice),
        Tool("open_jarvis_log", "Open Jarvis's own log file ('open your log', 'show me the Jarvis log').",
             params(), open_jarvis_log),
        Tool("what_went_wrong",
             "Jarvis's own day from its log: how many requests, which failed, were slow or got no answer ('what went "
             "wrong today', 'how did you do yesterday', 'show me today's report'). show=true opens the full report.",
             params(day={"type": "string", "description": "today (default), yesterday, or YYYY-MM-DD"},
                    show={"type": "boolean", "description": "open the full report (only when asked to show it)"}),
             what_went_wrong),
        Tool("open_jarvis_window",
             "Open Jarvis's own window: home, chat, activity, memory and permissions, performance ('open your "
             "window', 'show the Jarvis app', 'open your dashboard').", params(), panel.open_jarvis_window),
        Tool("ai_usage_today",
             "How much AI Jarvis used today (or another day): requests per provider (Gemini, Groq...) and how many are "
             "left of a free daily limit ('how much AI did you use today', 'how many Gemini requests are left').",
             params(day={"type": "string", "description": "today (default), yesterday, or YYYY-MM-DD"}),
             ai_usage.ai_usage_today),
        Tool("stop_listening",
             "Stop listening for the wake word for some minutes: 'mute yourself', 'stop listening', 'don't listen "
             "for 20 minutes', 'be quiet for a while'. Not the speakers' mute (that's toggle_mute).",
             params(minutes={"type": "integer", "description": "1-120, default 10"}), stop_listening),
        Tool("restart_jarvis", "Restart Jarvis itself, not the laptop ('restart Jarvis', 'restart yourself', "
             "'reload yourself'). Back in about 20 seconds.", params(), restart_jarvis),
        Tool("quit_jarvis", "Close Jarvis completely ('quit Jarvis', 'close yourself'). It can only be started again "
             "from the Start menu or by restarting the laptop.", params(), quit_jarvis,
             confirm="Quit Jarvis? You'll have to start me again from the Start menu."),
    ]
