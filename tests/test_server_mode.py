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
