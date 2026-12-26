"""Coordinator + CoordinatorBrain tests with a scripted fake LLM (no API key needed)."""

import asyncio
import datetime
import json
from dataclasses import replace

from app.agents.base import AgentResult, Confirmation, LLMResponse, Task, Tool, ToolCall, params
from app.agents.coordinator import MAX_TASK_TURNS, RATE_LIMITED, WORKING_LINES, CoordinatorBrain
from app.contracts import HANGUP, CallContext, Turn
from app.db.call_store import MemoryCallStore
from app.voice.container import build_container
from tests.fakes import SETTINGS, FakeSTT, FakeTelephony, FakeTTS


class ScriptedLLM:
    def __init__(self, *responses) -> None:
        self.responses = list(responses)
        self.requests: list[dict] = []

    async def generate(self, *, system, messages, tools):
        self.requests.append({"system": system, "messages": [replace(m) for m in messages], "tools": tools})
        r = self.responses.pop(0)
        if isinstance(r, Exception):
            raise r
        return r


def say(text: str) -> LLMResponse:
    return LLMResponse(text=text, model="fake")


def call(name: str, **args) -> LLMResponse:
    return LLMResponse(tool_calls=[ToolCall(id="c1", name=name, args=args)], model="fake")


class FakeAgent:
    """A specialist that asks to confirm everything, like place_call does."""

    name = "communication"
    description = "Makes phone calls."

    def __init__(self) -> None:
        self.tasks: list[Task] = []
        self.confirmed: list[tuple[str, bool]] = []

    async def run(self, task: Task) -> AgentResult:
        self.tasks.append(task)
        q = "Call +919812345678 and ask: are you free at 6?"
        return AgentResult(ok=True, summary=q, needs_confirmation=Confirmation(id="conf1", question=q))

    async def confirm(self, confirmation_id: str, approved: bool) -> AgentResult:
        self.confirmed.append((confirmation_id, approved))
        return AgentResult(ok=True, summary="Calling now.", data={"place_call": {"call_id": "out_1"}})


NOW = datetime.datetime(2026, 12, 1, 18, 30)


def brain(llm, agents=None, **kw) -> CoordinatorBrain:
    return CoordinatorBrain(llm=llm, agents=agents if agents is not None else [FakeAgent()],
                            owner_name="Hemanth", clock=lambda: NOW, **kw)


def local(language="en-IN", call_id="local_1") -> CallContext:
    return CallContext(call_id=call_id, direction="local", language=language, from_number="local",
                       to_number="local")


def outbound(task="Did you take your evening tablets?", language="te-IN") -> CallContext:
    return CallContext(call_id="out_1", direction="outbound", language=language,
                       from_number="+15550001111", to_number="+919812345678", task=task)


def collect(agen) -> list:
    async def go():
        return [x async for x in agen]

    return asyncio.run(go())


def last_user_content(llm: ScriptedLLM, request: int = -1) -> str:
    return llm.requests[request]["messages"][-1].content


def context_of(llm: ScriptedLLM, request: int = -1) -> dict:
    return json.loads(last_user_content(llm, request).split("Context: ", 1)[1])


# ---- owner talking to the coordinator ----------------------------------------------------


def test_answers_simple_question_itself_with_context():
    llm = ScriptedLLM(say("It's 6:30 PM."))
    out = collect(brain(llm).respond(local(), [], "What time is it in London?"))
    assert out == ["It's 6:30 PM."]
    req = llm.requests[0]
    assert "Hemanth" in req["system"]
    assert {t["name"] for t in req["tools"]} == {  # routine tools are looked up when needed (tool_search.py)
        "ask_communication_agent", "confirm_action", "find_tool", "run_tool",
        "find_contact", "remember", "recall"}  # the other contact and memory tools come with their words
    ctx = context_of(llm)
    assert ctx["now"] == "Tuesday 01 December 2026, 06:30 PM"
    assert ctx["language"] == "English" and ctx["channel"] == "laptop"
    assert last_user_content(llm).startswith("What time is it in London?")


def test_history_starts_with_user_and_merges_roles():
    llm = ScriptedLLM(say("ok"))
    history = [Turn("assistant", "Hi! How can I help?"), Turn("user", "open"), Turn("user", "chrome"),
               Turn("assistant", "Done."), Turn("assistant", "   ")]
    collect(brain(llm).respond(local(), history, "thanks"))
    msgs = llm.requests[0]["messages"]
    assert [(m.role, m.content) for m in msgs[:2]] == [("user", "open chrome"), ("assistant", "Done.")]
    assert msgs[2].role == "user" and msgs[2].content.startswith("thanks")


