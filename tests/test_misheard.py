# ruff: noqa: E501  (tables of phrases)
"""Short commands heard wrong (19 Dec 2026): what they're taken for, and that nothing said right is changed. No network."""

from __future__ import annotations

import asyncio
import json
import types
from pathlib import Path

import pytest

from app.contracts import CallContext, Turn
from app.desktop import misheard, offline, workplace
from app.desktop.misheard import ASKED, HEARD, Guess, alike, hint_words, meant
from app.desktop.offline_brain import LocalFirst
from app.tools import whatsapp
from tests.test_part1_bugs import Ai

CHATS = ["Nithin home", "Daddy", "Mummy", "BGMI Ultra Squad"]
REAL = {"whatsapp", "chrome", "brave", "settings", "teams", "word", "the calculator", "calculator"}


def guess(text):
    return meant(text, CHATS, lambda name: name in REAL)


@pytest.mark.parametrize("heard, said", [  # what Deepgram really wrote for Indian voices with noise
    ("Switch that.", "switch tab"), ("Switch cap", "switch tab"), ("Next step.", "next tab"), ("Previous time.", "previous tab"), ("Rhonda.", "scroll up"), ("Scrona", "scroll up"),
    ("Open brake.", "open brave"), ("Open grate.", "open brave"), ("Open versus code.", "open vs code"), ("Open buses code.", "open vs code"), ("Open UQ.", "open youtube"),
    ("Popida.", "copy that"), ("Rule back.", "go back"), ("Data screenshot", "take a screenshot"), ("Okay. Switch them.", "switch tab"),
    ("Open Nithin home.", "open nithin home chat"), ("Open Mummy check.", "open mummy chat"), ("Open BGMI Ultra Squad jack.", "open bgmi ultra squad chat")])
def test_taken_at_once(heard, said):
    assert guess(heard) == Guess(said, True)


@pytest.mark.parametrize("heard, said", [
    ("Same dick.", "send it"), ("Baste it.", "paste it"), ("Not the laptop.", "lock the laptop"), ("Close room.", "close chrome"), ("Close brain.", "close brave"), ("Close them.", "close tab"), ("David.", "save it"),
    ("Open meeting home chat", "open nithin home chat"), ("Open the team home chat.", "open nithin home chat"), ("Open my clean home chat.", "open nithin home chat")])
def test_asked_first_when_it_matters_or_is_a_person(heard, said):
    assert guess(heard) == Guess(said, False)


@pytest.mark.parametrize("said", [
    "open whatsapp", "open teams", "Open calculator.", "what is the weather in Hyderabad today", "tell me a joke", "play Arijit Singh songs", "I will come home late tonight", "how are you", "thank you",
    "no", "hmm", "", "Love", "స్విచ్ టాబ్", "what a nice day", "seven", "send hello to Nithin on WhatsApp now please", "my exam is on monday", "open Daddy chat"])
def test_left_as_it_is(said):
    assert guess(said) is None


def test_someones_chat_is_never_an_app():
    for text in ("open mummy chat", "open daddy chart", "open ravi chat"):
        assert meant(text, [], lambda name: False) is None


def test_sounds():
    assert alike("switch tab", "switch dab") > 0.9 > alike("switch tab", "close tab") and alike("meeting home", "nithin home") > 0.6
    assert alike("", "x") == 0.0 and alike("paste it", "paste it") == 1.0


def test_the_tables_fit_together():
    commands = {p for p, _ in misheard._PHRASES} | {f"open {o}" for o in misheard.OPENS}
    assert set(HEARD.values()) <= commands and not set(HEARD) & commands
    for risky in ("send it", "close chrome", "lock the laptop", "paste it"):
        assert risky in ASKED.split("|")


def brain():
    async def online():
        return True

    async def none(*a):
        return None
    ai = Ai("(AI)")
    return offline.OfflineFallbackBrain(LocalFirst(ai, chat=none), is_online=online), ai


