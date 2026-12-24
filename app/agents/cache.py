"""Answers kept for a short while, for information that isn't private (Jai Surya; master prompt phase 2).

    await cached(("weather", "Hyderabad", "today"), 900, lambda: _weather(...))

The weather for the next 15 minutes and the headlines for 10 don't change, so asking again doesn't wait for the
internet. Only for tools whose results are about the world, never the owner (nothing from files, messages, mail,
the screen or memory), kept in memory only (gone when Jarvis restarts), and an answer with an "error" is never kept.
"""

from __future__ import annotations

import time
from collections.abc import Awaitable, Callable, Hashable
from typing import Any

MAX_KEPT = 200
_kept: dict[Hashable, tuple[float, Any]] = {}


async def cached(key: Hashable, seconds: float, make: Callable[[], Awaitable[Any]], clock=time.monotonic) -> Any:
    now = clock()
    hit = _kept.get(key)
    if hit is not None and now < hit[0]:
        return hit[1]
    value = await make()
    if not (isinstance(value, dict) and value.get("error")):
        if len(_kept) >= MAX_KEPT:
            for old in sorted(_kept, key=lambda k: _kept[k][0])[: MAX_KEPT // 4]:
                del _kept[old]
        _kept[key] = (now + seconds, value)
    return value


def clear() -> None:
    _kept.clear()