def test_language_is_passed_on():
    llm = ScriptedLLM(say("నమస్కారం!"))
    collect(brain(llm).respond(local("te-IN"), [], "hello"))
    assert context_of(llm)["language"] == "Telugu"


def test_confirmation_is_remembered_across_turns():
    agent = FakeAgent()
    llm = ScriptedLLM(
        call("ask_communication_agent", instruction="Call +919812345678 and ask if he is free at 6"),
        say("Should I call +919812345678 and ask if he's free at 6?"),
        say("Calling him now."),  # the "yes" itself is applied in code (clear_answer), not by the model
        say("You're welcome."),
    )
    b = brain(llm, [agent])
    ctx = local()

    assert collect(b.respond(ctx, [], "Ask +919812345678 if he's free at 6")) == [
        "Should I call +919812345678 and ask if he's free at 6?"]
    assert agent.tasks[0].instruction.startswith("Call +919812345678")
    assert agent.confirmed == []  # nothing happens before the yes

    history = [Turn("user", "Ask +919812345678 if he's free at 6"),
               Turn("assistant", "Should I call +919812345678 and ask if he's free at 6?")]
    assert collect(b.respond(ctx, history, "yes")) == ["Calling him now."]
    assert agent.confirmed == [("conf1", True)]
    told = [m for m in llm.requests[2]["messages"] if m.role == "user"][-1].content
    assert "already applied" in told and "pending_confirmation" not in context_of(llm, 2)

    collect(b.respond(ctx, history, "thanks"))
    assert "pending_confirmation" not in context_of(llm)  # cleared after confirm_action


def test_pending_confirmation_is_per_call_and_expires():
    llm = ScriptedLLM(call("ask_communication_agent", instruction="call"), say("Should I call?"),
                      say("a"), say("b"))
    b = brain(llm)
    collect(b.respond(local(call_id="A"), [], "call him"))
    collect(b.respond(local(call_id="B"), [], "hi"))
    assert "pending_confirmation" not in context_of(llm)  # other conversation
    b.confirm_ttl = 0
    collect(b.respond(local(call_id="A"), [], "yes"))
    assert "pending_confirmation" not in context_of(llm)  # expired


def test_rate_limit_gives_clear_spoken_message():
    llm = ScriptedLLM(RuntimeError("429 RESOURCE_EXHAUSTED. quota exceeded"))
    assert collect(brain(llm).respond(local("hi-IN"), [], "hello")) == [RATE_LIMITED["hi-IN"]]


def test_other_llm_errors_are_spoken_too():
    llm = ScriptedLLM(RuntimeError("connection reset"))
    (out,) = collect(brain(llm).respond(local(), [], "hello"))
    assert "can't reach" in out


def test_agents_factory_runs_once_on_first_use():
    built = []

    def factory():
        built.append(1)
        return [FakeAgent()]

    b = CoordinatorBrain(llm=ScriptedLLM(say("a"), say("b")), agents=factory, owner_name="H")
    assert built == []
    collect(b.respond(local(), [], "x"))
    collect(b.respond(local(), [], "y"))
    assert built == [1]


def test_owner_opening_and_summary():
    b = brain(ScriptedLLM())
    assert collect(b.opening(local())) == ["Hi! I'm your assistant. How can I help you?"]
    r = asyncio.run(b.summarize(local(), [Turn("user", "open chrome")]))
    assert "open chrome" in r.summary


def test_memory_goes_into_context_for_free():
    from app.brain.memory import InMemoryStore, Memory

    memory = Memory(InMemoryStore())
    asyncio.run(memory.save_contact("owner", "Amma", "+919812345678", "mother"))
    asyncio.run(memory.remember("owner", "Amma takes her tablets at 7 pm."))
    llm = ScriptedLLM(say("Should I call Amma?"))
    collect(brain(llm, memory=memory).respond(local(), [], "Call Amma and ask about her tablets"))
    ctx = context_of(llm)
    assert ctx["known_contacts"] == [{"name": "Amma", "phone": "+919812345678", "relation": "mother"}]
    assert ctx["remembered_facts"] == ["Amma takes her tablets at 7 pm."]
    assert len(llm.requests) == 1  # no extra LLM call for the lookup


def test_memory_failure_never_breaks_the_reply():
    class Broken:
        async def context_for(self, *a):
            raise RuntimeError("firestore down")

    llm = ScriptedLLM(say("Hi!"))
    b = brain(llm)
    b.memory = Broken()
    assert collect(b.respond(local(), [], "hello")) == ["Hi!"]


