"""Tool search (GAIA plan #4): each Gemini call gets the core tools + the ones this request needs."""

import asyncio
import json

from app.agents.base import AgentResult, LLMMessage, Task, Tool, params
from app.agents.tool_contract import check_tools
from app.agents.tool_search import CORE_TOOLS, ToolIndex, choose, search_tools, words
from app.contracts import CallContext
from tests.test_coordinator import ScriptedLLM, brain, call, collect, local, say
from tests.test_routines import use

LAPTOP_TOOLS = {  # name: (description, confirm)
    "open_app": ("Open (start) an application by name, e.g. 'Notepad'.", None),
    "set_volume": ("Set the speaker volume from 0 to 100.", None),
    "set_bluetooth": ("Turn Bluetooth on or off.", None),
    "set_wifi": ("Turn Wi-Fi on or off. Off disconnects the internet.", "Turn Wi-Fi {on}?"),
    "radio_status": ("Is Wi-Fi on? Is Bluetooth on?", None),
    "set_brightness": ("Set the laptop screen brightness from 0 to 100.", None),
    "take_screenshot": ("Take a screenshot of the whole screen.", None),
    "lock_screen": ("Lock the laptop (shows the sign-in screen).", None),
}
DAILY_TOOLS = {
    "set_reminder": ("Remind the owner about something at a time.", None),
    "add_todo": ("Add an item to the owner's to-do list, e.g. 'buy milk'.", None),
    "list_todos": ("Read the to-do list.", None),
    "add_note": ("Save a note the owner dictates.", None),
    "create_event": ("Add an event to the owner's Google Calendar, e.g. 'meeting at 4 pm'.", None),
}


class ToolAgent:
    def __init__(self, name, tools):
        self.name, self.description = name, f"{name} agent"
        self.ran: list[tuple[str, dict]] = []

        def handler_for(tool_name):
            async def handler(**args):
                self.ran.append((tool_name, args))
                return {"done": tool_name, **args}
            return handler

        self.tools = {n: Tool(n, d, params([], on={"type": "boolean"}, name={"type": "string"},
                                           level={"type": "integer"}, text={"type": "string"}),
                              handler_for(n), confirm=c) for n, (d, c) in tools.items()}

    async def run(self, task: Task) -> AgentResult:
        return AgentResult(ok=True, summary="done")

    async def confirm(self, confirmation_id, approved):
        return AgentResult(ok=False, summary="nothing to confirm")


def setup(*responses):
    """Laptop + daily agents; their simple tools all go to the coordinator (FAST_TOOLS)."""
    import app.agents.coordinator as coord

    laptop, daily = ToolAgent("laptop", LAPTOP_TOOLS), ToolAgent("daily", DAILY_TOOLS)
    llm = ScriptedLLM(*responses)
    old = coord.FAST_TOOLS
    coord.FAST_TOOLS = frozenset(LAPTOP_TOOLS) | frozenset(DAILY_TOOLS)
    try:
        b = brain(llm, [laptop, daily])
        assert b.coordinator is not None  # build it now, with the test tools
    finally:
        coord.FAST_TOOLS = old
    return b, llm, laptop, daily


def sent(llm, request=0) -> set[str]:
    return {t["name"] for t in llm.requests[request]["tools"]}


# ---- matching ---------------------------------------------------------------------------------------


def test_words_normalises_what_people_say():
    assert words("Turn on the Wi-Fi please") == ["wifi"]
    assert words("add buy milk to my to-do list") == ["add", "buy", "milk", "todo", "list"]
    assert words("what meetings do I have") == ["calendar", "have"]


def test_telugu_and_hindi_loanwords_match_without_find_tool():
    assert "bluetooth" in words("బ్లూటూత్‌ని ఆన్ చెయ్")  # with a suffix and a zero-width joiner
    assert "screenshot" in words("స్క్రీన్‌షాట్ తీయి") and "screenshot" in words("स्क्रीनशॉट लो")
    assert "news" in words("ఈరోజు వార్తలు చెప్పు") and "news" in words("आज की खबर सुनाओ")
    assert words("ఎలా ఉన్నావు") == [] and words("अम्मा को कॉल करो") == []
    b, *_ = setup()
    index = ToolIndex(b.coordinator.tools)
    assert index.search("బ్లూటూత్ ఆన్ చెయ్", min_score=2)[0] == "set_bluetooth"
    assert index.search("स्क्रीनशॉट लो", min_score=2)[0] == "take_screenshot"


