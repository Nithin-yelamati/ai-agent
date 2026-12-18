"""Calls nobody answers: tried once more after CALL_RETRY_MINUTES, then given up."""

import asyncio

from app.voice.calls import OutboundRequest
from tests.test_calls import make


def test_an_unanswered_call_is_tried_once_more_then_given_up(monkeypatch):
    import datetime as dt

    from app.voice import calls

    monkeypatch.setenv("CALL_RETRY_MINUTES", "5")
    waited = []
    real_sleep = asyncio.sleep

    async def no_wait(seconds):
        waited.append(seconds)
        await real_sleep(0)

    monkeypatch.setattr(calls.asyncio, "sleep", no_wait)

    async def scenario():
        c, tel, *_ = make()
        c.finalizer.clock = lambda: dt.datetime(2026, 12, 18, 18, 0)
        rec = await c.outbound.place_call(OutboundRequest(to="+919000000000", task="Are you free?"))
        first = await c.finalizer.finalize(rec.call_id, "no-answer")
        assert "I'll try once more at 18:05" in first.summary
        await asyncio.gather(*c.finalizer._retries)
        assert waited == [300]
        retry = [r for r in await c.store.list_calls("assistant") if r.call_id != rec.call_id]
        assert len(retry) == 1 and retry[0].attempt == 1 and retry[0].task == "Are you free?"
        second = await c.finalizer.finalize(retry[0].call_id, "busy")
        assert "not answered again" in second.summary and "try once more" not in second.summary
        assert c.finalizer._retries == set()  # no third try

    asyncio.run(scenario())


def test_no_retry_for_a_wrong_number_or_when_switched_off(monkeypatch):
    async def scenario():
        c, *_ = make()
        rec = await c.outbound.place_call(OutboundRequest(to="+91800", task="Hi?"))
        out = await c.finalizer.finalize(rec.call_id, "failed")  # bad number: trying again won't help
        assert "try once more" not in out.summary and c.finalizer._retries == set()

        monkeypatch.setenv("CALL_RETRY_MINUTES", "off")
        rec = await c.outbound.place_call(OutboundRequest(to="+91800", task="Hi?"))
        out = await c.finalizer.finalize(rec.call_id, "no-answer")
        assert "try once more" not in out.summary

    monkeypatch.setenv("CALL_RETRY_MINUTES", "5")
    asyncio.run(scenario())
