"""Telegram reminders to the phone (no network: a fake Bot API)."""

import asyncio

import pytest

from app.agents.tool_contract import check_tools
from app.tools import telegram


def run(coro):
    return asyncio.run(coro)


@pytest.fixture
def tg(monkeypatch, tmp_path):
    monkeypatch.setenv("AGENT_DATA_DIR", str(tmp_path))
    monkeypatch.delenv("TELEGRAM_BOT_TOKEN", raising=False)
    calls = []
    replies = {
        "getMe": {"ok": True, "result": {"username": "jarvis_nithin_bot"}},
        "getUpdates": {"ok": True, "result": [
            {"message": {"chat": {"id": -100, "type": "group"}}},
            {"message": {"chat": {"id": 4242, "type": "private", "first_name": "Nithin"}}},
        ]},
        "sendMessage": {"ok": True, "result": {}},
    }

    async def fake_call(method, tok, **data):
        calls.append((method, tok, data))
        return replies[method]

    monkeypatch.setattr(telegram, "_call", fake_call)
    return calls


def test_not_set_up(tg):
    assert "one-time setup" in run(telegram.send_to_my_phone("hi"))["error"]
    assert "TELEGRAM_BOT_TOKEN" in run(telegram.setup())["error"]


def test_setup_finds_private_chat_saves_and_sends_test(tg, monkeypatch):
    monkeypatch.setenv("TELEGRAM_BOT_TOKEN", "123:abc")
    assert run(telegram.setup()) == {"connected": True, "bot": "jarvis_nithin_bot", "to": "Nithin"}
    assert telegram.CONFIG.load() == {"token": "123:abc", "chat_id": "4242", "bot": "jarvis_nithin_bot"}
    method, tok, data = tg[-1]
    assert (method, tok, data["chat_id"]) == ("sendMessage", "123:abc", "4242")
    # later, even without the env var (Task Scheduler / notify.ps1 read the file)
    monkeypatch.delenv("TELEGRAM_BOT_TOKEN")
    assert run(telegram.send_to_my_phone("Buy milk")) == {"sent_to_phone": True}
    assert tg[-1][2]["text"] == "Buy milk"


def test_setup_asks_to_press_start_first(tg, monkeypatch):
    monkeypatch.setenv("TELEGRAM_BOT_TOKEN", "123:abc")

    async def no_chats(method, tok, **data):
        return {"ok": True, "result": {"username": "b"}} if method == "getMe" else {"ok": True, "result": []}

    monkeypatch.setattr(telegram, "_call", no_chats)
    assert "press Start" in run(telegram.setup())["error"]


def test_send_failure_is_reported(tg, monkeypatch):
    telegram.CONFIG.save({"token": "t", "chat_id": "1"})

    async def boom(method, tok, **data):
        raise RuntimeError("Forbidden: bot was blocked by the user")

    monkeypatch.setattr(telegram, "_call", boom)
    assert "blocked" in run(telegram.send_to_my_phone("hi"))["error"]


def test_send_error_never_shows_the_token(tg, monkeypatch, caplog):
    telegram.CONFIG.save({"token": "123:AAH-secret_X", "chat_id": "1"})

    async def no_internet(method, tok, **data):
        raise RuntimeError(f"ConnectError for url https://api.telegram.org/bot{tok}/{method}")

    monkeypatch.setattr(telegram, "_call", no_internet)
    error = run(telegram.send_to_my_phone("hi"))["error"]
    assert "AAH-secret_X" not in error and "bot<token>" in error
    assert "AAH-secret_X" not in caplog.text
    monkeypatch.setenv("TELEGRAM_BOT_TOKEN", "123:AAH-secret_X")
    assert "AAH-secret_X" not in run(telegram.setup())["error"]


def test_tool_contract_and_reminder_script():
    assert check_tools(telegram.get_tools()) == []
    from pathlib import Path

    script = Path(telegram.__file__).with_name("notify.ps1").read_text(encoding="utf-8")
    assert "telegram.json" in script and "sendMessage" in script and "catch {}" in script


def test_bot_token_never_reaches_the_log(caplog):
    import logging

    with caplog.at_level(logging.INFO, logger="httpx"):
        logging.getLogger("httpx").info('HTTP Request: %s %s "%s"', "POST",
                                        "https://api.telegram.org/bot123456:AAH-secret_X/sendMessage", "200 OK")
    assert "AAH-secret_X" not in caplog.text and "bot<token>/sendMessage" in caplog.text
    assert telegram.hide_token("Client error for url https://api.telegram.org/bot9:abc-DEF/getFile") == \
        "Client error for url https://api.telegram.org/bot<token>/getFile"


def test_long_text_goes_in_parts_cut_at_lines(tg):
    telegram.CONFIG.save({"token": "t", "chat_id": "1"})
    lines = [f"{i}. item number {i}" for i in range(400)]  # about 8400 characters: 3 messages
    assert run(telegram.send_to_my_phone("\n".join(lines))) == {"sent_to_phone": True}
    sent = [data["text"] for method, tok, data in tg if method == "sendMessage"]
    assert len(sent) == 3 and all(len(t) <= telegram.MAX_TEXT for t in sent)
    assert "\n".join(sent).splitlines() == lines  # nothing lost, no line cut in half
    assert len(telegram.split_text("x" * 100_000)) == telegram.MAX_PARTS
    assert telegram.split_text("short") == ["short"]


def test_send_a_file_to_my_phone(tg, monkeypatch, tmp_path):
    """Photos go as photos, other files as documents, only to the owner's chat; no real network."""
    import httpx

    from app.tools import files

    telegram.CONFIG.save({"token": "123:abc", "chat_id": "4242"})
    sent = []

    def handler(request):
        sent.append((request.url.path, request.content))
        return httpx.Response(200, json={"ok": True})

    real = httpx.AsyncClient
    monkeypatch.setattr(httpx, "AsyncClient", lambda **kw: real(transport=httpx.MockTransport(handler), **kw))
    shot = tmp_path / "assistant-1.png"
    shot.write_bytes(b"\x89PNG..")
    monkeypatch.setattr(files, "_recent", {"found": [], "last": shot})
    assert run(telegram.send_file_to_my_phone("it")) == {"sent_to_phone": "assistant-1.png"}
    assert sent[-1][0] == "/bot123:abc/sendPhoto" and b'name="chat_id"' in sent[-1][1] and b"4242" in sent[-1][1]
    pdf = tmp_path / "plan.pdf"
    pdf.write_bytes(b"%PDF")
    assert run(telegram.send_file_to_my_phone(str(pdf))) == {"sent_to_phone": "plan.pdf"}
    assert sent[-1][0].endswith("/sendDocument")
    assert "no file like" in run(telegram.send_file_to_my_phone(str(tmp_path / "nope.pdf")))["error"]
    monkeypatch.setattr(telegram, "MAX_FILE_BYTES", 2)
    assert "up to 50 MB" in run(telegram.send_file_to_my_phone(str(pdf)))["error"]
    assert len(sent) == 2


def test_send_a_file_needs_setup(tg, tmp_path):
    assert "one-time setup" in run(telegram.send_file_to_my_phone(str(tmp_path)))["error"]
