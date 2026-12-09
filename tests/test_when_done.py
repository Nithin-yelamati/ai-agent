"""'Call me when it's done': notifying the owner, watching downloads, programs and commands.
No Windows, no network: the checks and the notifier are faked."""

import asyncio

import pytest

from app.tools import when_done


def run(coro):
    return asyncio.run(coro)


@pytest.fixture(autouse=True)
def data(tmp_path, monkeypatch):
    monkeypatch.setenv("AGENT_DATA_DIR", str(tmp_path))
    return tmp_path


# ---- telling the owner ---------------------------------------------------------------------------


def test_the_call_reads_the_news_twice_in_telugu_and_hangs_up():
    twiml = when_done.call_twiml("Download finished: video.mp4", "te-IN")
    assert twiml.count("Download finished: video.mp4") == 2
    assert "పని అయిపోయింది" in twiml and 'language="te-IN"' in twiml and twiml.endswith("<Hangup/></Response>")


def test_the_call_escapes_odd_file_names():
    twiml = when_done.call_twiml("done: a<b>&c.txt", "en-IN")
    assert "a&lt;b&gt;&amp;c.txt" in twiml and "<b>" not in twiml


def test_notify_sends_telegram_and_skips_the_call_without_twilio(monkeypatch):
    from app.tools import reminders, telegram

    sent = []

    async def fake_send(text):
        sent.append(text)
        return {"sent_to_phone": True}

    monkeypatch.setattr(telegram, "send_text", fake_send)
    monkeypatch.setattr(reminders, "calls_ready", lambda: False)
    out = run(when_done.notify_owner("Script finished"))
    assert sent == ["✅ Script finished"] and out["telegram"] and "called" not in out
