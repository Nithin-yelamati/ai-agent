"""What went wrong today (Jai Surya): reads jarvis.log and lists the requests that failed, were slow, got no
answer or had to be said again, plus the errors behind them. Every fix so far started from a pasted log; this
finds the same things without anyone reading the log by hand.

    python -m app.desktop.day_report              # today
    python -m app.desktop.day_report 2026-12-18   # another day

By voice: "what went wrong today" (a short summary is said; the full report is saved next to the log).
"""

from __future__ import annotations

import re
import sys
from collections import Counter
from dataclasses import dataclass, field
from datetime import date, datetime
from itertools import pairwise
from pathlib import Path

SLOW_SECONDS = 5.0  # from the request to the first real answer (not "One moment.")
SAID_AGAIN_SECONDS = 120.0  # the same request again within this: the first try didn't do it

_LINE = re.compile(r"^(\d{4}-\d{2}-\d{2} \d{2}:\d{2}:\d{2}),(\d{3}) (\w+) ([\w.]+): (.*)$")
# A reply that says it didn't do what was asked (or couldn't understand it).
_PROBLEM = re.compile(
    r"\b(?:sorry|couldn'?t|could not|can'?t|cannot|didn'?t|did not|not able|unable|failed|try again|"
    r"too many requests|free limit|don'?t know|not sure what|went wrong|isn'?t working|no (?:such|file|folder))\b"
    r"|క్షమించ|కాలేదు|లేదు\.|प्रयास|नहीं हो|माफ़", re.IGNORECASE)

# The old "working" line (before 18 Dec), logged a sentence a line: not an answer either.
_OLD_WORKING = re.compile(r"^(?:on it|okay, that too)\b[^.]*\.?$|^i'?ll tell you when it'?s done\.?$|"
                          r"^సరే,? (?:sir|సర్),? (?:చేస్తున్నాను|అది కూడా చేస్తాను)\.?$|^అయ్యాక చెబుతాను\.?$|"
                          r"^ठीक है,? (?:sir|सर),? (?:कर रहा हूँ|वह भी करता हूँ)\.?$|बता दूँगा\.?$", re.IGNORECASE)


@dataclass
class Turn:
    at: datetime
    said: str
    replies: list[str] = field(default_factory=list)
    first_answer: float | None = None  # seconds to the first real answer

    @property
    def reply(self) -> str:
        return " ".join(self.replies)

    @property
    def failed(self) -> bool:
        return bool(_PROBLEM.search(self.reply))


@dataclass
class Day:
    day: date
    turns: list[Turn]
    errors: Counter
    gemini_limits: int
    restarts: int

    @property
    def failed(self) -> list[Turn]:
        return [t for t in self.turns if t.replies and t.failed]

    @property
    def unanswered(self) -> list[Turn]:
        return [t for t in self.turns if not t.replies]

    @property
    def slow(self) -> list[Turn]:
        return sorted((t for t in self.turns if (t.first_answer or 0) > SLOW_SECONDS),
                      key=lambda t: -(t.first_answer or 0))

    @property
    def said_again(self) -> list[Turn]:
        """The first of each pair: said, then said again soon after (it didn't do it, or wasn't heard right)."""
        out = []
        for a, b in pairwise(self.turns):
            if _norm(a.said) and _norm(a.said) == _norm(b.said) and (b.at - a.at).total_seconds() < SAID_AGAIN_SECONDS:
                out.append(a)
        return out


def _norm(text: str) -> str:
    return re.sub(r"\s+", " ", re.sub(r"[.,!?;:'\"।|()-]+", " ", text.lower())).strip()  # keeps Telugu vowel signs


def _working_lines() -> set[str]:
    try:
        from app.agents.coordinator import ADDED, WORKING_LINES

        return {line for lines in WORKING_LINES.values() for line in lines} | set(ADDED.values())
    except Exception:
        return {"One moment.", "Working on it.", "Give me a second.", "Just a moment.", "On it."}


def log_files() -> list[Path]:
    from app.desktop.background import log_path

    log = log_path()
    return [p for p in (log.with_name(log.name + ".2"), log.with_name(log.name + ".1"), log) if p.exists()]


