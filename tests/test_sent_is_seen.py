# ruff: noqa: E501  (tables of words on screen)
"""\"Sent\" is said only when the message is seen in the chat, and the free voice doesn't keep the owner waiting (19 Dec 2026).
No window, key or network is touched."""

from __future__ import annotations

import array
import asyncio

import pytest

from app.agents.base import ToolCall
from app.agents.instant import instant_reply
from app.tools import screen, whatsapp
from app.voice import free_voice as fv
from tests.test_social import whatsapp_app, words  # noqa: F401  (a fixture)

BOX = (0, 0, 1000, 800)
REAL_LOOK = whatsapp._seen_in_chat  # conftest replaces it in every test
EMPTY = (9, 450, 760, 40, 16, "Type"), (9, 495, 760, 10, 16, "a"), (9, 510, 760, 60, 16, "message")


def row(line, x, y, text):
    return [(line, x + 60 * i, y, 50, 16, w) for i, w in enumerate(text.split())]


@pytest.mark.parametrize("screen_rows, text, seen", [
    ([*row(1, 700, 600, "I will come at 5"), *EMPTY], "I will come at 5 today", True),
    ([*row(1, 700, 600, "hello"), *EMPTY], "hello", True),
    ([*row(1, 450, 760, "hello")], "hello", False),  # still in the message box
    ([*row(1, 700, 300, "hello"), *row(2, 450, 760, "hello")], "hello", False),  # an older hello, and the new one unsent
    ([*row(1, 60, 300, "hello"), *EMPTY], "hello", False),  # only in the list of chats on the left
    ([*EMPTY], "hello", False), ([], "hello", False),
    ([*EMPTY], "నేను వస్తున్నాను", True), ([], "నేను వస్తున్నాను", False), ([*EMPTY], "मैं आ रहा हूँ", True)])
def test_message_seen(screen_rows, text, seen):
    assert whatsapp.message_seen(words(screen_rows), text, BOX) is seen


def test_it_looks_again_then_says_so_plainly(whatsapp_app, monkeypatch):  # noqa: F811
    monkeypatch.setattr(whatsapp, "SEEN_AFTER", 0)
    monkeypatch.setattr(whatsapp, "_seen_in_chat", REAL_LOOK)
    looks = []

    def show(*rows):
        left = [words(r) for r in rows]
        monkeypatch.setattr(screen, "_words", lambda: asyncio.sleep(0, looks.append(1) or (left.pop(0) if len(left) > 1 else left[0])))

    show([], [*row(1, 700, 600, "hi there"), *EMPTY])
    assert asyncio.run(whatsapp._sent("Amma", "hi there")) == {"sent_whatsapp_to": "Amma"} and len(looks) == 2
    show([])
    out = asyncio.run(whatsapp._sent("Amma", "hi there"))
    assert out["not_seen"] == whatsapp.NOT_SEEN["en-IN"]
    call = ToolCall("1", "send_whatsapp_to", {})
    assert instant_reply([(call, out)]) == whatsapp.NOT_SEEN["en-IN"]
    assert instant_reply([(call, out)], "te-IN") == whatsapp.NOT_SEEN["te-IN"]
    assert instant_reply([(call, {"sent_whatsapp_to": "Amma"})]) == "Sent it to Amma."


# ---- the voice ---------------------------------------------------------------------------------------------------

RATE = 1000


def sound(before, loud, after):
    return array.array("h", [0] * before + [5000] * loud + [0] * after).tobytes()


def test_the_silence_around_a_sentence_is_cut():
    out = array.array("h", fv.trim(sound(150, 1000, 900), RATE))
    assert len(out) == 40 + 1000 + 200 and max(out) == 5000
    assert fv.trim(sound(10, 100, 50), RATE) == sound(10, 100, 50)  # already short
    assert fv.trim(sound(50, 0, 0), RATE) == sound(50, 0, 0) and fv.trim(b"", RATE) == b""


class Voice:
    def __init__(self):
        self.asked = []

    async def stream(self, text, language):
        self.asked.append((text, language))
        yield b"mp3:" + text.encode()


def speaking(voice, phrases=None):
    return fv.FreeVoicePCM(RATE, voice=voice, decode=lambda mp3, rate: sound(0, len(mp3), 0), phrases=phrases)


def test_a_sentence_said_before_is_not_fetched_again():
    async def go():
        voice = Voice()
        tts = speaking(voice)
        for text, language in (("Sent it.", "en-IN"), ("Sent it.", "en-IN"), ("Sent it.", "te-IN"), ("x" * 200, "en-IN"), ("x" * 200, "en-IN")):
            assert b"".join([c async for c in tts.stream(text, language)])
        assert len(voice.asked) == 4  # the other language, and a long one, are fetched
        for n in range(fv.REMEMBER + 5):
            _ = [c async for c in tts.stream(f"n {n}", "en-IN")]
        assert len(tts._said) == fv.REMEMBER
    asyncio.run(go())


def test_fixed_sentences_are_prepared_once_and_private_ones_never_saved(monkeypatch):
    monkeypatch.setattr(fv, "PREPARE_EVERY", 0)

    async def go(voice, *texts):
        tts = speaking(voice, phrases=lambda language: ["Okay.", "Done."])
        for text in texts:
            _ = [c async for c in tts.stream(text, "en-IN")]
        await tts._prepared["en-IN"]
        return tts

    tts = asyncio.run(go(Voice(), "Typed my secret."))
    files = list(tts._file("Okay.", "en-IN").parent.iterdir())
    assert len(files) == 2 and not any(b"secret" in f.read_bytes() for f in files)
    later = Voice()
    asyncio.run(go(later, "Okay.", "Done."))  # after a restart: from disk
    assert later.asked == []


def test_the_fixed_sentences_hold_nothing_of_the_owner():
    for language in ("en-IN", "te-IN", "hi-IN"):
        said = fv.ready_phrases(language)
        assert 15 < len(said) < 90 and not any("{" in s for s in said), language