# ---- the assistant phoning someone else for a task ------------------------------------------


def test_task_call_opening_needs_no_llm():
    llm = ScriptedLLM()
    out = collect(brain(llm).opening(outbound()))
    assert "Hemanth" in out[0] and out[1] == "Did you take your evening tablets?"
    assert llm.requests == []


def test_task_call_never_gets_tools_and_hangs_up_on_end():
    llm = ScriptedLLM(say("ధన్యవాదాలు! [END]"))
    out = collect(brain(llm).respond(outbound(), [Turn("assistant", "intro + task")], "అవును, వేసుకున్నాను"))
    assert out == ["ధన్యవాదాలు!", HANGUP]
    req = llm.requests[0]
    assert req["tools"] == []
    assert "Did you take your evening tablets?" in req["system"] and "Telugu" in req["system"]


def test_task_call_can_ask_again():
    llm = ScriptedLLM(say("Sorry, did you take them?"))
    assert collect(brain(llm).respond(outbound(language="en-IN"), [], "what?")) == ["Sorry, did you take them?"]


def test_task_call_hangs_up_after_max_turns():
    llm = ScriptedLLM(say("Could you repeat?"))
    history = [Turn("user", "hmm")] * (MAX_TASK_TURNS - 1)
    assert collect(brain(llm).respond(outbound(), history, "hmm"))[-1] is HANGUP


def test_task_call_llm_failure_asks_again_instead_of_hanging_up():
    llm = ScriptedLLM(RuntimeError("down"))
    out = collect(brain(llm).respond(outbound(language="en-IN"), [], "yes"))
    assert out == ["Sorry, I couldn't hear you. Could you say that again?"]  # no HANGUP


def test_task_call_llm_failure_on_the_last_turn_says_bye():
    llm = ScriptedLLM(RuntimeError("down"))
    history = [Turn("user", "hmm")] * (MAX_TASK_TURNS - 1)
    out = collect(brain(llm).respond(outbound(language="en-IN"), history, "yes"))
    assert out == ["Thank you! I'll let Hemanth know. Bye!", HANGUP]


def test_task_call_prompt_handles_cut_off_speech_and_asks_for_more():
    llm = ScriptedLLM(say("Okay."))
    collect(brain(llm).respond(outbound(language="en-IN"), [], "yes I"))
    system = llm.requests[0]["system"]
    assert "cut off" in system and "anything else" in system


def test_outbound_without_task_never_reaches_coordinator():
    llm = ScriptedLLM()
    ctx = replace(outbound(language="en-IN"), task=None)
    assert collect(brain(llm).respond(ctx, [], "who is this?"))[-1] is HANGUP
    assert llm.requests == []


def test_task_summary_structured():
    llm = ScriptedLLM(say('```json\n{"summary": "Amma took her tablets.", "answered": true, '
                          '"data": {"took_tablets": true}}\n```'))
    r = asyncio.run(brain(llm).summarize(outbound(), [Turn("assistant", "Did you?"), Turn("user", "yes")]))
    assert r.summary == "Amma took her tablets."
    assert r.outcome == "completed"
    assert r.data == {"took_tablets": True, "reply": "yes"}
    assert "Them: yes" in last_user_content(llm)


def test_task_summary_falls_back_on_bad_json():
    llm = ScriptedLLM(say("not json"))
    r = asyncio.run(brain(llm).summarize(outbound(), [Turn("user", "yes")]))
    assert "Reply: yes" in r.summary and r.data == {"reply": "yes"}


def test_no_answer_summary_needs_no_llm():
    llm = ScriptedLLM()
    r = asyncio.run(brain(llm).summarize(outbound(), []))
    assert r.outcome == "no_answer" and llm.requests == []


# ---- wiring ------------------------------------------------------------------------------------


def test_loads_as_brain_impl_without_container_loop():
    s = replace(SETTINGS, brain_impl="app.agents.coordinator:CoordinatorBrain", gemini_api_key="test",
                voice_mode="simple")
    c = build_container(s, store=MemoryCallStore(), telephony=FakeTelephony(), stt=FakeSTT(), tts=FakeTTS())
    assert isinstance(c.brain.main, CoordinatorBrain)
    assert c.brain.main._coordinator is None  # agents are built on first use, not at startup


# ---- phone safety: calls never get laptop/daily tools -----------------------------------


class NamedAgent(FakeAgent):
    def __init__(self, name: str) -> None:
        super().__init__()
        self.name = name


