import asyncio
import base64

from app.brain.stub import StubBrain
from app.contracts import Turn
from app.db.call_store import MemoryCallStore
from app.voice.calls import OutboundRequest
from app.voice.container import build_container
from app.voice.stt import Transcript
from tests.fakes import SETTINGS, FakeSTT, FakeTelephony, FakeTTS, SlowBrain


def make(brain=None):
    tel, stt, tts = FakeTelephony(), FakeSTT(), FakeTTS()
    c = build_container(
        SETTINGS, store=MemoryCallStore(), brain=brain or StubBrain("Nithin"),
        telephony=tel, stt=stt, tts=tts,
    )
    return c, tel, stt, tts


def start_msg(token, call_sid="CA0001"):
    return {"event": "start", "start": {"streamSid": "MZ1", "callSid": call_sid,
                                        "customParameters": {"token": token}}}


def test_outbound_realtime_call_asks_and_reports_back_by_sms():
    async def scenario():
        c, tel, stt, tts = make()
        rec = await c.outbound.place_call(
            OutboundRequest(to="+919000000000", task="Did you take your evening tablets?")
        )
        assert rec.mode == "realtime"
        assert tel.calls[0]["url"] == f"https://example.ngrok.app/voice/answer?cid={rec.call_id}"

        twiml = await c.answer(rec.call_id)
        assert "<Stream url=\"wss://example.ngrok.app/voice/stream\">" in twiml
        token = twiml.split('value="')[1].split('"')[0]

        sent = []

        async def send(m):
            sent.append(m)

        s = c.new_realtime_session(send)
        await s.handle({"event": "connected"})
        await s.handle(start_msg(token))
        await s.wait_idle()
        assert tts.spoken == [
            "Hello!",
            "This is an AI assistant calling on behalf of Nithin.",
            "Did you take your evening tablets?",
        ]
        assert [m["event"] for m in sent] == ["media", "mark"] * 3

        # caller audio is forwarded to STT
        await s.handle({"event": "media", "media": {"payload": base64.b64encode(b"abc").decode()}})
        assert bytes(stt.session.audio) == b"abc"

        # Twilio confirms playback, caller answers
        for m in [x for x in sent if x["event"] == "mark"]:
            await s.handle({"event": "mark", "mark": m["mark"]})
        await stt.session.on_event(Transcript("Yes, I took them", is_final=True, speech_final=True))
        await s.wait_idle()
        assert tts.spoken[-3:] == ["Thank you!", "I'll let Nithin know.", "Bye!"]
        assert tel.hangups == []  # waits for goodbye to finish playing

        bye_marks = [x for x in sent if x["event"] == "mark"][-3:]
        for m in bye_marks[:-1]:
            await s.handle({"event": "mark", "mark": m["mark"]})
        assert tel.hangups == []  # still playing the last sentence
        await s.handle({"event": "mark", "mark": bye_marks[-1]["mark"]})
        assert tel.hangups == ["CA0001"]

        await s.handle({"event": "stop"})
        assert stt.session.closed
        assert tel.sms == [("+919999999999",
                            "Asked +919000000000: Did you take your evening tablets? Reply: Yes, I took them")]
        stored = await c.store.get_call(rec.call_id)
        assert stored.status == "completed" and stored.result["data"]["reply"] == "Yes, I took them"

        # status webhook arriving afterwards must not report twice
        assert await c.finalizer.finalize(rec.call_id, "completed") is None
        assert len(tel.sms) == 1

    asyncio.run(scenario())


def test_barge_in_clears_playback_and_records_interruption():
    async def scenario():
        brain = SlowBrain()
        c, tel, stt, tts = make(brain)
        await c.register_inbound("CA9", "+911", "+912")
        token = (await c.answer("CA9")).split('value="')[1].split('"')[0]
        sent = []

        async def send(m):
            sent.append(m)

        s = c.new_realtime_session(send)
        await s.handle(start_msg(token, "CA9"))
        await brain.started.wait()
        await asyncio.sleep(0.05)
        assert s.is_speaking

        await stt.session.on_event(Transcript("wait", is_final=False))
        assert {"event": "clear", "streamSid": "MZ1"} in sent
        assert not s.is_speaking
        turns = await c.store.get_turns("CA9")
        assert turns[-1].role == "assistant" and turns[-1].interrupted

        await stt.session.on_event(Transcript("wait stop", is_final=True, speech_final=True))
        await s.wait_idle()
        assert tts.spoken[-1] == "Got it: wait stop."
        await s.close()

    asyncio.run(scenario())


def test_invalid_stream_token_is_rejected():
    async def scenario():
        c, *_ = make()

        async def send(m):
            pass

        s = c.new_realtime_session(send)
        try:
            await s.handle(start_msg("forged"))
        except PermissionError:
            return
        raise AssertionError("expected PermissionError")

    asyncio.run(scenario())


