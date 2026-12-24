"""How fast and how right Jarvis is, from its own log and its test sentences (Jai Surya).

    python -m app.desktop.benchmark                  # numbers only: nothing is run, nothing leaves the laptop
    python -m app.desktop.benchmark --since 2026-12-20
    python -m app.desktop.benchmark --examples 10    # also the slowest requests and the ones the AI had to do
    python -m app.desktop.benchmark --json           # for comparing two versions

Read-only. It reads jarvis.log (and its two older copies) and replays the words people said through the laptop's
own rules, the same steps a request takes before the AI (false starts removed, misheard words put right), without
doing anything. "Median" is the typical time, "p95" the time only the slowest 5 in 100 took longer than.

Measured:
- first answer: from the end of the words to Jarvis's first real answer, with and without an AI call
- voice: from the answer to the first sound; hearing: from the last word to "the request is complete"
- how many requests the laptop's rules handle by themselves now (the rest need the AI), and how long choosing takes
- failures: replies that say it didn't work, requests with no reply, the same words said again soon after
- the wake word: accepted, and near misses turned down by the second check
- AI calls per request and which model answered first
"""

from __future__ import annotations

import argparse
import itertools
import json
import re
import statistics
import sys
import time
from collections import Counter
from dataclasses import dataclass, field
from datetime import datetime
from pathlib import Path


@dataclass
class Request:
    at: float
    said: str
    first: float | None = None
    replies: list[str] = field(default_factory=list)
    models: list[str] = field(default_factory=list)
    tools: list[tuple[str, float]] = field(default_factory=list)
    voice: float | None = None


def percentile(values: list[float], p: float) -> float | None:
    if not values:
        return None
    xs = sorted(values)
    return xs[min(len(xs) - 1, round(p / 100 * (len(xs) - 1)))]


def spread(values: list[float]) -> dict:
    if not values:
        return {"count": 0, "median": None, "p95": None}
    return {"count": len(values), "median": round(statistics.median(values), 3),
            "p95": round(percentile(values, 95) or 0, 3)}


_RESOURCES = re.compile(r"cpu=([\d.]+)%\s+memory=([\d.]+)MB")


def read_log(files: list[Path], since: str = "") -> tuple[list[Request], dict]:
    from app.desktop import day_report

    working = day_report._working_lines()
    requests: list[Request] = []
    heard: list[float] = []
    woke_to_listening: list[float] = []
    cpu: list[float] = []
    memory: list[float] = []
    woke_at: float | None = None
    wake = Counter()
    current: Request | None = None
    for path in files:
        with open(path, encoding="utf-8", errors="replace") as f:
            for line in f:
                if since and line[:10] < since:
                    continue
                m = day_report._LINE.match(line.rstrip("\n"))
                if not m:
                    continue
                stamp, ms, _level, logger, text = m.groups()
                at = datetime.strptime(stamp, "%Y-%m-%d %H:%M:%S").timestamp() + int(ms) / 1000
                if logger == "app.desktop.wakeword":
                    if "wasn't said" in text:
                        wake["turned_down"] += 1
                    elif "wake word: heard" in text:
                        wake["accepted"] += 1
                        woke_at = at
                    continue
                if logger == "jarvis" and text.startswith("[listening") and woke_at is not None:
                    if at - woke_at < 10:
                        woke_to_listening.append(at - woke_at)
                    woke_at = None
                if text.startswith("resources cpu=") and (found := _RESOURCES.search(text)):
                    cpu.append(float(found.group(1)))
                    memory.append(float(found.group(2)))
                    continue
                if logger == "jarvis" and text.startswith("You: "):
                    current = Request(at, text[5:].strip())
                    requests.append(current)
                    continue
                if logger == "jarvis" and text.startswith("Loading wake word model"):
                    current = None
                    continue
                if text.startswith("timing heard="):
                    heard.append(float(text.split("=")[1].split("s")[0]))
                if current is None:
                    continue
                if logger == "jarvis" and text.startswith("Assistant: "):
                    reply = text[11:].strip()
                    current.replies.append(reply)
                    if current.first is None and reply not in working and not day_report._OLD_WORKING.search(reply):
                        current.first = at - current.at
                elif "llm call agent=" in text:
                    found = re.search(r"model=(\S+)", text)
                    current.models.append(found.group(1) if found else "?")
                elif "tool agent=" in text and (found := re.search(r"tool=(\S+) took=([\d.]+)", text)):
                    current.tools.append((found.group(1), float(found.group(2))))
                elif text.startswith("timing voice=") and current.voice is None and current.first is not None:
                    current.voice = float(text.split("=")[1].rstrip("s"))
    return requests, {"heard": heard, "wake": wake, "woke_to_listening": woke_to_listening, "cpu": cpu,
                      "memory": memory}