def read_day(day: date, files: list[Path] | None = None) -> Day:
    working = _working_lines()
    prefix = day.isoformat()
    turns: list[Turn] = []
    errors: Counter = Counter()
    limits = restarts = 0
    current: Turn | None = None
    for path in log_files() if files is None else files:
        with open(path, encoding="utf-8", errors="replace") as f:
            for line in f:
                if not line.startswith(prefix):
                    continue
                m = _LINE.match(line.rstrip("\n"))
                if not m:
                    continue
                stamp, ms, level, logger, text = m.groups()
                at = datetime.strptime(stamp, "%Y-%m-%d %H:%M:%S").replace(microsecond=int(ms) * 1000)
                if logger == "jarvis":
                    if text.startswith("You: "):
                        current = Turn(at, text[5:].strip())
                        turns.append(current)
                    elif text.startswith("Assistant: ") and current is not None:
                        reply = text[11:].strip()
                        current.replies.append(reply)
                        if current.first_answer is None and reply not in working and not _OLD_WORKING.search(reply):
                            current.first_answer = (at - current.at).total_seconds()
                    elif text.startswith("Loading wake word model"):
                        restarts += 1
                        current = None
                    continue
                if level == "ERROR":
                    errors[f"{logger}: {text[:90]}"] += 1
                if logger == "app.agents.gemini" and ("limit" in text or "429" in text):
                    limits += 1
    return Day(day, turns, errors, limits, restarts)


def _q(turn: Turn, width: int = 60) -> str:
    said = turn.said if len(turn.said) <= width else turn.said[: width - 1] + "…"
    return f"'{said}'"


def report(d: Day) -> str:
    """The full report, as text."""
    lines = [f"Jarvis on {d.day:%A %d %B %Y}",
             f"{len(d.turns)} requests, {len(d.failed)} went wrong, {len(d.slow)} slow (over {SLOW_SECONDS:.0f} s), "
             f"{len(d.unanswered)} got no answer, {len(d.said_again)} had to be said again."]
    if d.restarts:
        lines.append(f"Jarvis started {d.restarts} time{'s' * (d.restarts != 1)}.")
    if d.gemini_limits:
        lines.append(f"Gemini's free limit was hit {d.gemini_limits} time{'s' * (d.gemini_limits != 1)}.")

    def section(title: str, turns: list[Turn], show) -> None:
        if turns:
            lines.extend(["", f"{title} ({len(turns)})"])
            lines.extend(f"  {t.at:%H:%M:%S}  {_q(t)}  ->  {show(t)}" for t in turns)

    section("Went wrong", d.failed, lambda t: t.reply[:120])
    section("Slow", d.slow, lambda t: f"{t.first_answer:.1f} s: {t.reply[:80]}")
    section("No answer", d.unanswered, lambda t: "(nothing said back)")
    section("Said again", d.said_again, lambda t: t.reply[:100] or "(nothing said back)")
    if d.errors:
        lines.extend(["", f"Errors ({sum(d.errors.values())})"])
        lines.extend(f"  {n:3d} x {what}" for what, n in d.errors.most_common(15))
    most = [(s, n) for s, n in Counter(_norm(t.said) for t in d.failed + d.unanswered if _norm(t.said)).most_common(5)
            if n > 1]
    if most:
        lines.extend(["", "Fix these first (most often wrong)"])
        lines.extend(f"  {n} x '{said}'" for said, n in most)
    return "\n".join(lines) + "\n"


def summary(d: Day) -> str:
    """A few sentences to say aloud."""
    if not d.turns:
        return "You haven't asked me anything today."
    wrong = len(d.failed) + len(d.unanswered)
    parts = [f"Today you asked me {len(d.turns)} thing{'s' * (len(d.turns) != 1)}."]
    if not wrong and not d.slow:
        return parts[0] + " Everything worked, and nothing was slow."
    parts.append(f"{wrong} went wrong." if wrong else "Nothing went wrong.")
    if d.gemini_limits:
        parts.append("Most of that was the online AI's free limit." if wrong and d.gemini_limits >= wrong / 2
                     else "The online AI hit its free limit too.")
    elif wrong:
        worst = (d.failed + d.unanswered)[-1]
        parts.append(f"The last one was {_q(worst, 40)}.")
    if d.slow:
        parts.append(f"{len(d.slow)} {'was' if len(d.slow) == 1 else 'were'} slow, the slowest {_q(d.slow[0], 40)} "
                     f"at {d.slow[0].first_answer:.0f} seconds.")
    return " ".join(parts)


def save(d: Day) -> Path:
    from app.desktop.background import data_dir

    folder = data_dir() / "reports"
    folder.mkdir(exist_ok=True)
    path = folder / f"{d.day.isoformat()}.txt"
    path.write_text(report(d), encoding="utf-8")
    return path


def main(argv: list[str]) -> None:  # pragma: no cover
    day = date.fromisoformat(argv[0]) if argv else date.today()
    d = read_day(day)
    if hasattr(sys.stdout, "reconfigure"):
        sys.stdout.reconfigure(encoding="utf-8")
    print(report(d))
    print(f"Saved to {save(d)}")


if __name__ == "__main__":  # pragma: no cover
    main(sys.argv[1:])
