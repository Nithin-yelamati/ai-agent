# ruff: noqa: E501  (tables of phrases)
"""The owner's log of 19 Dec 2026, 11:41-11:45: Jarvis answered its own voice, a stray "No." cut off a message already
approved, and a message that couldn't be sent was never said to have failed. No window, key or network is touched."""

from __future__ import annotations

import asyncio

import pytest

from app.agents.base import SAID, Tool, ToolCall, params
from app.agents.coordinator import clear_answer, failure, may_approve
from app.agents.instant import instant_reply
from app.desktop.assistant import State, interrupts_silent_work, repeats, without_own_voice
from app.desktop.window_words import window_command
from app.tools import whatsapp
from app.voice.stt import Transcript
from tests.test_agents import ScriptedLLM, call, say
from tests.test_coordinator import brain as build
from tests.test_coordinator import local
from tests.test_desktop import EchoBrain, make, until
from tests.test_desktop import say as hear

ASK = 'Send this WhatsApp to Nithin home: "hello"?'


# ---- its own voice, heard back seconds later ------------------------------------------------------------------

@pytest.mark.parametrize("heard, said", [
    ("Opening WhatsApp.", "Opening WhatsApp."),
    ("Could you please repeat the exact message you want to send?", "Could you please repeat the exact message you want to send?"),
    ("The exact message you said is", "The exact message to send is “hello”."),
    ("Send us WhatsApp.", ASK), ("You would like to send", "Could you clarify the exact text you’d like to send, sir?"),
    ("Yes or no?", "Yes or no?"), ("క్రోమ్ ఓపెన్ చేశాను", "క్రోమ్ ఓపెన్ చేశాను.")])
def test_our_own_sentences_are_not_the_owner(heard, said):
    assert repeats(heard, said) and without_own_voice(heard, ["Okay.", said]) == ""


@pytest.mark.parametrize("heard, said", [
    ("Nithin home", "Do you want Nithin home or Nithin Office?"), ("Nithin office chat", "Nithin home or Nithin office chat?"),
    ("Yes.", ASK), ("No.", "Yes or no?"), ("send it", ASK), ("send this WhatsApp to Ravi", ASK), ("send hi", "What should I send?"),
    ("set volume to 50", "Volume set to 40."), ("volume set to 60", "Volume set to 40."), ("switch to Edge", "Switched to Chrome."),
    ("open the chat with daddy", "Opened the chat with Nithin home."), ("open WhatsApp", "Opening WhatsApp."), ("close tab", "Close this tab?"),
    ("వాల్యూమ్ పెంచు", "వాల్యూమ్ పెంచాను.")])
def test_the_owners_answers_and_commands_stay(heard, said):
    assert without_own_voice(heard, [said]) == heard


def test_the_owners_part_of_a_mixed_sentence_is_kept():
    said = ["Could you clarify which app or window you’d like to switch to, sir?"]
    assert without_own_voice("you'd like to switch to? Which tab do WhatsApp?", said) == "Which tab do WhatsApp?"
    assert clear_answer(without_own_voice("Yes. Yes or no? Yes.", [ASK, "Yes or no?"])) is True


class Fixed(EchoBrain):
    def __init__(self, reply):
        super().__init__()
        self.reply, self.asked = reply, []

    async def respond(self, ctx, history, text):
        self.asked.append(text)
        yield self.reply


def test_a_reply_heard_back_late_is_not_answered_and_it_keeps_listening():
    async def scenario():
        brain = Fixed("Could you please repeat the exact message you want to send?")
        a, stt, *_ = make(brain=brain, barge_in=True, beeps=False, followup_seconds=5)
        await a.on_wake()
        await hear(stt, "send hello to daddy")
        await until(lambda: a.state is State.LISTENING and a._responding is None)
        a._echo_until = 0.0  # later than the 2 seconds that were covered before
        await hear(stt, "Could you please repeat the exact message you want to send?")
        await asyncio.sleep(0.02)
        assert brain.asked == ["send hello to daddy"] and a.state is State.LISTENING
        await hear(stt, "see you at five")
        await until(lambda: len(brain.asked) == 2)
        assert brain.asked[1] == "see you at five"
        await a.close()
    asyncio.run(scenario())


