"""Call delay meter (Nithin)."""

import asyncio

from app.contracts import CallResult, Turn
from app.db.call_store import CallRecord
from app.voice import latency, live
from app.voice.latency import ReplyClock


class FakeTime:
    def __init__(self):
        self.t = 100.0

    def __call__(self):
        return self.t


def test_clock_measures_once_per_reply():
    now = FakeTime()
    clock = ReplyClock(now)
    assert clock.first_sound() is None  # the opening: nobody asked yet
    clock.heard()
    now.t += 1.234
    assert clock.first_sound() == 1.23
    now.t += 5
    assert clock.first_sound() is None  # later audio of the same reply doesn't count again


def test_clock_counts_from_the_latest_words():
    now = FakeTime()
    clock = ReplyClock(now)
    clock.heard()
    now.t += 3
    clock.heard()  # they kept talking
    now.t += 0.5
    assert clock.first_sound() == 0.5


def test_summary_and_report_line():
    turns = [Turn("assistant", "hi"), Turn("user", "hello"), Turn("assistant", "a", delay=1.0),
             Turn("assistant", "b", delay=3.0), Turn("assistant", "c", delay=1.4)]
    s = latency.summarize(turns)
    assert s == {"replies": 3, "median": 1.4, "slowest": 3.0}
    assert latency.report_line(s, "live") == "⏱ Replies took about 1.4 s (slowest 3.0 s, live)"
    assert latency.report_line({"replies": 1, "median": 0.8, "slowest": 0.8}) == "⏱ The reply took 0.8 s"
    assert latency.summarize([Turn("assistant", "x")]) is None and latency.report_line(None) == ""


def rec(mode, median, to="+91900", when="2026-12-27 10:00"):
    r = CallRecord(call_id=f"{mode}{median}", direction="outbound", to_number=to, from_number="+1555",
                   language="te-IN", mode=mode, created_at=when)
    r.result = {"summary": "ok", "data": {"reply_delay": {"replies": 4, "median": median, "slowest": median + 1}}}
    return r


def test_table_is_slowest_first_with_a_line_per_mode():
    plain = CallRecord(call_id="x", direction="outbound", to_number="+91", from_number="+1555",
                       language="te-IN", mode="simple")
    lines = latency.table([rec("live", 0.9), rec("simple", 3.6), rec("live", 1.3), plain])
    assert lines[0].startswith("  3.6 s") and "simple" in lines[0]
    assert "live: about 1.1 s per reply over 2 call(s)" in lines
    assert "simple: about 3.6 s per reply over 1 call(s)" in lines


def test_table_with_nothing_measured():
    assert "No measured calls yet" in latency.table([])[0]


def test_live_call_turns_carry_the_delay(monkeypatch):
    from tests.test_live_calls import FakeConnector, make, placed, start_msg

    now = FakeTime()
    monkeypatch.setattr(latency.time, "monotonic", now)

    connector = FakeConnector([])
    c, _ = make(connector)

    async def scenario():
        rec_, _, token = await placed(c)
        s = c.new_stream_session(lambda m: asyncio.sleep(0))
        await s.handle(start_msg(token))
        session = s.inner
        await session._on_event(live.LiveText("user", "Yes, free at six."))
        now.t += 0.7
        await session._on_event(live.LiveAudio(bytes(480)))
        await session._on_event(live.LiveText("assistant", "Great, I'll tell him."))
        await session._on_event(live.LiveTurnDone())
        await s.close()
        turns = await c.store.get_turns(rec_.call_id)
        assert [(t.role, t.delay) for t in turns] == [("user", None), ("assistant", 0.7)]
        result = (await c.store.get_call(rec_.call_id)).result
        assert result["data"]["reply_delay"]["median"] == 0.7

    asyncio.run(scenario())


def test_report_line_reaches_telegram(monkeypatch):
    from app.tools import telegram
    from tests.test_live_calls import FakeConnector, make, placed

    sent = []

    async def send_text(text):
        sent.append(text)
        return {"sent": True}

    monkeypatch.setattr(telegram, "send_text", send_text)
    c, _ = make(FakeConnector())

    async def scenario():
        rec_, _, _ = await placed(c)
        await c.store.update_call(rec_.call_id, report_via="telegram")
        await c.store.add_turn(rec_.call_id, Turn("user", "hello"))
        await c.store.add_turn(rec_.call_id, Turn("assistant", "hi", delay=1.25))

        async def summarize(ctx, turns):
            return CallResult(summary="He is free at 6.")

        c.finalizer.brain.summarize = summarize
        await c.finalizer.finalize(rec_.call_id)

    asyncio.run(scenario())
    assert sent == ["📞 He is free at 6.\n⏱ The reply took 1.2 s, live"]



def test_realtime_call_turns_carry_the_delay():
    from app.voice.calls import OutboundRequest
    from app.voice.stt import Transcript
    from tests.test_calls import make, start_msg

    c, tel, stt, tts = make()

    async def scenario():
        rec_ = await c.outbound.place_call(OutboundRequest(to="+919000000000", task="Did you eat?"))
        token = (await c.answer(rec_.call_id)).split('value="')[1].split('"')[0]
        s = c.new_realtime_session(lambda m: asyncio.sleep(0))
        await s.handle(start_msg(token))
        await s.wait_idle()
        await stt.session.on_event(Transcript("Yes I ate", is_final=True, speech_final=True))
        await s.wait_idle()
        turns = await c.store.get_turns(rec_.call_id)
        opening, answer, reply = turns[0], turns[1], turns[2]
        assert opening.delay is None and answer.delay is None
        assert reply.role == "assistant" and reply.delay is not None and 0 <= reply.delay < 1

    asyncio.run(scenario())
