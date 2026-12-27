"""Server start/stop messages (Nithin)."""

import asyncio

from app.server import lifecycle


def test_clean_start_then_stop():
    assert lifecycle.started().startswith("🟢 Jarvis server started on ")
    assert lifecycle.marker_path().exists()
    assert lifecycle.stopped().startswith("🔴 Jarvis server stopped")
    assert not lifecycle.marker_path().exists()
    assert lifecycle.started().startswith("🟢")  # a clean stop before: no crash warning


def test_a_start_without_a_clean_stop_says_it_restarted():
    lifecycle.started()  # ... and then the power went out
    text = lifecycle.started()
    assert text.startswith("⚠️ Jarvis server restarted on ") and "after a crash or reboot" in text
    assert "it had been running since" in text


def test_notify_setting(monkeypatch):
    monkeypatch.delenv("SERVER_NOTIFY", raising=False)
    assert lifecycle.wanted()
    monkeypatch.setenv("SERVER_NOTIFY", "off")
    assert not lifecycle.wanted()


def test_server_sends_start_and_stop_messages(monkeypatch):
    from app.desktop import call_server
    from app.server import __main__ as server
    from app.server import reminder_runner
    from app.tools import telegram

    sent = []

    async def send_text(text):
        sent.append(text)
        return {"sent": True}

    async def check_once(now=None):
        return 0

    monkeypatch.delenv("JARVIS_ROLE", raising=False)
    monkeypatch.setattr(telegram, "token", lambda: "t")
    monkeypatch.setattr(telegram, "chat_id", lambda: "1")
    monkeypatch.setattr(telegram, "send_text", send_text)
    monkeypatch.setattr(call_server, "wanted", lambda s: False)
    monkeypatch.setattr(reminder_runner, "check_once", check_once)

    async def serve(settings, handle):  # the Telegram poller, not needed here
        await asyncio.Event().wait()

    import app.tools.telegram_voice as tv

    monkeypatch.setattr(tv, "serve", serve)

    async def go():
        stop = asyncio.Event()
        asyncio.get_running_loop().call_later(0.2, stop.set)
        await asyncio.wait_for(server.main(stop), timeout=5)

    asyncio.run(go())
    assert sent[0].startswith("🟢") and sent[-1].startswith("🔴")


def test_a_failed_message_never_stops_the_server(monkeypatch):
    from app.server import __main__ as server
    from app.tools import telegram

    async def broken(text):
        raise OSError("no internet")

    monkeypatch.setattr(telegram, "token", lambda: "t")
    monkeypatch.setattr(telegram, "chat_id", lambda: "1")
    monkeypatch.setattr(telegram, "send_text", broken)
    asyncio.run(server._tell("hello"))  # no exception
