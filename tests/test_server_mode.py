"""Server mode (Nithin): Jarvis's phone side on an always-on machine, with the laptop off."""

from app.config import server_mode


def test_server_mode_is_off_unless_asked(monkeypatch):
    monkeypatch.delenv("JARVIS_ROLE", raising=False)
    assert not server_mode()
    monkeypatch.setenv("JARVIS_ROLE", "laptop")
    assert not server_mode()
    monkeypatch.setenv("JARVIS_ROLE", " Server ")
    assert server_mode()


def agent_names(monkeypatch, role):
    from app.agents.base import UsageTracker
    from app.agents.coordinator import default_agents
    from app.db.call_store import MemoryCallStore
    from app.voice.container import build_container
    from tests.fakes import SETTINGS, FakeSTT, FakeTelephony, FakeTTS

    monkeypatch.setenv("JARVIS_ROLE", role)
    container = build_container(SETTINGS, store=MemoryCallStore(), telephony=FakeTelephony(),
                                stt=FakeSTT(), tts=FakeTTS())
    return [a.name for a in default_agents(container, object(), UsageTracker(), "Nithin")]


def test_the_server_brain_has_no_laptop_agent(monkeypatch):
    on_laptop, on_server = agent_names(monkeypatch, "laptop"), agent_names(monkeypatch, "server")
    assert "laptop" in on_laptop and "laptop" not in on_server
    assert set(on_server) == set(on_laptop) - {"laptop"}  # calls, daily and web stay


def test_start_up_check_says_what_is_missing(monkeypatch):
    from dataclasses import replace

    from app.desktop import call_server
    from app.server.__main__ import check
    from app.tools import telegram
    from tests.fakes import SETTINGS

    monkeypatch.setattr(telegram, "token", lambda: "")
    monkeypatch.setattr(call_server, "wanted", lambda s: False)
    lines = "\n".join(check(replace(SETTINGS, brain_impl="app.brain.stub:StubBrain", use_firestore=False)))
    assert "echo stub" in lines and "telegram: NOT set up" in lines
    assert "calls: off" in lines and "USE_FIRESTORE=true" in lines
    assert "token" not in lines.lower().replace("telegram", "")  # never prints secrets


def test_server_starts_and_stops_cleanly(monkeypatch):
    import asyncio

    from app.desktop import call_server
    from app.server import __main__ as server
    from app.server import reminder_runner
    from app.tools import telegram

    monkeypatch.delenv("JARVIS_ROLE", raising=False)
    monkeypatch.setattr(telegram, "token", lambda: "")
    monkeypatch.setattr(call_server, "wanted", lambda s: False)
    checks = []

    async def check_once(now=None):
        checks.append(now)
        return 0

    monkeypatch.setattr(reminder_runner, "check_once", check_once)

    async def go():
        stop = asyncio.Event()
        asyncio.get_running_loop().call_later(0.2, stop.set)
        await asyncio.wait_for(server.main(stop), timeout=5)

    asyncio.run(go())
    import os

    assert os.environ["JARVIS_ROLE"] == "server" and checks  # the runner checked at least once
    monkeypatch.delenv("JARVIS_ROLE")