ANSWER = "an answer or the wake word"


class Router:
    """Which of the laptop's own steps would take these words, without running anything."""

    def __init__(self) -> None:
        from types import SimpleNamespace

        from app.contracts import CallContext
        from app.desktop.offline import OfflineFallbackBrain
        from app.desktop.offline_brain import INSTANT, enabled
        from app.desktop.offline_commands import understand

        self.understand, self.instant = understand, INSTANT

        async def online() -> bool:
            return True

        self.brain = OfflineFallbackBrain(
            SimpleNamespace(knows=lambda t: enabled() and understand(t)["tool"] in INSTANT), is_online=online)
        self.ctx = CallContext("benchmark", "local", "en-IN", "", "")

    def plain(self, text: str) -> str:
        return self.brain._said_plainly(self.ctx, self.brain._as_meant(text))

    def step(self, text: str) -> str | None:
        """The step that would answer without the AI, or None (the AI's)."""
        from app.agents.coordinator import clear_answer
        from app.desktop import compound, follow_up, laptop_words, whatsapp_local, window_words, workplace
        from app.desktop.offline import _JUST_OK, _ONLY_WAKE, COMMANDS, FAST, clean, media_volume, spoken_fast
        from app.desktop.offline_brain import asks_here

        if clear_answer(text) is not None or _JUST_OK.match(text.strip()) or _ONLY_WAKE.match(text.strip()) \
                or re.fullmatch(r"\W*(?:hey |hi )?(?:jarvis|జార్విస్|जार्विस)\W*", text, re.I):
            return ANSWER  # a yes, no, okay or the wake word: what it means depends on what was asked
        text = self.plain(text)
        t = clean(media_volume(text)[1])
        if asks_here(call := self.understand(text), text):
            return f"asked here: {call['tool']}"
        if follow_up.parse(text) is not None:
            return "follow-up"
        if compound.split(text, self.brain._knows):
            return "several commands"
        if (w := workplace.parse(text, chat=None, typed=False)) is not None:
            return f"in the window: {w.kind}"
        if laptop_words.local(text):
            return "system doctor words"
        if window_words.window_command(text):
            return "window and tab words"
        if any(p.match(t) and h in FAST for p, h in COMMANDS) or spoken_fast(text):
            return "fast rules"
        if (chat := whatsapp_local.parse(text)) and chat.kind == "open":
            return "whatsapp chat"
        if (tool := self.understand(text)["tool"]) in self.instant:
            return f"instant: {tool}"
        return None


def route_all(said: list[str]) -> tuple[dict[str, str | None], list[float]]:
    router, steps, took = Router(), {}, []
    for text in said:
        start = time.perf_counter()
        steps[text] = router.step(text)
        took.append((time.perf_counter() - start) * 1000)
    return steps, took


def measure(files: list[Path], since: str = "") -> tuple[dict, list[Request], dict]:
    from app.desktop import day_report

    requests, extra = read_log(files, since)
    answered = [r for r in requests if r.first is not None]
    failed = [r for r in requests if r.replies and day_report._PROBLEM.search(" ".join(r.replies))]
    again = sum(1 for a, b in itertools.pairwise(requests)
                if day_report._norm(a.said) and day_report._norm(a.said) == day_report._norm(b.said)
                and b.at - a.at < day_report.SAID_AGAIN_SECONDS)
    steps, took = route_all([r.said for r in requests])
    commands = [r for r in requests if steps[r.said] != ANSWER]
    local_now = sum(1 for r in commands if steps[r.said])
    calls = [len(r.models) for r in requests if r.models]
    first_models = Counter(r.models[0].split("/")[0] for r in requests if r.models)
    n = max(1, len(requests))
    report = {
        "requests": len(requests),
        "first_answer_without_ai_s": spread([r.first for r in answered if not r.models]),
        "first_answer_with_ai_s": spread([r.first for r in answered if r.models]),
        "voice_start_s": spread([r.voice for r in answered if r.voice is not None]),
        "hearing_end_s": spread(extra["heard"]),
        "answered_without_ai_then": round(sum(1 for r in answered if not r.models) / max(1, len(answered)), 3),
        "answers_and_wake_words": round((len(requests) - len(commands)) / n, 3),
        "commands_done_by_laptop_rules_now": round(local_now / max(1, len(commands)), 3),
        "choosing_ms": spread(took),
        "failed_replies": round(len(failed) / n, 3),
        "no_reply": round(sum(1 for r in requests if not r.replies) / n, 3),
        "said_again": round(again / n, 3),
        "ai_calls_per_ai_request": spread([float(c) for c in calls]),
        "first_model": dict(first_models.most_common(6)),
        "wake_word": dict(extra["wake"]),
        "wake_to_listening_s": spread(extra["woke_to_listening"]),
        "jarvis_cpu_percent": spread(extra["cpu"]),
        "jarvis_memory_mb": spread(extra["memory"]),
        "steps": dict(Counter((steps[r.said] or "the AI").split(":")[0] for r in requests).most_common()),
    }
    return report, requests, steps


