"""Hard caps on what Jarvis sends out, whatever the AI or a "yes" says.

Every send already asks first. These caps are the backstop if a web page ever talks the AI into a loop,
or someone keeps saying yes: at most LIMITS[kind] sends of that kind in any hour. Messages to the
owner's own phone (send_to_my_phone...) are not capped. ToolLoopAgent._execute_one asks check() before
a capped tool runs and refund() when it failed, so only real sends count.

Kept in memory: a restart starts the hour again, which is fine for its purpose (stopping a runaway loop).
"""

from __future__ import annotations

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

_sent: dict[str, deque[float]] = {}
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


def reset() -> None:
    with _lock:
        _sent.clear()