def test_telugu_uses_realtime_when_keys_are_set():
    async def scenario():
        c, *_ = make()
        rec = await c.outbound.place_call(OutboundRequest(
            to="+919000000000", task="మీరు భోజనం చేశారా?", language="te-IN"))
        assert rec.mode == "realtime"

    asyncio.run(scenario())


def test_telugu_simple_mode_end_to_end():
    async def scenario():
        c, tel, *_ = make()
        rec = await c.outbound.place_call(OutboundRequest(
            to="+919000000000", task="మీరు సాయంత్రం టాబ్లెట్లు వేసుకున్నారా?",
            language="te-IN", report_via="call", mode="simple",
        ))
        assert rec.mode == "simple"

        twiml = await c.answer(rec.call_id)
        assert "<Gather" in twiml and 'language="te-IN"' in twiml
        assert "మీరు సాయంత్రం టాబ్లెట్లు వేసుకున్నారా?" in twiml

        # silence -> reprompt, then give up
        assert "మీ మాట వినిపించడం లేదు" in await c.simple.turn(rec.call_id, None, silent=1)
        assert "<Hangup/>" in await c.simple.turn(rec.call_id, "", silent=3)

        twiml = await c.simple.turn(rec.call_id, "అవును, వేసుకున్నాను")
        assert "ధన్యవాదాలు" in twiml and "<Hangup/>" in twiml

        result = await c.finalizer.finalize(rec.call_id, "completed")
        assert "అవును, వేసుకున్నాను" in result.summary
        report = tel.calls[-1]
        assert report["to"] == "+919999999999" and "అవును" in report["twiml"]

    asyncio.run(scenario())


def test_unanswered_call_reports_no_answer():
    async def scenario():
        c, tel, *_ = make()
        rec = await c.outbound.place_call(OutboundRequest(to="+91800", task="Hi?"))
        result = await c.finalizer.finalize(rec.call_id, "no-answer")
        assert result.outcome == "no-answer"
        assert "not answered" in tel.sms[0][1]

    asyncio.run(scenario())


def test_inbound_simple_echo_keeps_history():
    async def scenario():
        settings_no_rt = SETTINGS.__class__(**{**SETTINGS.__dict__, "voice_mode": "simple"})
        c = build_container(settings_no_rt, store=MemoryCallStore(), brain=StubBrain(),
                            telephony=FakeTelephony(), stt=FakeSTT(), tts=FakeTTS())
        await c.register_inbound("CA5", "+911", "+912")
        assert "How can I help you?" in await c.answer("CA5")
        assert "You said: remind me at 6." in await c.simple.turn("CA5", "remind me at 6")
        turns = await c.store.get_turns("CA5")
        assert [t.role for t in turns] == ["assistant", "user", "assistant"]
        assert isinstance(turns[0], Turn)

    asyncio.run(scenario())


def test_call_result_can_go_to_telegram(monkeypatch):
    from app.tools import telegram

    sent = []

    async def fake_send(text):
        sent.append(text)
        return {"sent_to_phone": True}

    monkeypatch.setattr(telegram, "send_text", fake_send)

    async def scenario():
        c, tel, *_ = make()
        rec = await c.outbound.place_call(OutboundRequest(to="+91800", task="Hi?", report_via="telegram"))
        await c.finalizer.finalize(rec.call_id, "no-answer")
        assert sent == ["📞 Call to +91800 was not answered (no-answer)."]
        assert tel.sms == []  # not by SMS as well

    asyncio.run(scenario())


def test_place_call_reports_to_telegram_when_it_is_set_up(monkeypatch):
    from app.agents import communication
    from app.tools import telegram

    monkeypatch.setattr(telegram, "token", lambda: "T")
    monkeypatch.setattr(telegram, "chat_id", lambda: "1")
    assert communication.default_report_via() == "telegram"
    monkeypatch.setattr(telegram, "chat_id", lambda: "")
    assert communication.default_report_via() == "sms"


def test_call_language_wins_over_the_language_of_the_request():
    from dataclasses import replace

    async def scenario():
        tel, stt, tts = FakeTelephony(), FakeSTT(), FakeTTS()
        c = build_container(replace(SETTINGS, call_language="te-IN"), store=MemoryCallStore(),
                            brain=StubBrain("Nithin"), telephony=tel, stt=stt, tts=tts)
        rec = await c.outbound.place_call(OutboundRequest(to="+91800", task="Hi?", language="en-IN"))
        assert rec.language == "te-IN"

    asyncio.run(scenario())


def test_calls_not_ready_says_why():
    from dataclasses import replace

    from app.agents.communication import calls_not_ready

    assert calls_not_ready(SETTINGS) == ""
    assert "TWILIO_PHONE_NUMBER" in calls_not_ready(replace(SETTINGS, twilio_phone_number=""))
    assert "laptop" in calls_not_ready(replace(SETTINGS, public_base_url="auto"))


