"""Agent framework tests with a scripted fake LLM (no API key needed)."""

import asyncio
import json
import time
from dataclasses import replace

from app.agents.base import (
    AgentRegistry,
    LLMResponse,
    Task,
    Tool,
    ToolCall,
    ToolLoopAgent,
    UsageTracker,
    params,
)
from app.agents.communication import CommunicationAgent
from app.brain.stub import StubBrain
from app.db.call_store import MemoryCallStore
from app.voice.container import build_container
from tests.fakes import SETTINGS, FakeSTT, FakeTelephony, FakeTTS


class ScriptedLLM:
    """Returns the given responses in order and records what it was sent."""

    def __init__(self, *responses: LLMResponse) -> None:
        self.responses = list(responses)
        self.requests: list[dict] = []

    async def generate(self, *, system, messages, tools):
        self.requests.append({"system": system, "messages": list(messages), "tools": tools})
        return self.responses.pop(0)


def say(text: str) -> LLMResponse:
    return LLMResponse(text=text, model="fake", input_tokens=10, output_tokens=5)


def call(*calls: tuple[str, dict]) -> LLMResponse:
    return LLMResponse(tool_calls=[ToolCall(id=f"c{i}", name=n, args=a) for i, (n, a) in enumerate(calls)],
                       model="fake", input_tokens=20, output_tokens=8)


def tool_results(llm: ScriptedLLM, request: int) -> dict:
    msgs = llm.requests[request]["messages"]
    return {m.name: json.loads(m.content) for m in msgs if m.role == "tool"}


def agent(llm, *tools, **kw):
    return ToolLoopAgent(name="test", description="test agent", instructions="be brief",
                         tools=list(tools), llm=llm, **kw)


def run(coro):
    return asyncio.run(coro)


# ---- tool loop --------------------------------------------------------------

def test_answers_directly_without_tools():
    llm = ScriptedLLM(say("It's 6 pm."))
    result = run(agent(llm).run(Task("what time is it")))
    assert result.ok and result.summary == "It's 6 pm."
    assert llm.requests[0]["system"] == "be brief"


def test_runs_tool_and_feeds_result_back():
    async def add(a: int, b: int) -> dict:
        return {"sum": a + b}

    adder = Tool("add", "add numbers", params(["a", "b"], a={"type": "integer"}, b={"type": "integer"}), add)
    llm = ScriptedLLM(call(("add", {"a": 2, "b": 3})), say("2 + 3 is 5."))
    result = run(agent(llm, adder).run(Task("add 2 and 3")))
    assert result.summary == "2 + 3 is 5."
    assert result.data == {"add": {"sum": 5}}
    assert tool_results(llm, 1) == {"add": {"sum": 5}}
    assert llm.requests[0]["tools"][0]["name"] == "add"


def test_parallel_tools_run_at_the_same_time():
    async def slow(name: str) -> dict:
        await asyncio.sleep(0.2)
        return {"done": name}

    t = Tool("slow", "slow", params(["name"], name={"type": "string"}), slow)
    llm = ScriptedLLM(call(("slow", {"name": "a"}), ("slow", {"name": "b"}), ("slow", {"name": "c"})), say("ok"))
    start = time.monotonic()
    run(agent(llm, t).run(Task("x")))
    assert time.monotonic() - start < 0.45  # 3 x 0.2 s would be 0.6 s if sequential


def test_bad_tool_calls_are_reported_back_not_crashing():
    def boom() -> dict:
        raise RuntimeError("disk full")

    async def hang() -> dict:
        await asyncio.sleep(5)

    tools = [Tool("boom", "x", params(), boom), Tool("hang", "x", params(), hang, timeout=0.05),
             Tool("need", "x", params(["a"], a={"type": "string"}), lambda a: {"a": a})]
    llm = ScriptedLLM(call(("boom", {}), ("hang", {}), ("ghost", {}), ("need", {"a": "1", "made_up": 2})),
                      call(("need", {})), say("Partly done."))
    result = run(agent(llm, *tools).run(Task("x")))
    first = tool_results(llm, 1)
    assert "disk full" in first["boom"]["error"]
    assert "timed out" in first["hang"]["error"]
    assert "unknown tool 'ghost'" in first["ghost"]["error"]
    assert first["need"] == {"a": "1"}  # invented argument dropped
    assert "missing required" in tool_results(llm, 2)["need"]["error"]
    assert result.ok and result.summary == "Partly done."


