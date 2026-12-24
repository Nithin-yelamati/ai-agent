"""Jarvis's window (app/desktop/panel.py): every screen's data, the stop button, and that nothing else can use it.

Through FastAPI's test client only: no server is started, no browser or window is opened.
"""

import asyncio
import threading
import types

import pytest
from fastapi.testclient import TestClient

from app.brain.memory import InMemoryStore, Memory
from app.contracts import HANGUP
from app.desktop import panel as panel_module
from app.desktop.panel import Panel, make_app


class Brain:
    def __init__(self):
        self.memory = Memory(InMemoryStore())
        self.user_id = "owner"
        self.said = []

    async def respond(self, ctx, history, text):
        self.said.append((ctx.call_id, ctx.direction, len(history), text))
        yield f"You said {text}."
        yield HANGUP


@pytest.fixture
def window(monkeypatch):
    p = Panel()
    controls = types.SimpleNamespace(stop_now=threading.Event(), muted=threading.Event())
    controls.toggle_mute = lambda: (controls.muted.clear() if controls.muted.is_set() else controls.muted.set()) \
        or controls.muted.is_set()
    p.assistant = types.SimpleNamespace(state=types.SimpleNamespace(value="idle"),
                                        ctx=types.SimpleNamespace(language="en-IN"))
    p.brain, p.controls = Brain(), controls
    client = TestClient(make_app(p, 8765))
    client.headers["X-Jarvis-Token"] = p.token
    opened = []
    monkeypatch.setattr(panel_module.subprocess, "Popen", lambda *a, **k: opened.append(a))
    return p, client, opened


def test_the_page_needs_this_runs_key(window):
    p, client, _ = window
    page = client.get(f"/?t={p.token}")
    assert page.status_code == 200 and p.token in page.text and "Stop everything" in page.text
    assert "frame-ancestors 'none'" in page.headers["content-security-policy"]
    assert client.get("/?t=wrong").status_code == 403
    assert client.get("/").status_code == 403


def test_the_api_needs_the_key_and_this_laptop(window):
    p, client, _ = window
    assert client.get("/api/status").status_code == 200
    assert client.get("/api/status", headers={"X-Jarvis-Token": "old"}).status_code == 403
    assert client.post("/api/stop", headers={"X-Jarvis-Token": ""}).status_code == 403
    assert client.get("/api/status", headers={"Host": "evil.example"}).status_code == 403  # DNS rebinding
    assert not p.controls.stop_now.is_set()


def test_home_status_and_never_a_key(window, monkeypatch):
    p, client, _ = window
    monkeypatch.setenv("GEMINI_API_KEY", "secret-value-123")
    s = client.get("/api/status").json()
    assert s["state"] == "idle" and s["muted"] is False and s["memory"]["on"] is True
    assert s["keys"]["GEMINI_API_KEY"] is True and "secret-value-123" not in str(s)


def test_stop_and_mute(window):
    p, client, _ = window
    assert client.post("/api/stop").json() == {"stopped": True} and p.controls.stop_now.is_set()
    assert client.post("/api/mute").json() == {"muted": True}
    assert client.get("/api/status").json()["state"] == "muted"
    assert client.post("/api/mute").json() == {"muted": False}


def test_chat_goes_through_the_same_brain_and_keeps_the_conversation(window):
    p, client, _ = window
    assert client.post("/api/chat", json={"text": "open notepad"}).json() == {"reply": "You said open notepad."}
    client.post("/api/chat", json={"text": "yes"})
    assert p.brain.said == [("panel", "local", 0, "open notepad"), ("panel", "local", 2, "yes")]
    assert "error" in client.post("/api/chat", json={"text": "  "}).json()
    assert "error" in client.post("/api/chat", content=b"not json").json()


def test_memory_screen(window):
    p, client, _ = window
    fact = asyncio.run(p.brain.memory.remember("owner", "I prefer Telugu"))
    m = client.get("/api/memory").json()
    assert m["on"] is True and m["facts"][0]["text"] == "I prefer Telugu"
    assert client.post("/api/memory/choice", json={"on": False, "keep_days": 30}).json() == \
        {"memory_on": False, "keep_days": 30}
    assert "error" in client.post("/api/memory/choice", json={"keep_days": 99999}).json()
    assert client.delete(f"/api/memory/{fact.id}").json() == {"forgot": "I prefer Telugu"}
    assert "error" in client.delete(f"/api/memory/{fact.id}").json()
    exported = client.post("/api/memory/export").json()
    assert exported["facts"] == 0 and exported["saved_to"].endswith(".txt")


def test_permissions_screen_lists_every_group_with_its_levels(window):
    _, client, _ = window
    t = client.get("/api/tools").json()
    assert len(t["groups"]) == 10 and t["levels"]["4"] == "destructive"
    desktop = next(g for g in t["groups"] if g["name"] == "desktop")
    shutdown = next(x for x in desktop["tools"] if x["name"] == "shutdown_computer")
    assert shutdown == {"name": "shutdown_computer", "risk": 4, "asks_first": True}


