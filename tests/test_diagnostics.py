# ruff: noqa: E501  (tables of cases)
"""Diagnosing the laptop (app/tools/diagnostics.py): made-up answers from Windows; nothing is scanned or opened."""

from __future__ import annotations

import asyncio
import json
import types

import pytest

from app.desktop import offline
from app.tools import diagnostics as d


def run(coro):
    return asyncio.run(coro)


HEALTHY = {
    d._SECURITY: {"on": True, "mode": "Normal", "signatures": 0, "scan": 3, "firewall_off": [], "found": []},
    d._APPS: {"crashes": {"name": "x.exe", "times": 1}, "stuck": "SystemSettings", "blue": 0, "sudden": 0, "memory": 60},
    d._AUDIO: {"stopped": [], "broken": [], "devices": ["Speaker"]},
    d._FILES: {"disks": {"name": "SSD", "health": "Healthy"}, "errors": 1,
               "drives": [{"letter": "C", "health": "Healthy", "free": 100e9, "size": 500e9}]},
    d._DEVICES: {"broken": []},
    d._UPDATES: {"restart": False, "days": 2},
    d._SPEED: {"startup": ["OneDrive", "Teams"]},
}
GOOD_LEVELS = {"speaker": {"name": "Speaker", "muted": False, "level": 60},
               "microphone": {"name": "Mic", "muted": False, "level": 90}}


@pytest.fixture
def windows(monkeypatch):
    """Windows' answers by script; change them in the test."""
    from app.tools import health

    answers = {k: dict(v) for k, v in HEALTHY.items()}
    state = types.SimpleNamespace(answers=answers, levels=dict(GOOD_LEVELS), cmd="jarvis-ok\n", autorun=[], opened=[])

    async def ask(script, timeout=25):
        return {"ok": "yes", "autorun": state.autorun} if "Command Processor" in script else state.answers[script]

    async def fine(*a):
        return None

    async def online():
        return ("internet", True, "internet")

    monkeypatch.setattr(d, "is_windows", lambda: True)
    monkeypatch.setattr(d, "_ask", ask)
    monkeypatch.setattr(d, "_levels", lambda: state.levels)
    monkeypatch.setattr(d, "_folder_problems", lambda: [])
    monkeypatch.setattr(health, "_microphone", fine)
    monkeypatch.setattr(health, "_internet", online)
    monkeypatch.setattr(d.subprocess, "run", lambda *a, **k: types.SimpleNamespace(stdout=state.cmd))
    monkeypatch.setattr(d.os, "startfile", state.opened.append, raising=False)
    return state


def test_a_healthy_laptop_is_said_in_one_sentence(windows):
    out = run(d.check_laptop())
    assert out["problems"] == [] and out["summary"].startswith("Your laptop looks fine: virus protection, apps, audio")
    assert run(d.check_laptop("audio"))["summary"] == "No problems with audio."
    assert "I can check" in run(d.check_laptop("the fridge"))["error"]


@pytest.mark.parametrize("part, change, said", [
    ("security", {"on": False}, "virus protection is off"),
    ("security", {"signatures": 9}, "definitions are 9 days old"),
    ("security", {"firewall_off": "Public"}, "firewall is off"),
    ("security", {"found": {"name": "Trojan:X", "fixed": False}}, "found Trojan:X and it isn't fixed"),
    ("apps", {"crashes": {"name": "redis-server.exe", "times": 14}}, "redis-server crashed 14 times"),
    ("apps", {"stuck": ["SystemSettings", "brave"]}, "brave is not responding"),
    ("apps", {"blue": 2}, "blue screen twice"),
    ("apps", {"memory": 95, "biggest": {"name": "chrome", "mb": 4000}}, "memory is 95% full (chrome"),
    ("audio", {"stopped": "Windows Audio"}, "service 'Windows Audio' isn't running"),
    ("audio", {"broken": "Realtek"}, "Realtek has a driver problem"),
    ("files", {"disks": {"name": "SSD", "health": "Warning"}}, "back up your files now"),
    ("files", {"drives": {"letter": "C", "health": "Healthy", "free": 5e9, "size": 250e9}}, "drive C is nearly full, 5 GB"),
    ("files", {"errors": 7}, "7 disk errors"),
    ("devices", {"broken": {"name": "USB camera", "kind": "Camera"}}, "USB camera isn't working"),
    ("updates", {"restart": True}, "updates waiting for a restart"),
    ("speed", {"startup": [f"App{i}" for i in range(15)]}, "15 apps start with Windows"),
])
def test_each_problem_is_found_and_said_with_what_to_do(windows, part, change, said):
    script = {"security": d._SECURITY, "apps": d._APPS, "audio": d._AUDIO, "files": d._FILES, "devices": d._DEVICES,
              "updates": d._UPDATES, "speed": d._SPEED}[part]
    windows.answers[script].update(change)
    out = run(d.check_laptop(part))
    assert len(out["problems"]) == 1 and said in out["problems"][0] and out["summary"].startswith("I found one problem: ")


