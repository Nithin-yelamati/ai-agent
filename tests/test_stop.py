""""Jarvis, stop" (GAIA plan #3): cancels the running background request, not just the speech."""

import asyncio

from app.agents.base import AgentResult, Task
from app.agents.coordinator import WORKING_LINES, is_stop
from app.contracts import CallContext
from tests.test_coordinator import ScriptedLLM, call, local, say
from tests.test_inbox import SlowLLM, ask, slow_brain


def test_is_stop_only_for_a_plain_stop():
    for text in ["stop", "Stop.", "Jarvis, stop", "hey jarvis stop it", "cancel", "cancel that", "cancel the task",
                 "stop everything", "never mind", "forget it", "okay stop stop", "no, stop", "abort",
                 "ruko", "ruk jao", "band karo", "रुको", "रुक जाओ", "बस", "ఆపు", "ఆపేయ్", "వద్దు", "సార్ ఆపండి",
                 "aapu", "vaddu"]:
        assert is_stop(text), text
    for text in ["stop the music", "cancel my 4 pm meeting", "stop the timer", "don't call Ravi", "ok", "no",
                 "wait", "what time is it", "", "bus timings to Hyderabad", "also open Spotify",
                 "please stop sending messages to Ravi from now on okay"]:
        assert not is_stop(text), text


class SlowWebAgent:
    """Takes a while, like a website task; records whether it finished."""

    name = "web"
    description = "Does things on websites."

    def __init__(self, seconds=0.5) -> None:
        self.seconds = seconds
        self.started: list[str] = []
        self.finished: list[str] = []
        self.cancelled = False

    async def run(self, task: Task) -> AgentResult:
        self.started.append(task.instruction)
        try:
            await asyncio.sleep(self.seconds)
        except asyncio.CancelledError:
            self.cancelled = True
            raise
        self.finished.append(task.instruction)
        return AgentResult(ok=True, summary="Booked the 8 am train.")

    async def confirm(self, confirmation_id: str, approved: bool) -> AgentResult:
        return AgentResult(ok=False, summary="nothing to confirm")


def test_stop_cancels_the_running_request():
    async def scenario():
        web = SlowWebAgent()
        llm = SlowLLM(0.05, call("ask_web_agent", instruction="Book the cheapest train to Delhi"),
                      say("Booked the 8 am train."))
        b, announced = slow_brain(llm, [web])
        b.quick_seconds = 0.02
        assert await ask(b, "book the cheapest train to Delhi") in [[w] for w in WORKING_LINES["en-IN"]]
        await asyncio.sleep(0.15)  # the web agent is working
        assert web.started and not web.finished
        assert await ask(b, "Jarvis, stop") == ["Okay, sir, I've stopped that."]
        await asyncio.sleep(0.6)

        assert web.cancelled and web.finished == []  # stopped mid-way, never finished
        assert len(llm.requests) == 1  # no more steps after the stop
        assert announced == []  # and nothing announced
        assert b.background_tasks() == 0 and b._jobs == {} and b._inboxes == {}

    asyncio.run(scenario())


def test_stop_never_goes_into_the_inbox():
    async def scenario():
        llm = SlowLLM(0.3, say("Found it."))
        b, announced = slow_brain(llm)
        await ask(b, "find the train")
        await asyncio.sleep(0.1)
        assert await ask(b, "ruk jao") == ["Okay, sir, I've stopped that."]
        await asyncio.sleep(0.4)
        assert announced == [] and llm.responses == [say("Found it.")]  # cancelled mid-step: no more LLM calls
        assert not any("ruk jao" in m.content for r in llm.requests for m in r["messages"])  # not in the inbox

    asyncio.run(scenario())


def test_after_stop_the_next_message_is_a_new_request():
    async def scenario():
        llm = SlowLLM(0.3, say("It's 5 pm."))  # the stopped request never gets an answer
        b, _ = slow_brain(llm)
        await ask(b, "find the train")
        await asyncio.sleep(0.1)
        await ask(b, "stop")
        llm.delay = 0.0
        assert await ask(b, "what time is it in London") == ["It's 5 pm."]  # answered now, not added to the stopped job

    asyncio.run(scenario())


def test_stop_in_telugu_and_hindi():
    async def scenario():
        for lang, word, reply in [("te-IN", "ఆపు", "సరే, sir, అది ఆపేశాను."),
                                  ("hi-IN", "रुको", "ठीक है, sir, मैंने वह रोक दिया।")]:
            b, announced = slow_brain(SlowLLM(0.3, say("done")))
            await ask(b, "ట్రైన్ వెతుకు", local(language=lang))
            await asyncio.sleep(0.1)
            assert await ask(b, word, local(language=lang)) == [reply]
            await asyncio.sleep(0.3)
            assert announced == []

    asyncio.run(scenario())


def test_stop_with_nothing_running_goes_to_the_coordinator():
    """Nothing in the background: "stop" is a normal request (e.g. pause the music, or answer a question)."""
    llm = ScriptedLLM(say("Okay."))
    b, _ = slow_brain(llm)
    b.quick_seconds = 1.0
    assert asyncio.run(ask(b, "stop")) == ["Okay."]
    assert len(llm.requests) == 1


def test_stop_only_cancels_its_own_conversation():
    async def scenario():
        llm = SlowLLM(0.3, say("Found the flight."))  # only "b" gets that far
        b, announced = slow_brain(llm)
        await ask(b, "find the train", local(call_id="a"))
        await ask(b, "find the flight", local(call_id="b"))
        await asyncio.sleep(0.1)
        await ask(b, "stop", local(call_id="a"))
        await asyncio.sleep(0.5)
        assert announced == ["Found the flight."]
        assert llm.requests[0]["messages"][-1].content.startswith("find the flight")

    asyncio.run(scenario())


def test_phone_calls_are_never_stopped_this_way():
    llm = ScriptedLLM(say("Okay, I won't."))
    b, _ = slow_brain(llm)
    phone = CallContext(call_id="in_1", direction="inbound", language="en-IN", from_number="+91", to_number="+1")
    assert asyncio.run(ask(b, "stop", phone)) == ["Okay, I won't."]


def test_stop_background_reports_whether_something_was_running():
    b, _ = slow_brain(ScriptedLLM())
    assert b.stop_background("local_1") is False
