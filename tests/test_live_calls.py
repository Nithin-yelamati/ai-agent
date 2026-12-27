"""Faster calls with Gemini Live (Nithin): CALL_ENGINE=live, with a fake Gemini Live."""

import asyncio
import base64
from dataclasses import replace
from types import SimpleNamespace as NS

from app.brain.stub import StubBrain
from app.db.call_store import MemoryCallStore
from app.voice import live
from app.voice.calls import OutboundRequest
from app.voice.container import build_container
from tests.fakes import SETTINGS, FakeSTT, FakeTelephony, FakeTTS

LIVE = replace(SETTINGS, call_engine="live", gemini_api_key="test-key")
TASK = "Ask Hemanth if he is free at 6"


class FakeConnection:
    def __init__(self, script):
        self.script, self.audio, self.texts, self.tool_results = script, [], [], []
        self.closed = False
        self.queue: asyncio.Queue = asyncio.Queue()

    async def send_audio(self, pcm16k):
        self.audio.append(pcm16k)

    async def send_text(self, text):
        self.texts.append(text)

    async def send_tool_result(self, call_id, name, result):
        self.tool_results.append((call_id, name, result))

    async def events(self):
        for event in self.script:
            yield event
        while True:  # stays open like the real one, until closed
            yield await self.queue.get()

    async def close(self):
        self.closed = True


class FakeConnector:
    def __init__(self, script=(), fail=False):
        self.script, self.fail = list(script), fail
        self.system = None
        self.conn = None

    async def connect(self, system, language):
        if self.fail:
            raise RuntimeError("model not found")
        self.system, self.language = system, language
        self.conn = FakeConnection(self.script)
        return self.conn


def make(connector, settings=LIVE):
    tel = FakeTelephony()
    c = build_container(settings, store=MemoryCallStore(), brain=StubBrain("Nithin"),
                        telephony=tel, stt=FakeSTT(), tts=FakeTTS())
    c.live = connector
    return c, tel


def start_msg(token, call_sid="CA0001"):
    return {"event": "start", "start": {"streamSid": "MZ1", "callSid": call_sid,
                                        "customParameters": {"token": token}}}


async def placed(c):
    rec = await c.outbound.place_call(OutboundRequest(to="+919000000000", task=TASK))
    twiml = await c.answer(rec.call_id)
    return rec, twiml, twiml.split('value="')[1].split('"')[0]


def test_live_is_off_unless_call_engine_live():
    async def scenario():
        c, _ = make(None, SETTINGS)
        rec = await c.outbound.place_call(OutboundRequest(to="+919000000000", task=TASK))
        assert rec.mode == "realtime"
        c2, _ = make(FakeConnector(), replace(LIVE, gemini_api_key=""))  # no key: off
        assert (await c2.outbound.place_call(OutboundRequest(to="+91900", task=TASK))).mode != "live"
        c3, _ = make(FakeConnector())
        asked = await c3.outbound.place_call(OutboundRequest(to="+91900", task=TASK, mode="simple"))
        assert asked.mode == "simple"  # a request that names its mode keeps it
    asyncio.run(scenario())


def test_live_call_streams_with_a_fallback_redirect():
    async def scenario():
        c, _ = make(FakeConnector())
        rec, twiml, _ = await placed(c)
        assert rec.mode == "live"
        assert '<Stream url="wss://example.ngrok.app/voice/stream">' in twiml
        assert f'<Redirect method="POST">https://example.ngrok.app/voice/answer?cid={rec.call_id}</Redirect>' in twiml
    asyncio.run(scenario())