def test_index_finds_the_right_tool_and_ignores_small_talk():
    b, *_ = setup()
    index = ToolIndex(b.coordinator.tools)
    assert index.search("turn on bluetooth", min_score=2)[0] == "set_bluetooth"
    assert index.search("is my wifi on", min_score=2)[:2] == ["set_wifi", "radio_status"]
    assert index.search("make the screen brighter", min_score=2)[0] == "set_brightness"
    assert index.search("add buy milk to my to-do list", min_score=2)[0] == "add_todo"
    assert index.search("schedule a meeting at 4", min_score=2) == ["create_event"]
    assert index.search("what time is it", min_score=2) == []
    assert index.search("hi how are you", min_score=2) == []
    assert not {n for n in index.search("bluetooth wifi screen todo note meeting volume app", 50)} & CORE_TOOLS


def test_choose_sends_core_matched_and_found_tools():
    decls = [{"name": n} for n in ["ask_laptop_agent", "confirm_action", "open_app", "set_bluetooth",
                                   "take_screenshot", "lock_screen", "add_note"]]
    b, *_ = setup()
    index = ToolIndex(b.coordinator.tools)
    msgs = [LLMMessage(role="user", content='turn on bluetooth\n\nContext: {"note": "take_screenshot"}')]
    assert {d["name"] for d in choose(decls, msgs, index)} == {
        "ask_laptop_agent", "confirm_action", "open_app", "set_bluetooth"}  # Context JSON isn't matched
    msgs.append(LLMMessage(role="tool", name="find_tool", content=json.dumps({"tools": [{"name": "lock_screen"}]})))
    assert "lock_screen" in {d["name"] for d in choose(decls, msgs, index)}


# ---- through the coordinator ----------------------------------------------------------------------------


def test_matched_tool_is_called_in_one_step_with_fewer_tools():
    b, llm, laptop, _ = setup(call("set_bluetooth", on=True), say("Bluetooth is on."))
    assert collect(b.respond(local(), [], "turn on bluetooth")) == ["Bluetooth is on."]
    assert laptop.ran == [("set_bluetooth", {"on": True})]
    first = sent(llm)
    assert "set_bluetooth" in first and "find_tool" in first
    assert not first & {"take_screenshot", "lock_screen", "add_note", "create_event", "set_wifi"}
    assert len(first) < len(b.coordinator.tools)


def test_find_tool_then_call_it_directly():
    """Words the matcher doesn't know (here Telugu without a known loanword): the model looks the
    tool up, then calls it."""
    b, llm, laptop, _ = setup(call("find_tool", query="turn on bluetooth"), call("set_bluetooth", on=True),
                              say("బ్లూటూత్ ఆన్ చేశాను."))
    assert collect(b.respond(local(language="te-IN"), [], "హెడ్‌సెట్ కనెక్ట్ అయ్యేలా చెయ్")) == ["బ్లూటూత్ ఆన్ చేశాను."]
    assert "set_bluetooth" not in sent(llm, 0)
    found = json.loads([m for m in llm.requests[1]["messages"] if m.role == "tool"][-1].content)
    assert found["tools"][0]["name"] == "set_bluetooth" and "parameters" in found["tools"][0]
    assert "set_bluetooth" in sent(llm, 1)  # declared on the next step
    assert laptop.ran == [("set_bluetooth", {"on": True})]


def test_run_tool_runs_a_found_tool():
    b, llm, laptop, _ = setup(use("run_tool", name="take_screenshot", arguments="{}"), say("Saved a screenshot."))
    assert collect(b.respond(local(), [], "grab the display")) == ["Saved a screenshot."]
    assert laptop.ran == [("take_screenshot", {})]


def test_run_tool_never_skips_a_confirmation():
    b, llm, laptop, _ = setup(use("run_tool", name="set_wifi", arguments='{"on": false}'),
                              call("set_wifi", on=False), say("Should I turn Wi-Fi off?"))
    out = collect(b.respond(local(), [], "kill the wireless"))
    assert laptop.ran == []  # nothing ran without a yes
    refused = json.loads([m for m in llm.requests[1]["messages"] if m.role == "tool"][-1].content)
    assert "call set_wifi directly" in refused["error"]
    assert "set_wifi" in sent(llm, 1)  # so the model can call it and the usual question comes
    assert out == ["Turn Wi-Fi False?"]  # the tool's own confirmation question
    assert b._get_pending("local_1") is not None  # a "yes" runs it


