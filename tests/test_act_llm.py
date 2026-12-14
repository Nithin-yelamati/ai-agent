"""A reply that claims an action ("Opening Chrome") with no tool call is asked once more.

From the 10 Dec log: "ఓపెన్ క్రోమ్" (open Chrome) got "క్రోమ్ ఓపెన్ చేస్తున్నాను, సర్" (opening Chrome,
sir) twice, with no tool call, so Chrome never opened. Real Gemini did the same 13/13 times with that
conversation: the earlier replies ("Opening Edge.") are plain text in the history, and it copied them.
"""

import asyncio

from app.agents.base import Tool, params
from app.agents.coordinator import COORDINATOR_INSTRUCTIONS, claims_action
from app.contracts import Turn
from tests.test_coordinator import ScriptedLLM, brain, local, say
from tests.test_routines import use

HISTORY = [Turn("user", "Open the Edge browser."), Turn("assistant", "Opening Edge.")]


def laptop_brain(llm, opened):
    async def open_app(name: str) -> dict:
        opened.append(name)
        return {"opened": name}

    b = brain(llm, agents=[])
    b.tool_search = False
    b._coordinator = b._build([], [Tool("open_app", "Opens an app.", params(["name"], name={"type": "string"}),
                                        open_app)])
    return b


def ask(b, text, history=(), language="te-IN"):
    return "".join(asyncio.run(_collect(b, text, list(history), language)))


async def _collect(b, text, history, language):
    return [x async for x in b.respond(local(language=language), history, text)]


def test_claim_without_a_tool_is_asked_again_and_the_tool_runs():
    llm = ScriptedLLM(say("క్రోమ్ ఓపెన్ చేస్తున్నాను, సర్."), use("open_app", name="Chrome"),
                      say("క్రోమ్ ఓపెన్ చేశాను, సర్."))
    opened: list[str] = []
    b = laptop_brain(llm, opened)

    reply = ask(b, "ఓపెన్ క్రోమ్", HISTORY)
    assert opened == ["Chrome"]
    assert "ఓపెన్" in reply  # the fixed Telugu sentence or Gemini's own: either way it really opened
    retry = llm.requests[1]["messages"]
    # only the request, its own claim and the nudge: not the history it was copying
    assert [m.role for m in retry] == ["user", "assistant", "user"]
    assert retry[0].content.startswith("ఓపెన్ క్రోమ్")
    assert "called no tool" in retry[2].content


def test_plain_answers_are_not_asked_again():
    llm = ScriptedLLM(say("Paris, sir."))
    b = laptop_brain(llm, [])
    assert ask(b, "what's the capital of France", language="en-IN") == "Paris, sir."
    assert len(llm.requests) == 1


def test_claim_after_the_tool_ran_is_fine():
    llm = ScriptedLLM(use("open_app", name="Chrome"), say("Opening Chrome."))
    opened: list[str] = []
    b = laptop_brain(llm, opened)
    assert ask(b, "open chrome", language="en-IN") == "Opening Chrome."
    assert opened == ["Chrome"]
    assert not any("called no tool" in m.content for r in llm.requests for m in r["messages"])


def test_asked_again_only_once():
    llm = ScriptedLLM(say("Opening Chrome."), say("I can't open Chrome, sir."))
    b = laptop_brain(llm, [])
    assert ask(b, "open chrome", language="en-IN") == "I can't open Chrome, sir."
    assert len(llm.requests) == 2


def test_what_counts_as_claiming_an_action():
    for claim in ["Opening Chrome.", "Searching for ChatGPT in Edge.", "I've opened it, sir.", "Done, sir.",
                  "క్రోమ్ ఓపెన్ చేస్తున్నాను, సర్.", "ఫైల్ ఎక్స్‌ప్లోరర్ ఓపెన్ చేశాను, సర్.", "नोटपैड खोल दिया है",
                  "क्रोम खोल रहा हूँ"]:
        assert claims_action(claim), claim
    for answer in ["Paris, sir.", "What would you like me to open, sir?", "I can manage apps and play music.",
                   "మైక్రోఫోన్‌తో సెర్చ్ చేయడం కుదరదు, సర్.", "నేను మీ వ్యక్తిగత సహాయకుడిని, సర్.", ""]:
        assert not claims_action(answer), answer


def test_rule_says_do_it_again_when_asked_again():
    assert "do it again with the tool" in COORDINATOR_INSTRUCTIONS
    assert "already open" in COORDINATOR_INSTRUCTIONS
