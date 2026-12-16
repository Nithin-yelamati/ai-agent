"""Other apps' own volume: 'volume down' lowers the video, not Jarvis; ducking while Jarvis is busy."""

import asyncio
import time
import types

from app.desktop import app_volume


class Vol:
    def __init__(self, level):
        self.level = level

    def GetMasterVolume(self):
        return self.level

    def SetMasterVolume(self, level, ctx):
        self.level = level


def session(name, pid, level=1.0):
    return types.SimpleNamespace(Process=types.SimpleNamespace(name=lambda: f"{name}.exe"), ProcessId=pid,
                                 State=app_volume.ACTIVE, SimpleAudioVolume=Vol(level))


def test_change_and_set_the_playing_app(monkeypatch):
    yt = session("brave", 10, 0.8)
    monkeypatch.setattr(app_volume, "other_sessions", lambda only_playing=True: [yt])
    assert app_volume.change_playing(-20) == {"apps": ["brave"], "volume": 60, "at_max": False}
    assert round(yt.SimpleAudioVolume.level, 2) == 0.6
    assert app_volume.set_playing(30) == {"apps": ["brave"], "volume": 30}
    yt.SimpleAudioVolume.level = 1.0
    assert app_volume.change_playing(20)["at_max"] is True  # already full: the laptop's volume goes up instead
    monkeypatch.setattr(app_volume, "other_sessions", lambda only_playing=True: [])
    assert app_volume.change_playing(-20) is None  # nothing playing: the laptop's volume


def test_ducking_restores_unless_the_owner_changed_it():
    a, b = session("brave", 1, 0.9), session("vlc", 2, 0.5)
    d = app_volume.Ducker(sessions=lambda: [a, b])
    d.duck()
    assert round(a.SimpleAudioVolume.level, 2) == 0.18 and round(b.SimpleAudioVolume.level, 2) == 0.1
    d.duck()  # twice: still remembers the real levels
    b.SimpleAudioVolume.level = 0.7  # the owner turned VLC up meanwhile
    d.restore()
    assert a.SimpleAudioVolume.level == 0.9 and b.SimpleAudioVolume.level == 0.7
    assert not d.ducked


def test_status_ducks_while_busy_and_restores_when_idle_in_order():
    yt = session("brave", 1, 1.0)
    seen = []
    status = app_volume.duck_on_status(lambda k, t: seen.append((k, t)),
                                       app_volume.Ducker(sessions=lambda: [yt]))

    async def go():
        status("state", "listening")
        status("state", "idle")  # a quick listen-then-idle must not leave it quiet
        status("state", "responding")
        status("hearing", "hello")
        await asyncio.sleep(0.2)
        assert round(yt.SimpleAudioVolume.level, 2) == 0.2  # busy again: ducked
        status("state", "idle")
        await asyncio.sleep(0.2)

    asyncio.run(go())
    status.worker.shutdown(wait=True)
    assert yt.SimpleAudioVolume.level == 1.0
    assert ("hearing", "hello") in seen and len(seen) == 5  # everything still reaches the widget / tray


def test_volume_tools_change_the_playing_app_first(monkeypatch):
    from app.tools import system

    monkeypatch.setattr(system, "is_windows", lambda: True)
    pressed = []
    monkeypatch.setattr(system, "_press", lambda key, n: pressed.append((key, n)))
    monkeypatch.setattr(app_volume, "change_playing", lambda by: {"apps": ["brave"], "volume": 40, "at_max": False})
    assert asyncio.run(system.change_volume(-20)) == {"changed_by": -20, "volume": 40, "app": "brave"}
    assert pressed == []  # the laptop's volume (and Jarvis's voice) untouched
    monkeypatch.setattr(app_volume, "change_playing", lambda by: None)
    asyncio.run(system.change_volume(-20))
    assert pressed  # nothing playing: the laptop's volume as before


def test_no_pycaw_means_no_sessions(monkeypatch):
    monkeypatch.setattr(app_volume, "_com", lambda: None)
    assert app_volume.other_sessions() == [] and app_volume.playing_apps() == []
    assert time.monotonic()  # nothing to wait for
