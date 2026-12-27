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

    def __init__(self, now: Callable[[], float] | None = None) -> None:
        self._now = now or (lambda: time.monotonic())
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


def by_mode(records: Iterable) -> dict[str, dict]:
    """Median of the per-call medians for each call mode (live / realtime / simple)."""
    groups: dict[str, list[float]] = {}
    for rec in records:
        waited = ((rec.result or {}).get("data") or {}).get("reply_delay")
        if waited:
            groups.setdefault(rec.mode, []).append(waited["median"])
    return {mode: {"calls": len(v), "median": round(median(v), 2)} for mode, v in sorted(groups.items())}


def table(records: Iterable) -> list[str]:
    """One line per measured call, slowest first, then a line per mode."""
    records = list(records)
    rows = []
    for rec in records:
        waited = ((rec.result or {}).get("data") or {}).get("reply_delay")
        if waited:
            rows.append((waited["median"], f"{waited['median']:>5.1f} s  (slowest {waited['slowest']:.1f} s, "
                                           f"{waited['replies']} replies)  {rec.mode:<8} {rec.to_number}  "
                                           f"{str(rec.created_at)[:16]}"))
    if not rows:
        return ["No measured calls yet: make a call (the delay meter came in with the Gemini Live change)."]
    lines = [row for _, row in sorted(rows, reverse=True)]
    lines.append("")
    for mode, stats in by_mode(records).items():
        lines.append(f"{mode}: about {stats['median']:.1f} s per reply over {stats['calls']} call(s)")
    return lines


def main() -> None:  # pragma: no cover - needs Firestore
    import asyncio

    from app.config import get_settings

    settings = get_settings()
    if not settings.use_firestore:
        print("Call history lives in Firestore (USE_FIRESTORE=true). Without it, each call's delay is only "
              "in its Telegram report.")
        return
    from app.db.call_store import FirestoreCallStore
    from app.db.firebase import get_firestore

    store = FirestoreCallStore(get_firestore(settings))
    print("\n".join(table(asyncio.run(store.list_calls("assistant", limit=20)))))


if __name__ == "__main__":  # pragma: no cover
    main()
