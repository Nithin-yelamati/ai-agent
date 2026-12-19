"""Simple commands on the laptop without Gemini (app/desktop/offline_brain.py, offline_commands.py). Fake tools."""

from __future__ import annotations

import asyncio
import json
import types
from pathlib import Path

import pytest

from app.agents.base import Tool, params
from app.agents.coordinator import RATE_LIMITED
from app.contracts import CallContext
from app.desktop import offline_brain
from app.desktop.offline_brain import LocalFirst
from app.desktop.offline_commands import ORDER, understand
from brain.evaluate import same

DATA = Path(__file__).resolve().parents[1] / "brain" / "dataset"


@pytest.fixture(autouse=True)
def laptop(monkeypatch):
    from app.agents import gemini

    monkeypatch.setitem(gemini._OUT, "until", 0.0)
    monkeypatch.setattr("app.tools._shell.session_locked", lambda: False)


class Runner:
    def __init__(self, *names, confirm=(), answer=None):
        self.tools = {n: Tool(n, "t", params(), lambda **kw: {}, confirm="Sure?" if n in confirm else None)
                      for n in (*names, *confirm)}
        self.ran, self.answer = [], answer or {"ok": True}

    async def _execute(self, call):
        self.ran.append((call.name, call.args))
        return self.answer


def brain(runner, *replies, clock=None):
    said = list(replies) or ["(Gemini)"]

    async def respond(ctx, history, text):
        yield said.pop(0) if len(said) > 1 else said[0]

    primary = types.SimpleNamespace(coordinator=runner, respond=respond, _get_pending=lambda cid: None, _inboxes={},
                                    call_llm=None, llm=None)
    return LocalFirst(primary, **({"clock": clock} if clock else {}))


def ctx(language="en-IN", **kw):
    return CallContext(**{"call_id": "c1", "direction": "local", "language": language, "from_number": "local",
                          "to_number": "local", **kw})


def say(b, text, c=None):
    async def go():
        return [x async for x in b.respond(c or ctx(), [], text)]
    return asyncio.run(go())


def offline(b, text, language="en-IN"):
    return asyncio.run(b.offline_reply(ctx(language), text))


@pytest.mark.parametrize("said, tool, args", [
    ("volume 40", "set_volume", {"level": 40}),
    ("YouTube open చెయ్యి", "open_website", {"site": "YouTube"}),
    ("सुबह छह बजे का alarm set कर दो", "set_alarm", {"time": "06:00"}),
    ("remind me in half an hour to call amma", "set_reminder", {"text": "call amma", "in_minutes": 30}),
])
def test_the_owners_four_commands_run_with_no_ai(said, tool, args):
    r = Runner(tool)
    assert offline(brain(r), said) and r.ran == [(tool, args)]


def test_how_are_you_in_telugu_does_nothing():
    r = Runner(*ORDER)
    assert understand("బాగున్నావా జార్విస్")["tool"] == "none"
    assert offline(brain(r), "బాగున్నావా జార్విస్", "te-IN") is None and r.ran == []


def test_gemini_goes_first_until_it_struggles_then_comes_back():
    now = [100.0]
    r = Runner("set_volume")
    b = brain(r, RATE_LIMITED["en-IN"], "(Gemini)", clock=lambda: now[0])
    assert say(b, "volume 40") != ["(Gemini)"] and len(r.ran) == 1  # this same command is done at once
    assert say(b, "volume 30") != ["(Gemini)"] and len(r.ran) == 2  # struggling: here first
    assert say(b, "who won the match") == ["(Gemini)"]  # not a command: still asked
    now[0] += offline_brain.STRUGGLE_FOR + 1
    assert say(b, "volume 50") == ["(Gemini)"] and len(r.ran) == 2


def test_a_slow_turn_hands_over_and_a_failed_tool_goes_to_gemini():
    now = [0.0]
    r = Runner("open_app", answer={"error": "I couldn't find it"})
    b = brain(r, clock=lambda: now[0])
    assert not b._note("(Gemini)", offline_brain.SLOW_TURN + 1) and b.gemini_struggling()
    assert say(b, "open discord") == ["(Gemini)"] and len(r.ran) == 1


@pytest.mark.parametrize("said", [
    "shut down the laptop", "restart the computer", "close chrome", "put the laptop to sleep", "turn off wifi",
    "send buy milk to my phone", "call amma", "message ravi that i am late", "delete my resume",
    "open chrome and play music", "cancel my 6 am alarm"])
def test_risky_or_several_things_are_never_done_here(said):
    r = Runner(*ORDER)  # even if a tool forgot its confirm
    b = brain(r)
    b._struggling_until = b.clock() + 60
    assert say(b, said) == ["(Gemini)"] and offline(b, said) is None and r.ran == []


def test_a_tool_that_asks_first_a_locked_laptop_a_phone_call_and_the_setting(monkeypatch):
    r = Runner(confirm=("set_volume",))
    assert offline(brain(r), "volume 40") is None
    r = Runner("set_volume")
    b = brain(r)
    b._struggling_until = b.clock() + 60
    assert say(b, "volume 40", ctx(direction="inbound", from_number="+91")) == ["(Gemini)"]
    monkeypatch.setattr("app.tools._shell.session_locked", lambda: True)
    assert offline(b, "volume 40") is None
    monkeypatch.setattr("app.tools._shell.session_locked", lambda: False)
    monkeypatch.setenv("OFFLINE_BRAIN", "off")
    assert offline(b, "volume 40") is None and r.ran == []


@pytest.mark.parametrize("name, least, most_wrong", [
    ("real_world.jsonl", 0.95, 0), ("real_world_telugu.jsonl", 0.85, 1), ("check.jsonl", 0.97, 1),
    ("test.jsonl", 0.97, 1), ("train.jsonl", 0.99, 20)])
def test_the_scores_dont_slip(name, least, most_wrong):
    """The numbers in brain/README.md. "Wrong" counts any difference, also a bigger step of the right command."""
    rows = [json.loads(line) for line in (DATA / name).read_text(encoding="utf-8").splitlines()]
    got = [(row, understand(row["text"])) for row in rows]
    right = sum(same(g, row) for row, g in got)
    wrong = [(row["text"], g) for row, g in got if not same(g, row) and g["tool"] != "none"]
    assert right / len(rows) >= least and len(wrong) <= most_wrong, wrong[:5]
    if name.startswith("real_world"):  # never a different command
        assert all(g["tool"] in (row["tool"], "none") for row, g in got)
