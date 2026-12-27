"""Telegram slash commands (Nithin)."""

import asyncio
import time

import pytest

from app.tools import telegram_commands as tc


def run(coro):
    return asyncio.run(coro)


@pytest.mark.parametrize("text, name", [
    ("/status", "status"), ("/Status@JarvisBot", "status"), ("/reminders now", "reminders"),
    ("hello", None), ("/", None),
])
def test_command_name(text, name):
    assert tc.command_name(text) == name


def test_unknown_commands_go_to_the_brain():
    assert run(tc.run("/dance")) is None and run(tc.run("what time is it")) is None


def test_a_failing_command_says_so_instead_of_crashing(monkeypatch):
    async def broken():
        raise RuntimeError("boom")

    monkeypatch.setitem(tc.COMMANDS, "broken", ("test", broken))
    assert run(tc.run("/broken")) == "/broken failed: RuntimeError"


@pytest.mark.parametrize("seconds, text", [(59, "0 min"), (3720, "1 h 2 min"), (90000, "1 d 1 h")])
def test_uptime(seconds, text):
    assert tc.uptime(seconds) == text


def test_status_text_on_the_server():
    info = {"role": "server", "host": "jarvis-vm", "system": "Linux 6.8", "uptime": "3 h 5 min",
            "calls": True, "live_calls": True, "firestore": True, "last_check": time.monotonic() - 12}
    text = tc.status_text(info, "drink water (in 10 minutes)")
    assert text.startswith("✅ Jarvis is running on the server (jarvis-vm, Linux 6.8), up 3 h 5 min.")
    assert "Calls: on (Gemini Live). Memory: Firestore (shared)." in text
    assert "Reminders checked 12 s ago." in text or "Reminders checked 11 s ago." in text
    assert text.endswith("Next: drink water (in 10 minutes)")


def test_status_text_on_the_laptop_without_extras():
    info = {"role": "laptop", "host": "NITHIN-PC", "system": "Windows 11", "uptime": "5 min",
            "calls": False, "live_calls": True, "firestore": False}
    text = tc.status_text(info)
    assert "laptop (NITHIN-PC" in text and "Calls: off." in text and "this machine only" in text
    assert "checked" not in text and text.endswith("No reminders set.")


def test_reminders_text(monkeypatch):
    from app.tools import reminders

    async def two():
        return {"reminders": [{"number": 1, "kind": "reminder", "text": "drink water", "when": "at 6 PM"},
                              {"number": 2, "kind": "alarm", "text": "wake up", "when": "daily at 06:30"}]}

    monkeypatch.setattr(reminders, "list_reminders", two)
    assert run(tc.reminders_text()) == "Upcoming:\n1. drink water: at 6 PM\n2. ⏰ wake up: daily at 06:30"

    async def none():
        return {"reminders": []}

    monkeypatch.setattr(reminders, "list_reminders", none)
    assert run(tc.reminders_text()) == "No reminders or alarms set."


def test_status_reads_real_settings(monkeypatch):
    from app.tools import reminders

    async def none():
        return {"reminders": []}

    monkeypatch.setattr(reminders, "list_reminders", none)
    monkeypatch.setenv("JARVIS_ROLE", "server")
    text = run(tc.run("/status"))
    assert text.startswith("✅ Jarvis is running on the server")


def test_version_reads_the_last_commit(tmp_path):
    import subprocess

    def git(*args):
        subprocess.run(["git", *args], cwd=tmp_path, check=True, capture_output=True)

    git("init", "-q")
    (tmp_path / "a.txt").write_text("x")
    git("add", ".")
    git("-c", "user.name=t", "-c", "user.email=t@t", "commit", "-q", "-m", "Server: first")
    assert tc.code_version(tmp_path).endswith(": Server: first")


def test_version_outside_git(tmp_path):
    assert tc.code_version(tmp_path) == "unknown (not a git folder)"
    assert "/version" in run(tc.help_text())