def inbound_owner(call_id="CA_owner") -> CallContext:
    return CallContext(call_id=call_id, direction="inbound", language="en-IN",
                       from_number="+919999999999", to_number="+15550001111")


def tool_names(llm: ScriptedLLM, request: int = -1) -> set[str]:
    return {t["name"] for t in llm.requests[request]["tools"]}


def test_phone_call_only_gets_communication_and_contact_lookup():
    agents = [NamedAgent("communication"), NamedAgent("laptop"), NamedAgent("daily")]
    llm = ScriptedLLM(say("phone"), say("laptop"))
    b = brain(llm, agents)

    collect(b.respond(inbound_owner(), [], "open chrome"))
    phone = tool_names(llm, 0)
    assert "ask_communication_agent" in phone and "find_contact" in phone
    assert not phone & {"ask_laptop_agent", "ask_daily_agent", "save_contact", "delete_contact",
                        "remember", "recall", "forget"}

    collect(b.respond(local(), [], "open chrome"))  # the laptop still has everything
    assert {"ask_laptop_agent", "ask_daily_agent", "remember"} <= tool_names(llm, 1)


def test_phone_call_does_not_get_remembered_facts():
    from app.brain.memory import InMemoryStore, Memory

    memory = Memory(InMemoryStore())
    asyncio.run(memory.save_contact("owner", "Amma", "+919812345678", "mother"))
    asyncio.run(memory.remember("owner", "Amma takes her tablets at 7 pm."))
    llm = ScriptedLLM(say("ok"), say("ok"))  # a bare "ok" to a request is asked again once
    collect(brain(llm, memory=memory).respond(inbound_owner(), [], "Call Amma about her tablets"))
    ctx = context_of(llm, 0)
    assert ctx["channel"] == "phone call"
    assert "remembered_facts" not in ctx
    assert ctx["known_contacts"][0]["name"] == "Amma"  # needed to place calls


def test_agents_are_built_once_for_both_coordinators():
    built = []

    def factory():
        built.append(1)
        return [NamedAgent("communication"), NamedAgent("laptop")]

    b = CoordinatorBrain(llm=ScriptedLLM(say("a"), say("b")), agents=factory, owner_name="H")
    collect(b.respond(local(), [], "x"))
    collect(b.respond(inbound_owner(), [], "y"))
    assert built == [1]


# ---- multi-step requests -------------------------------------------------------------------


class PlainAgent:
    """A specialist that just does the job and reports back."""

    def __init__(self, name: str, summary: str, data: dict | None = None) -> None:
        self.name, self.description = name, f"The {name} agent."
        self.summary, self.data = summary, data or {}
        self.tasks: list[Task] = []

    async def run(self, task: Task) -> AgentResult:
        self.tasks.append(task)
        return AgentResult(ok=True, summary=self.summary, data=self.data)

    async def confirm(self, confirmation_id, approved):
        return AgentResult(ok=False, summary="nothing pending")


def test_dependent_steps_run_in_order_with_real_values():
    daily = PlainAgent("daily", "You're free from 5 pm to 7 pm.", {"free": "17:00-19:00"})
    comm = FakeAgent()
    llm = ScriptedLLM(
        call("ask_daily_agent", instruction="When am I free this evening?"),
        call("ask_communication_agent", instruction="Text +919812345678: I'm free at 5 pm, call me."),
        say("You're free at 5. Should I text Ravi that you're free at 5 pm?"),
    )
    out = collect(brain(llm, [daily, comm]).respond(local(), [], "Check when I'm free and text Ravi"))
    assert out == ["You're free at 5. Should I text Ravi that you're free at 5 pm?"]
    assert daily.tasks[0].instruction == "When am I free this evening?"
    assert "5 pm" in comm.tasks[0].instruction  # second step used the first step's result
    second_request = llm.requests[1]["messages"]
    assert any(m.role == "tool" and "17:00-19:00" in m.content for m in second_request)
    assert {t["name"] for t in llm.requests[0]["tools"]} >= {"ask_daily_agent", "ask_communication_agent"}