def test_activity_and_performance_screens(window, tmp_path, monkeypatch):
    p, client, _ = window
    from app.agents import activity
    from app.desktop import day_report

    activity.record("laptop", "open_app", {"name": "Notepad"}, {"opened": "Notepad"})
    a = client.get("/api/activity").json()
    assert a["activity"][0]["tool"] == "open_app"
    log = tmp_path / "jarvis.log"
    import datetime as dt

    day = dt.date.today().isoformat()
    log.write_text(f"{day} 10:00:01,000 INFO jarvis: You: volume up\n"
                   f"{day} 10:00:01,400 INFO jarvis: Assistant: Volume up.\n"
                   "2026-01-01 10:00:01,000 INFO jarvis: You: an old version\n", encoding="utf-8")
    monkeypatch.setattr(day_report, "log_files", lambda: [log])
    perf = client.get("/api/performance").json()
    assert perf["requests"] == 1 and perf["days"] == 7  # only the last week: the version in use
    assert perf["first_answer_without_ai_s"]["median"] == 0.4


def test_a_failure_never_shows_a_stack_trace(window, monkeypatch):
    p, client, _ = window

    def boom():
        raise RuntimeError("internal details")

    monkeypatch.setattr(p, "tools", boom)
    quiet = TestClient(make_app(p, 8765), raise_server_exceptions=False)
    r = quiet.get("/api/tools", headers={"X-Jarvis-Token": p.token})
    assert r.status_code == 500 and "internal details" not in r.text


def test_opening_the_window(window, monkeypatch):
    p, _, opened = window
    monkeypatch.setattr(panel_module, "edge", lambda: r"C:\Edge\msedge.exe")
    p.port = 8765
    assert panel_module.open_window(p.url)
    assert opened[0][0][0] == r"C:\Edge\msedge.exe" and opened[0][0][1].startswith("--app=http://127.0.0.1:8765/?t=")
    monkeypatch.setattr(panel_module, "PANEL", Panel())  # not started
    assert "error" in asyncio.run(panel_module.open_jarvis_window())


def test_switched_off(monkeypatch):
    monkeypatch.setenv("PANEL", "off")
    p = Panel()
    assert asyncio.run(p.attach(object(), object(), None)) is None and p.url is None


def test_laptop_health_screen(window, monkeypatch):
    p, client, _ = window
    from app.tools import diagnostics, doctor

    async def check(what="all"):
        return {"summary": "I found one problem.", "problems": ["15 apps start with Windows"], "notes": [],
                "fine": ["audio"], "ok": False, "score": 92, "fixes_available": ["open Startup apps settings"]}

    fixed = []

    async def fix():
        fixed.append(1)
        return {"summary": "Done: opened Startup apps settings."}

    monkeypatch.setattr(diagnostics, "check_laptop", check)
    monkeypatch.setattr(doctor, "fix_laptop", fix)
    r = client.post("/api/health").json()
    assert r["score"] == 92 and r["fixes_available"] == ["open Startup apps settings"]
    assert client.post("/api/health/fix").json()["summary"].startswith("Done") and fixed == [1]
    assert client.post("/api/health/fix", headers={"X-Jarvis-Token": "x"}).status_code == 403


def test_settings_screen_and_switching_language_and_voice(window, monkeypatch, tmp_path):
    p, client, _ = window
    chosen = []
    p.assistant.choose_language = chosen.append
    from app.voice import free_voice

    monkeypatch.setattr(free_voice, "_choice_file", lambda: types.SimpleNamespace(save=lambda v: None))
    monkeypatch.setenv("AI_DAILY_CAPS", "gemini=400")
    monkeypatch.setenv("GEMINI_API_KEY", "set-for-the-test")
    s = client.get("/api/settings").json()
    assert s["language"] == "en-IN" and s["languages"]["te-IN"] == "Telugu"
    assert {"name": "gemini", "today": 0, "cap": 400, "limit": 500} in s["providers"]
    assert "set-for-the-test" not in str(s)
    assert client.post("/api/settings/language", json={"language": "te-IN"}).json() == {"language": "te-IN"}
    assert chosen == ["te-IN"]
    assert "error" in client.post("/api/settings/language", json={"language": "fr-FR"}).json()
    assert client.post("/api/settings/voice", json={"fast": True}).json() == {"voice": "fast"}


def test_editing_a_fact(window):
    p, client, _ = window
    fact = asyncio.run(p.brain.memory.remember("owner", "my project folder is D:\\old"))
    assert client.put(f"/api/memory/{fact.id}", json={"text": "my project folder is D:\\work"}).json() == \
        {"changed": "my project folder is D:\\work"}
    assert client.get("/api/memory").json()["facts"][0]["text"] == "my project folder is D:\\work"
    secret = client.put(f"/api/memory/{fact.id}", json={"text": "my password is x9"}).json()
    assert "don't keep passwords" in secret["error"]
    assert "error" in client.put("/api/memory/nope", json={"text": "x"}).json()