def test_a_live_call_talks_saves_the_transcript_and_hangs_up_after_goodbye():
    async def scenario():
        script = [
            live.LiveAudio(bytes(4800)),  # 100 ms of 24 kHz audio
            live.LiveText("assistant", "Hello, I'm Nithin's AI assistant. "),
            live.LiveText("assistant", "Are you free at 6?"),
            live.LiveTurnDone(),
            live.LiveText("user", "Yes, I'm free."),
            live.LiveText("assistant", "Great, I'll tell him. Bye!"),
            live.LiveTurnDone(),
            live.LiveToolCall("t1", "end_call"),
        ]
        connector = FakeConnector(script)
        c, tel = make(connector)
        rec, _, token = await placed(c)
        sent = []

        async def send(m):
            sent.append(m)

        s = c.new_stream_session(send)
        await s.handle({"event": "connected"})
        await s.handle(start_msg(token))
        assert isinstance(s.inner, live.LiveSession)
        assert "Nithin's AI assistant" in connector.system and TASK in connector.system
        assert connector.language == rec.language
        assert f"Speak {live.LANGUAGE_NAMES.get(rec.language, rec.language)}" in connector.system
        assert connector.conn.texts == [live.KICKOFF]

        await s.handle({"event": "media", "media": {"payload": base64.b64encode(bytes([0xFF] * 160)).decode()}})
        assert len(connector.conn.audio) == 1 and len(connector.conn.audio[0]) == 640

        await asyncio.sleep(0.05)
        media = [m for m in sent if m["event"] == "media"]
        assert len(base64.b64decode(media[0]["media"]["payload"])) == 800  # 24k -> 8k mu-law
        assert connector.conn.tool_results == [("t1", "end_call", {"ok": True})]
        assert tel.hangups == []  # the goodbye is still playing
        for m in [m for m in sent if m["event"] == "mark"]:
            await s.handle({"event": "mark", "mark": m["mark"]})
        assert tel.hangups == ["CA0001"]

        await s.handle({"event": "stop"})
        turns = [(t.role, t.text) for t in await c.store.get_turns(rec.call_id)]
        assert turns == [
            ("assistant", "Hello, I'm Nithin's AI assistant. Are you free at 6?"),
            ("user", "Yes, I'm free."),
            ("assistant", "Great, I'll tell him. Bye!"),
        ]
        assert connector.conn.closed
    asyncio.run(scenario())


def test_talking_over_jarvis_clears_the_phone_audio():
    async def scenario():
        connector = FakeConnector([live.LiveAudio(bytes(480)), live.LiveInterrupted()])
        c, _ = make(connector)
        _, _, token = await placed(c)
        sent = []

        async def send(m):
            sent.append(m)

        s = c.new_stream_session(send)
        await s.handle(start_msg(token))
        await asyncio.sleep(0.05)
        assert {"event": "clear", "streamSid": "MZ1"} in sent
        await s.close()
    asyncio.run(scenario())


def test_if_gemini_live_fails_the_call_falls_back_to_simple():
    async def scenario():
        c, tel = make(FakeConnector(fail=True))
        rec, _, token = await placed(c)
        s = c.new_stream_session(lambda m: asyncio.sleep(0))
        try:
            await s.handle(start_msg(token))
            raise AssertionError("should end the stream")
        except live.StreamDone:
            pass
        await s.close()
        rec = await c.store.get_call(rec.call_id)
        assert rec.mode == "simple" and rec.status != "completed"  # not finalized: the call goes on
        assert "<Gather" in await c.answer(rec.call_id)  # the <Redirect> lands in the normal flow
        assert tel.hangups == []
    asyncio.run(scenario())


def test_a_stuck_call_is_hung_up_at_the_time_limit():
    async def scenario():
        connector = FakeConnector()
        c, tel = make(connector)
        _, _, token = await placed(c)
        s = c.new_stream_session(lambda m: asyncio.sleep(0))
        await s.handle(start_msg(token))
        s.inner._timers[0].cancel()
        s.inner._timers[0] = asyncio.create_task(s.inner._time_limit())
        s.inner.max_seconds = 0
        await asyncio.sleep(0.05)
        assert tel.hangups == ["CA0001"]
        await s.close()
    asyncio.run(scenario())


def test_bad_token_is_rejected():
    async def scenario():
        c, _ = make(FakeConnector())
        s = c.new_stream_session(lambda m: asyncio.sleep(0))
        try:
            await s.handle(start_msg("nope"))
            raise AssertionError("should reject")
        except PermissionError:
            pass
    asyncio.run(scenario())


def test_translate_reads_google_genai_messages():
    msg = NS(server_content=NS(
        interrupted=False, input_transcription=NS(text="avunu"),
        model_turn=NS(parts=[NS(inline_data=NS(data=b"\x01\x02")), NS(inline_data=None)]),
        output_transcription=NS(text="Sare"), turn_complete=True), tool_call=None)
    events = live.translate(msg)
    assert [type(e).__name__ for e in events] == ["LiveText", "LiveAudio", "LiveText", "LiveTurnDone"]
    call = NS(server_content=None, tool_call=NS(function_calls=[NS(id="x", name="end_call")]))
    assert live.translate(call)[0] == live.LiveToolCall("x", "end_call")
