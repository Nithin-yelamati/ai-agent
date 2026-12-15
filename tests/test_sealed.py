"""Sealed files (Windows DPAPI): only the owner's Windows account can read Jarvis's memories, notes,
reminders, the Google sign-in and the activity log. Logic tests use a stand-in cipher (they run on Linux CI
too); the real DPAPI and notify.ps1 tests run on Windows."""

import json
import subprocess
import sys
from datetime import datetime, timedelta
from pathlib import Path

import pytest

from app.tools import sealed
from app.tools._shell import JsonStore

on_windows = pytest.mark.skipif(sys.platform != "win32", reason="Windows DPAPI")


@pytest.fixture
def data(monkeypatch, tmp_path):
    monkeypatch.setenv("AGENT_DATA_DIR", str(tmp_path))
    return tmp_path


@pytest.fixture
def fake_dpapi(monkeypatch):
    """A stand-in cipher, so the logic is tested anywhere (not encryption: a byte flip)."""
    monkeypatch.setattr(sealed, "enabled", lambda: True)
    monkeypatch.setattr(sealed, "_dpapi", lambda data, protect: bytes(b ^ 0x5A for b in data))


def test_store_is_sealed_on_disk_and_reads_back(data, fake_dpapi):
    store = JsonStore("memory.json", {"facts": {}})
    store.save({"facts": {"mom": "Lakshmi, 98480 12345"}})
    raw = (data / "memory.json").read_text(encoding="utf-8")
    assert raw.startswith(sealed.PREFIX) and "Lakshmi" not in raw and "98480" not in raw
    assert store.load() == {"facts": {"mom": "Lakshmi, 98480 12345"}}


def test_plain_file_from_before_still_reads_and_is_sealed_on_the_next_save(data, fake_dpapi):
    (data / "notes.json").write_text(json.dumps({"notes": [{"text": "wifi on the fridge"}]}), encoding="utf-8")
    store = JsonStore("notes.json", {"notes": []})
    assert store.load()["notes"][0]["text"] == "wifi on the fridge"
    store.save(store.load())
    assert (data / "notes.json").read_text(encoding="utf-8").startswith(sealed.PREFIX)


def test_unreadable_file_is_kept_aside_not_overwritten(data, fake_dpapi, monkeypatch):
    def refuse(data_, protect):
        raise sealed.Unreadable("sealed by another account")

    (data / "memory.json").write_text(sealed.PREFIX + "AAAA", encoding="utf-8")
    monkeypatch.setattr(sealed, "_dpapi", refuse)
    assert JsonStore("memory.json", {"facts": {}}).load() == {"facts": {}}
    kept = list(data.glob("memory.json.broken-*"))
    assert len(kept) == 1 and kept[0].read_text(encoding="utf-8") == sealed.PREFIX + "AAAA"


def test_nothing_is_sealed_where_there_is_no_dpapi(data, monkeypatch):
    monkeypatch.setattr(sealed, "enabled", lambda: False)
    JsonStore("notes.json").save({"a": 1})
    assert json.loads((data / "notes.json").read_text(encoding="utf-8")) == {"a": 1}
    with pytest.raises(sealed.Unreadable):  # a file sealed on Windows, copied elsewhere
        sealed.unseal(sealed.PREFIX + "AAAA")


def test_activity_log_lines_are_sealed_one_by_one(data, fake_dpapi):
    from app.agents import activity

    activity.record("laptop", "open_app", {"name": "Chrome"}, {"opened": "Chrome"})
    activity.record("daily", "add_note", {"text": "wifi password on the fridge"}, {"saved_note": "x"})
    lines = (data / "activity.jsonl").read_text(encoding="utf-8").splitlines()
    assert len(lines) == 2 and all(line.startswith(sealed.PREFIX) for line in lines)
    assert "fridge" not in "".join(lines)
    got = activity.entries(datetime.now() - timedelta(minutes=1))
    assert [e["tool"] for e in got] == ["open_app", "add_note"]


def test_google_token_is_sealed(data, fake_dpapi, monkeypatch):
    from app.tools import google

    google._save_token(json.dumps({"refresh_token": "1//secret", "client_id": "c"}))
    raw = google.token_path().read_text(encoding="utf-8")
    assert raw.startswith(sealed.PREFIX) and "1//secret" not in raw
    assert google._read_token()["refresh_token"] == "1//secret"


@on_windows
def test_real_dpapi_round_trip_and_tamper():
    text = json.dumps({"నోట్": "నీళ్ళు తాగు", "n": 1}, ensure_ascii=False)
    s = sealed.seal(text)
    assert s.startswith(sealed.PREFIX) and "నీళ్ళు" not in s
    assert sealed.unseal(s) == text
    with pytest.raises(sealed.Unreadable):
        sealed.unseal(s[:-8] + "AAAAAAA=")  # changed: DPAPI refuses it


@on_windows
def test_notify_script_reads_a_sealed_reminder(data):
    from app.tools import reminders

    JsonStore("reminders.json").save({"items": {"r1": {"kind": "reminder", "text": "నీళ్ళు తాగు & rest"}}})
    store = data / "reminders.json"
    assert store.read_text(encoding="utf-8").startswith(sealed.PREFIX)
    script = Path(reminders.__file__).with_name("notify.ps1")
    out = subprocess.run(["powershell", "-NoProfile", "-ExecutionPolicy", "Bypass", "-File", str(script),
                          "-Store", str(store), "-Id", "r1", "-DryRun"],
                         capture_output=True, timeout=60, check=True)
    xml = out.stdout.decode("utf-8")
    assert "<text>నీళ్ళు తాగు &amp; rest</text>" in xml and "<text>Reminder</text>" in xml


def test_existing_files_are_sealed_once_at_start(data, fake_dpapi):
    (data / "telegram.json").write_text('{"token": "123:ABC", "chat_id": 42}', encoding="utf-8")
    (data / "google_client_secret.json").write_text('{"installed": {}}', encoding="utf-8")
    (data / "activity.jsonl").write_text('{"tool": "open_app"}\n' + sealed.seal('{"tool": "add_note"}') + "\n",
                                         encoding="utf-8")
    assert sorted(sealed.seal_existing(data)) == ["activity.jsonl", "telegram.json"]
    assert "123:ABC" not in (data / "telegram.json").read_text(encoding="utf-8")
    assert JsonStore("telegram.json").load() == {"token": "123:ABC", "chat_id": 42}
    lines = (data / "activity.jsonl").read_text(encoding="utf-8").splitlines()
    assert [json.loads(sealed.unseal(x))["tool"] for x in lines] == ["open_app", "add_note"]
    assert (data / "google_client_secret.json").read_text(encoding="utf-8") == '{"installed": {}}'  # Google reads it
    assert sealed.seal_existing(data) == []  # nothing left to do the next time