def test_call_uses_twilios_voice_when_elevenlabs_has_no_credits():
    from app.voice.calls import OutboundService

    async def scenario(problem):
        async def voice_problem():
            return problem

        tel = FakeTelephony()
        svc = OutboundService(SETTINGS, MemoryCallStore(), tel, voice_problem=voice_problem)
        return (await svc.place_call(OutboundRequest(to="+91800", task="Hi?", language="te-IN"))).mode

    assert asyncio.run(scenario("quota_exceeded: You have 0 credits remaining")) == "simple"
    assert asyncio.run(scenario("")) == "realtime"


def test_gather_waits_longer_when_asked_and_expects_the_owners_name(monkeypatch):
    async def scenario():
        c, *_ = make()
        rec = await c.outbound.place_call(OutboundRequest(
            to="+919000000000", task="ఫ్రీగా ఉన్నారా?", language="te-IN", mode="simple"))
        twiml = await c.answer(rec.call_id)
        assert 'speechTimeout="auto"' in twiml and 'hints="Nithin"' in twiml
        monkeypatch.setenv("CALL_SPEECH_TIMEOUT", "2")
        assert 'speechTimeout="2"' in await c.simple.turn(rec.call_id, None, silent=1)
        monkeypatch.setenv("CALL_SPEECH_TIMEOUT", "soon")  # nonsense -> auto
        assert 'speechTimeout="auto"' in await c.simple.turn(rec.call_id, None, silent=1)

    asyncio.run(scenario())


class ThinkingBrain:
    """Takes a moment to answer, like Gemini on a busy day."""

    def __init__(self, delay: float) -> None:
        self.delay = delay

    async def opening(self, ctx):
        yield "Are you free to talk?"

    async def respond(self, ctx, history, user_text):
        await asyncio.sleep(self.delay)
        yield f"Got it: {user_text}."

    async def summarize(self, ctx, history):
        from app.contracts import CallResult

        return CallResult(summary="ok")


def simple_call(brain):
    settings = SETTINGS.__class__(**{**SETTINGS.__dict__, "voice_mode": "simple"})
    return build_container(settings, store=MemoryCallStore(), brain=brain,
                           telephony=FakeTelephony(), stt=FakeSTT(), tts=FakeTTS())


def test_a_slow_reply_gets_a_filler_first_then_the_answer(monkeypatch):
    monkeypatch.setenv("CALL_FILLER_AFTER", "0.05")

    async def scenario():
        c = simple_call(ThinkingBrain(0.3))
        rec = await c.outbound.place_call(OutboundRequest(to="+919000000000", task="Free?", language="te-IN",
                                                          mode="simple"))
        await c.answer(rec.call_id)
        first = await c.simple.turn(rec.call_id, "అవును")
        assert "<Redirect" in first and f"/voice/simple/reply?cid={rec.call_id}" in first
        assert any(f in first for f in ("సరే...", "హా, ఒక్క క్షణం...", "అలాగా...")) and "<Gather" not in first
        answer = await c.simple.reply(rec.call_id)
        assert "Got it: అవును." in answer and "<Gather" in answer
        turns = [t.role for t in await c.store.get_turns(rec.call_id)]
        assert turns == ["assistant", "user", "assistant"]  # the filler isn't part of the conversation

    asyncio.run(scenario())


def test_a_quick_reply_needs_no_filler(monkeypatch):
    monkeypatch.setenv("CALL_FILLER_AFTER", "1")

    async def scenario():
        c = simple_call(ThinkingBrain(0))
        rec = await c.outbound.place_call(OutboundRequest(to="+919000000000", task="Free?", mode="simple"))
        await c.answer(rec.call_id)
        out = await c.simple.turn(rec.call_id, "yes")
        assert "Got it: yes." in out and "/voice/simple/reply" not in out

    asyncio.run(scenario())


def test_filler_can_be_switched_off_and_a_lost_reply_asks_again(monkeypatch):
    from app.voice import simple

    monkeypatch.setenv("CALL_FILLER_AFTER", "off")
    assert simple.filler_after() is None
    monkeypatch.setenv("CALL_FILLER_AFTER", "soon")
    assert simple.filler_after() == 1.0
    assert simple.filler("te-IN", 0) != simple.filler("te-IN", 1)  # not the same word every turn

    async def scenario():
        c = simple_call(ThinkingBrain(0))
        rec = await c.outbound.place_call(OutboundRequest(to="+919000000000", task="Free?", mode="simple"))
        out = await c.simple.reply(rec.call_id)  # nothing pending (e.g. Jarvis restarted)
        assert "<Gather" in out

    asyncio.run(scenario())