def test_hardly_anything_said_right_is_questioned():
    """3,700 different requests (brain/dataset): at most a handful may get a needless question, none is changed."""
    b, _ = brain()
    b.place = types.SimpleNamespace(chat="", typed=False, in_whatsapp=False)
    folder = Path(__file__).parents[1] / "brain" / "dataset"
    texts = {json.loads(line)["text"] for f in folder.glob("*.jsonl") for line in f.read_text(encoding="utf-8").splitlines()}
    short = [t for t in texts if t.isascii() and len(t.split()) <= 8]
    assert len(short) > 3000
    asked = []
    for t in short:
        if b._makes_sense(t) and not t.lower().startswith("open "):
            continue
        found = meant(t, CHATS, lambda name: True)
        assert found is None or not found.sure, (t, found)
        asked += [t] if found else []
    assert len(asked) <= 5, asked


@pytest.fixture
def talk(monkeypatch):
    b, ai = brain()
    did = []

    async def window(kind, args):
        did.append((kind, args.get("action")))
        return {"ok": True}

    async def open_app(name):
        did.append(("open", name))
        return {"opened": name}
    monkeypatch.setattr("app.desktop.window_words.run", window)
    monkeypatch.setattr("app.tools.apps.open_app", open_app)
    monkeypatch.setattr(offline, "_there_is", lambda name: name in REAL)
    monkeypatch.setattr(workplace, "_front", lambda: None)
    whatsapp._chat_opened("Nithin home")
    whatsapp.opened["chat"] = ""

    async def tool(tool_name, /, **args):
        did.append((tool_name, args.get("name")))
        return {"opened_chat": args.get("name")}
    b.whatsapp()._run = tool
    history = []

    def say(text, language="en-IN"):
        ctx = CallContext(call_id="c", direction="local", language=language, from_number="local", to_number="local")

        async def go():
            return "".join([x async for x in b.respond(ctx, list(history), text)])
        reply = asyncio.run(go())
        history.extend([Turn("user", text), Turn("assistant", reply)])
        return reply
    return types.SimpleNamespace(say=say, did=did, ai=ai)


def test_a_sure_one_is_done_as_if_it_was_said(talk):
    assert talk.say("Switch that.") == "Switched the tab." and talk.did == [("tab", "next")] and talk.ai.said == []


def test_an_unsure_one_is_asked_and_done_on_a_yes(talk):
    assert talk.say("Open meeting home chat") == "Did you mean: open nithin home chat?" and talk.did == []
    assert talk.say("S") == "Opened the chat with nithin home." and talk.did == [("read_whatsapp", "nithin home")]
    talk.say("Open the team home chat")
    talk.say("No.")  # perhaps a new chat that is really called that
    assert talk.did[-1] == ("read_whatsapp", "team home")
    assert talk.say("Same dick.") == "Did you mean: send it?" and talk.say("No.") == "Okay. Please say it again."
    talk.say("Open the team home chat")
    assert talk.say("what is the capital of Peru") == "(AI)" and talk.ai.said == ["what is the capital of Peru"]  # moved on


def test_an_answer_to_a_question_is_never_put_right(talk):
    talk.ai.reply = "Which one should I open?"
    talk.say("is the server broken today")
    talk.say("David")  # a name, not "save it"
    assert talk.ai.said[-1] == "David"


def test_the_question_in_their_language(talk):
    assert talk.say("Same dick.", "te-IN") == "send it అన్నారా?" and talk.say("వద్దు", "te-IN") == "సరే. మళ్ళీ చెప్పండి."


def test_what_the_speech_to_text_listens_for():
    hints = hint_words(["Amma", "Ravi"], ["Jai Surya", "Jarvis", "Naukri"], CHATS)
    assert len(hints) <= misheard.MOST_HINTS and hints[:4] == ["Nithin home chat", "Daddy chat", "Mummy chat", "BGMI Ultra Squad chat"]
    assert {"Amma", "switch tab", "open Brave", "Jarvis"} <= set(hints) and len({h.lower() for h in hints}) == len(hints)
    assert len(hint_words([f"Name {n}" for n in range(80)], [], CHATS)) == misheard.MOST_HINTS
