"""Call delay meter (Nithin): how long the other person waits for Jarvis to answer.

Each assistant turn on a call can carry `delay`: seconds from the end of the caller's words to the
first sound of Jarvis's reply. The realtime path measures from the speech-to-text "they finished"
signal; Gemini Live from its last transcription of their words (it arrives a little after they stop,
so live numbers are slightly flattering). The call report on Telegram gets one line, and

    python -m app.voice.latency          # the last 20 calls, slowest first

compares modes on real calls, to check what CALL_ENGINE=live really buys.
"""

from __future__ import annotations

import time
from collections.abc import Callable, Iterable
from statistics import median

from app.contracts import Turn


class ReplyClock:
    """heard() when the caller finishes, first_sound() when Jarvis's first audio goes out."""

    def __init__(self, now: Callable[[], float] = time.monotonic) -> None:
        self._now = now
        self._heard_at: float | None = None

    def heard(self) -> None:
        self._heard_at = self._now()  # the latest words count: they may say more before Jarvis answers

    def first_sound(self) -> float | None:
        """Seconds since heard(), once per reply; None for a reply nobody asked for (the opening)."""
        if self._heard_at is None:
            return None
        delay, self._heard_at = self._now() - self._heard_at, None
        return round(max(delay, 0.0), 2)

    def reset(self) -> None:
        self._heard_at = None


def summarize(turns: Iterable[Turn]) -> dict | None:
    """{"replies", "median", "slowest"} over the assistant turns that were measured."""
    delays = sorted(t.delay for t in turns if t.role == "assistant" and t.delay is not None)
    if not delays:
        return None
    return {"replies": len(delays), "median": round(median(delays), 2), "slowest": delays[-1]}


def report_line(summary: dict | None, mode: str = "") -> str:
    """One line for the Telegram call report, e.g. "⏱ Replies took about 1.2 s (slowest 2.0 s, live)"."""
    if not summary:
        return ""
    extra = f", {mode}" if mode else ""
    if summary["replies"] == 1:
        return f"⏱ The reply took {summary['median']:.1f} s{extra}"
    return f"⏱ Replies took about {summary['median']:.1f} s (slowest {summary['slowest']:.1f} s{extra})"