def test_after_hey_jarvis_everything_counts():
    async def scenario():
        brain = Fixed("Opening WhatsApp.")
        a, stt, *_ = make(brain=brain, barge_in=True, beeps=False, followup_seconds=0)
        for _ in range(2):
            await a.on_wake()
            a._echo_until = 0.0
            await hear(stt, "Opening WhatsApp.")
            await until(lambda: a.state is State.IDLE)
        assert len(brain.asked) == 2
        await a.close()
    asyncio.run(scenario())


# ---- a stray "no" while it works silently ---------------------------------------------------------------------

def test_what_stops_silent_work():
    assert interrupts_silent_work("stop", False) and interrupts_silent_work("No.", True) and interrupts_silent_work("వద్దు", True)
    assert not interrupts_silent_work("No.", False)  # the rest was "Not the most kind of No."
    assert not interrupts_silent_work("Not the most kind of No.", True)


def test_a_stray_no_does_not_cut_off_the_work_but_a_real_one_does():
    class Slow(Fixed):
        cut = False

        async def respond(self, ctx, history, text):
            self.asked.append(text)
            try:
                await asyncio.sleep(0.3)
            except asyncio.CancelledError:
                self.cut = True
                raise
            yield "Sent it."

    async def scenario(*heard):
        brain = Slow("")
        a, stt, *_ = make(brain=brain, barge_in=True, beeps=False)
        await a.on_wake()
        await hear(stt, "yes")
        await asyncio.sleep(0.05)
        for text, final in heard:
            await stt.session.on_event(Transcript(text, is_final=final, speech_final=final))
        await asyncio.sleep(0.02)
        cut = brain.cut
        await a.close()
        return cut
    assert asyncio.run(scenario(("No.", False), ("Not the most kind of No.", True))) is False
    assert asyncio.run(scenario(("No.", False), ("No.", True))) is True


# ---- the yes, and what came of it -----------------------------------------------------------------------------

@pytest.mark.parametrize("said, may", [
    ("Not the most kind of No.", False), ("no, don't send it", False), ("Fitness wants that.", False), ("yes but to Ravi too", True),
    ("okay send it now", True), ("అవును పంపు", True), ("", True)])
def test_when_the_model_may_approve(said, may):
    assert may_approve(said) is may


@pytest.mark.parametrize("said", ["S.", "s", "Yes.", "Es."])
def test_a_short_yes_is_a_yes(said):
    assert clear_answer(said) is True


def brain_with(send, *replies):
    tool = Tool("send_whatsapp_to", "send", params(["name", "text"], name={"type": "string"}, text={"type": "string"}), send,
                confirm=whatsapp.WHATSAPP_CONFIRM)
    llm = ScriptedLLM(call(("send_whatsapp_to", {"name": "Nithin home", "text": "hello"})), *replies)
    b = build(llm, agents=[])
    b.tool_search = False
    b._coordinator = b._build([], [tool])
    return b, llm


async def tell(brain, text):
    return "".join([str(x) async for x in brain.respond(local(), [], text)])


def test_a_message_that_could_not_be_sent_is_said_to_have_failed():
    async def send(name, text):
        return {"error": "I can't see WhatsApp's search box."}

    async def go():
        brain, llm = brain_with(send)
        assert await tell(brain, "send hello") == ASK
        assert await tell(brain, "Yes.") == "I couldn't do that: I can't see WhatsApp's search box."
        assert len(llm.requests) == 1  # the outcome isn't left to the model
    asyncio.run(go())


