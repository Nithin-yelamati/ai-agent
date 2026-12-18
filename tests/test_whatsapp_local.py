"""WhatsApp with no online AI (app/desktop/whatsapp_local.py): chats and messages from the words alone. Fake tools
and contacts: WhatsApp is never opened and nothing is sent."""

from __future__ import annotations

import asyncio
import types

import pytest

from app.agents.base import Tool, params
from app.agents.coordinator import OUT_FOR_TODAY
from app.brain.memory import InMemoryStore, Memory
from app.contracts import CallContext
from app.desktop import offline
from app.desktop.whatsapp_local import parse


@pytest.mark.parametrize("said, name", [
    ("Okay. Open daddy chat.", "daddy"), ("Open chat daddy in WhatsApp.", "daddy"),  # 18 Dec 22:32
    ("Now open, Nithin Home chat in WhatsApp.", "Nithin Home"), ("open whatsapp chat with Nithin", "Nithin"),
    ("open Daddy's chat", "Daddy"), ("ఇప్పుడు డాడీ కాంటాక్ట్ని ఓపెన్ చేయండి", "డాడీ"),
    ("డాడీ చాట్ని ఓపెన్ చేయండి", "డాడీ"), ("पापा की चैट खोलो", "पापा"),
])
def test_open_a_chat_however_it_is_said(said, name):
    got = parse(said)
    assert got and (got.kind, got.name) == ("open", name)


@pytest.mark.parametrize("said, name, text", [
    ("send hi to daddy on whatsapp", "daddy", "hi"),
    ("message amma that I will be late", "amma", "I will be late"),
    ("send a message to Nithin saying call me", "Nithin", "call me"),
    ("డాడీకి హలో డాడీ అని వాట్సాప్ మెసేజ్ పంపండి", "డాడీ", "హలో డాడీ"),
    ("पापा को नमस्ते भेजो", "पापा", "नमस्ते"),
])
def test_send_a_message_however_it_is_said(said, name, text):
    got = parse(said)
    assert got and (got.kind, got.name, got.text) == ("send", name, text)


@pytest.mark.parametrize("said", ["open chat", "Now open chat.", "open new chat", "open chatgpt chat", "open this chat",
                                  "open chrome and open amma chat", "send the file to my phone", "open whatsapp",
                                  "send an email to ravi saying hi", "text me that it works", "what's up", ""])
def test_other_things_are_left_alone(said):
    assert parse(said) is None


class Runner:
    def __init__(self, answers=None):
        names = ("open_whatsapp_chat", "read_whatsapp", "send_whatsapp", "send_whatsapp_to")
        self.tools = {n: Tool(n, "t", params(), lambda **kw: {}) for n in names}
        self.ran, self.answers = [], answers or {}

    async def _execute(self, call):
        self.ran.append((call.name, call.args))
        return self.answers.get(call.name, {"ok": True})


def brain(runner, reply=None, online=True, contacts=()):
    asked = []

    async def respond(ctx, history, text):
        asked.append(text)
        yield reply or "(AI)"

    memory = Memory(InMemoryStore())

    async def is_online():
        return online

    async def fill():
        for name, phone, relation in contacts:
            await memory.save_contact("owner", name, phone, relation)

    asyncio.run(fill())
    primary = types.SimpleNamespace(coordinator=runner, respond=respond, memory=memory, user_id="owner")
    b = offline.OfflineFallbackBrain(primary, is_online=is_online)
    b.asked = asked
    return b


def say(b, text, language="en-IN"):
    ctx = CallContext(call_id="c1", direction="local", language=language, from_number="local", to_number="local")

    async def go():
        return [x async for x in b.respond(ctx, [], text)]
    return asyncio.run(go())


@pytest.fixture(autouse=True)
def unlocked(monkeypatch):
    monkeypatch.setattr("app.tools._shell.session_locked", lambda: False)


