"""What went wrong today (app/desktop/day_report.py): read from a made-up log in a temp folder, never the real one."""

from __future__ import annotations

import asyncio
from datetime import date

import pytest

from app.desktop import day_report

LOG = """\
2026-12-17 23:59:00,000 INFO jarvis: You: yesterday's request
2026-12-17 23:59:01,000 INFO jarvis: Assistant: Sorry, that didn't work.
2026-12-18 10:00:00,000 INFO jarvis: Loading wake word model...
2026-12-18 10:00:05,000 INFO jarvis: You: what time is it
2026-12-18 10:00:05,400 INFO jarvis: Assistant: It's 10 AM.
2026-12-18 10:01:00,000 INFO jarvis: You: send hi to Amma
2026-12-18 10:01:01,000 INFO jarvis: Assistant: One moment.
2026-12-18 10:01:02,000 INFO jarvis: Assistant: On it, sir.
2026-12-18 10:01:03,000 INFO jarvis: Assistant: I'll tell you when it's done.
2026-12-18 10:01:20,500 INFO jarvis: Assistant: Sent hi to Amma.
2026-12-18 10:02:00,000 INFO jarvis: You: Decrease the wall.
2026-12-18 10:02:00,100 WARNING app.agents.gemini: Gemini gemini-3.5-flash-lite is at its daily limit; using x
2026-12-18 10:02:01,000 ERROR app.agents.base: coordinator: LLM call failed
2026-12-18 10:02:02,000 INFO jarvis: Assistant: I'm getting too many requests right now.
2026-12-18 10:02:30,000 INFO jarvis: You: Decrease the wall.
2026-12-18 10:02:31,000 INFO jarvis: Assistant: Sorry, I couldn't do that.
2026-12-18 10:03:00,000 INFO jarvis: You: ఈరోజు వీడియో ప్లే చేయండి
2026-12-18 10:03:01,000 INFO jarvis: Assistant: సరే, sir, చేస్తున్నాను.
2026-12-18 10:03:02,000 INFO jarvis: Assistant: అయ్యాక చెబుతాను.
2026-12-18 10:03:09,000 INFO jarvis: Assistant: ప్లే చేశాను, సర్.
2026-12-18 10:04:00,000 INFO jarvis: You: hello?
2026-12-18 10:04:10,000 INFO jarvis: [ready] say 'hey jarvis'
"""


@pytest.fixture
def log(tmp_path, monkeypatch):
    from app.desktop import background

    (tmp_path / "jarvis.log").write_text(LOG, encoding="utf-8")
    monkeypatch.setattr(background, "data_dir", lambda: tmp_path)
    monkeypatch.setattr(background, "log_path", lambda: tmp_path / "jarvis.log")
    opened = []
    monkeypatch.setattr(background, "_open_file", opened.append)
    return tmp_path, opened


def test_the_day_is_read_request_by_request(log):
    d = day_report.read_day(date(2026, 12, 18))
    assert [t.said for t in d.turns] == ["what time is it", "send hi to Amma", "Decrease the wall.",
                                         "Decrease the wall.", "ఈరోజు వీడియో ప్లే చేయండి", "hello?"]
    assert d.restarts == 1 and d.gemini_limits == 1
    assert d.errors == {"app.agents.base: coordinator: LLM call failed": 1}
    # "One moment." and the old "On it, sir. I'll tell you when it's done." aren't answers: 19.5 s, not 1 s
    assert [(t.said, round(t.first_answer, 1)) for t in d.slow] == [("send hi to Amma", 20.5),
                                                                    ("ఈరోజు వీడియో ప్లే చేయండి", 9.0)]
    assert [t.said for t in d.failed] == ["Decrease the wall.", "Decrease the wall."]
    assert [t.said for t in d.unanswered] == ["hello?"]
    assert [t.at.strftime("%H:%M:%S") for t in d.said_again] == ["10:02:00"]


def test_the_report_lists_what_to_fix_first_and_the_summary_is_short(log):
    d = day_report.read_day(date(2026, 12, 18))
    text = day_report.report(d)
    assert "6 requests, 2 went wrong, 2 slow (over 5 s), 1 got no answer, 1 had to be said again." in text
    assert "Fix these first" in text and "2 x 'decrease the wall'" in text
    assert "10:01:00  'send hi to Amma'  ->  20.5 s" in text
    said = day_report.summary(d)
    assert said.startswith("Today you asked me 6 things. 3 went wrong.")
    assert "free limit" in said and "slowest 'send hi to Amma' at 20 seconds" in said
    assert day_report.summary(day_report.Day(date(2026, 12, 18), [], {}, 0, 0)) == \
        "You haven't asked me anything today."


def test_by_voice_it_is_said_saved_and_opened_only_when_asked(log, monkeypatch):
    from app.desktop import offline
    from app.tools import jarvis_self

    folder, opened = log
    out = asyncio.run(jarvis_self.what_went_wrong("2026-12-18"))
    assert out["requests"] == 6 and out["went_wrong"] == 3 and out["slow"] == 2 and not opened
    assert (folder / "reports" / "2026-12-18.txt").read_text(encoding="utf-8").startswith("Jarvis on Friday")
    assert asyncio.run(jarvis_self.what_went_wrong("someday")) == {
        "error": "Which day? Say today, yesterday, or a date like 2026-12-18."}
    # the fast command: no AI (it works when the AI is what went wrong)
    handler = next(h for p, h in offline.COMMANDS if p.match("show me today's report"))
    assert handler in offline.FAST
    for said in ("what went wrong today", "how did you do yesterday", "give me your daily report"):
        assert any(p.match(said) and h is handler for p, h in offline.COMMANDS), said
    assert not any(p.match("read the report") and h is handler for p, h in offline.COMMANDS)
    assert offline.spoken_fast("ఈరోజు ఏం తప్పు జరిగింది") == "what went wrong today"
    assert offline.spoken_fast("आज क्या गलत हुआ") == "what went wrong today"
    seen = {}

    async def fake(day="", show=False):
        seen.update(day=day, show=show)
        return {"summary": "Today you asked me 6 things."}

    monkeypatch.setattr(jarvis_self, "what_went_wrong", fake)
    m = next(p.match("show me today's report") for p, h in offline.COMMANDS if p.match("show me today's report"))
    assert asyncio.run(handler(m)) == "Today you asked me 6 things." and seen == {"day": "today", "show": True}
    m = next(p.match("what went wrong yesterday") for p, h in offline.COMMANDS if p.match("what went wrong yesterday"))
    asyncio.run(handler(m))
    assert seen == {"day": "yesterday", "show": False}


def test_the_ai_can_ask_for_it_and_says_the_summary_as_it_is():
    from app.agents.base import ToolCall
    from app.agents.coordinator import FAST_TOOLS
    from app.agents.instant import instant_reply
    from app.tools.jarvis_self import get_tools

    assert "what_went_wrong" in FAST_TOOLS and "what_went_wrong" in {t.name for t in get_tools()}
    call = ToolCall(id="1", name="what_went_wrong", args={})
    result = {"summary": "Today you asked me 6 things."}
    assert instant_reply([(call, result)]) == "Today you asked me 6 things."
    assert instant_reply([(call, result)], "te-IN") is None  # in Telugu the AI says it, not English
