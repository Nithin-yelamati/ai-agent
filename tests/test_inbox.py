"""Inbox (GAIA plan #2): what the owner says while a background request runs joins that request."""

import asyncio

from app.agents.base import AgentResult, Task
from app.agents.coordinator import Inbox, InboxLLM, inbox_note
from app.contracts import CallContext
from tests.test_coordinator import FakeAgent, ScriptedLLM, brain, call, local, say


class SlowLLM(ScriptedLLM):
    def __init__(self, delay, *responses):
        super().__init__(*responses)
        self.delay = delay

    async def generate(self, **kw):
        await asyncio.sleep(self.delay)
        return await super().generate(**kw)


class WebAgent:
    """A specialist that just does the job (no confirmation)."""

    name = "web"
    description = "Does things on websites."

    def __init__(self) -> None:
        self.tasks: list[Task] = []

    async def run(self, task: Task) -> AgentResult:
        self.tasks.append(task)
        return AgentResult(ok=True, summary="Cheapest: Telangana Express, 8 am, Rs 900.")

    async def confirm(self, confirmation_id: str, approved: bool) -> AgentResult:
        return AgentResult(ok=False, summary="nothing to confirm")


def slow_brain(llm, agents=None):
    b = brain(llm, agents=agents if agents is not None else [WebAgent()], owner_address="sir")
    b.quick_seconds = 0.05
    announced: list[str] = []
    b.announce = lambda text, lang: announced.append(text)
    return b, announced


async def ask(b, text, ctx=None):
    return [x async for x in b.respond(ctx or local(), [], text)]


def last_user_text(request) -> str:
    return [m for m in request["messages"] if m.role == "user"][-1].content


def test_added_mid_task_is_read_before_the_next_step():
    async def scenario():
        llm = SlowLLM(0.5, call("ask_web_agent", instruction="Find the cheapest train to Delhi on Friday"),
                      say("The cheapest train is the Telangana Express at 8 am, and Spotify is open."))
        b, announced = slow_brain(llm)
        assert await ask(b, "find the cheapest train to Delhi on Friday") == [
            "On it, sir. I'll tell you when it's done."]
        await asyncio.sleep(0.1)  # step 1 is still thinking
        assert await ask(b, "also open Spotify") == ["Okay, sir, I'll do that too."]
        await until(lambda: announced and b.background_tasks() == 0)

        assert len(llm.requests) == 2  # no extra LLM call: it rode along with step 2
        assert last_user_text(llm.requests[1]) == inbox_note("Hemanth", ["also open Spotify"])
        assert announced == ["The cheapest train is the Telangana Express at 8 am, and Spotify is open."]
        assert b.background_tasks() == 0 and b._inboxes == {}

    asyncio.run(scenario())


def test_added_after_the_last_step_gets_one_more_round():
    async def scenario():
        llm = SlowLLM(0.5, say("The cheapest train is at 8 am."),
                      say("The cheapest train is at 8 am, and I set an alarm for 7."))
        b, announced = slow_brain(llm)
        await ask(b, "find the cheapest train to Delhi")
        await asyncio.sleep(0.1)  # its only step is running: too late to ride along
        await ask(b, "and set an alarm for 7")
        await ask(b, "and lower the volume")
        await until(lambda: announced and b.background_tasks() == 0)

        assert len(llm.requests) == 2
        second = llm.requests[1]["messages"]
        assert second[-2].role == "assistant" and second[-2].content == "The cheapest train is at 8 am."
        assert second[-1].content == inbox_note("Hemanth", ["and set an alarm for 7", "and lower the volume"])
        assert announced == ["The cheapest train is at 8 am, and I set an alarm for 7."]  # one announcement

    asyncio.run(scenario())


def test_after_the_job_is_done_a_new_message_is_a_new_request():
    async def scenario():
        llm = SlowLLM(0.1, say("Found it."), say("It's 5 pm."))
        b, announced = slow_brain(llm)
        await ask(b, "find the train")
        await until(lambda: announced and b._inboxes == {})
        assert announced == ["Found it."]
        llm.delay = 0.0
        assert await ask(b, "what time is it in London") == ["It's 5 pm."]  # answered, not "I'll do that too"

    asyncio.run(scenario())


