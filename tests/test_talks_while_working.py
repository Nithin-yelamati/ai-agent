"""Jarvis says what it's doing while it works, and doesn't go silent for 8 s (Jai Surya, 28 Dec). All faked."""

from __future__ import annotations

import asyncio

import pytest

from app.agents import narrate
from app.agents.narrate import Narrator, step_line


@pytest.mark.parametrize("tool, args, language, line", [
    ("play_youtube", {"query": "lofi music"}, "en-IN", "Finding lofi music on YouTube."),
    ("send_whatsapp_to", {"name": "Nithin", "text": "hi"}, "en-IN", "Sending the message to Nithin."),
    ("open_app", {"name": "Chrome"}, "en-IN", "Opening Chrome."),
    ("read_screen", {}, "en-IN", "Reading the screen."),
    ("open_app", {}, "en-IN", ""),  # no name: unsaid, never "Opening ."
    ("find_tool", {"query": "x"}, "en-IN", ""),  # the AI looking something up: never said
    ("recall", {"query": "x"}, "en-IN", ""),
    ("browser_control", {"action": "back"}, "en-IN", ""),
    ("open_app", {"name": "Chrome"}, "te-IN", "Chrome ఓపెన్ చేస్తున్నాను."),
    ("get_news", {}, "te-IN", ""),  # no Telugu line for it: unsaid, never English in a Telugu talk
    ("web_search", {"query": "x" * 80}, "en-IN", "Searching for " + "x" * 40 + "…."),
])
def test_how_each_step_is_said(tool, args, language, line):
    assert step_line(tool, args, language) == line


def test_before_the_hand_off_the_latest_step_is_kept_then_said_first():
    said = []
    n = Narrator("en-IN", lambda text, lang: said.append(text), clock=lambda: 0.0)
    n("open_app", {"name": "Chrome"})
    n("play_youtube", {"query": "lofi"})
    assert said == [] and n.go_live("One moment.") == "Finding lofi on YouTube."


def test_without_a_step_the_old_line_is_said():
    n = Narrator("en-IN", lambda text, lang: None)
    assert n.go_live("One moment.") == "One moment."


def test_after_the_hand_off_steps_are_said_spaced_and_not_repeated():
    said, now = [], [0.0]
    n = Narrator("en-IN", lambda text, lang: said.append(text), clock=lambda: now[0])
    n.go_live("One moment.")
    n("play_shown_video", {})  # too soon after the first line
    now[0] += narrate.GAP
    n("play_shown_video", {})
    now[0] += narrate.GAP
    n("play_shown_video", {})  # the same again: not said twice
    now[0] += narrate.GAP
    n("send_whatsapp_to", {"name": "Nithin"})
    assert said == ["Playing it.", "Sending the message to Nithin."]


def test_never_more_than_a_few_lines():
    said, now = [], [0.0]
    n = Narrator("en-IN", lambda text, lang: said.append(text), clock=lambda: now[0])
    n.go_live("One moment.")
    for i in range(10):
        now[0] += narrate.GAP
        n("open_app", {"name": f"App{i}"})
    assert len(said) == narrate.MAX_LINES


def test_a_tool_run_tells_the_narrator(monkeypatch):
    from app.agents.base import Tool, ToolCall, ToolLoopAgent, params

    heard = []
    agent = ToolLoopAgent.__new__(ToolLoopAgent)
    agent.name, agent._pending, agent.confirm_ttl = "coordinator", {}, 300
    agent.tools = {"open_app": Tool("open_app", "t", params(), lambda **k: {"opened": "Chrome"})}

    async def go():
        token = narrate.STEP_SAY.set(lambda tool, args: heard.append((tool, args)))
        try:
            return await agent._execute(ToolCall(id="1", name="open_app", args={"name": "Chrome"}))
        finally:
            narrate.STEP_SAY.reset(token)

    monkeypatch.setattr("app.agents.activity.record", lambda *a, **k: None)
    asyncio.run(go())
    assert heard == [("open_app", {"name": "Chrome"})]


def _brain(reply_after: float, steps: list[tuple[float, str, dict]]):
    """A coordinator brain whose request takes `reply_after` s and starts `steps` at their times."""
    from app.agents.coordinator import CoordinatorBrain

    brain = CoordinatorBrain.__new__(CoordinatorBrain)
    brain._background, brain._inboxes, brain._jobs, brain._announcing = set(), {}, {}, set()
    brain._narrators = {}
    brain.quick_seconds, brain.early_step_seconds = 0.8, 0.2
    spoken = []
    brain.announce = lambda text, language: spoken.append(text)

    async def owner_reply(ctx, history, text, inbox=None):
        start = asyncio.get_running_loop().time()
        for at, tool, args in steps:
            await asyncio.sleep(max(0.0, at - (asyncio.get_running_loop().time() - start)))
            narrate.STEP_SAY.get()(tool, args)
        await asyncio.sleep(max(0.0, reply_after - (asyncio.get_running_loop().time() - start)))
        return "Playing lofi music."

    brain._owner_reply = owner_reply
    return brain, spoken


def _ctx():
    from app.contracts import CallContext

    return CallContext(call_id="c1", direction="local", language="en-IN", from_number="local", to_number="local")


def test_a_quick_request_just_answers():
    brain, spoken = _brain(0.05, [(0.01, "play_youtube", {"query": "lofi music"})])

    async def go():
        return [x async for x in brain._reply_or_background(_ctx(), [], "play lofi")]

    assert asyncio.run(go()) == ["Playing lofi music."] and spoken == []


def test_the_screen_and_what_are_you_doing_while_it_works_in_the_background(monkeypatch):
    from app.agents import progress

    seen = []
    monkeypatch.setattr(progress, "LISTENERS", [lambda kind, text: seen.append((kind, text))])
    brain, spoken = _brain(0.6, [(0.05, "play_youtube", {"query": "lofi music"})])
    brain.start_routines, brain.clock, brain.owner_address = lambda: None, __import__("datetime").datetime.now, ""

    async def go():
        [x async for x in brain._reply_or_background(_ctx(), [], "play lofi")]
        busy = list(seen)
        answer = [x async for x in brain.respond(_ctx(), [], "What are you doing?")]
        await asyncio.sleep(0.7)
        return busy, answer

    busy, answer = asyncio.run(go())
    assert busy == [("step", "Finding lofi music on YouTube."), ("busy", "1")]
    assert answer == ["Still on it. Finding lofi music on YouTube. 0 seconds so far."]
    assert seen[-1] == ("busy", "0") and brain._narrators == {}  # done: the widget may go


def test_a_slow_request_says_its_step_soon_not_after_8_seconds():
    brain, spoken = _brain(0.6, [(0.05, "play_youtube", {"query": "lofi music"})])

    async def go():
        first = [x async for x in brain._reply_or_background(_ctx(), [], "play lofi")]
        await asyncio.sleep(0.7)  # the background request finishes and is announced
        return first

    first = asyncio.run(go())
    assert first == ["Finding lofi music on YouTube."]  # at ~0.2 s, not after quick_seconds
    assert spoken[-1] == "Playing lofi music."


def test_without_a_step_it_waits_as_before_then_says_one_moment():
    brain, _ = _brain(1.2, [])

    async def go():
        return [x async for x in brain._reply_or_background(_ctx(), [], "think hard")]

    out = asyncio.run(go())
    assert out[0] in {"One moment.", "Working on it.", "Give me a second.", "Just a moment.", "On it."}

