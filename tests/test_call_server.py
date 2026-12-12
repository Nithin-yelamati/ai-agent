"""Jarvis's call server + Cloudflare quick tunnel (app/desktop/call_server.py)."""

import asyncio
from dataclasses import replace

import pytest

from app.desktop import call_server as cs
from tests.fakes import SETTINGS


@pytest.fixture(autouse=True)
def clean_env(monkeypatch):
    for name in ("CALL_SERVER", "CALL_SERVER_PORT", "PUBLIC_BASE_URL"):
        monkeypatch.delenv(name, raising=False)


def test_only_when_twilio_is_set_up_and_not_turned_off(monkeypatch):
    assert cs.wanted(SETTINGS)
    assert not cs.wanted(replace(SETTINGS, twilio_phone_number=""))
    monkeypatch.setenv("CALL_SERVER", "off")
    assert not cs.wanted(SETTINGS)


def test_own_address_skips_the_quick_tunnel():
    assert cs.own_address(replace(SETTINGS, public_base_url="https://jarvis.example.com/")) == \
        "https://jarvis.example.com"
    for url in ("http://localhost:8000", "https://your-subdomain.ngrok-free.app",
                "https://old-words.trycloudflare.com"):
        assert cs.own_address(replace(SETTINGS, public_base_url=url)) is None


def test_port_setting(monkeypatch):
    assert cs.port() == cs.DEFAULT_PORT
    monkeypatch.setenv("CALL_SERVER_PORT", "9001")
    assert cs.port() == 9001
    monkeypatch.setenv("CALL_SERVER_PORT", "nine")
    assert cs.port() == cs.DEFAULT_PORT


def test_reads_the_address_cloudflared_prints():
    async def lines(*items, hang=False):
        for item in items:
            yield item
        if hang:
            await asyncio.sleep(10)

    out = [b"INF Requesting new quick Tunnel on trycloudflare.com...\n",
           b"INF |  https://brave-lion-river-sun.trycloudflare.com                    |\n"]
    assert asyncio.run(cs.read_tunnel_url(lines(*out))) == "https://brave-lion-river-sun.trycloudflare.com"
    assert asyncio.run(cs.read_tunnel_url(lines(b"ERR no internet\n", hang=True), timeout=0.05)) is None


def test_start_uses_the_tunnel_address_for_calls(monkeypatch):
    used = []
    server = cs.CallServer()

    async def serve():
        used.append("served")
        server._server = object()  # listening

    async def tunnel():
        return "https://a-b-c.trycloudflare.com"

    monkeypatch.setattr(server, "_serve", serve)
    monkeypatch.setattr(server, "_open_tunnel", tunnel)
    monkeypatch.setattr(cs, "use_public_url", used.append)
    assert asyncio.run(server.start(replace(SETTINGS, public_base_url="auto"))) == "https://a-b-c.trycloudflare.com"
    assert used == ["served", "https://a-b-c.trycloudflare.com"]


def test_never_on_the_internet_without_twilio_signatures(monkeypatch):
    server = cs.CallServer()

    async def boom():
        raise AssertionError("must not start")

    monkeypatch.setattr(server, "_serve", boom)
    assert asyncio.run(server.start(replace(SETTINGS, validate_twilio_signature=False))) is None


def test_use_public_url_updates_settings_and_a_built_container(monkeypatch):
    from app.config import get_settings
    from app.voice import container as voice

    built = voice.build_container(replace(SETTINGS), brain=object.__new__(type("B", (), {})))
    monkeypatch.setattr(voice, "get_container", _cached(built))
    cs.use_public_url("https://x-y.trycloudflare.com")
    assert get_settings().public_base_url == "https://x-y.trycloudflare.com"
    assert built.settings.public_base_url == "https://x-y.trycloudflare.com"
    assert built.outbound.settings.stream_ws_url.startswith("wss://x-y.trycloudflare.com")
    get_settings.cache_clear()