def test_after_yes_the_remaining_steps_are_finished():
    comm, daily = FakeAgent(), PlainAgent("daily", "Reminder set for 6 pm.")
    llm = ScriptedLLM(
        call("ask_communication_agent", instruction="Call +919812345678, ask if free at 6"),
        say("Should I call Ravi and ask if he's free at 6?"),
        call("ask_daily_agent", instruction="Remind me at 6 pm to meet Ravi"),
        say("Calling Ravi now, and I've set a reminder for 6."),
    )
    b = brain(llm, [comm, daily])
    request = "Ask Ravi if he's free at 6, then remind me at 6 to meet him"
    collect(b.respond(local(), [], request))
    out = collect(b.respond(local(), [Turn("user", request), Turn("assistant", "Should I call Ravi...?")], "yes"))
    assert out == ["Calling Ravi now, and I've set a reminder for 6."]
    told = [m for m in llm.requests[2]["messages"] if m.role == "user"][-1].content
    assert request in told  # the model is told the original request, to finish what's left
    assert comm.confirmed == [("conf1", True)] and daily.tasks  # step after the confirmation ran


def test_new_confirmation_after_yes_keeps_the_original_request():
    comm = FakeAgent()
    llm = ScriptedLLM(
        call("ask_communication_agent", instruction="call A"), say("Call A?"),
        call("ask_communication_agent", instruction="call B"), say("Done A. Call B too?"),
        say("ok"),
    )
    b = brain(llm, [comm])
    collect(b.respond(local(), [], "Call A, then call B"))
    collect(b.respond(local(), [], "yes"))
    collect(b.respond(local(), [], "what was that about then"))
    assert context_of(llm)["pending_confirmation"]["original_request"] == "Call A, then call B"


def test_unrelated_question_does_not_inherit_the_old_request():
    comm = FakeAgent()
    llm = ScriptedLLM(
        call("ask_communication_agent", instruction="call A"), say("Call A?"),
        call("ask_communication_agent", instruction="call B"), say("Call B?"),
        say("ok"),
    )
    b = brain(llm, [comm])
    collect(b.respond(local(), [], "Call A"))
    collect(b.respond(local(), [], "Actually, call B"))  # no confirm_action: a new request
    collect(b.respond(local(), [], "what was that about then"))
    assert context_of(llm)["pending_confirmation"]["original_request"] == "Actually, call B"


def test_too_many_steps_gets_a_clear_spoken_message():
    daily = PlainAgent("daily", "ok")
    llm = ScriptedLLM(*[call("ask_daily_agent", instruction=f"step {i}") for i in range(10)])
    out = collect(brain(llm, [daily]).respond(local("te-IN"), [], "do everything"))
    assert out == ["అదంతా ఒకేసారి పూర్తి చేయలేకపోయాను. ముందు ఏది చేయమంటారు?"]
    assert len(daily.tasks) == 10


def test_confirmation_reply_is_always_a_question():
    llm = ScriptedLLM(call("ask_communication_agent", instruction="Call Amma"),
                      say("అమ్మకు ఫోన్ చేసి కనుక్కుంటాను."))  # sounds like it's already calling
    out = collect(brain(llm).respond(local("te-IN"), [], "Ammaki phone chey"))
    assert out == ["అమ్మకు ఫోన్ చేసి కనుక్కుంటాను. ముందుకు వెళ్ళమంటారా?"]


def test_proper_question_and_plain_answers_are_left_alone():
    llm = ScriptedLLM(call("ask_communication_agent", instruction="Call Amma"), say("Should I call Amma?"),
                      say("It's 6 pm."))
    b = brain(llm)
    assert collect(b.respond(local(), [], "call amma")) == ["Should I call Amma?"]
    assert collect(b.respond(local(call_id="other"), [], "time in London?")) == ["It's 6 pm."]


# ---- speed: common one-step tools called by the coordinator itself ------------------------


class ToolAgent(FakeAgent):
    def __init__(self, name: str, tools: list[str]) -> None:
        super().__init__()
        self.name = name
        self.ran: list[tuple[str, dict]] = []

        def handler_for(tool_name):
            async def handler(**args):
                self.ran.append((tool_name, args))
                return {"done": tool_name, **args}
            return handler

        close_confirm = {"close_app": "Close {name}?"}
        self.tools = {t: Tool(t, f"{t} tool", params([], site={"type": "string"}, name={"type": "string"},
                                                     browser={"type": "string"}),
                              handler_for(t), confirm=close_confirm.get(t)) for t in tools}