@pytest.mark.parametrize("device, state, said", [
    ("speaker", None, "no speaker"), ("speaker", {"name": "S", "muted": True, "level": 50}, "sound is muted"),
    ("speaker", {"name": "S", "muted": False, "level": 2}, "volume is only 2"), ("microphone", None, "no microphone"),
    ("microphone", {"name": "M", "muted": True, "level": 50}, "microphone is muted"),
    ("microphone", {"name": "M", "muted": False, "level": 5}, "microphone level is only 5")])
def test_audio_in_and_out(windows, device, state, said):
    windows.levels[device] = state
    assert said in run(d.check_laptop("audio"))["summary"]


def test_command_prompt_and_what_starts_with_it(windows):
    windows.autorun = ["C:\\odd.bat"]
    out = run(d.check_laptop("command prompt"))
    assert out["problems"] == [] and "odd.bat" in out["notes"][0]
    windows.cmd = ""
    assert "doesn't answer" in run(d.check_laptop("command prompt"))["problems"][0]


def test_a_part_that_fails_is_said_and_the_rest_still_checked(windows, monkeypatch):
    async def broken():
        raise TimeoutError

    monkeypatch.setitem(d.PARTS, "devices", broken)
    out = run(d.check_laptop())
    assert "I couldn't check devices." in out["summary"] and "audio" in out["fine"]
    windows.answers[d._SECURITY] = {}
    assert "couldn't read Windows Defender" in run(d.check_laptop("security"))["summary"]


def test_missing_folders(monkeypatch, tmp_path):
    (tmp_path / "ok").mkdir()
    monkeypatch.setattr(d, "known_folder", lambda n: tmp_path / ("gone" if n == "music" else "ok"))
    assert d._folder_problems() == [f"your Music folder is missing ({tmp_path / 'gone'})"]


@pytest.mark.parametrize("code, said", [(0, "nothing found"), (2, "found something"), (1, "didn't finish")])
def test_a_virus_scan_runs_in_the_background_and_its_result_is_announced(windows, monkeypatch, tmp_path, code, said):
    started, announced = [], []

    class Process:
        def __init__(self, command, **kw):
            started.append(command)
            self.asked = 0

        def poll(self):
            self.asked += 1
            return None if self.asked < 2 else code

    real_sleep = asyncio.sleep
    monkeypatch.setattr(d, "_scanner", lambda: tmp_path / "MpCmdRun.exe")
    monkeypatch.setattr(d.subprocess, "Popen", Process)
    monkeypatch.setattr(d.asyncio, "sleep", lambda s: real_sleep(0))
    monkeypatch.setitem(d.ANNOUNCE, "say", lambda text, language: announced.append(text))
    monkeypatch.setitem(d._scan, "process", None)

    async def go():
        out = await d.scan_for_viruses()
        assert out["scanning"] and "I'll tell you" in out["summary"]
        assert (await d.scan_for_viruses()).get("already")  # one at a time
        await d._scan["task"]
    run(go())
    assert started == [[str(tmp_path / "MpCmdRun.exe"), "-Scan", "-ScanType", "1"]] and said in announced[0]


def test_scanning_one_folder_or_without_defender(windows, monkeypatch, tmp_path):
    assert "isn't on this laptop" in run(d.scan_for_viruses())["error"]
    monkeypatch.setattr(d, "_scanner", lambda: tmp_path / "x.exe")
    monkeypatch.setattr(d, "known_folder", lambda n: None)
    monkeypatch.setitem(d._scan, "process", None)
    assert "folder" in run(d.scan_for_viruses("C:\\Windows"))["error"]


@pytest.mark.parametrize("said, opened, uri", [
    ("", "Settings", "ms-settings:"), ("the bluetooth settings", "bluetooth settings", "ms-settings:bluetooth"),
    ("Wi-Fi", "wifi settings", "ms-settings:network-wifi"), ("windows update", "windows update settings", "ms-settings:windowsupdate"),
    ("start menu", "start menu settings", "ms-settings:personalization-start"), ("device manager", "device manager", "devmgmt.msc"),
    ("virus", "virus settings", "windowsdefender://threat/")])
