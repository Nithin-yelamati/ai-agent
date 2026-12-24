"""Hard caps on what Jarvis sends out, whatever the AI or a "yes" says.

Every send already asks first. These caps are the backstop if a web page ever talks the AI into a loop,
or someone keeps saying yes: at most LIMITS[kind] sends of that kind in any hour. Messages to the
owner's own phone (send_to_my_phone...) are not capped. ToolLoopAgent._execute_one asks check() before
a capped tool runs and refund() when it failed, so only real sends count.

Kept in memory: a restart starts the hour again, which is fine for its purpose (stopping a runaway loop).

The same message twice: exactly the same words to the same person within DUPLICATE_WITHIN seconds is not sent again
the first time (duplicate()): after "I can't see the message in the chat", a second "send" would have sent it twice.
Jarvis says so; if the owner asks again, it goes.
"""

from __future__ import annotations

import json
import threading
import time
from collections import deque

# Tool -> what kind of send it is.
KINDS = {
    "send_sms": "messages", "send_whatsapp": "messages", "send_whatsapp_to": "messages",
    "send_whatsapp_file": "messages",
    "send_email": "messages", "reply_email": "messages", "send_written_email": "messages",
    "send_now": "messages",
    "place_call": "calls",
}
LIMITS = {"messages": 20, "calls": 6}
WINDOW = 3600.0
DUPLICATE_WITHIN = 120.0

_sent: dict[str, deque[float]] = {}
_same: dict[str, float] = {}  # this message to this person -> when it was sent
_refused: dict[str, float] = {}  # -> when sending it twice was refused (asked again: it goes)
_last_key: dict[str, str] = {}  # tool -> the message it sent last (taken back when the send failed)
_lock = threading.Lock()


def _recent(kind: str, now: float) -> deque[float]:
    times = _sent.setdefault(kind, deque())
    while times and now - times[0] >= WINDOW:
        times.popleft()
    return times


def check(tool: str) -> dict | None:
    """None, and the send is counted; or an error when this hour's limit is reached."""
    kind = KINDS.get(tool)
    if kind is None:
        return None
    now = time.monotonic()
    with _lock:
        times = _recent(kind, now)
        if len(times) >= LIMITS[kind]:
            minutes = max(1, round((WINDOW - (now - times[0])) / 60))
            return {"error": f"I've already sent {LIMITS[kind]} {kind} in the last hour, which is my limit, "
                             f"so I stopped. Tell the owner; I can send more in about {minutes} minutes.",
                    "limit_reached": kind}
        times.append(now)
    return None


def at_limit() -> list[str]:
    """The kinds ("messages", "calls") that can't be sent again this hour."""
    now = time.monotonic()
    with _lock:
        return [kind for kind, limit in LIMITS.items() if len(_recent(kind, now)) >= limit]


def refund(tool: str) -> None:
    """The send failed or was refused: it doesn't count."""
    kind = KINDS.get(tool)
    if kind is None:
        return
    with _lock:
        if _sent.get(kind):
            _sent[kind].pop()
        _same.pop(_last_key.pop(tool, ""), None)


def _key(tool: str, args: dict) -> str | None:
    if KINDS.get(tool) != "messages":
        return None
    said = sorted((k, " ".join(str(v).lower().split())) for k, v in (args or {}).items() if v not in (None, "", []))
    return tool + json.dumps(said, ensure_ascii=False)


def duplicate(tool: str, args: dict) -> dict | None:
    """None, and this message is remembered; or an error: exactly this was just sent (the first time it's asked)."""
    key = _key(tool, args)
    if key is None:
        return None
    now = time.monotonic()
    with _lock:
        for book in (_same, _refused):
            for old in [k for k, at in book.items() if now - at >= DUPLICATE_WITHIN]:
                del book[old]
        if key in _same and key not in _refused:
            _refused[key] = now
            seconds = max(1, round(now - _same[key]))
            return {"error": f"I already sent exactly this {seconds} seconds ago, so I didn't send it twice. If it "
                             "should go again, the owner can say 'send it again'.", "duplicate": True}
        _refused.pop(key, None)
        _same[key] = now
        _last_key[tool] = key
    return None


def forget_last(tool: str) -> None:
    """The send was stopped before it went (the hourly limit): it isn't 'just sent'."""
    with _lock:
        _same.pop(_last_key.pop(tool, ""), None)


def reset() -> None:
    with _lock:
        _sent.clear()
        _same.clear()
        _refused.clear()
        _last_key.clear()