def test_laptop_coordinator_calls_common_tools_itself_but_phone_does_not():
    laptop = ToolAgent("laptop", ["open_website", "play_youtube", "close_app", "find_file", "move_file", "fill_form"])
    daily = ToolAgent("daily", ["set_reminder", "list_emails", "open_email", "send_email"])
    comms = ToolAgent("communication", ["place_call"])
    llm = ScriptedLLM(say("a"), say("b"))
    b = brain(llm, [comms, laptop, daily])

    collect(b.respond(local(), [], "x"))
    names = tool_names(llm, 0)
    assert {"open_website", "play_youtube", "close_app"} <= names
    # every tool of these agents is the laptop coordinator's own, sent when the request needs it (tool_words.py)
    assert {"open_email", "move_file", "fill_form", "send_email", "place_call"} <= set(b.coordinator.tools)
    assert not names & {"move_file", "place_call", "ask_laptop_agent", "ask_daily_agent"}  # no second AI for them

    collect(b.respond(inbound_owner(), [], "x"))
    assert not tool_names(llm, 1) & {"open_website", "close_app", "set_reminder", "open_email"}


def test_open_youtube_in_brave_takes_two_llm_calls():
    laptop = ToolAgent("laptop", ["open_website"])
    llm = ScriptedLLM(call("open_website", site="youtube.com", browser="Brave"), say("Opened YouTube in Brave."))
    reply = collect(brain(llm, [laptop]).respond(local(), [], "open YouTube in Brave"))
    assert reply == ["Opened YouTube in Brave."]
    assert laptop.ran == [("open_website", {"site": "youtube.com", "browser": "Brave"})]
    assert len(llm.requests) == 2  # coordinator -> tool -> coordinator; no specialist round-trips


def test_risky_fast_tool_still_asks_first():
    laptop = ToolAgent("laptop", ["close_app"])
    close = LLMResponse(tool_calls=[ToolCall(id="c1", name="close_app", args={"name": "Chrome"})], model="fake")
    llm = ScriptedLLM(close)
    b = brain(llm, [laptop])
    reply = collect(b.respond(local(), [], "close Chrome"))
    assert reply[0].endswith("?") and laptop.ran == []  # nothing closed before a yes


def test_prompt_says_dont_restart_tasks_on_ok_or_good():
    llm = ScriptedLLM(say("Great."))
    collect(brain(llm).respond(local(), [], "Good."))
    system = llm.requests[0]["system"]
    assert '"Ok", "good"' in system and "never repeat or start a task" in system


def test_prompt_limits_web_search_and_knows_gmail_setup():
    llm = ScriptedLLM(say("ok"))
    collect(brain(llm).respond(local(), [], "how do I connect Google?"))
    system = " ".join(llm.requests[0]["system"].split())
    assert "Use web_search only when" in system and "never for questions about you" in system
    assert "python -m app.tools.google" in system and "open_website with the name" in system


def test_google_not_connected_explains_the_fix():
    from app.tools.google import NOT_CONNECTED

    msg = NOT_CONNECTED["error"]
    assert "python -m app.tools.google" in msg and "docs/TOOLS.md" in msg and "don't search the web" in msg


# ---- instant replies: simple commands skip the second LLM call -----------------------------------


class OpenerAgent(FakeAgent):
    def __init__(self, result: dict) -> None:
        super().__init__()
        self.name = "laptop"

        async def open_website(site: str, browser: str = "") -> dict:
            return result

        self.tools = {"open_website": Tool("open_website", "Open a site.",
                                           params(["site"], site={"type": "string"},
                                                  browser={"type": "string"}), open_website)}


def test_simple_command_replies_without_a_second_llm_call():
    llm = ScriptedLLM(call("open_website", site="YouTube", browser="brave"))
    b = brain(llm, [OpenerAgent({"opened": "https://www.youtube.com", "browser": "brave"})])
    assert collect(b.respond(local(), [], "open YouTube in Brave")) == ["Opening YouTube in Brave."]
    assert len(llm.requests) == 1


def test_multi_step_error_or_other_language_still_use_the_llm():
    for text, result, ctx in [
        ("open YouTube and then text Ravi", {"opened": "https://www.youtube.com"}, local()),
        ("open YouTube", {"error": "not a web address"}, local()),
        ("open YouTube", {"opened": "https://www.youtube.com", "note": "Brave isn't installed"}, local()),
        ("YouTube open cheyyi", {"opened": "https://www.youtube.com"}, local(language="ta-IN")),
        ("YouTube ఓపెన్ చేసి తర్వాత పాట ప్లే చేయి", {"opened": "https://www.youtube.com"}, local(language="te-IN")),
    ]:
        llm = ScriptedLLM(call("open_website", site="YouTube"), say("LLM reply"))
        b = brain(llm, [OpenerAgent(result)])
        assert collect(b.respond(ctx, [], text)) == ["LLM reply"], text
        assert len(llm.requests) == 2


