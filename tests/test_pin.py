"""Calls from the owner's own number must pass a PIN before reaching the assistant."""

import asyncio
from dataclasses import replace

from app.brain.stub import StubBrain
from app.contracts import CallContext, Turn
from app.db.call_store import MemoryCallStore
from app.voice.container import build_container
from app.voice.messages import PIN_PLACEHOLDER, PinGate, spoken_digits
from app.voice.stt import Transcript
from app.voice.twiml import gather_twiml
from tests.fakes import SETTINGS, FakeSTT, FakeTelephony, FakeTTS

OWNER = "+919999999999"  # SETTINGS.owner_phone_number
PIN = "4321"


def make(**overrides):
    settings = replace(SETTINGS, **{"voice_mode": "simple", "owner_pin": PIN, **overrides})
    tel = FakeTelephony()
    c = build_container(settings, store=MemoryCallStore(), telephony=tel, stt=FakeSTT(),
                        tts=FakeTTS(), brain=StubBrain())
    return c, tel


async def incoming(c, caller=OWNER, call_id="CA1"):
    await c.register_inbound(call_id, caller, "+15550001111")
    return await c.answer_inbound(call_id)


def test_spoken_digits_in_three_languages_and_keypad():
    assert spoken_digits("four three two one") == "4321"
    assert spoken_digits("4 3 2 1") == "4321"
    assert spoken_digits("4321#") == "4321"
    assert spoken_digits("my pin is four, three, two, one.") == "4321"
    assert spoken_digits("चार तीन दो एक") == "4321"
    assert spoken_digits("నాలుగు మూడు రెండు ఒకటి") == "4321"
    assert spoken_digits("४३२१") == "4321"
    assert spoken_digits("hello") == ""


def test_owner_number_is_asked_for_pin_not_given_assistant():
    async def scenario():
        c, _ = make()
        twiml = await incoming(c)
        assert "PIN" in twiml and "How can I help" not in twiml
        assert 'input="dtmf speech"' in twiml  # keypad works too
        rec = await c.store.get_call("CA1")
        assert rec.purpose == "verify"

    asyncio.run(scenario())


def test_right_pin_unlocks_assistant_and_is_not_stored():
    async def scenario():
        c, tel = make()
        await incoming(c)
        twiml = await c.simple.turn("CA1", "four three two one")
        assert "verified" in twiml
        assert 'input="speech"' in twiml  # back to normal listening
        rec = await c.store.get_call("CA1")
        assert rec.purpose == "assistant" and rec.report_to is None
        twiml = await c.simple.turn("CA1", "hello")  # now the normal assistant answers
        assert "verified" not in twiml
        turns = await c.store.get_turns("CA1")
        assert all(PIN not in t.text and "four three" not in t.text for t in turns)
        assert any(t.text == PIN_PLACEHOLDER for t in turns)
        await c.finalizer.finalize("CA1", "completed")
        assert tel.sms == []  # no alert on success

    asyncio.run(scenario())


def test_keypad_digits_work():
    async def scenario():
        c, _ = make()
        await incoming(c)
        assert "verified" in await c.simple.turn("CA1", PIN)
        assert (await c.store.get_call("CA1")).purpose == "assistant"

    asyncio.run(scenario())


def test_three_wrong_pins_hang_up_and_alert_owner():
    async def scenario():
        c, tel = make()
        await incoming(c)
        assert "try again" in await c.simple.turn("CA1", "one one one one")
        assert "try again" in await c.simple.turn("CA1", "two two two two")
        twiml = await c.simple.turn("CA1", "1234")
        assert "<Hangup" in twiml
        assert (await c.store.get_call("CA1")).purpose == "verify"  # never unlocked
        await c.finalizer.finalize("CA1", "completed")
        (to, body), = [(m[0], m[1]) for m in tel.sms]
        assert to == OWNER
        assert "wrong PIN 3 time" in body
        assert "1111" not in body and "1234" not in body

    asyncio.run(scenario())


def test_no_pin_set_means_owner_number_only_leaves_a_message():
    async def scenario():
        c, _ = make(owner_pin="")
        twiml = await incoming(c)
        assert "PIN" not in twiml
        assert (await c.store.get_call("CA1")).purpose == "message"

    asyncio.run(scenario())


