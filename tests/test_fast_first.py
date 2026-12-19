"""The quicker AI chooses the tool, and the voice connects early (19 Dec 2026). No AI and no network here."""

from __future__ import annotations

import asyncio
import types

import pytest

from app.agents.backup_llm import BackupLLM, Provider
from app.agents.base import LLMMessage, LLMResponse, ToolCall
from app.agents.fast_first import FastFirst, fast_first, suits
from app.agents.gemini import NOT_OURS, GeminiLLM
from app.voice import free_voice as fv
from app.voice.edge_stream import EdgeStream, read_message


def run(coro):
    return asyncio.run(coro)


def asked(text, language="English", extra=""):
    return [LLMMessage(role="user", content=f'{text}\n\nContext: {{"language": "{language}"{extra}}}')]


TOOLS = [{"name": "new_folder"}, {"name": "open_app"}, {"name": "find_tool"}]
PICK = LLMResponse(text="Sure thing!", tool_calls=[ToolCall("1", "new_folder", {"name": "x"})], model="groq/x")


class Ai:
    def __init__(self, answer, after=0.0, room=True):
        self.answer, self.after, self.room, self.asked = answer, after, room, 0

    def has_room(self, **kw):
        return self.room

    async def generate(self, **kw):
        self.asked += 1
        await asyncio.sleep(self.after)
        if isinstance(self.answer, Exception):
            raise self.answer
        return self.answer


GEMINI = LLMResponse(text="Made it.", tool_calls=[], model="gemini")


def ask(quick, main, messages=None, wait=0.05):
    llm = FastFirst(main, quick, wait=wait)
    return run(llm.generate(system="s", messages=messages or asked("make a new folder called x"), tools=TOOLS))


def test_the_quick_one_chooses_and_its_words_are_dropped():
    quick, main = Ai(PICK), Ai(GEMINI)
    got = ask(quick, main)
    assert got.model == "groq/x" and got.tool_calls[0].name == "new_folder" and got.text == "" and main.asked == 0


@pytest.mark.parametrize("answer", [
    LLMResponse(text="Could you clarify, sir?", tool_calls=[], model="groq/x"),
    LLMResponse(text="", tool_calls=[ToolCall("1", "made_up", {})], model="groq/x"),
    LLMResponse(text="", tool_calls=[ToolCall("1", "find_tool", {})], model="groq/x"), RuntimeError("429")])
def test_anything_else_from_it_goes_to_the_main_one(answer):
    main = Ai(GEMINI)
    assert ask(Ai(answer), main).model == "gemini" and main.asked == 1


def test_a_slow_quick_one_is_raced_and_the_first_good_answer_wins():
    assert ask(Ai(PICK, after=1.0), Ai(GEMINI)).model == "gemini"
    assert ask(Ai(PICK, after=0.1), Ai(GEMINI, after=1.0)).model == "groq/x"
    assert ask(Ai(PICK, after=0.1), Ai(RuntimeError("503"))).model == "groq/x"  # the main one is down
    with pytest.raises(RuntimeError, match="503"):
        ask(Ai(RuntimeError("429")), Ai(RuntimeError("503")))


def test_without_room_this_minute_it_is_not_asked():
    quick = Ai(PICK, room=False)
    assert ask(quick, Ai(GEMINI)).model == "gemini" and quick.asked == 0


@pytest.mark.parametrize("messages, yes", [
    (asked("make a new folder called x"), True), (asked("close spotify"), True), (asked("set the volume to 40"), True),
    (asked("ఫోల్డర్ చేయి", "Telugu"), False), (asked("open the ఫోల్డర్"), False), (asked("folder kholo"), False),
    (asked("make a folder", "Telugu"), False), (asked("how are you"), False), (asked(""), False),
    (asked("delete the file " + "and " * 40), False), (asked("delete it", extra=', "pending_confirmation": {}'), False),
    ([*asked("make a new folder"), LLMMessage(role="tool", content="{}")], False)])  # wording a result
def test_what_it_is_asked_for(messages, yes):
    assert suits(messages, TOOLS) is yes and suits(messages, []) is False


def test_the_free_minute_is_kept_for_what_fits():
    now = [0.0]
    b = BackupLLM([Provider("groq", "u", "k", ["openai/gpt-oss-120b"])], clock=lambda: now[0])
    request = {"system": "s", "messages": asked("make a new folder"), "tools": []}
    assert b.has_room(**request)
    b.providers[0].used["openai/gpt-oss-120b"] = [(0.0, 7800)]
    assert not b.has_room(**request)
    now[0] = 61.0
    assert b.has_room(**request)
    b.providers[0].resting["openai/gpt-oss-120b"] = 100.0
    assert not b.has_room(**request) and not BackupLLM([]).has_room(**request)


def test_switched_off_or_without_groq_nothing_changes(monkeypatch):
    main = object()
    groq = BackupLLM([Provider("groq", "u", "k", ["m"])])
    monkeypatch.setenv("BACKUP_LLM", "on")
    assert fast_first(main, groq) is main  # FAST_LLM is off in tests
    monkeypatch.setenv("FAST_LLM", "on")
    assert isinstance(fast_first(main, groq), FastFirst)
    assert fast_first(main, BackupLLM([Provider("mistral", "u", "k", ["m"])])) is main
    monkeypatch.setenv("BACKUP_LLM", "off")
    assert fast_first(main, groq) is main