def test_quick_replies_and_phone_calls_have_no_inbox():
    async def scenario():
        b, _ = slow_brain(ScriptedLLM(say("Opened YouTube."), say("Hi")))
        b.quick_seconds = 1.0
        assert await ask(b, "open youtube") == ["Opened YouTube."]
        assert b._inboxes == {}
        phone = CallContext(call_id="in_1", direction="inbound", language="en-IN", from_number="+91",
                            to_number="+1")
        assert await ask(b, "hi", phone) == ["Hi"]
        assert b._inboxes == {}

    asyncio.run(scenario())


def test_each_conversation_has_its_own_inbox():
    async def scenario():
        llm = SlowLLM(0.5, say("Found it."), say("It's 5 pm."))
        b, _ = slow_brain(llm)
        await ask(b, "find the train", local(call_id="local_1"))
        await asyncio.sleep(0.08)
        out = await ask(b, "what time is it in London", local(call_id="local_2"))
        assert out == ["On it, sir. I'll tell you when it's done."]  # its own request, not an addition
        await until(lambda: b.background_tasks() == 0)

    asyncio.run(scenario())


def test_added_in_telugu_gets_a_telugu_reply():
    async def scenario():
        b, _ = slow_brain(SlowLLM(0.5, say("సరే"), say("అయింది")))
        await ask(b, "ట్రైన్ వెతుకు", local(language="te-IN"))
        await asyncio.sleep(0.08)
        assert await ask(b, "స్పాటిఫై కూడా ఓపెన్ చెయ్", local(language="te-IN")) == [
            "సరే, sir, అది కూడా చేస్తాను."]
        await until(lambda: b.background_tasks() == 0)

    asyncio.run(scenario())


def test_waiting_for_a_yes_keeps_the_added_items_for_after_it():
    async def scenario():
        comm = FakeAgent()  # asks to confirm, like place_call
        llm = SlowLLM(0.5, call("ask_communication_agent", instruction="Call Amma and ask about dinner"),
                      say("Should I call Amma and ask about dinner?"))
        b, announced = slow_brain(llm, [comm])
        await ask(b, "call Amma and ask if she had dinner")
        await until(lambda: len(llm.requests) == 1)  # step 1 answered (a request is counted when it answers)
        await asyncio.sleep(0.1)  # step 2 (the question) is running: 0.5 s, so 0.4 s of margin
        await ask(b, "also text Ravi I'm late")
        await until(lambda: announced)

        assert announced == ["Should I call Amma and ask about dinner?"]  # the question comes first
        assert len(llm.requests) == 2  # no extra round while waiting for the yes
        pending = b._get_pending("local_1")
        assert pending["original_request"].endswith("Also: also text Ravi I'm late")

    asyncio.run(scenario())


class GatedLLM(ScriptedLLM):
    """Answers only once the test opens the gate: the order of events doesn't depend on how busy the laptop is
    (fixed sleeps here failed now and then)."""

    def __init__(self, *responses) -> None:
        super().__init__(*responses)
        self.gate = asyncio.Event()

    async def generate(self, **kw):
        await self.gate.wait()
        return await super().generate(**kw)


async def until(condition, limit: float = 3.0) -> None:
    deadline = asyncio.get_running_loop().time() + limit
    while not condition():
        assert asyncio.get_running_loop().time() < deadline, "timed out waiting"
        await asyncio.sleep(0.01)


def test_failed_extra_round_keeps_the_first_answer():
    async def scenario():
        llm = GatedLLM(say("The cheapest train is at 8 am."), RuntimeError("503"))
        b, announced = slow_brain(llm)
        await ask(b, "find the train")  # Gemini hasn't answered within quick_seconds: it runs in the background
        await ask(b, "and set an alarm")  # joins that request
        llm.gate.set()  # now the first answer comes; the extra round for "and set an alarm" fails (503)
        await until(lambda: len(llm.requests) == 2 and announced)
        await asyncio.sleep(0.05)  # nothing else is announced after
        assert announced == ["The cheapest train is at 8 am."]

    asyncio.run(scenario())


def test_inbox_llm_does_nothing_outside_a_background_request():
    inner = ScriptedLLM(say("ok"))
    llm = InboxLLM(inner, "Hemanth")
    asyncio.run(llm.generate(system="s", messages=[], tools=[]))
    assert inner.requests[0]["messages"] == []


def test_inbox_keeps_everything_it_received():
    async def scenario():
        box = Inbox()
        box.put("a")
        box.put("b")
        assert box.take_all() == ["a", "b"] and box.take_all() == []
        assert box.received == ["a", "b"]

    asyncio.run(scenario())