def test_other_callers_never_see_pin_gate():
    async def scenario():
        c, _ = make()
        twiml = await incoming(c, caller="+918888888888")
        assert "PIN" not in twiml
        assert (await c.store.get_call("CA1")).purpose != "verify"

    asyncio.run(scenario())


def test_pin_gate_brain_directly():
    class Store:
        def __init__(self):
            self.updates = []

        async def update_call(self, call_id, **kw):
            self.updates.append((call_id, kw))

    async def scenario():
        store = Store()
        gate = PinGate("Nithin", PIN, store, max_attempts=2)
        ctx = CallContext(call_id="X", direction="inbound", language="te-IN",
                          from_number=OWNER, to_number="+1", purpose="verify")
        opening = [x async for x in gate.opening(ctx)]
        assert "Nithin" in opening[0]
        wrong = [x async for x in gate.respond(ctx, [], "ఒకటి")]
        assert len(wrong) == 1 and ctx.purpose == "verify"
        ok = [x async for x in gate.respond(ctx, [Turn("user", PIN_PLACEHOLDER)], "నాలుగు మూడు రెండు ఒకటి")]
        assert ok and ctx.purpose == "assistant"
        assert store.updates == [("X", {"purpose": "assistant", "report_to": None})]
        none = await gate.summarize(ctx, [])
        assert none.outcome == "pin_failed" and "ended before" in none.summary

    asyncio.run(scenario())


def test_gather_keypad_flag():
    plain = gather_twiml("hi", voice="v", language="en-IN", action_url="/a", no_input_url="/b")
    keypad = gather_twiml("hi", voice="v", language="en-IN", action_url="/a", no_input_url="/b", keypad=True)
    assert 'input="speech"' in plain and "finishOnKey" not in plain
    assert 'input="dtmf speech"' in keypad and 'finishOnKey="#"' in keypad


def test_realtime_keypad_and_spoken_pin_are_redacted():
    async def scenario():
        settings = replace(SETTINGS, owner_pin=PIN)  # SETTINGS default is realtime mode
        tel, stt, tts = FakeTelephony(), FakeSTT(), FakeTTS()
        c = build_container(settings, store=MemoryCallStore(), brain=StubBrain(),
                            telephony=tel, stt=stt, tts=tts)
        twiml = await incoming(c, call_id="CA7")
        token = twiml.split('value="')[1].split('"')[0]

        async def send(m):
            pass

        s = c.new_realtime_session(send)
        await s.handle({"event": "start", "start": {"streamSid": "MZ1", "callSid": "CA7",
                                                    "customParameters": {"token": token}}})
        await s.wait_idle()
        assert "PIN" in " ".join(tts.spoken)

        # wrong PIN spoken
        await stt.session.on_event(Transcript("one one one one", is_final=True, speech_final=True))
        await s.wait_idle()
        assert "try again" in tts.spoken[-1]

        # right PIN on the keypad, ended with '#'
        for d in PIN + "#":
            await s.handle({"event": "dtmf", "dtmf": {"digit": d}})
        await s.wait_idle()
        assert "verified" in " ".join(tts.spoken[-2:])
        assert (await c.store.get_call("CA7")).purpose == "assistant"

        turns = await c.store.get_turns("CA7")
        user = [t.text for t in turns if t.role == "user"]
        assert user == [PIN_PLACEHOLDER, PIN_PLACEHOLDER]
        await s.handle({"event": "stop"})

    asyncio.run(scenario())


def test_weak_or_non_numeric_pin_is_ignored():
    from app.voice.messages import valid_pin

    assert valid_pin("4321") and valid_pin("12345678")
    assert not valid_pin("123") and not valid_pin("abcd") and not valid_pin("123456789")
    assert not valid_pin("١٢٣٤")  # only plain 0-9 in .env

    async def scenario():
        c, _ = make(owner_pin="12")
        assert c.settings.owner_pin == ""
        await incoming(c)
        assert (await c.store.get_call("CA1")).purpose == "message"

    asyncio.run(scenario())
