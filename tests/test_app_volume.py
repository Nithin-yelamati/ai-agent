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


# ---- a playing video is paused while Jarvis listens, then resumed ---------------------------------------------


def test_pauser_resumes_only_what_it_paused():
    from app.desktop import media_pause

    calls = []

    def run(script, **args):
        calls.append(("pause" if script is media_pause.PAUSE else "resume", args.get("ids")))
        return ["Chrome"] if script is media_pause.PAUSE else []

    p = media_pause.Pauser(run=run)
    p.pause()
    p.pause()  # already paused: not asked again
    p.resume()
    p.resume()  # nothing left to resume
    assert calls == [("pause", None), ("resume", "Chrome")]


def test_music_apps_are_never_paused_only_ducked():
    from app.desktop import media_pause

    assert "spotify" in media_pause.MUSIC_APPS
    assert "$music | Where-Object" in media_pause.PAUSE and "TryPauseAsync" in media_pause.PAUSE
    assert "-eq 'Paused'" in media_pause.RESUME  # resumes only what is still paused (not what the owner stopped)


def test_listening_ducks_then_pauses_and_idle_restores_then_resumes():
    order = []

    class D:
        ducked = False

        def duck(self):
            order.append("duck")

        def restore(self):
            order.append("restore")

    class P:
        def pause(self):
            order.append("pause")

        def resume(self):
            order.append("resume")

    status = app_volume.duck_on_status(None, D(), P())

    async def go():
        status("state", "listening")
        status("state", "responding")
        await asyncio.sleep(0.1)
        status("state", "idle")
        await asyncio.sleep(0.1)

    asyncio.run(go())
    status.worker.shutdown(wait=True)
    assert order == ["duck", "pause", "restore", "resume"]


def test_stopping_jarvis_puts_everything_back():
    order = []

    class P:
        def pause(self):
            order.append("pause")

        def resume(self):
            order.append("resume")

    status = app_volume.duck_on_status(None, None, P())

    async def go():
        status("state", "listening")
        await asyncio.sleep(0.1)

    asyncio.run(go())
    status.worker.shutdown(wait=True)
    status.put_back()
    assert order == ["pause", "resume"]


# ---- while a video is paused / ducked for listening, "volume" and "pause" mean that video -------------------


def test_volume_while_listening_changes_the_level_the_video_returns_to():
    yt = session("brave", 7, 0.8)
    d = app_volume.Ducker(sessions=lambda: [yt])
    app_volume.current_ducker = d
    try:
        d.duck()  # "hey Jarvis": the video is at 16% now (and paused, so not 'playing')
        assert app_volume.set_playing(50) == {"apps": ["brave"], "volume": 50, "at_max": False}
        assert round(yt.SimpleAudioVolume.level, 2) == 0.1  # still ducked while Jarvis talks
        d.restore()
        assert yt.SimpleAudioVolume.level == 0.5  # back at what was asked, not 80%
        d.duck()
        assert app_volume.change_playing(20)["volume"] == 70
        d.restore()
        assert round(yt.SimpleAudioVolume.level, 2) == 0.7
    finally:
        app_volume.current_ducker = None


def test_pause_while_paused_for_listening_keeps_it_paused(monkeypatch):
    from app.desktop import media_pause

    ran = []
    p = media_pause.Pauser(run=lambda script, **a: ran.append(script) or ["Brave"])
    try:
        p.pause()
        assert media_pause.pause_now() is True  # no toggle key, no second pause
        p.resume()
        assert ran == [media_pause.PAUSE]  # and it is NOT resumed afterwards
        p.pause()
        assert media_pause.play_now() is True  # "play it": it plays again when Jarvis is done
        p.resume()
        assert ran[-1] == media_pause.RESUME
    finally:
        media_pause.current = None


def test_play_pause_tool_respects_a_video_paused_for_listening(monkeypatch):
    from app.desktop import media_pause
    from app.tools import browser

    monkeypatch.setattr("app.tools._shell.is_windows", lambda: True)
    keys = []
    monkeypatch.setattr("app.tools.keyboard._send", lambda e: keys.append(e))
    p = media_pause.Pauser(run=lambda script, **a: ["Brave"])
    try:
        p.pause()
        assert asyncio.run(browser.browser_control("play_pause")) == {"done": "pause"}
        assert keys == [] and p.paused == []  # no toggle key; it stays paused
    finally:
        media_pause.current = None