def test_open_settings(windows, said, opened, uri):
    assert run(d.open_settings(said)) == {"opened": opened} and windows.opened == [uri]


def test_a_page_windows_doesnt_have(windows):
    assert "don't know" in run(d.open_settings("whatsapp"))["error"] and windows.opened == []


@pytest.mark.parametrize("said, call", [
    ("check my laptop", ("check", "all")), ("run diagnostics", ("check", "all")), ("check for viruses", ("check", "security")),
    ("check my audio inputs and outputs", ("check", "audio")), ("is there any problem in my apps", ("check", "apps")),
    ("are there any problems in my folders", ("check", "files")), ("check the command prompt", ("check", "command prompt")),
    ("scan for viruses", ("scan", "")), ("scan my downloads", ("scan", "downloads")),
    ("open bluetooth settings", ("open", "bluetooth ")), ("open device manager", ("open", "device manager"))])
def test_said_by_voice_without_the_ai(windows, monkeypatch, said, call):
    asked = []

    def record(kind, answer):
        async def f(x=""):
            asked.append((kind, x))
            return answer
        return f

    monkeypatch.setattr("app.tools._shell.session_locked", lambda: False)
    monkeypatch.setattr(d, "check_laptop", record("check", {"summary": "Fine."}))
    monkeypatch.setattr(d, "scan_for_viruses", record("scan", {"summary": "Scanning."}))
    monkeypatch.setattr(d, "open_settings", record("open", {"opened": "it"}))
    assert run(offline.handle(said, fast_only=True)) and asked == [call]
    assert bool(offline.said_first(said)) == (call[0] == "check")  # some seconds: "Checking." is said first


def test_other_things_stay_what_they_were(windows, monkeypatch):
    monkeypatch.setattr("app.tools._shell.session_locked", lambda: True)
    assert run(offline.handle("open whatsapp settings", fast_only=True)) is None  # the AI's
    assert "locked" in run(offline.handle("open sound settings", fast_only=True)) and windows.opened == []
    for said in ("check my email", "check the weather", "check yourself", "what is a virus"):
        assert offline.said_first(said) is None


def test_the_ai_has_them_and_they_only_look():
    from app.agents.coordinator import FAST_TOOLS
    from app.agents.locked import LOCKED_OK

    names = {t.name for t in d.get_tools()}
    assert names == {"check_laptop", "fix_laptop", "scan_for_viruses", "open_settings"} and names <= FAST_TOOLS and not names & LOCKED_OK
    scripts = " ".join((d._SECURITY, d._APPS, d._AUDIO, d._FILES, d._DEVICES, d._UPDATES))
    for word in ("Set-", "Remove-", "Stop-", "Start-", "Repair-", "Disable-", "Invoke-", "Clear-"):
        assert word not in scripts, word


def test_unreadable_answers_are_empty(monkeypatch):
    async def powershell(script, timeout=15, **args):
        return types.SimpleNamespace(stdout="oops")

    monkeypatch.setattr(d, "powershell", powershell)
    assert run(d._ask("x")) == {}

    async def good(script, timeout=15, **args):
        return types.SimpleNamespace(stdout=json.dumps({"a": 1}))

    monkeypatch.setattr(d, "powershell", good)
    assert run(d._ask("x")) == {"a": 1}


def test_a_health_score_after_checking_everything(windows):
    out = run(d.check_laptop())
    assert out["score"] == 100 and out["summary"].endswith("Health score: 100 out of 100.")
    windows.answers[d._SPEED]["startup"] = [f"App{i}" for i in range(15)]
    windows.answers[d._UPDATES]["days"] = 20  # a note: not restarted for 20 days
    out = run(d.check_laptop())
    assert out["score"] == 100 - d.SCORE_PROBLEM - d.SCORE_NOTE
    assert "Health score: 89 out of 100." in out["summary"]
    assert "open Startup apps settings" in out["fixes_available"]
    assert "score" not in run(d.check_laptop("speed"))  # one part only: no score


def test_the_score_in_telugu_and_hindi(windows):
    from app.tools import doctor

    for language, said in (("te-IN", "హెల్త్ స్కోర్: 100 కి 100."), ("hi-IN", "हेल्थ स्कोर: 100 में से 100।")):
        token = doctor.LANGUAGE.set(language)
        try:
            assert said in run(d.check_laptop())["summary"]
        finally:
            doctor.LANGUAGE.reset(token)


def test_speed_is_asked_in_words():
    assert offline.understands("check the startup apps")
    assert offline.understands("check the speed")
