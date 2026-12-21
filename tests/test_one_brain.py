# ruff: noqa: E501  (tables of phrases)
"""One brain with every tool (19 Dec 2026): each request sees the few tools its words point to, and their know-how. No AI."""

from __future__ import annotations

import asyncio
import types

import pytest

from app.agents.base import SAID, LLMMessage, ToolCall
from app.agents.communication import CommunicationAgent
from app.agents.coordinator import CoordinatorBrain
from app.agents.daily import DailyAgent
from app.agents.deep import Deep
from app.agents.instant import instant_reply, more_to_do
from app.agents.laptop import LaptopAgent
from app.agents.tool_search import CORE_TOOLS, choose
from app.agents.tool_words import GUIDES, HINTS, guides, hinted
from app.agents.web import WebAgent
from app.brain.memory import InMemoryStore, Memory
from app.brain.routines import InMemoryRoutineStore
from app.config import Settings
from tests.external.test_live_actions import CASES
from tests.test_agents import ScriptedLLM, call, say
from tests.test_coordinator import local


@pytest.fixture(scope="module")
def whole():
    """The real brain with the real agents and their ~150 tools, and an AI that is never asked."""
    llm, settings = types.SimpleNamespace(generate=None), Settings()
    agents = [CommunicationAgent(types.SimpleNamespace(settings=settings, store=None), llm), LaptopAgent(llm), DailyAgent(llm), WebAgent(llm)]
    b = CoordinatorBrain(deep=Deep(None), llm=llm, agents=agents, owner_name="Sir", memory=Memory(InMemoryStore()), routines=InMemoryRoutineStore())
    search = b.coordinator.llm.inner.inner
    tools = [t.declaration() for t in b.coordinator.tools.values()]

    def shown(text, *before, working_in=""):
        context = f'\n\nContext: {{"working_in": "{working_in}"}}' if working_in else ""
        messages = [LLMMessage(role="user", content=x) for x in (*before, text)]
        messages[-1].content += context
        return {d["name"] for d in choose(tools, messages, search.index)}
    return types.SimpleNamespace(shown=shown, tools=set(b.coordinator.tools), brain=b)


def test_every_tool_of_the_laptop_daily_and_phone_agents_is_its_own(whole):
    for agent in whole.brain._all_agents():
        if agent.name != "web":
            assert set(agent.tools) <= whole.tools, agent.name
    assert {t for _, tools in HINTS for t in tools} - whole.tools == {"run_routine"} - whole.tools  # no tool that doesn't exist
    assert {t for tools, _ in GUIDES for t in tools.split()} <= whole.tools


def test_no_tool_is_out_of_reach(whole):
    pointed = {t for _, tools in HINTS for t in tools} | CORE_TOOLS
    assert {t for t in whole.tools if not t.startswith("ask_")} - pointed == {"run_routine_now"}  # (found by its name)
    assert "run_routine_now" in whole.shown("run my morning routine now")


@pytest.mark.parametrize("case", [c for c in CASES if {t for t in c.tools if not t.startswith("fast:")} - {"ASK", "NOTHING"}], ids=lambda c: c.id)
def test_the_right_tool_is_in_view_at_once(whole, case):
    """62% of these before: the rest needed find_tool or a second AI."""
    want = {t for t in case.tools if not t.startswith("fast:")} - {"ASK", "NOTHING"}
    shown = whole.shown(case.said, *case.before)
    assert want & shown and len(shown) <= 32, (case.said, sorted(want))


@pytest.mark.parametrize("said, tool", [  # the owner's own words, 18-19 Dec, that went to a second AI or a search
    ("వీడియోని మళ్ళీ బిగినింగ్ నుంచి ప్లే చేయండి", "video_control"), ("విఎస్ కోడ్ టెర్మినల్లో జైసూర్యా అని టైప్ చేయండి", "type_text"), ("బిజిఎం అల్ట్రాస్క్వాడ్ చాట్ని ఓపెన్ చేయండి", "read_whatsapp"),
    ("హలో డాడీ అని చేసి సెండ్ చేయండి", "send_whatsapp_to"), ("ఎంటర్ ప్లేస్ చేయండి Jarvis", "send_now"), ("Can you delete the screenshot?", "delete_file"), ("వీడియోలు రిఫ్రెష్ చేయండి", "browser_control"),
    ("Check diagnostics.", "check_laptop"), ("Now paste the video that you copied", "press_shortcut"), ("Go to videos.", "open_folder"), ("The c o nine four nine dot m p four video copy", "cut_or_copy_file"),
    ("Now scroll down.", "scroll_window"), ("Undo the type.", "press_shortcut"), ("Undo the type.", "clear_typed_text"), ("वेनक्कि पीछे जाओ", "browser_control"), ("Decrease to 2%.", "set_volume")])
def test_the_owners_real_sentences(whole, said, tool):
    assert tool in whole.shown(said)


