"""Telegram voice notes (issue #44, part 2): voice note in, spoken answer out, owner only."""

import asyncio
import types

import pytest

from app.tools import telegram
from app.tools import telegram_voice as tv


@pytest.fixture(autouse=True)
def configured(monkeypatch, tmp_path):
    monkeypatch.setenv("AGENT_DATA_DIR", str(tmp_path))
    monkeypatch.setattr(telegram, "token", lambda: "TOKEN")
    monkeypatch.setattr(telegram, "chat_id", lambda: "111")


class FakeTTS:
    def __init__(self, fail=False):
        self.calls, self.fail = [], fail

    async def stream(self, text, language):
        self.calls.append((text, language))
        if self.fail:
            raise RuntimeError("quota")
        yield b"ID3"
        yield b"mp3"


class Resp:
    def __init__(self, body=None, content=b"", status=200):
        self._body, self.content, self.status_code = body or {}, content, status

    def json(self):
        return self._body

    def raise_for_status(self):
        if self.status_code >= 400:
            raise RuntimeError(f"HTTP {self.status_code}")


class FakeHTTP:
    """Telegram getFile / file download / sendVoice / sendMessage and Deepgram, recorded."""

    def __init__(self, transcript="Time ఎంత?"):
        self.transcript, self.posts, self.gets = transcript, [], []

    async def post(self, url, **kw):
        self.posts.append((url, kw))
        if url.endswith("/getFile"):
            return Resp({"ok": True, "result": {"file_path": "voice/file_7.oga"}})
        if url.startswith(tv.DEEPGRAM_URL):
            alt = {"transcript": self.transcript}
            return Resp({"results": {"channels": [{"alternatives": [alt]}]}})
        return Resp({"ok": True})

    async def get(self, url, **kw):
        self.gets.append(url)
        return Resp(content=b"OggS-voice")

    def sent(self, method):
        return [kw for url, kw in self.posts if url.endswith("/" + method)]


def voice_message(chat="111", **voice):
    return {"chat": {"id": int(chat), "type": "private"},
            "voice": {"file_id": "F1", "mime_type": "audio/ogg", "file_size": 9000, **voice}}


SETTINGS = types.SimpleNamespace(deepgram_api_key="DG", local_stt_language="", local_stt_model="")


def replies(log):
    async def handle_text(text, language):
        log.append((text, language))
        return "ఇప్పుడు సమయం 4:47 PM, sir." if language == "te-IN" else "It's 4:47 PM, sir."
    return handle_text


def test_telugu_voice_note_gets_a_telugu_voice_answer():
    http, asked, tts = FakeHTTP("Time ఎంత?"), [], FakeTTS()
    reply = asyncio.run(tv.answer_voice_message(voice_message(), replies(asked), settings=SETTINGS, tts=tts,
                                                client=http))
    assert asked == [("Time ఎంత?", "te-IN")]
    assert reply.text == "ఇప్పుడు సమయం 4:47 PM, sir." and reply.audio == b"ID3mp3"
    assert tts.calls == [("ఇప్పుడు సమయం 4:47 PM, sir.", "te-IN")]
    assert http.gets == ["https://api.telegram.org/file/botTOKEN/voice/file_7.oga"]
    deepgram = [kw for url, kw in http.posts if url == tv.DEEPGRAM_URL][0]
    assert deepgram["content"] == b"OggS-voice" and deepgram["params"]["language"] == "multi"
    assert deepgram["headers"]["Authorization"] == "Token DG"
    (voice,) = http.sent("sendVoice")
    assert voice["data"] == {"chat_id": "111", "caption": "ఇప్పుడు సమయం 4:47 PM, sir."}
    assert voice["files"]["voice"][1] == b"ID3mp3"
    assert http.sent("sendMessage") == []  # the caption already has the text


def test_only_the_owner_is_answered():
    http, asked = FakeHTTP(), []
    out = asyncio.run(tv.answer_voice_message(voice_message(chat="999"), replies(asked), settings=SETTINGS,
                                              tts=FakeTTS(), client=http))
    assert out is None and asked == [] and http.posts == []


def test_not_a_voice_note_or_too_big_is_left_alone():
    assert tv.owner_voice({"chat": {"id": 111}, "text": "hi"}, "111") is None
    assert tv.owner_voice(voice_message(file_size=tv.MAX_VOICE_BYTES + 1), "111") is None
    assert tv.owner_voice(voice_message(), "") is None  # Telegram not set up


