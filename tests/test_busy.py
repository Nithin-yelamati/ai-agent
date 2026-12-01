"""Answering calls when the owner is busy: forwarding, message taking, SMS to owner."""

import asyncio
import time
from dataclasses import replace

from app.brain.stub import StubBrain
from app.db.call_store import MemoryCallStore
from app.voice.container import build_container
from app.voice.messages import OwnerStatus, same_number
from app.voice.stt import Transcript
from tests.fakes import SETTINGS, FakeSTT, FakeTelephony, FakeTTS

OWNER = "+919999999999"  # SETTINGS.owner_phone_number
CALLER = "+918888888888"


def make(**overrides):
    settings = replace(SETTINGS, voice_mode="simple", **overrides)
    tel = FakeTelephony()
    c = build_container(settings, store=MemoryCallStore(), brain=StubBrain("Nithin"),
                        telephony=tel, stt=FakeSTT(), tts=FakeTTS())
    return c, tel


async def incoming(c, sid="CA100", caller=CALLER):
    await c.register_inbound(sid, caller, "+15550001111")
    return await c.answer_inbound(sid)


def test_available_owner_gets_the_call_first():
    async def scenario():
        c, tel = make()
        twiml = await incoming(c)
        assert f"<Number>{OWNER}</Number>" in twiml
        assert 'timeout="20"' in twiml
        assert 'action="https://example.ngrok.app/voice/dial-result?cid=CA100"' in twiml
        assert (await c.store.get_call("CA100")).purpose == "forwarded"

        # owner picked up and talked: just hang up afterwards, no SMS
        assert "<Hangup/>" in await c.after_dial("CA100", "completed")
        await c.finalizer.finalize("CA100", "completed")
        assert tel.sms == []

    asyncio.run(scenario())


def test_no_answer_then_message_is_taken_and_texted():
    async def scenario():
        c, tel = make()
        await incoming(c)
        twiml = await c.after_dial("CA100", "no-answer")
        assert "Nithin can&apos;t take your call" in twiml or "Nithin can't take your call" in twiml
        assert "<Gather" in twiml

        twiml = await c.simple.turn("CA100", "Hi this is Ravi, please call me back about the project")
        assert "I&apos;ll pass this on" in twiml or "I'll pass this on" in twiml
        assert "<Hangup/>" in twiml

        result = await c.finalizer.finalize("CA100", "completed")
        assert result.outcome == "message"
        assert tel.sms == [(OWNER, f"Message from {CALLER}: Hi this is Ravi, please call me back about the project")]
        msgs = await c.store.list_calls("message")
        assert [m.call_id for m in msgs] == ["CA100"]

    asyncio.run(scenario())


def test_busy_owner_skips_ringing():
    async def scenario():
        c, tel = make()
        await c.availability.set(True, minutes=60, note="in class")
        twiml = await incoming(c)
        assert "<Dial" not in twiml
        assert "can" in twiml and "<Gather" in twiml
        assert (await c.store.get_call("CA100")).purpose == "message"

    asyncio.run(scenario())


def test_busy_expires():
    status = OwnerStatus(busy=True, until=time.time() - 1)
    assert not status.is_busy()
    assert OwnerStatus(busy=True).is_busy()
    assert not OwnerStatus(busy=False).is_busy()


def test_short_reply_gets_one_follow_up_question():
    async def scenario():
        c, tel = make()
        await c.availability.set(True)
        await incoming(c)
        twiml = await c.simple.turn("CA100", "Ravi here")
        assert "what&apos;s your message" in twiml or "what's your message" in twiml
        assert "<Hangup/>" not in twiml
        twiml = await c.simple.turn("CA100", "call me back")
        assert "<Hangup/>" in twiml
        await c.finalizer.finalize("CA100", "completed")
        assert tel.sms[0][1] == f"Message from {CALLER}: Ravi here call me back"

    asyncio.run(scenario())


def test_silent_caller_still_reported():
    async def scenario():
        c, tel = make()
        await c.availability.set(True)
        await incoming(c)
        await c.finalizer.finalize("CA100", "completed")  # hung up without speaking
        assert tel.sms == [(OWNER, f"Missed call from {CALLER} (no message left).")]

    asyncio.run(scenario())


def test_owner_number_without_pin_only_leaves_a_message():
    async def scenario():
        c, tel = make()  # SETTINGS has no OWNER_PIN: caller ID alone is never trusted
        twiml = await incoming(c, caller="09999999999")  # same number, local format
        assert "<Dial" not in twiml  # don't ring the owner's own phone
        assert "How can I help you?" not in twiml
        assert (await c.store.get_call("CA100")).purpose == "message"

    asyncio.run(scenario())


def test_owner_number_with_pin_is_asked_for_it():
    async def scenario():
        c, tel = make(owner_pin="2580")
        twiml = await incoming(c, caller="09999999999")
        assert "PIN" in twiml
        assert (await c.store.get_call("CA100")).purpose == "verify"

    asyncio.run(scenario())


def test_forwarding_off_or_no_owner_number_takes_message():
    async def scenario():
        c, tel = make(forward_calls=False)
        assert "<Dial" not in await incoming(c)
        c, tel = make(owner_phone_number="")
        twiml = await incoming(c)
        assert "<Dial" not in twiml and "<Gather" in twiml
        await c.simple.turn("CA100", "this is a long enough message for him")
        await c.finalizer.finalize("CA100", "completed")
        assert tel.sms == []  # nowhere to send it, but it's saved
        assert (await c.store.list_calls("message"))[0].result["outcome"] == "message"

    asyncio.run(scenario())


def test_message_in_telugu():
    async def scenario():
        c, tel = make(default_language="te-IN")
        await c.availability.set(True)
        twiml = await incoming(c)
        assert "సందేశం" in twiml and 'language="te-IN"' in twiml
        twiml = await c.simple.turn("CA100", "నేను రవి, సాయంత్రం ఫోన్ చేయమని చెప్పండి")
        assert "ధన్యవాదాలు" in twiml and "<Hangup/>" in twiml

    asyncio.run(scenario())


def test_message_call_in_realtime_mode():
    async def scenario():
        settings = replace(SETTINGS, voice_mode="realtime")
        tel, stt, tts = FakeTelephony(), FakeSTT(), FakeTTS()
        c = build_container(settings, store=MemoryCallStore(), brain=StubBrain("Nithin"),
                            telephony=tel, stt=stt, tts=tts)
        await c.availability.set(True)
        twiml = await incoming(c)
        token = twiml.split('value="')[1].split('"')[0]
        sent = []

        async def send(m):
            sent.append(m)

        s = c.new_realtime_session(send)
        await s.handle({"event": "start", "start": {"streamSid": "MZ1", "callSid": "CA100",
                                                   "customParameters": {"token": token}}})
        await s.wait_idle()
        assert "Nithin can't take your call right now." in tts.spoken
        await stt.session.on_event(Transcript("Ravi calling about tomorrow's meeting", True, True))
        await s.wait_idle()
        assert tts.spoken[-1] == "Bye!"
        for m in [x for x in sent if x["event"] == "mark"]:
            await s.handle({"event": "mark", "mark": m["mark"]})
        assert tel.hangups == ["CA100"]
        await s.handle({"event": "stop"})
        assert tel.sms == [(OWNER, f"Message from {CALLER}: Ravi calling about tomorrow's meeting")]

    asyncio.run(scenario())


def test_same_number():
    assert same_number("+91 99999 99999", "09999999999")
    assert same_number("+919999999999", "9999999999")
    assert not same_number("+919999999999", "+918888888888")
    assert not same_number("", "+919999999999")
    assert not same_number("123", "123")
