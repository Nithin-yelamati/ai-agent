"""What Jarvis is doing right now, for the screen (Jai Surya, 28 Dec).

"It said it would, but nothing happened" often meant it was still working: the widget hid itself 3 s after the
spoken "On it", while the request went on in the background for another 10-20 s. Now the agents tell the screen
as they go, and the widget (app/desktop/widget.py) shows it until the work is really done:

    step    "Finding lofi music on YouTube."   each step as it starts (in English, also for Telugu and Hindi)
    busy    "1"                                how many requests are still running in the background ("0": none)

Listeners are called on the agents' thread; they must be quick and thread-safe (the widget only queues them).
"""

from __future__ import annotations

import logging
from collections.abc import Callable

log = logging.getLogger(__name__)

Listener = Callable[[str, str], None]
LISTENERS: list[Listener] = []


def listen(listener: Listener) -> Callable[[], None]:
    """Hear every step and busy count from now on. Returns a function that stops it."""
    LISTENERS.append(listener)

    def stop() -> None:
        if listener in LISTENERS:
            LISTENERS.remove(listener)

    return stop


def emit(kind: str, text: str = "") -> None:
    for listener in list(LISTENERS):
        try:
            listener(kind, text)
        except Exception:  # the screen must never break the work
            log.debug("a progress listener failed", exc_info=True)