def test_small_talk_gets_few_tools_and_no_know_how(whole):
    for said in ("how are you", "tell me a joke", "ఎలా ఉన్నావు", "what is the capital of peru"):
        assert len(whole.shown(said)) <= 18, said
    assert guides({"open_app", "web_search"}) == ""


def test_the_window_they_are_in_brings_its_tools(whole):
    assert {"type_text", "send_now", "scroll_window"} <= whole.shown("okay now do it", working_in="WhatsApp, the chat with Amma")
    assert "scroll_window" not in whole.shown("okay now do it")


def test_a_second_ai_only_for_a_long_job(whole):
    assert not {"ask_laptop_agent", "ask_daily_agent", "ask_communication_agent"} & whole.shown("delete the last screenshot and tell me my reminders")
    assert "ask_web_agent" in whole.shown("find the cheapest train to Delhi")
    assert "ask_laptop_agent" in whole.shown("apply for the second job on naukri")


def test_the_instructions_are_half_as_long(whole):
    assert len(whole.brain.coordinator.instructions) < 6000
    assert max(len(g) for _, g in GUIDES) < 750


def test_hints_are_quick():
    import time

    started = time.perf_counter()
    for _ in range(200):
        hinted("ఇప్పుడు డాడీ చాట్ ఓపెన్ చేసి హలో అని పంపండి", "WhatsApp")
    assert (time.perf_counter() - started) / 200 < 0.005


# ---- one call instead of two ----------------------------------------------------------------------------------------------

@pytest.mark.parametrize("tool, args, result, said, reply", [
    ("open_folder", {"name": "downloads"}, {"opened": "Downloads"}, "open my downloads", "Opened Downloads."),
    ("browser_control", {"action": "reload"}, {"done": "reload"}, "refresh the page", "Reloaded."),
    ("press_shortcut", {"shortcut": "paste"}, {"pressed": "paste"}, "paste it", "Pasted."),
    ("read_whatsapp", {"name": "Amma"}, {"opened_chat": "Amma", "screen_text": "hi"}, "open Amma chat", "Opened the chat with Amma."),
    ("read_whatsapp", {"name": "Amma"}, {"opened_chat": "Amma", "screen_text": "hi"}, "what did Amma say on WhatsApp", None),
    ("new_folder", {"name": "college notes"}, {"made_folder": "college notes", "in": "D:\\Desktop"}, "make a folder called college notes", "Made the folder college notes."),
    ("delete_file", {"path": "it"}, {"deleted": "a.png", "note": "It's in the Recycle Bin."}, "delete it", "Deleted a.png. It's in the Recycle Bin."),
    ("copy_file", {}, {"copied": "a.pdf", "to": "D:\\Work"}, "copy a to work", "Copied a.pdf to Work."), ("social_action", {"action": "like"}, {"done": "liked"}, "like it", "Liked."),
    ("social_action", {"action": "like"}, {"done": "liked", "checked": False}, "like it", None), ("complete_todo", {}, {"completed": "buy milk"}, "done with milk", "Ticked off buy milk."),
    ("scroll_window", {}, {"scrolled": "up"}, "scroll up", "Scrolled up.")])
def test_a_fixed_sentence_needs_no_second_call(tool, args, result, said, reply):
    SAID.set(said)
    assert instant_reply([(ToolCall("1", tool, args), result)]) == reply


@pytest.mark.parametrize("names, said, more", [
    (["open_app"], "type hello in notepad", True), (["switch_to_app"], "విఎస్ కోడ్ టెర్మినల్లో జైసూర్యా అని టైప్ చేయండి", True), (["open_app"], "open notepad", False),
    (["press_shortcut"], "paste it", False), (["press_shortcut"], "copy this", False), (["set_volume"], "what", False), (["open_website"], "open youtube", False)])
def test_opening_is_not_the_end_when_more_was_asked(names, said, more):
    assert more_to_do(names, said) is more


def test_typing_in_an_app_is_not_cut_short_after_opening_it():
    from app.agents.base import Tool, params
    from tests.test_coordinator import brain as build

    did = []

    async def open_app(name):
        did.append("open")
        return {"opened": name}

    async def type_text(text):
        did.append(text)
        return {"typed_characters": len(text)}
    b = build(ScriptedLLM(call(("open_app", {"name": "Notepad"})), call(("type_text", {"text": "hello"})), say("Typed hello in Notepad.")), agents=[])
    b.tool_search = False
    b._coordinator = b._build([], [Tool("open_app", "o", params(["name"], name={"type": "string"}), open_app),
                                   Tool("type_text", "t", params(["text"], text={"type": "string"}), type_text)])

    async def go():
        return "".join([x async for x in b.respond(local(), [], "type hello in notepad")])
    assert asyncio.run(go()) == "Typed hello in Notepad." and did == ["open", "hello"]
