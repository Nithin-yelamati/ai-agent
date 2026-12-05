"""Instant replies: skip the second Gemini call for simple commands.

A command like "open YouTube" normally costs two LLM round-trips: one to pick the tool, one to turn
the tool's result into a sentence ("Opening YouTube."). For the simple tools below the sentence is
predictable, so it is written here from the tool's arguments and result instead (saves 1-4 s).

Each function returns the sentence, or None to let the LLM write the reply as usual (an error, a
note to explain, anything unexpected).
"""

from __future__ import annotations

from collections.abc import Callable
from typing import Any

Reply = Callable[[dict[str, Any], dict[str, Any]], "str | None"]


def _clean(result: dict) -> bool:
    return isinstance(result, dict) and not result.get("error") and not result.get("note")


def _browser(result: dict) -> str:
    b = result.get("browser")
    return f" in {b.title()}" if isinstance(b, str) and b and b != "default" else ""


INSTANT_REPLIES: dict[str, Reply] = {
    "open_app": lambda a, r: f"Opening {r['opened']}." if r.get("opened") else None,
    "close_app": lambda a, r: f"Closed {r['closed']}." if r.get("closed") else None,
    "switch_to_app": lambda a, r: f"Switched to {a.get('name') or 'it'}." if r.get("switched_to") else None,
    "open_website": lambda a, r: f"Opening {a.get('site', 'it')}{_browser(r)}." if r.get("opened") else None,
    "web_search": lambda a, r: f"Searching for {a['query']}{_browser(r)}." if a.get("query") else None,
    "play_youtube": lambda a, r: f"Playing {a['query']} on YouTube{_browser(r)}." if a.get("query") else None,
    "set_volume": lambda a, r: f"Volume set to {r['volume']}." if "volume" in r else None,
    "change_volume": lambda a, r: ("Turned it up." if r.get("changed_by", 0) > 0 else "Turned it down.")
    if "changed_by" in r else None,
    "toggle_mute": lambda a, r: "Done." if r.get("toggled_mute") else None,
    "set_brightness": lambda a, r: f"Brightness set to {r['brightness']}." if "brightness" in r else None,
    "set_reminder": lambda a, r: f"Reminder set for {r['when']}: {a.get('text', '').strip()}."
    if r.get("when") and a.get("text", "").strip() else None,
    "set_alarm": lambda a, r: f"Alarm set for {r['when']}." if r.get("when") else None,
    "open_email": lambda a, r: "Opening that email." if r.get("opened_email") else None,
    "send_to_my_phone": lambda a, r: "Sent to your phone." if r.get("sent_to_phone") else None,
}

# Words that mean the owner asked for more than one thing: then the LLM must plan the rest.
MULTI_STEP = (" and ", " then ", " also ", " after ", " before ", " if ", " when ", " but ")


def single_request(text: str) -> bool:
    t = f" {text.lower()} "
    return not any(w in t for w in MULTI_STEP)


def instant_reply(calls: list[tuple[Any, dict]]) -> str | None:
    """One sentence for these (call, result) pairs, or None if the LLM should reply."""
    parts = []
    for call, result in calls:
        make = INSTANT_REPLIES.get(call.name)
        if make is None or not _clean(result):
            return None
        try:
            sentence = make(call.args or {}, result)
        except (KeyError, TypeError, ValueError):
            return None
        if not sentence:
            return None
        parts.append(sentence)
    return " ".join(parts) if parts else None