def test_stops_runaway_loops():
    t = Tool("ping", "x", params(), lambda: {"pong": True})
    llm = ScriptedLLM(*[call(("ping", {})) for _ in range(10)])
    result = run(agent(llm, t).run(Task("x")))
    assert not result.ok and result.error == "max_steps"
    assert len(llm.requests) == ToolLoopAgent.max_steps


def test_llm_failure_is_a_clean_error():
    class DownLLM:
        async def generate(self, **kw):
            raise ConnectionError("quota exceeded")

    result = run(agent(DownLLM()).run(Task("x")))
    assert not result.ok and "quota exceeded" in result.error


def test_usage_is_tracked_per_agent():
    usage = UsageTracker()
    llm = ScriptedLLM(say("a"), say("b"))
    a = agent(llm, usage=usage)
    run(a.run(Task("1")))
    run(a.run(Task("2")))
    assert usage.summary() == {"test": {"calls": 2, "input_tokens": 20, "output_tokens": 10}}


# ---- confirmations ------------------------------------------------------------

def make_risky():
    done = []

    def delete(path: str) -> dict:
        done.append(path)
        return {"deleted": path}

    t = Tool("delete_file", "delete", params(["path"], path={"type": "string"}), delete,
             confirm="Delete {path}?")
    return t, done


def test_risky_tool_waits_for_yes():
    async def scenario():
        t, done = make_risky()
        llm = ScriptedLLM(call(("delete_file", {"path": "notes.txt"})), say("Deleted notes.txt."))
        a = agent(llm, t)
        result = await a.run(Task("delete notes.txt"))
        assert result.needs_confirmation and result.summary == "Delete notes.txt?"
        assert done == []  # nothing happened yet
        final = await a.confirm(result.needs_confirmation.id, approved=True)
        assert done == ["notes.txt"] and final.summary == "Deleted notes.txt."
        again = await a.confirm(result.needs_confirmation.id, approved=True)
        assert not again.ok and done == ["notes.txt"]  # can't be replayed

    run(scenario())


def test_risky_tool_cancelled_on_no():
    async def scenario():
        t, done = make_risky()
        a = agent(ScriptedLLM(call(("delete_file", {"path": "x"}))), t)
        result = await a.run(Task("delete x"))
        final = await a.confirm(result.needs_confirmation.id, approved=False)
        assert done == [] and final.data == {"cancelled": True}

    run(scenario())


def test_confirmation_expires():
    async def scenario():
        t, done = make_risky()
        a = agent(ScriptedLLM(call(("delete_file", {"path": "x"}))), t)
        a.confirm_ttl = 0.01
        result = await a.run(Task("delete x"))
        await asyncio.sleep(0.03)
        final = await a.confirm(result.needs_confirmation.id, approved=True)
        assert not final.ok and done == []

    run(scenario())


# ---- coordinator delegation -------------------------------------------------------

