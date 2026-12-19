"""19 Dec 2026, 15:41-15:50: Windows couldn't use the speaker any more (headset pulled out, then sleep) and Jarvis
stopped with an error again and again. Now it listens on without sound, says so on screen, and speaks
again when it can."""

from __future__ import annotations

import asyncio
import sys
import time
import types

import pytest

from app.desktop import audio
from app.tools import diagnostics as d
from app.tools import doctor
from tests.test_diagnostics import windows  # noqa: F401  (a fixture)


def sounddevice(monkeypatch, works):
    """A sounddevice whose streams open only for the ways in `works` ("plain", "wasapi")."""
    opened = []

    class Stream:
        latency = 0.0

        def __init__(self, **kw):
            way = "wasapi" if kw.get("extra_settings") else "plain"
            opened.append(way)
            if way not in works:
                raise RuntimeError("Unanticipated host error: the specified format is not supported [MME error 32]")

        def start(self): ...
        def stop(self): ...
        def close(self): ...
        def write(self, data): ...

    monkeypatch.setitem(sys.modules, "sounddevice", types.SimpleNamespace(
        RawOutputStream=Stream, WasapiSettings=lambda **kw: "auto",
        query_hostapis=lambda: [{"name": "MME", "default_output_device": 3},
                                {"name": "Windows WASAPI", "default_output_device": 6}]))
    return opened


@pytest.mark.parametrize("works, kind, tried", [
    (("plain",), audio.SpeakerOutput, ["plain"]), (("wasapi",), audio.SpeakerOutput, ["plain", "wasapi"]),
    ((), audio.NoSpeaker, ["plain", "wasapi"])])
def test_the_speaker_is_opened_another_way_or_done_without(monkeypatch, works, kind, tried):
    opened = sounddevice(monkeypatch, works)
    out = audio.open_speaker(24000)
    assert type(out) is kind and opened == tried
    out.play(b"\0\0" * 10)
    asyncio.run(asyncio.wait_for(out.drain(), 2))
    out.close()


def test_sound_comes_back_by_itself():
    state = {"works": False}
    out = audio.NoSpeaker(every=0.01, works=lambda: state["works"])
    time.sleep(0.05)
    assert out.broken is False
    state["works"] = True
    end = time.monotonic() + 3
    while not out.broken and time.monotonic() < end:
        time.sleep(0.01)
    assert out.broken is True  # the voice loop then starts the audio again
    out.close()


def test_it_is_found_and_fixed_after_a_yes(windows, monkeypatch):  # noqa: F811
    state = {"works": False}
    monkeypatch.setattr(audio, "speaker_works", lambda: state["works"])
    out = asyncio.run(d.check_laptop("audio"))
    assert out["problems"] == ["Windows can't use the speaker, so no app can play sound"]
    assert out["summary"].endswith(
        "Windows will ask for your permission. I can restart Windows' sound system. Shall I?")

    async def shell(script, timeout=60, **args):
        state["works"] = True
        return "ran"
    monkeypatch.setattr(doctor, "_powershell", shell)
    assert asyncio.run(doctor.fix())["summary"] == "Done: the speaker works again."
    assert asyncio.run(d.check_laptop("audio"))["problems"] == []


def test_refused_or_no_help_is_said(monkeypatch):
    monkeypatch.setattr(audio, "speaker_works", lambda: False)
    assert asyncio.run(doctor.FIXES["speaker_dead"].run({})) == doctor.REFUSED

    async def ran(script, timeout=60, **args):
        return "ran"
    monkeypatch.setattr(doctor, "_powershell", ran)
    assert asyncio.run(doctor.FIXES["speaker_dead"].run({})) == doctor.FAILED


# ---- asked on the screen: a deaf Jarvis can't be told to repair itself ----------------------------------------------

def looking(states, *, yes=True, result=doctor.OK, locked=False):
    """A SoundRepair that sees `states` one after the other; what it asked, did and said."""
    import threading

    from app.desktop.sound_repair import SoundRepair

    seen = types.SimpleNamespace(asked=0, repaired=0, told=[], button=threading.Event(), locked=locked)
    left = list(states)

    def ask():
        seen.asked += 1
        return yes

    async def repair():
        seen.repaired += 1
        return result
    seen.it = SoundRepair(seen.told.append, seen.button, state=lambda: left.pop(0), ask=ask, repair=repair,
                          locked=lambda: seen.locked)
    return seen


def look(seen, times):
    async def go():
        for _ in range(times):
            await seen.it.look()
    asyncio.run(go())
    return seen


def test_a_stuck_sound_system_is_asked_about_once():
    from app.desktop import sound_repair

    s = look(looking(["ok", "stuck", "stuck", "stuck", "stuck"], yes=False), 5)
    assert s.asked == 1 and s.repaired == 0 and s.told == []
    s = look(looking(["stuck", "stuck", "ok", "stuck", "stuck"]), 5)
    assert s.asked == s.repaired == 2 and s.told == [sound_repair.DONE] * 2  # it broke again later


def test_nothing_is_asked_for_a_moment_or_without_a_speaker_or_while_locked():
    assert look(looking(["stuck", "ok", "stuck", "ok"]), 4).asked == 0
    assert look(looking(["none"] * 4), 4).asked == 0 and look(looking([None] * 4), 4).asked == 0
    s = look(looking(["stuck"] * 4, locked=True), 2)
    assert s.asked == 0
    s.locked = False  # asked once the owner is back
    assert look(s, 2).asked == 1


@pytest.mark.parametrize("result, said", [(doctor.OK, "works again"), (doctor.REFUSED, "Permission wasn't given"),
                                          (doctor.FAILED, "restart the laptop")])
def test_the_tray_button_repairs_at_once_and_says_what_happened(result, said):
    s = looking([], result=result)
    s.button.set()
    look(s, 1)
    assert s.repaired == 1 and s.asked == 0 and said in s.told[0] and not s.button.is_set()
