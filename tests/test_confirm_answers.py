"""A plain yes / no to "Should I...?" is applied in code, not left to the model.

From the 4 Dec log: "close YouTube and set volume to fifty" -> "Should I go ahead?" -> "Go ahead." got the
same question again three times, and the volume was never set. Real Gemini still did it 1 in 3 times on
10 Dec: it called close_app again (a new question) instead of confirm_action.
"""

import asyncio

from app.agents.base import Tool, params
from app.agents.coordinator import clear_answer
from app.contracts import Turn
from tests.test_coordinator import ScriptedLLM, brain, local, say
from tests.test_routines import use


def laptop_brain(llm, ran):
    async def close_app(name: str) -> dict:
        ran.append(("close_app", name))
        return {"closed": name}

    async def set_volume(level: int) -> dict:
        ran.append(("set_volume", level))
        return {"volume": level}

    b = brain(llm, agents=[])
    b.tool_search = False
    b._coordinator = b._build([], [
        Tool("close_app", "Closes an app.", params(["name"], name={"type": "string"}), close_app,
             confirm="Close {name}? Unsaved work may be lost."),
        Tool("set_volume", "Sets the volume.", params(["level"], level={"type": "integer"}), set_volume)])
    return b


def ask(b, text, history=()):
    async def go():
        return "".join([x async for x in b.respond(local(), list(history), text)])
    return asyncio.run(go())


def last_user(llm, i):
    return [m for m in llm.requests[i]["messages"] if m.role == "user"][-1].content


def test_go_ahead_closes_it_without_asking_again():
    request = "Now close YouTube and set volume to fifty."
    llm = ScriptedLLM(
        # turn 1: volume now, closing waits for a yes
        use("set_volume", level=50), use("close_app", name="YouTube"),  # the tool itself asks "Close YouTube?"
        # turn 2: "Go ahead." is applied in code; the model only replies
        say("Done, sir."))
    ran: list = []
    b = laptop_brain(llm, ran)

    ask(b, request)
    assert ran == [("set_volume", 50)]  # nothing closed before the yes
    history = [Turn("user", request), Turn("assistant", "Close YouTube? Should I go ahead?")]
    assert ask(b, "Go ahead.", history) == "Done, sir."
    assert ran == [("set_volume", 50), ("close_app", "YouTube")]  # closed once, volume not set again
    told = last_user(llm, 2)
    assert "already applied" in told and "set_volume" in told  # told what was done before the question
    assert "pending_confirmation" not in told


def test_no_cancels_it():
    llm = ScriptedLLM(use("close_app", name="Chrome"), say("Okay, I won't close it."))
    ran: list = []
    b = laptop_brain(llm, ran)
    ask(b, "close chrome")
    assert ask(b, "వద్దు", [Turn("user", "close chrome"), Turn("assistant", "Close Chrome?")]) == \
        "Okay, I won't close it."
    assert ran == []
    assert "The owner said no" in last_user(llm, 1)


def test_an_unclear_reply_is_asked_about_again_and_never_used():
    """19 Dec: "Fitness wants that." while "Send this?" waited, and the AI offered to send those words instead."""
    llm = ScriptedLLM(use("close_app", name="Chrome"))
    ran: list = []
    b = laptop_brain(llm, ran)
    ask(b, "close chrome")
    history = [Turn("user", "close chrome"), Turn("assistant", "Close Chrome?")]
    for noise in ("ಆ ಬಡು ಬಡು", "Fitness wants that."):
        again = ask(b, noise, history)
        assert "didn't catch that" in again and "Close Chrome?" in again and "Fitness" not in again
    assert ran == [] and len(llm.requests) == 1  # not taken as a yes, and no AI was needed
    ask(b, "thirty seven. Yes.", history)
    assert ran  # the question still waited: this is a yes, the noise before it is nothing


def test_a_longer_reply_while_a_question_waits_goes_to_the_model():
    llm = ScriptedLLM(use("close_app", name="Chrome"), say("Which browser do you mean?"))
    ran: list = []
    b = laptop_brain(llm, ran)
    ask(b, "close chrome")
    ask(b, "actually wait, what happens to my tabs", [Turn("user", "close chrome"), Turn("assistant", "Close Chrome?")])
    assert ran == [] and "pending_confirmation" in last_user(llm, 1)


def test_after_the_answer_nothing_is_pending():
    llm = ScriptedLLM(use("close_app", name="Chrome"), say("Done, sir."), say("Hi, sir."))
    ran: list = []
    b = laptop_brain(llm, ran)
    ask(b, "close chrome")
    ask(b, "yes", [Turn("user", "close chrome"), Turn("assistant", "Close Chrome?")])
    ask(b, "yes")  # a later "yes" with nothing waiting is just talk
    assert ran == [("close_app", "Chrome")]
    assert "already applied" not in last_user(llm, 2)


def test_what_counts_as_a_clear_answer():
    for yes in ["yes", "Go ahead.", "OK go ahead", "yes please", "Jarvis, do it", "సరే", "అవును", "చెయ్",
                "ఓకే", "हाँ", "ठीक है", "haan"]:
        assert clear_answer(yes) is True, yes
    for no in ["no", "Cancel.", "don't", "వద్దు", "లేదు", "नहीं", "मत करो", "leave it"]:
        assert clear_answer(no) is False, no
    for other in ["Go ahead and open", "close it and open YouTube", "ಆ ಬಡು ಬಡು", "what?", "",
                  "yes but first set the volume to 40 please"]:
        assert clear_answer(other) is None, other
