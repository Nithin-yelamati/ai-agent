"""While Windows is locked, a voice at the laptop gets only harmless things (Jai Surya).

The owner walks away and locks the laptop. Anyone nearby can still say "hey Jarvis, read my emails"
or "send a WhatsApp to ...". So for requests heard by the laptop's own microphone while the session is
locked, only LOCKED_OK tools run (volume, weather, reminders, locking...); everything else (messages,
emails, files, the screen, the clipboard, notes, calendar, forms, memory, sending) is refused until
the owner unlocks. The owner's own phone call and Telegram chat are verified differently and are not
affected.

The coordinator sets LOCKED for the request (a contextvar, so it follows the request into the
specialists' tools and background work); ToolLoopAgent._execute asks refusal() before every tool.
"""

from __future__ import annotations

import contextvars

LOCKED: contextvars.ContextVar[bool] = contextvars.ContextVar("laptop_locked", default=False)

LOCKED_OK = frozenset({
    "get_weather", "get_news", "get_time", "battery_status",
    "set_volume", "change_volume", "toggle_mute", "set_brightness", "change_brightness", "radio_status",
    "set_reminder", "set_alarm", "snooze_reminder", "lock_screen", "cancel_shutdown",
})
# How requests move between agents (the specialist then checks its own tools).
PASS_THROUGH = frozenset({"confirm_action", "find_tool", "run_tool"})

LOCKED_ERROR = ("The laptop is locked, so I won't do that for a voice at the laptop. Unlock it first "
                "(or ask from your phone).")


def refusal(tool: str) -> dict | None:
    """An error for this tool if the request came from the locked laptop, else None."""
    an_agent = tool.startswith("ask_") and tool.endswith("_agent")  # not ask_ai_website: that opens a browser
    if not LOCKED.get() or tool in LOCKED_OK or tool in PASS_THROUGH or an_agent:
        return None
    return {"error": LOCKED_ERROR, "locked": True}