def test_run_tool_errors():
    b, *_ = setup()
    tools = {t.name: t for t in search_tools(ToolIndex(b.coordinator.tools), b.coordinator._execute)}
    run_tool = tools["run_tool"].handler
    assert "No tool" in asyncio.run(run_tool(name="fly_drone"))["error"]
    assert "No tool" in asyncio.run(run_tool(name="find_tool"))["error"]
    assert "JSON" in asyncio.run(run_tool(name="take_screenshot", arguments="not json"))["error"]
    assert "JSON" in asyncio.run(run_tool(name="take_screenshot", arguments="[1]"))["error"]
    assert asyncio.run(tools["find_tool"].handler(query="zzz"))["tools"] == []


def test_search_tools_follow_contract_3():
    b, *_ = setup()
    assert check_tools(search_tools(ToolIndex(b.coordinator.tools), b.coordinator._execute)) == []


def test_routine_tools_come_when_routines_are_mentioned():
    b, llm, *_ = setup(say("You have no routines."), say("ok"))
    collect(b.respond(local(), [], "what routines do I have"))
    assert {"list_routines", "create_routine"} <= sent(llm, 0)
    collect(b.respond(local(), [], "open notepad"))
    assert not sent(llm, 1) & {"list_routines", "create_routine", "delete_routine"}


def test_inbox_note_brings_its_tools():
    """'also take a screenshot' added mid-task: the next step gets take_screenshot."""
    from app.agents.coordinator import _INBOX, Inbox

    async def scenario():
        b, llm, laptop, _ = setup(use("open_app", name="Notepad"), say("Opened Notepad and took a screenshot."))
        inbox = Inbox()
        _INBOX.set(inbox)
        b.coordinator.tools["open_app"].handler = _add_then_open(inbox, laptop)
        await b.coordinator.chat([LLMMessage(role="user", content="open notepad")])
        assert "take_screenshot" not in sent(llm, 0) and "take_screenshot" in sent(llm, 1)

    asyncio.run(scenario())


def _add_then_open(inbox, laptop):
    async def handler(**args):
        inbox.put("also take a screenshot")
        laptop.ran.append(("open_app", args))
        return {"opened": args.get("name")}
    return handler


def test_phone_and_routine_coordinators_are_unchanged():
    b, llm, *_ = setup(say("Hi"))
    phone = CallContext("CA1", "inbound", "en-IN", "+919999999999", "+15550001111")
    collect(b.respond(phone, [], "turn on bluetooth"))
    assert not sent(llm) & {"find_tool", "run_tool", "set_bluetooth"}
    assert "find_tool" not in b.routine_coordinator.tools


def test_switch_off_sends_every_tool_again():
    llm = ScriptedLLM(say("ok"))
    b = brain(llm, [ToolAgent("laptop", LAPTOP_TOOLS)])
    b.tool_search = False
    collect(b.respond(local(), [], "hi"))
    assert "find_tool" not in b.coordinator.tools
    assert sent(llm) == set(b.coordinator.tools)  # every tool, like before


def test_rule_says_to_act_with_a_tool_not_just_say_it():
    """Live bug (Telugu chat, 7 Dec): "File Explorer open చేయండి" got "opening it" with no tool call, 6/8 times.
    The old rule ("you see your most-used tools, more exist...") made the model talk instead of act."""
    b, llm, *_ = setup(say("ok"))
    collect(b.respond(local(), [], "hi"))
    system = llm.requests[0]["system"]
    assert "call its tool now" in system and "does nothing" in system
    assert "most-used tools" not in system


def test_coordinator_opens_browser_profiles_itself():
    """'Chrome with the Surya profile' must not go through open_app/open_website or a specialist."""
    import app.agents.coordinator as coord

    assert {"open_browser_profile", "list_browser_profiles"} <= coord.FAST_TOOLS
    b, llm, *_ = setup(say("ok"))
    from app.agents.tool_words import guides, hinted

    assert hinted("open chrome with the surya profile")[0] == "open_browser_profile"
    assert "never open_app or open_website" in guides({"open_browser_profile"}) and guides({"open_app"}) == ""
