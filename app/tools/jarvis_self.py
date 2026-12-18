"""Jarvis about itself (Jai Surya): open its log, stop listening for a while, quit.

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


def get_tools() -> list[Tool]:
    return [
        Tool("open_jarvis_log", "Open Jarvis's own log file ('open your log', 'show me the Jarvis log').",
             params(), open_jarvis_log),
        Tool("stop_listening",
             "Stop listening for the wake word for some minutes: 'mute yourself', 'stop listening', 'don't listen "
             "for 20 minutes', 'be quiet for a while'. Not the speakers' mute (that's toggle_mute).",
             params(minutes={"type": "integer", "description": "1-120, default 10"}), stop_listening),
        Tool("quit_jarvis", "Close Jarvis completely ('quit Jarvis', 'close yourself'). It can only be started again "
             "from the Start menu or by restarting the laptop.", params(), quit_jarvis,
             confirm="Quit Jarvis? You'll have to start me again from the Start menu."),
    ]