def test_coordinator_delegates_and_relays_confirmation():
    async def scenario():
        t, done = make_risky()
        laptop = ToolLoopAgent(name="laptop", description="Controls the laptop.", instructions="",
                               tools=[t], llm=ScriptedLLM(call(("delete_file", {"path": "old.zip"})),
                                                          say("Deleted old.zip.")))
        registry = AgentRegistry()
        registry.register(laptop)
        tools = registry.delegation_tools()
        assert [x.name for x in tools] == ["ask_laptop_agent", "confirm_action"]

        coord_llm = ScriptedLLM(
            call(("ask_laptop_agent", {"instruction": "delete old.zip"})),
            say("Should I delete old.zip?"),
        )
        coordinator = ToolLoopAgent(name="coordinator", description="", instructions="", tools=tools,
                                    llm=coord_llm)
        first = await coordinator.run(Task("clean up old.zip"))
        assert first.summary == "Should I delete old.zip?" and done == []
        cid = tool_results(coord_llm, 1)["ask_laptop_agent"]["needs_confirmation"]["confirmation_id"]

        coord_llm.responses += [call(("confirm_action", {"confirmation_id": cid, "approved": True})),
                                say("Done, deleted it.")]
        second = await coordinator.run(Task("yes"))
        assert done == ["old.zip"] and second.summary == "Done, deleted it."

    run(scenario())


# ---- communication agent ------------------------------------------------------------

def comm(llm):
    tel = FakeTelephony()
    c = build_container(replace(SETTINGS, voice_mode="simple"), store=MemoryCallStore(),
                        brain=StubBrain(), telephony=tel, stt=FakeSTT(), tts=FakeTTS())
    return CommunicationAgent(c, llm), c, tel


def test_communication_agent_calls_only_after_yes():
    async def scenario():
        llm = ScriptedLLM(call(("place_call", {"to": "+919000000000", "task": "Are you free at 6?"})),
                          say("Calling now; I'll text you the answer."))
        a, c, tel = comm(llm)
        result = await a.run(Task("ask Hemanth if he's free at 6", {"hemanth": "+919000000000"}))
        assert result.summary == 'Call +919000000000 and ask: "Are you free at 6?"?'
        assert tel.calls == []
        final = await a.confirm(result.needs_confirmation.id, True)
        assert tel.calls[0]["to"] == "+919000000000"
        rec = await c.store.get_call(final.data["place_call"]["call_id"])
        assert rec.task == "Are you free at 6?" and rec.report_to == "+919999999999"
        assert "Nithin" in llm.requests[0]["system"]

    run(scenario())


def test_communication_agent_busy_mode_and_messages():
    async def scenario():
        llm = ScriptedLLM(call(("set_busy", {"busy": True, "minutes": 60, "note": "in class"})),
                          say("Busy for an hour."),
                          call(("get_busy_status", {}), ("list_messages", {"limit": 3})),
                          say("You're busy and have no messages."))
        a, c, tel = comm(llm)
        await a.run(Task("I'm in class for an hour"))
        assert (await c.availability.get()).is_busy()
        result = await a.run(Task("any messages?"))
        assert result.data["get_busy_status"]["busy"] is True
        assert result.data["list_messages"] == {"messages": []}

    run(scenario())


def test_communication_agent_sms_needs_yes():
    async def scenario():
        llm = ScriptedLLM(call(("send_sms", {"to": "+918000000000", "text": "Running late"})), say("Sent."))
        a, c, tel = comm(llm)
        result = await a.run(Task("text Ravi I'm running late"))
        assert tel.sms == []
        await a.confirm(result.needs_confirmation.id, True)
        assert tel.sms == [("+918000000000", "Running late")]

    run(scenario())


# ---- search text in a script the owner doesn't use --------------------------------


def test_foreign_script_spots_cyrillic_but_not_the_owners_scripts():
    from app.agents.base import foreign_script

    assert foreign_script("Бутта Бомма song") == "CYRILLIC"
    for fine in ("Butta Bomma song", "బుట్ట బొమ్మ పాట", "बुट्टा बोम्मा गाना", "café 2026 #1", "", "Ala Vaikunthapurramuloo"):
        assert foreign_script(fine) is None, fine