def test_a_sent_message_is_said_to_be_sent_at_once():
    sent = []

    async def send(name, text):
        sent.append((name, text))
        return {"sent_whatsapp_to": name, "in": "WhatsApp app"}

    async def go():
        brain, llm = brain_with(send)
        await tell(brain, "send hello")
        assert await tell(brain, "S.") == "Sent it to Nithin home."
        assert sent == [("Nithin home", "hello")] and len(llm.requests) == 1
    asyncio.run(go())


def test_the_model_cannot_approve_for_noise():
    sent = []

    async def send(name, text):
        sent.append(text)
        return {"sent_whatsapp_to": name}

    async def go():
        brain, llm = brain_with(send, None, say("Sent."))
        assert await tell(brain, "send hello") == ASK
        cid = brain._get_pending(local().call_id)["confirmation_id"]
        llm.responses[0] = call(("confirm_action", {"confirmation_id": cid, "approved": True}))
        assert await tell(brain, "Not the most kind of No.") == f"Sorry, I didn't catch that. {ASK} Yes or no?"
        assert sent == []
        assert await tell(brain, "yes") == "Sent it to Nithin home." and sent == ["hello"]
    asyncio.run(go())


def test_false_as_a_word_is_not_a_yes():
    async def go():
        brain, _ = brain_with(lambda name, text: pytest.fail("sent"))
        await tell(brain, "send hello")
        cid = brain._get_pending(local().call_id)["confirmation_id"]
        SAID.set("")
        out = await brain._coordinator.tools["confirm_action"].handler(confirmation_id=cid, approved="false")
        assert out["summary"] == "Cancelled."
    asyncio.run(go())


def test_interrupted_while_sending_the_question_still_stands():
    tries = []

    async def send(name, text):
        tries.append(text)
        if len(tries) == 1:
            await asyncio.sleep(5)
        return {"sent_whatsapp_to": name}

    async def go():
        brain, _ = brain_with(send)
        await tell(brain, "send hello")
        first = asyncio.create_task(tell(brain, "yes"))
        await until(lambda: tries)
        first.cancel()
        await asyncio.gather(first, return_exceptions=True)
        await asyncio.sleep(0.01)
        assert await tell(brain, "yes") == "Sent it to Nithin home." and len(tries) == 2
    asyncio.run(go())


def test_failure_only_when_nothing_worked_and_in_the_owners_language():
    assert failure({"data": {"a": {"error": "x"}, "b": {"ok": True}}}, "en-IN") is None and failure({"summary": "Cancelled."}, "en-IN") is None
    assert failure({"data": {"a": {"error": "x"}}}, "te-IN") == "అది చేయలేకపోయాను: x"
    assert instant_reply([(ToolCall("1", "send_whatsapp_to", {}), {"sent_whatsapp_to": "Amma"})], "hi-IN") == "ठीक है, हो गया।"


def test_an_interrupted_search_leaves_nothing_in_the_search_box(monkeypatch):
    keys = []

    async def stuck(*a):
        await asyncio.sleep(5)

    monkeypatch.setattr(whatsapp, "_whatsapp_chat", stuck)
    monkeypatch.setattr(whatsapp, "is_windows", lambda: True)
    monkeypatch.setattr(whatsapp, "_press_escape", lambda: keys.append("esc"))

    async def go(front):
        monkeypatch.setattr(whatsapp, "foreground_app", lambda: front)
        task = asyncio.create_task(whatsapp.send_whatsapp_to("Nithin home", "hello"))
        await asyncio.sleep(0.01)
        task.cancel()
        with pytest.raises(asyncio.CancelledError):
            await task
    asyncio.run(go("WhatsApp.Root.exe"))
    asyncio.run(go("chrome.exe"))  # never a key into another window
    assert keys == ["esc"]


def test_switch_cap_is_switch_tab():
    assert window_command("Switch cap") == ("tab", {"action": "next"}) == window_command("switch tap")
    assert window_command("switch cab company") is None or window_command("switch cab company")[0] != "tab"