DADDY = ("Daddy", "+919800000000", "father")


def test_open_daddy_chat_needs_no_ai_and_uses_the_saved_number_in_any_language():
    r = Runner()
    b = brain(r, contacts=[DADDY])
    assert say(b, "Okay. Open daddy chat.") == ["Opened the chat with daddy."]
    assert say(b, "డాడీ చాట్ ఓపెన్ చేయండి", "te-IN") == ["డాడీ చాట్ ఓపెన్ చేశాను."]
    assert say(b, "पापा की चैट खोलो", "hi-IN") == ["पापा की चैट खोल दी।"]
    assert r.ran == [("open_whatsapp_chat", {"phone": DADDY[1]})] * 3 and b.asked == []
    # not a saved contact: WhatsApp's own search finds it; a problem is said as it is
    assert say(b, "open Nithin Home chat") == ["Opened the chat with Nithin Home."]
    assert r.ran[-1] == ("read_whatsapp", {"name": "Nithin Home"})
    r.answers["read_whatsapp"] = {"error": "Several chats match 'Nithin'. Which one?",
                                  "chats": ["Nithin A", "Nithin B"]}
    assert say(b, "open Nithin chat") == ["Several chats match 'Nithin'. Which one? Nithin A, Nithin B."]


def test_with_no_ai_a_message_is_read_back_and_sent_only_on_yes():
    r = Runner()
    b = brain(r, reply=OUT_FOR_TODAY["en-IN"], contacts=[DADDY])
    ask = ['Should I send "hi" to daddy on WhatsApp?']
    assert say(b, "send hi to daddy on whatsapp") == ask and r.ran == []
    assert say(b, "no") == ["Okay, I didn't send it."] and r.ran == []
    assert say(b, "send hi to daddy on whatsapp") == ask
    say(b, "what's the weather")  # something else: the question is dropped
    assert say(b, "yes") != ["Sent it to daddy."] and r.ran == []
    assert say(b, "send hi to daddy on whatsapp") == ask
    assert say(b, "Yes, send it.") == ["Sent it to daddy."]
    assert r.ran == [("send_whatsapp", {"phone": DADDY[1], "text": "hi"})]
    say(b, "yes")  # once only
    assert len(r.ran) == 1
    # no internet at all: the same; by name when the number isn't saved
    off = brain(r, online=False)
    assert say(off, "message Nithin that call me") == ['Should I send "call me" to Nithin on WhatsApp?']
    assert say(off, "yes") == ["Sent it to Nithin."]
    assert r.ran[-1] == ("send_whatsapp_to", {"name": "Nithin", "text": "call me"})


def test_with_the_ai_working_it_handles_messages_and_a_near_name_is_never_used():
    r = Runner()
    b = brain(r, contacts=[("Daddy Office", "+919811111111", "")])
    assert say(b, "send hi to daddy on whatsapp") == ["(AI)"] and r.ran == []
    say(b, "open daddy chat")
    assert r.ran == [("read_whatsapp", {"name": "daddy"})]  # not "Daddy Office"'s number


def test_the_locked_laptop_opens_no_chat(monkeypatch):
    monkeypatch.setattr("app.tools._shell.session_locked", lambda: True)
    r = Runner()
    say(brain(r, contacts=[DADDY]), "open daddy chat")
    assert r.ran == []


def test_the_laptops_model_never_says_it_cant_for_these(monkeypatch):
    from app.desktop import ailite

    monkeypatch.setenv("AILITE_KEY", "k")
    monkeypatch.delenv("AILITE_BRAIN", raising=False)
    first = ailite.AILiteFirst(types.SimpleNamespace(), chat=lambda *a: pytest.fail("the model was asked"))
    ctx = CallContext(call_id="c1", direction="local", language="en-IN", from_number="local", to_number="local")
    assert asyncio.run(first._chat_reply(ctx, "send hi to daddy on whatsapp")) is None