def _fmt(s: dict, unit: str = "s") -> str:
    if not s["count"]:
        return "none"
    return f"median {s['median']:.2f} {unit}, p95 {s['p95']:.2f} {unit} ({s['count']})"


def show(report: dict) -> str:
    from app.desktop import day_report

    lines = [
        f"Requests in the log: {report['requests']}",
        f"First answer, no AI:   {_fmt(report['first_answer_without_ai_s'])}",
        f"First answer, with AI: {_fmt(report['first_answer_with_ai_s'])}",
        f"Voice starts after:    {_fmt(report['voice_start_s'])}",
        f"End of words noticed:  {_fmt(report['hearing_end_s'])}",
        f"Done without AI back then: {report['answered_without_ai_then']:.0%} of the answered requests",
        f"Replayed now: {report['answers_and_wake_words']:.0%} are answers (yes, no, okay) or the wake word; "
        f"the laptop's rules do {report['commands_done_by_laptop_rules_now']:.0%} of the rest without the AI",
        f"Choosing the step:     {_fmt(report['choosing_ms'], 'ms')}",
        f"Replies saying it failed: {report['failed_replies']:.1%}; no reply: {report['no_reply']:.1%}; "
        f"said again within {day_report.SAID_AGAIN_SECONDS / 60:.0f} minutes: {report['said_again']:.1%}",
        f"AI calls per AI request: {_fmt(report['ai_calls_per_ai_request'], 'calls')}",
        f"First model: {report['first_model']}",
        f"Wake word: {report['wake_word']}; from the wake word to listening: {_fmt(report['wake_to_listening_s'])}",
        f"Jarvis's own processor use: {_fmt(report['jarvis_cpu_percent'], '%')}; "
        f"memory: {_fmt(report['jarvis_memory_mb'], 'MB')}",
        f"Steps now: {report['steps']}",
    ]
    return "\n".join(lines)


def main(argv: list[str] | None = None) -> int:
    from app.desktop import day_report

    p = argparse.ArgumentParser(prog="python -m app.desktop.benchmark", description=__doc__.split("\n")[0])
    p.add_argument("--since", default="", help="only days from this one, e.g. 2026-12-20")
    p.add_argument("--log", action="append", type=Path, help="another log file (default: Jarvis's own)")
    p.add_argument("--examples", type=int, default=0, help="show this many slow and AI-handled requests")
    p.add_argument("--json", action="store_true", help="print the numbers as JSON")
    args = p.parse_args(argv)
    files = [f for f in (args.log or day_report.log_files()) if f.exists()]
    if not files:
        print("There's no Jarvis log yet: use Jarvis for a while, then run this again.")
        return 1
    report, requests, steps = measure(files, args.since)
    print(json.dumps(report, indent=1, ensure_ascii=False) if args.json else show(report))
    if args.examples:
        print("\nSlowest first answers:")
        for r in sorted((r for r in requests if r.first is not None), key=lambda r: -(r.first or 0))[:args.examples]:
            print(f"  {r.first:5.1f} s  AI calls {len(r.models)}  {r.said[:70]!r}")
        print("\nStill the AI's (said most):")
        for said, n in Counter(r.said for r in requests if steps[r.said] is None).most_common(args.examples):
            print(f"  {n}x {said[:80]!r}")
    return 0


if __name__ == "__main__":  # pragma: no cover
    sys.exit(main())