def test_instant_reply_sentences():
    from app.agents.instant import instant_reply, single_request

    def c(tool, **args):
        return ToolCall(id="x", name=tool, args=args)

    assert instant_reply([(c("open_app", name="chrome"), {"opened": "Chrome"})]) == "Opening Chrome."
    assert instant_reply([(c("set_volume", level=33), {"volume": 30})]) == "Volume set to 30."
    assert instant_reply([(c("set_reminder", text="drink water"), {"id": "r1", "when": "today at 17:30"})]) == \
        "Reminder set for today at 17:30: drink water."
    assert instant_reply([(c("play_youtube", query="lofi"), {"playing": "x"}),
                          (c("set_volume", level=20), {"volume": 20})]) == \
        "Playing lofi on YouTube. Volume set to 20."
    assert instant_reply([(c("find_file", name="cv"), {"files": []})]) is None  # not a simple tool
    assert instant_reply([(c("open_app", name="x"), {"error": "no app"})]) is None
    assert single_request("Jarvis, open YouTube") and not single_request("open YouTube and play lofi")
    assert instant_reply([(c("open_browser_profile", profile="surya"), {"opened": "chrome", "profile": "Surya"})]) \
        == "Opening Chrome in the Surya profile."


def test_instant_reply_in_telugu_and_hindi():
    from app.agents.instant import instant_reply, single_request

    def c(tool, **args):
        return ToolCall(id="x", name=tool, args=args)

    assert instant_reply([(c("open_website", site="YouTube"), {"opened": "u"})], "te-IN") == "YouTube ఓపెన్ చేశాను."
    assert instant_reply([(c("open_app", name="chrome"), {"opened": "Chrome"})], "hi-IN") == "Chrome खोल दिया।"
    assert instant_reply([(c("play_youtube", query="lofi"), {"playing": "x"})], "te-IN") == \
        "YouTube లో lofi ప్లే చేస్తున్నాను."
    assert instant_reply([(c("set_volume", level=3), {"volume": 3}), (c("toggle_mute"), {"toggled_mute": True})],
                         "te-IN") == "సరే, అయిపోయింది."
    assert instant_reply([(c("open_app", name="x"), {"error": "no app"})], "te-IN") is None
    assert instant_reply([(c("open_app", name="x"), {"opened": "X"})], "ta-IN") is None  # no fixed Tamil yet
    assert not single_request("YouTube ఓపెన్ చేసి తర్వాత పాట ప్లే చేయి")
    assert not single_request("YouTube kholo aur gaana chalao")


def test_more_instant_replies():
    from app.agents.instant import instant_reply

    def c(tool, **args):
        return ToolCall(id="x", name=tool, args=args)

    assert instant_reply([(c("open_file", path="it"), {"opened": "plan.pdf"})]) == "Opening plan.pdf."
    assert instant_reply([(c("take_screenshot"), {"saved": "a.png", "copied": True})]) == (
        "Screenshot saved in your Screenshots folder and copied.")  # where it went: the owner looked in vain
    assert instant_reply([(c("battery_status"), {"battery": True, "percent": 64, "charging": True})]) == \
        "Battery is at 64%, charging."
    on_battery = {"battery": True, "percent": 80, "charging": False, "time_left": "2 h 30 min"}
    assert instant_reply([(c("battery_status"), on_battery)]) == "Battery is at 80%, about 2 h 30 min left."
    low = {"battery": True, "percent": 9, "charging": False, "note": "The battery is low: plug in the charger soon."}
    assert instant_reply([(c("battery_status"), low)]) is None  # a warning: the LLM says it properly
    assert instant_reply([(c("battery_status"), {"battery": True, "percent": 64})], "te-IN") == "బ్యాటరీ 64% ఉంది."
    assert instant_reply([(c("open_file", path="it"), {"opened": "plan.pdf"})], "hi-IN") == "plan.pdf खोल दिया।"
    assert instant_reply([(c("send_file_to_my_phone"), {"sent_to_phone": "a.png"})]) == "Sent a.png to your phone."
    assert instant_reply([(c("lock_screen"), {"locked": True})]) == "Locked."


def test_telugu_command_replies_without_a_second_llm_call():
    llm = ScriptedLLM(call("open_website", site="YouTube"))
    b = brain(llm, [OpenerAgent({"opened": "https://www.youtube.com"})])
    assert collect(b.respond(local(language="te-IN"), [], "YouTube ఓపెన్ చేయి")) == ["YouTube ఓపెన్ చేశాను."]
    assert len(llm.requests) == 1