def test_no_voice_if_elevenlabs_fails_the_text_still_goes():
    http = FakeHTTP("what's the time")
    reply = asyncio.run(tv.answer_voice_message(voice_message(), replies([]), settings=SETTINGS,
                                                tts=FakeTTS(fail=True), client=http))
    assert reply.audio == b"" and http.sent("sendVoice") == []
    assert http.sent("sendMessage") == [{"json": {"chat_id": "111", "text": "It's 4:47 PM, sir."}}]


def test_silent_voice_note_and_brain_failure():
    async def hear_nothing(audio):
        return "  "

    async def broken(text, language):
        raise RuntimeError("gemini down")

    empty = asyncio.run(tv.handle_voice(b"x", replies([]), transcribe_fn=hear_nothing))
    assert empty.text == tv.DIDNT_HEAR["en-IN"]

    async def hear_telugu(audio):
        return "యూట్యూబ్ ఓపెన్ చెయ్యి"

    failed = asyncio.run(tv.handle_voice(b"x", broken, transcribe_fn=hear_telugu))
    assert failed.language == "te-IN" and failed.text == tv.SOMETHING_WRONG["te-IN"]


def test_long_reply_goes_as_a_message_next_to_the_voice():
    async def long_reply(text, language):
        return "word " * 400

    http = FakeHTTP("summarise my emails")
    asyncio.run(tv.answer_voice_message(voice_message(), long_reply, settings=SETTINGS, tts=FakeTTS(), client=http))
    (voice,) = http.sent("sendVoice")
    assert "caption" not in voice["data"]
    assert len(http.sent("sendMessage")) == 1


def test_transcript_parsing():
    assert tv.transcript_of({}) == ""
    assert tv.transcript_of({"results": {"channels": [{"alternatives": [{"transcript": " hi "}]}]}}) == "hi"


def test_stand_in_handle_text_uses_the_brain_with_history():
    from app.contracts import HANGUP

    seen = []

    class Brain:
        async def respond(self, ctx, history, text):
            seen.append((ctx.direction, ctx.language, [t.text for t in history], text))
            yield "Opening "
            yield "YouTube."
            yield HANGUP

    handle = tv.brain_handle_text(Brain())
    assert asyncio.run(handle("open youtube", "en-IN")) == "Opening YouTube."
    asyncio.run(handle("యూట్యూబ్ మూసేయ్", "te-IN"))
    assert seen[1] == ("local", "te-IN", ["open youtube", "Opening YouTube."], "యూట్యూబ్ మూసేయ్")


class FakeVoice:
    def __init__(self, data=b"", fail=None):
        self.data, self.fail, self.calls = data, fail, []

    async def stream(self, text, language):
        self.calls.append(language)
        if self.fail:
            raise RuntimeError(self.fail)
        yield self.data


def collect(voice, text="హలో", language="te-IN"):
    async def run_it():
        return b"".join([c async for c in voice.stream(text, language)])
    return asyncio.run(run_it())


def test_free_voice_when_elevenlabs_refuses_and_why_is_logged_once(caplog):
    asked = []

    async def explain():
        asked.append(1)
        return "quota_exceeded: This request exceeds your quota"

    eleven, free = FakeVoice(fail="Client error '401 Unauthorized'"), FakeVoice(b"edge-mp3")
    voice = tv.FallbackVoice(eleven, free, explain)
    with caplog.at_level("WARNING"):
        assert collect(voice) == b"edge-mp3"
        assert collect(voice) == b"edge-mp3"
    assert free.calls == ["te-IN", "te-IN"] and asked == [1]  # asked ElevenLabs why only once
    assert "quota_exceeded" in caplog.text


def test_elevenlabs_first_when_it_works():
    eleven, free = FakeVoice(b"eleven-mp3"), FakeVoice(b"edge-mp3")
    assert collect(tv.FallbackVoice(eleven, free)) == b"eleven-mp3" and free.calls == []