def _cached(value):
    def get():
        return value
    get.cache_info = lambda: type("I", (), {"currsize": 1})()
    return get


def test_call_app_has_only_the_call_routes():
    pytest.importorskip("fastapi")
    from fastapi.openapi.utils import get_openapi

    app = cs.call_app()  # its /openapi.json is off, so build the same description directly
    paths = set(get_openapi(title="x", version="1", routes=app.routes)["paths"])
    assert "/voice/answer" in paths and "/voice/status" in paths
    assert not any(p.startswith("/brain") for p in paths)  # contacts/memories never go on the internet
    assert all(p.startswith("/voice/") for p in paths), paths  # not /calls, /messages, /owner/status


def test_the_tunnel_shows_no_docs_and_no_api_routes():
    pytest.importorskip("fastapi")
    from fastapi.testclient import TestClient

    client = TestClient(cs.call_app())
    for path in ("/docs", "/redoc", "/openapi.json", "/calls/x", "/owner/status", "/messages"):
        assert client.get(path, headers={"x-api-key": "anything"}).status_code == 404, path
    assert client.post("/voice/status").status_code in (403, 422)  # Twilio's routes are there (and checked)


def test_jarvis_starts_it_once(monkeypatch):
    from app.desktop import __main__ as desktop

    started = []

    async def fake_start_once(settings):
        started.append(settings)

    monkeypatch.setattr(cs, "start_once", fake_start_once)
    monkeypatch.setattr(desktop, "_call_server_task", None)

    async def scenario():
        assert desktop.start_call_server(SETTINGS) is True
        assert desktop.start_call_server(SETTINGS) is False  # assistant loop restarted: not again
        await asyncio.sleep(0)

    asyncio.run(scenario())
    assert started == [SETTINGS]
    monkeypatch.setattr(desktop, "_call_server_task", None)
    assert desktop.start_call_server(replace(SETTINGS, twilio_account_sid="")) is False


def test_jarvis_starts_the_telegram_bot_once(monkeypatch):
    from app.desktop import __main__ as desktop
    from app.tools import telegram, telegram_voice

    served = []

    async def fake_serve(settings, handle_text):
        served.append(settings)

    monkeypatch.setattr(telegram, "token", lambda: "T")
    monkeypatch.setattr(telegram, "chat_id", lambda: "1")
    monkeypatch.setattr(telegram_voice, "serve", fake_serve)
    monkeypatch.setattr(desktop, "_telegram_task", None)

    async def scenario():
        assert desktop.start_telegram_bot(SETTINGS, object()) is True
        assert desktop.start_telegram_bot(SETTINGS, object()) is False
        await asyncio.sleep(0)

    asyncio.run(scenario())
    assert served == [SETTINGS]
    monkeypatch.setattr(desktop, "_telegram_task", None)
    monkeypatch.setenv("TELEGRAM_BOT", "off")
    assert desktop.start_telegram_bot(SETTINGS, object()) is False


def test_busy_port_tries_the_next_and_never_stops_jarvis(monkeypatch):
    import sys
    import types

    tried = []

    class Server:
        def __init__(self, config):
            self.config, self.started, self.should_exit = config, False, False

        async def serve(self):
            tried.append(self.config.port)
            if self.config.port == cs.DEFAULT_PORT:  # another Jarvis holds it: uvicorn gives up
                raise SystemExit(3)
            self.started = True
            while not self.should_exit:
                await asyncio.sleep(0.01)

    fake = types.SimpleNamespace(Config=lambda app, host, port, log_level: types.SimpleNamespace(port=port),
                                 Server=Server)
    monkeypatch.setitem(sys.modules, "uvicorn", fake)
    monkeypatch.setattr(cs, "call_app", lambda: None)

    async def scenario():
        server = cs.CallServer()
        await server._serve()
        assert server.port == cs.DEFAULT_PORT + 1 and server._server.started
        await server.stop()

    asyncio.run(scenario())
    assert tried == [cs.DEFAULT_PORT, cs.DEFAULT_PORT + 1]
