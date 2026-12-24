"""Server mode (Nithin): Jarvis's phone side on an always-on machine, with the laptop off."""

from app.config import server_mode


def test_server_mode_is_off_unless_asked(monkeypatch):
    monkeypatch.delenv("JARVIS_ROLE", raising=False)
    assert not server_mode()
    monkeypatch.setenv("JARVIS_ROLE", "laptop")
    assert not server_mode()
    monkeypatch.setenv("JARVIS_ROLE", " Server ")
    assert server_mode()