def test_no_voice_at_all_still_sends_the_text():
    voice = tv.FallbackVoice(FakeVoice(fail="401"), None)

    async def hear(audio):
        return "what's the time"

    async def reply(text, language):
        return "It's 4 PM, sir."

    out = asyncio.run(tv.handle_voice(b"x", reply, transcribe_fn=hear, tts=voice))
    assert out.text == "It's 4 PM, sir." and out.audio == b""


def test_elevenlabs_reason_reads_its_error():
    class Client:
        async def post(self, url, **kw):
            return Resp({"detail": {"status": "quota_exceeded", "message": "You have 0 credits left."}}, status=401)

    settings = types.SimpleNamespace(elevenlabs_voice_id="v", elevenlabs_api_key="k", elevenlabs_model="m")
    assert asyncio.run(tv.elevenlabs_reason(settings, Client())) == "quota_exceeded: You have 0 credits left."


def test_edge_voices_are_male_jarvis_voices():
    assert tv.EdgeVoice.VOICES["te-IN"] == "te-IN-MohanNeural"
    assert set(tv.EdgeVoice.VOICES) == {"te-IN", "en-IN", "hi-IN"}


def test_free_voice_tries_the_same_male_voice_again(monkeypatch):
    import sys

    used = []

    class Communicate:
        def __init__(self, text, voice):
            self.voice = voice
            used.append(voice)

        async def stream(self):
            if len(used) == 2:  # the first try sent nothing
                yield {"type": "audio", "data": b"mohan"}

    monkeypatch.setitem(sys.modules, "edge_tts", types.SimpleNamespace(Communicate=Communicate))
    assert collect(tv.EdgeVoice()) == b"mohan"
    assert used == ["te-IN-MohanNeural", "te-IN-MohanNeural"]  # never a woman's voice (owner, 18 Dec)


def test_typed_message_gets_a_text_answer_owner_only():
    asked = []
    http = FakeHTTP()
    reply = asyncio.run(tv.answer_text_message({"chat": {"id": 111}, "text": "Time ఎంత?"}, replies(asked),
                                               client=http))
    assert asked == [("Time ఎంత?", "te-IN")] and reply == "ఇప్పుడు సమయం 4:47 PM, sir."
    assert http.sent("sendMessage") == [{"json": {"chat_id": "111", "text": reply}}]
    assert asyncio.run(tv.answer_text_message({"chat": {"id": 999}, "text": "hi"}, replies(asked),
                                              client=FakeHTTP())) is None
    assert len(asked) == 1


def test_start_command_says_hello_without_the_brain():
    asked = []
    reply = asyncio.run(tv.answer_text_message({"chat": {"id": 111}, "text": "/start"}, replies(asked),
                                               client=FakeHTTP()))
    assert reply.startswith(tv.HELLO) and "/status" in reply and "/reminders" in reply
    assert asked == []


def test_updates_are_routed_by_kind(monkeypatch):
    seen = []

    async def voice(message, handle_text, **kw):
        seen.append("voice")

    async def text(message, handle_text, **kw):
        seen.append("text")

    monkeypatch.setattr(tv, "answer_voice_message", voice)
    monkeypatch.setattr(tv, "answer_text_message", text)
    for update in ({"message": voice_message()}, {"message": {"chat": {"id": 111}, "text": "hi"}},
                   {"message": {"chat": {"id": 111}, "sticker": {}}}):
        asyncio.run(tv.handle_update(update, replies([]), settings=SETTINGS))
    assert seen == ["voice", "text"]


def test_a_misheard_voice_note_is_not_acted_on():
    asked = []

    async def brain(text, language):
        asked.append(text)
        return "Timer set."

    async def hear_arabic(audio):  # a short Telugu clip Deepgram returned in Arabic letters
        return "تايمر"

    out = asyncio.run(tv.handle_voice(b"x", brain, transcribe_fn=hear_arabic))
    assert asked == []  # nothing was done
    assert "didn't do anything" in out.text and "تايمر" in out.text
    assert "మళ్ళీ చెప్పండి" in out.text


def test_mixed_telugu_and_english_is_still_acted_on():
    asked = []

    async def brain(text, language):
        asked.append((text, language))
        return "Opening YouTube."

    async def hear(audio):
        return "YouTube ఓపెన్ చెయ్యి"

    asyncio.run(tv.handle_voice(b"x", brain, transcribe_fn=hear))
    assert asked == [("YouTube ఓపెన్ చెయ్యి", "te-IN")]