def test_search_in_a_foreign_script_goes_back_to_the_model_and_nothing_runs():
    ran = []

    async def play(query: str) -> dict:
        ran.append(query)
        return {"playing": query}

    tool = Tool("play_youtube", "Play a video.", params(["query"], query={"type": "string"}), play)
    llm = ScriptedLLM(call(("play_youtube", {"query": "Бутта Бомма song"})),
                      call(("play_youtube", {"query": "Butta Bomma song"})), say("Playing Butta Bomma."))
    agent = ToolLoopAgent(name="t", description="d", instructions="i", llm=llm, tools=[tool])
    result = asyncio.run(agent.run(Task(instruction="బుట్ట బొమ్మ పాట పెట్టు")))
    assert ran == ["Butta Bomma song"]  # only the corrected search ran
    told = [m.content for m in llm.requests[1]["messages"] if m.role == "tool"][-1]
    assert "Cyrillic letters" in told and "call play_youtube again" in told
    assert result.ok


def test_other_text_in_any_script_is_left_alone():
    sent = []

    async def message(text: str) -> dict:
        sent.append(text)
        return {"sent": True}

    tool = Tool("send_note", "Send.", params(["text"], text={"type": "string"}), message)
    agent = ToolLoopAgent(name="t", description="d", instructions="i",
                          llm=ScriptedLLM(call(("send_note", {"text": "Привет"})), say("Sent.")), tools=[tool])
    asyncio.run(agent.run(Task(instruction="send hi in russian")))
    assert sent == ["Привет"]  # only search text is checked: a message can be in any language


# ---- a call that failed is not repeated as it was ---------------------------------------------------------


def _counting_tool(name, result):
    ran = []

    async def handler(**kw):
        ran.append(kw)
        return result(len(ran)) if callable(result) else result

    return Tool(name, "t", params([], name={"type": "string"}, site={"type": "string"}), handler), ran


def test_the_exact_failed_call_is_not_run_again_but_another_way_is():
    open_app, app_ran = _counting_tool("open_app", {"error": "No app called Hotstar is installed."})
    open_site, site_ran = _counting_tool("open_website", {"opened": "https://hotstar.com"})
    llm = ScriptedLLM(call(("open_app", {"name": "Hotstar"})), call(("open_app", {"name": "Hotstar"})),
                      call(("open_website", {"site": "hotstar.com"})), say("Opened Hotstar in the browser."))
    agent = ToolLoopAgent(name="t", description="d", instructions="i", llm=llm, tools=[open_app, open_site])
    result = asyncio.run(agent.run(Task(instruction="open hotstar")))
    assert app_ran == [{"name": "Hotstar"}]  # the repeat was not run
    told = [m.content for m in llm.requests[2]["messages"] if m.role == "tool"][-1]
    assert "already failed" in told and "try a different way" in told
    assert site_ran == [{"site": "hotstar.com"}] and result.summary == "Opened Hotstar in the browser."


def test_a_timeout_gets_one_identical_retry():
    def flaky(n):
        return {"error": "open_app timed out after 15s"} if n == 1 else {"opened": "Chrome"}

    tool, ran = _counting_tool("open_app", flaky)
    llm = ScriptedLLM(call(("open_app", {"name": "Chrome"})), call(("open_app", {"name": "Chrome"})), say("Opened."))
    agent = ToolLoopAgent(name="t", description="d", instructions="i", llm=llm, tools=[tool])
    asyncio.run(agent.run(Task(instruction="open chrome")))
    assert len(ran) == 2  # a timeout may be passing: one more try


def test_same_tool_with_other_arguments_still_runs():
    tool, ran = _counting_tool("open_app", lambda n: {"error": "not installed"} if n == 1 else {"opened": "x"})
    llm = ScriptedLLM(call(("open_app", {"name": "Hotstar"})), call(("open_app", {"name": "JioHotstar"})), say("ok"))
    agent = ToolLoopAgent(name="t", description="d", instructions="i", llm=llm, tools=[tool])
    asyncio.run(agent.run(Task(instruction="open hotstar")))
    assert ran == [{"name": "Hotstar"}, {"name": "JioHotstar"}]