def test_owner_is_addressed_as_sir():
    llm = ScriptedLLM(say("Done, sir."))
    b = brain(llm, owner_address="sir")
    collect(b.respond(local(), [], "hi"))
    system = llm.requests[0]["system"]
    assert 'Call Hemanth "sir" now and then' in system and "never by their" in system
    plain = ScriptedLLM(say("Hi."))
    collect(brain(plain).respond(local(), [], "hi"))
    assert '"sir" now and then' not in plain.requests[0]["system"]


# ---- talker / doer: slow requests finish in the background (GAIA plan #1) -------------------------


class SlowLLM(ScriptedLLM):
    def __init__(self, delay, *responses):
        super().__init__(*responses)
        self.delay = delay

    async def generate(self, **kw):
        await asyncio.sleep(self.delay)
        return await super().generate(**kw)


def test_quick_requests_answer_as_before_even_with_an_announcer():
    announced = []
    b = brain(ScriptedLLM(say("It's 5 pm.")), owner_address="sir")
    b.announce = lambda text, lang: announced.append(text)
    assert collect(b.respond(local(), [], "what time is it in London")) == ["It's 5 pm."]
    assert announced == []


def test_slow_request_says_on_it_then_announces_the_result():
    async def scenario():
        announced = []
        b = brain(SlowLLM(0.2, say("The cheapest train is the Telangana Express at 8 am.")), owner_address="sir")
        b.quick_seconds = 0.05
        b.announce = lambda text, lang: announced.append((text, lang))
        out = [x async for x in b.respond(local(), [], "find the cheapest train to Delhi on Friday")]
        assert out in [[w] for w in WORKING_LINES["en-IN"]]
        assert b.background_tasks() == 1 and announced == []
        await asyncio.sleep(0.3)
        assert announced == [("The cheapest train is the Telangana Express at 8 am.", "en-IN")]
        assert b.background_tasks() == 0

    asyncio.run(scenario())


def test_async_announcer_is_kept_alive_until_it_finishes():
    async def scenario():
        spoken, release = [], asyncio.Event()

        async def speak(text, lang):  # e.g. the voice loop: speaking takes a while
            await release.wait()
            spoken.append(text)

        b = brain(SlowLLM(0.1, say("Your report is ready.")), owner_address="sir")
        b.quick_seconds = 0.02
        b.announce = speak
        [x async for x in b.respond(local(), [], "make my weekly report")]
        await asyncio.sleep(0.2)
        assert len(b._announcing) == 1 and spoken == []  # held, not left to the garbage collector
        release.set()
        await asyncio.sleep(0.01)
        assert spoken == ["Your report is ready."] and not b._announcing

    asyncio.run(scenario())


def test_background_reply_in_telugu_and_phone_calls_never_background():
    async def scenario():
        b = brain(SlowLLM(0.1, say("మూడు రైళ్లు ఉన్నాయి."), say("ok")))  # not a bare "సరే": that is asked again
        b.quick_seconds = 0.01
        b.announce = lambda text, lang: None
        out = [x async for x in b.respond(local(language="te-IN"), [], "ట్రైన్ వెతుకు")]
        assert out in [[w] for w in WORKING_LINES["te-IN"]]
        await asyncio.sleep(0.15)
        phone = CallContext(call_id="in_1", direction="inbound", language="en-IN", from_number="+91",
                            to_number="+1")
        b.llm.delay = 0.05
        assert [x async for x in b.respond(phone, [], "hi")] == ["ok"]  # waited, no "on it"

    asyncio.run(scenario())


def test_interrupted_before_handing_off_cancels_the_work():
    async def scenario():
        b = brain(SlowLLM(0.3, say("done")))
        b.quick_seconds = 1.0
        announced = []
        b.announce = lambda text, lang: announced.append(text)
        gen = b.respond(local(), [], "do something slow")
        step = asyncio.ensure_future(gen.__anext__())
        await asyncio.sleep(0.05)
        step.cancel()  # the owner talked over it
        await asyncio.gather(step, return_exceptions=True)
        await gen.aclose()
        await asyncio.sleep(0.4)
        assert announced == [] and b.background_tasks() == 0

    asyncio.run(scenario())


def test_time_question_is_answered_without_gemini():
    llm = ScriptedLLM()  # no responses: any LLM call would fail
    b = brain(llm, owner_address="sir")
    assert collect(b.respond(local("te-IN"), [], "Time ఎంత?")) == [
        f"ఇప్పుడు సమయం {NOW.strftime('%I:%M %p').lstrip('0')}, sir."]
    assert llm.requests == []
