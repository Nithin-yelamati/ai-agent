"""Server mode reminders (Nithin): saved without Task Scheduler, set off by the runner."""

import asyncio
from datetime import datetime, timedelta

import pytest

from app.server import reminder_runner as runner
from app.tools import reminders
from app.voice.twiml import say_lines_twiml

NOW = datetime(2026, 12, 24, 9, 0, 0)


def run(coro):
    return asyncio.run(coro)


@pytest.fixture
def server(monkeypatch):
    monkeypatch.setenv("JARVIS_ROLE", "server")
    monkeypatch.setattr(reminders, "is_windows", lambda: False)
    monkeypatch.setattr(reminders, "_last_set", {"id": None})
    sent, calls = [], []

    async def send_text(text):
        sent.append(text)
        return {"sent": True}

    async def call_owner(script):
        calls.append(script)
        return "CA123"

    monkeypatch.setattr(runner, "_send_text", send_text)
    monkeypatch.setattr(runner, "_call_owner", call_owner)
    monkeypatch.setattr(reminders, "calls_ready", lambda: True)
    return sent, calls


def save(**items):
    reminders.STORE.save({"items": items})


def item(at, repeat="none", kind="reminder", text="drink water", **extra):
    return {"kind": kind, "text": text, "at": at.isoformat(), "repeat": repeat, **extra}


def test_off_the_server_linux_still_says_not_windows(monkeypatch):
    monkeypatch.delenv("JARVIS_ROLE", raising=False)
    monkeypatch.setattr(reminders, "is_windows", lambda: False)
    assert run(reminders.set_reminder("drink water", in_minutes=5)) == reminders.NOT_WINDOWS


def test_on_the_server_a_reminder_is_saved_without_powershell(server, monkeypatch):
    async def no_powershell(*a, **kw):
        raise AssertionError("no Task Scheduler on the server")

    monkeypatch.setattr(reminders, "powershell", no_powershell)
    out = run(reminders.set_reminder("drink water", in_minutes=5))
    assert "id" in out
    assert reminders.STORE.load()["items"][out["id"]]["text"] == "drink water"
    assert run(reminders.cancel_reminder(out["id"]))["cancelled"] == "drink water"
    assert reminders.STORE.load()["items"] == {}


def test_nothing_goes_off_early(server):
    sent, _ = server
    save(a=item(NOW + timedelta(minutes=1)))
    assert run(runner.check_once(NOW)) == 0
    assert sent == [] and "a" in reminders.STORE.load()["items"]


def test_a_due_one_off_messages_then_is_forgotten(server):
    sent, calls = server
    save(a=item(NOW - timedelta(seconds=10)))
    assert run(runner.check_once(NOW)) == 1
    assert sent == ["⏰ drink water"] and calls == []
    assert reminders.STORE.load()["items"] == {}
    assert run(runner.check_once(NOW)) == 0  # never twice


def test_call_me_rings_the_phone_with_the_saved_lines(server):
    sent, calls = server
    script = {"language": "te-IN", "voice": "Google.te-IN-Standard-A", "lines": ["intro", "drink water"]}
    save(a=item(NOW, call=script))
    run(runner.check_once(NOW))
    assert calls == [script] and sent == ["⏰ drink water"]


def test_a_failed_call_is_reported_on_telegram(server, monkeypatch):
    sent, _ = server

    async def broken(script):
        raise RuntimeError("no credit")

    monkeypatch.setattr(runner, "_call_owner", broken)
    save(a=item(NOW, call={"language": "en-IN", "voice": "x", "lines": ["hi"]}))
    run(runner.check_once(NOW))
    assert sent[0] == "⏰ drink water" and "no credit" in sent[1]


def test_over_half_an_hour_late_is_missed_and_does_not_call(server):
    sent, calls = server
    save(a=item(NOW - timedelta(hours=2), call={"language": "en-IN", "voice": "x", "lines": ["hi"]}))
    run(runner.check_once(NOW))
    assert calls == [] and sent == ["⏰ Missed while the server was down: drink water"]


def test_a_daily_one_goes_off_once_a_day(server):
    sent, _ = server
    save(a=item(NOW - timedelta(days=3, minutes=-1), repeat="daily", kind="alarm", text="wake up"))  # 9:01
    assert run(runner.check_once(NOW)) == 1  # 3 days of backlog: one "missed", not three
    assert sent == ["⏰ Missed while the server was down: Alarm: wake up"]
    assert run(runner.check_once(NOW + timedelta(minutes=5))) == 1  # today's 9:01 still rings
    assert sent[-1] == "⏰ Alarm: wake up"
    assert run(runner.check_once(NOW + timedelta(minutes=6))) == 0
    tomorrow = NOW + timedelta(days=1, minutes=1)
    assert run(runner.check_once(tomorrow)) == 1
    assert run(runner.check_once(tomorrow + timedelta(minutes=1))) == 0
    assert len(sent) == 3 and "a" in reminders.STORE.load()["items"]


def test_say_lines_twiml_pauses_between_lines_and_escapes():
    xml = say_lines_twiml(["Sir & madam", "", "again"], voice="v", language="te-IN")
    assert xml.count("<Say") == 2 and xml.count("<Pause") == 1
    assert "Sir &amp; madam" in xml and xml.endswith("<Hangup/></Response>")
