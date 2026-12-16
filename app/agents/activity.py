"""What the assistant did, kept on this laptop (Jai Surya): an audit trail the owner can ask about.

Every tool call is one line in <data dir>/activity.jsonl: when, which agent and tool, a short summary
of its arguments (secrets hidden, card / Aadhaar numbers masked, long text cut) and whether it worked.
"What did you do today?" reads it back (recent_activity). Only the newest MAX_LINES are kept.
"""

from __future__ import annotations

import json
import logging
import threading
from datetime import datetime, timedelta
from typing import Any

log = logging.getLogger(__name__)

MAX_LINES = 2000
ARG_CHARS = 60
_lock = threading.Lock()

# Reading and looking around: not "something I did" when the owner asks what happened.
READ_ONLY_PREFIXES = ("read_", "list_", "get_", "find_", "recent_", "search_", "web_look", "youtube_choices",
                      "download_status", "radio_status", "battery_status", "disk_space", "system_usage", "recall",
                      "self_check", "suggest_routines")
INTERNAL = {"find_tool", "run_tool", "recent_activity"}


def _path():
    from app.tools._shell import data_dir

    return data_dir() / "activity.jsonl"


def _short(value: Any) -> str:
    from app.agents.privacy import mask_text
    from app.desktop.redact import redact

    text = value if isinstance(value, str) else json.dumps(value, ensure_ascii=False, default=str)
    text = redact(mask_text(" ".join(text.split())))
    return text if len(text) <= ARG_CHARS else text[:ARG_CHARS - 1] + "…"


def record(agent: str, tool: str, args: dict, result: Any, now: datetime | None = None) -> None:
    """Add one line. Never raises: the activity log must not break a tool call."""
    if tool in INTERNAL:
        return
    try:
        ok = not (isinstance(result, dict) and "error" in result)
        line = {"when": (now or datetime.now()).isoformat(timespec="seconds"), "agent": agent, "tool": tool,
                "args": {k: _short(v) for k, v in (args or {}).items()}, "ok": ok}
        if not ok:
            line["error"] = _short(result.get("error"))
        path = _path()
        with _lock:
            from app.tools import sealed

            with path.open("a", encoding="utf-8") as f:  # one sealed line per entry: appends stay cheap
                f.write(sealed.seal(json.dumps(line, ensure_ascii=False)) + "\n")
            _trim(path)
    except Exception:
        log.debug("couldn't write the activity log", exc_info=True)


def _trim(path) -> None:
    if path.stat().st_size < MAX_LINES * 100:  # cheap check before reading the file (lines are 100+ bytes)
        return
    lines = path.read_text(encoding="utf-8").splitlines()
    if len(lines) > MAX_LINES:
        path.write_text("\n".join(lines[-MAX_LINES:]) + "\n", encoding="utf-8")


def entries(since: datetime) -> list[dict]:
    try:
        lines = _path().read_text(encoding="utf-8").splitlines()
    except OSError:
        return []
    from app.tools import sealed

    out = []
    for raw in lines:
        try:
            item = json.loads(sealed.unseal(raw))
        except ValueError:  # damaged, or sealed by another Windows account
            continue
        if item.get("when", "") >= since.isoformat(timespec="seconds"):
            out.append(item)
    return out


def is_action(tool: str) -> bool:
    return not tool.startswith(READ_ONLY_PREFIXES)


async def recent_activity(hours: float = 24, include_reading: bool = False) -> dict:
    """What the assistant did lately, newest first: actions only unless include_reading."""
    hours = min(max(float(hours or 24), 0.1), 24 * 30)
    items = entries(datetime.now() - timedelta(hours=hours))
    done = [i for i in items if include_reading or is_action(i.get("tool", ""))]
    if not done:
        return {"activity": [], "note": f"I didn't do anything in the last {hours:g} hours."}
    out = []
    for i in reversed(done[-MAX_SHOWN:]):
        item = {"when": i["when"].replace("T", " ")[:16], "tool": i["tool"], "worked": i.get("ok", True)}
        if i.get("args"):
            item["details"] = i["args"]
        if not i.get("ok", True):
            item["problem"] = i.get("error", "")
        out.append(item)
    return {"activity": out, "total": len(done), "shown": len(out)}