def test_gemini_accepts_a_call_it_did_not_make():
    llm = GeminiLLM(model="m", client=object())
    part = llm._contents([LLMMessage(role="assistant", tool_calls=[ToolCall("1", "new_folder", {})])])[0].parts[0]
    assert part.thought_signature == NOT_OURS
    llm._remember("2", b"own")
    part = llm._contents([LLMMessage(role="assistant", tool_calls=[ToolCall("2", "new_folder", {})])])[0].parts[0]
    assert part.thought_signature == b"own"


# ---- the voice ----------------------------------------------------------------------------------------------------

def message(kind, data):
    return types.SimpleNamespace(type=types.SimpleNamespace(name=kind), data=data)


def audio(data):
    return message("BINARY", (4).to_bytes(2, "big") + b"head" + data)


END = message("TEXT", "Path:turn.end\r\n\r\n")


class Socket:
    def __init__(self, *messages):
        self.messages, self.sent, self.closed = list(messages), [], False

    async def send_str(self, text):
        self.sent.append(text)

    async def receive(self):
        if not self.messages:
            await asyncio.sleep(10)
        return self.messages.pop(0)

    async def close(self):
        self.closed = True


class Plain:
    VOICES = {"en-IN": "Prabhat", "te-IN": "Mohan"}

    def __init__(self):
        self.said = []

    async def stream(self, text, language):
        self.said.append(text)
        yield b"plain"


def voice(*sockets):
    opened, left, plain = [], list(sockets), Plain()

    async def connect():
        await asyncio.sleep(0)
        if not left or isinstance(left[0], Exception):
            raise left.pop(0) if left else ConnectionError("offline")
        opened.append(left.pop(0))
        return Socket(), opened[-1]
    return EdgeStream(plain, connect=connect, request=lambda text, v: f"{v}:{text}"), opened, plain


async def said(v, text, language="en-IN"):
    return b"".join([c async for c in v.stream(text, language)])


def test_one_connection_opened_early_says_every_sentence():
    async def go():
        v, opened, plain = voice(Socket(audio(b"one"), END, audio(b"tw"), audio(b"o"), END))
        v.warm()
        v.warm()
        await asyncio.sleep(0.01)
        assert len(opened) == 1
        assert await said(v, "a") == b"one" and await said(v, "b", "te-IN") == b"two"
        assert len(opened) == 1 and opened[0].sent == ["Prabhat:a", "Mohan:b"] and plain.said == []
        await v.close()
        assert opened[0].closed
    run(go())


def test_a_dead_connection_is_replaced_and_then_the_plain_way_is_used():
    async def go():
        gone = message("CLOSED", None)
        v, opened, plain = voice(Socket(gone), Socket(audio(b"again"), END))
        assert await said(v, "a") == b"again" and len(opened) == 2 and opened[0].closed
        v, opened, plain = voice(Socket(gone), Socket(gone))
        assert await said(v, "a") == b"plain" and plain.said == ["a"]
        v, opened, plain = voice()  # offline
        v.warm()
        assert await said(v, "a") == b"plain"
    run(go())


def test_an_interrupted_sentence_never_leaks_into_the_next():
    async def go():
        v, opened, _ = voice(Socket(audio(b"old1"), audio(b"old2"), END), Socket(audio(b"new"), END))
        sentence = v.stream("a", "en-IN")
        assert await sentence.__anext__() == b"old1"
        await sentence.aclose()
        assert opened[0].closed and await said(v, "b") == b"new"
    run(go())


def test_half_a_sentence_is_not_said_again_by_the_other_way():
    async def go():
        v, _, plain = voice(Socket(audio(b"half"), message("ERROR", None)))
        with pytest.raises(ConnectionError):
            await said(v, "a")
        assert plain.said == []
    run(go())


def test_messages():
    assert read_message("BINARY", b"\x00\x02abXYZ") == ("audio", b"XYZ") and read_message("BINARY", b"") == ("", b"")
    assert read_message("TEXT", "Path:audio.metadata") == ("", b"") and read_message("CLOSE", None)[0] == "gone"


def test_it_plays_as_it_arrives_and_joins_without_a_gap():
    """The decoder here: each byte of "mp3" is 4 loud samples after 100 silent ones, and 100 silent ones at the end."""
    import array

    def decode(mp3, rate):
        loud = [1000 + n % 500 for n in range(4 * len(mp3))]
        return array.array("h", [0] * 100 + loud + [0] * 100).tobytes()

    class Slow:
        async def stream(self, text, language):
            for _ in range(8):
                yield b"x" * 1000

    async def go():
        tts = fv.FreeVoicePCM(1000, voice=Slow(), decode=decode)
        pieces = [c async for c in tts.stream("hello", "en-IN")]
        whole = fv.trim(decode(b"x" * 8000, 1000), 1000)
        assert b"".join(pieces) == whole
    run(go())


def test_warming_reaches_only_the_voice_that_will_speak():
    class Free:
        warmed = 0

        def warm(self):
            Free.warmed += 1

        async def stream(self, text, language):
            yield b"x"
    now = [0.0]
    v = fv.LaptopVoice(object(), Free(), clock=lambda: now[0])
    v.warm()  # ElevenLabs speaks: nothing to prepare
    assert Free.warmed == 0
    v._skip_until = 10.0
    v.warm()
    assert Free.warmed == 1