MAX_SHOWN = 15

# ---- "what could you do for me on your own?": habits worth a routine -----------------------------------------

# Things worth doing on a schedule, and how to say them. Volume, sends, deletes... are never suggested.
HABITS = {
    "open_app": lambda a: f"open {a.get('name', 'an app')}",
    "open_website": lambda a: f"open {a.get('site', 'a website')}",
    "open_browser_profile": lambda a: f"open {a.get('browser', 'the browser')} ({a.get('profile', '')})",
    "play_youtube": lambda a: f"play {a.get('query', 'something')} on YouTube",
    "set_alarm": lambda a: f"set an alarm for {a.get('time', a.get('when', 'the same time'))}",
    "get_weather": lambda a: "check the weather",
    "get_news": lambda a: "read the news",
    "morning_briefing": lambda a: "give the morning briefing",
    "list_events": lambda a: "read today's calendar",
    "list_emails": lambda a: "check the email",
}
HABIT_DAYS = 3  # on at least this many different days, at about the same hour


def _clock(hour: int) -> str:
    return f"{hour % 12 or 12} {'AM' if hour < 12 else 'PM'}"


async def suggest_routines(days: float = 14) -> dict:
    """What the owner has had Jarvis do at about the same time on several days: routine candidates."""
    days = min(max(float(days or 14), 3), 60)
    since = datetime.now() - timedelta(days=days)
    seen: dict[tuple[str, str], list[datetime]] = {}
    for item in entries(since):
        say = HABITS.get(item.get("tool", ""))
        if say is None or not item.get("ok", True):
            continue
        try:
            when = datetime.fromisoformat(item["when"])
        except (KeyError, ValueError):
            continue
        what = say(item.get("args") or {})
        seen.setdefault((what.lower(), what), []).append(when)
    found = []
    for (_key, what), times in seen.items():
        best_hour, best_days, best_exact = None, set(), -1
        for hour in range(24):  # the hour (+/- 1) that most different days fall in; ties: the hour itself
            near = {t.date() for t in times if abs(t.hour - hour) <= 1 or abs(t.hour - hour) == 23}
            exact = sum(t.hour == hour for t in times)
            if (len(near), exact) > (len(best_days), best_exact):
                best_hour, best_days, best_exact = hour, near, exact
        if len(best_days) >= HABIT_DAYS:
            weekdays = all(d.weekday() < 5 for d in best_days)
            found.append({"what": what, "usually": f"around {_clock(best_hour)}", "days": len(best_days),
                          "out_of_days": int(days), "only_weekdays": weekdays})
    found.sort(key=lambda f: -f["days"])
    if not found:
        return {"suggestions": [], "note": f"Nothing done at the same time on {HABIT_DAYS}+ days in the last "
                                           f"{days:g} days yet."}
    return {"suggestions": found[:5],
            "note": "Offer each as a routine (create_routine) and make it only if the owner says yes."}


def get_tools() -> list:
    from app.agents.base import Tool, params

    return [Tool("recent_activity",
                 "What the assistant itself did lately, from its own log on this laptop: 'what did you do today?', "
                 "'did you send that message?', 'what happened while I was away?'. Actions only, unless "
                 "include_reading.",
                 params([], hours={"type": "number", "description": "how far back, default 24"},
                        include_reading={"type": "boolean"}),
                 recent_activity),
            Tool("suggest_routines",
                 "Habits worth automating, from the assistant's own log: things the owner had it do at about the "
                 "same time on several days ('what could you do for me automatically?', 'any routines you'd "
                 "suggest?'). Read-only; offer each with create_routine only if the owner agrees.",
                 params([], days={"type": "number", "description": "how far back, default 14"}),
                 suggest_routines)]
