"""Jarvis mode: background run, tray icon, single instance, start with Windows."""

import asyncio
import logging
import sys
import time
import types
from pathlib import Path

import pytest

from app.desktop import autostart, background
from app.desktop.__main__ import parse_args, run_background
from app.desktop.background import Controls, SingleInstance, Tray, retry_delay, setup_logging


@pytest.fixture
def restore_io():
    out, err, handlers = sys.stdout, sys.stderr, logging.getLogger().handlers[:]
    level = logging.getLogger().level
    yield
    sys.stdout, sys.stderr = out, err
    for h in logging.getLogger().handlers:
        h.close()
    logging.getLogger().handlers[:] = handlers
    logging.getLogger().setLevel(level)


def test_background_flag_means_wake_mode():
    args = parse_args(["--background", "--mode", "text"])
    assert args.background and args.mode == "wake"
    assert parse_args([]).background is False


def test_print_goes_to_the_log_file_without_a_console(tmp_path, restore_io):
    path = setup_logging(tmp_path / "jarvis.log")
    sys.stdout = background._LogWriter(logging.getLogger("jarvis"), logging.INFO)  # as under pythonw
    print("You: open chrome")
    print("Assistant: ఓపెన్ చేశాను")  # Telugu must not crash it
    sys.stderr.write("boom\n")
    for h in logging.getLogger().handlers:
        h.flush()
    text = path.read_text(encoding="utf-8")
    assert "You: open chrome" in text and "ఓపెన్ చేశాను" in text and "WARNING jarvis: boom" in text


def test_only_one_jarvis_runs():
    import socket

    with socket.socket() as s:  # find a free port
        s.bind(("127.0.0.1", 0))
        port = s.getsockname()[1]
    first, second = SingleInstance(port), SingleInstance(port)
    assert first.acquire()
    assert not second.acquire()
    first.release()
    assert second.acquire()
    second.release()


def test_controls_mute_and_quit():
    c = Controls()
    called = []
    c.on_quit = lambda: called.append(1)
    assert c.toggle_mute() is True and c.muted.is_set()
    assert c.toggle_mute() is False
    c.quit()
    assert c.quit_requested.is_set() and called == [1]


def test_retry_waits_grow_then_stay_at_a_minute():
    assert [retry_delay(n) for n in range(1, 7)] == [5, 15, 30, 60, 60, 60]


def test_tray_is_optional(monkeypatch, tmp_path):
    monkeypatch.setitem(sys.modules, "pystray", None)  # "not installed"
    tray = Tray(Controls(), tmp_path / "x.log").start()
    assert not tray.available
    tray.on_status("state", "listening")
    tray.notify("hi")
    tray.stop()
    assert tray.state == "listening"


def fake_pystray():
    mod = types.ModuleType("pystray")

    class MenuItem:
        def __init__(self, text, action, enabled=True):
            self.text, self.action, self.enabled = text, action, enabled

    class Menu:
        def __init__(self, *items):
            self.items = items

    class Icon:
        def __init__(self, name, icon, title, menu):
            self.name, self.icon, self.title, self.menu = name, icon, title, menu
            self.notes, self.running = [], False

        def run_detached(self):
            self.running = True

        def update_menu(self):
            pass

        def notify(self, message, title):
            self.notes.append(message)

        def stop(self):
            self.running = False

    mod.MenuItem, mod.Menu, mod.Icon = MenuItem, Menu, Icon
    return mod


def test_tray_menu_mute_and_quit(monkeypatch, tmp_path):
    pytest.importorskip("PIL")  # laptop extra (requirements-desktop.txt); not installed in CI
    monkeypatch.setitem(sys.modules, "pystray", fake_pystray())
    controls = Controls()
    tray = Tray(controls, tmp_path / "x.log").start()
    icon = tray._icon
    assert tray.available and icon.running
    status, window, stop, mute, repair, _open_log, quit_item = icon.menu.items
    assert window.text == "Open Jarvis"
    assert not status.enabled
    repair.action(icon, repair)
    assert controls.repair_sound.is_set()
    assert stop.text == "Stop everything now"
    stop.action(icon, stop)
    assert controls.stop_now.is_set()

    tray.on_status("state", "idle")
    assert "hey Jarvis" in icon.title
    mute.action(icon, mute)
    assert controls.muted.is_set() and icon.title == "Jarvis: muted"
    assert mute.text(mute) == "Unmute"
    tray.on_status("state", "listening")  # stays muted
    assert icon.title == "Jarvis: muted"
    mute.action(icon, mute)
    assert not controls.muted.is_set()

    tray.notify("Ready")
    assert icon.notes == ["Ready"]
    quit_item.action(icon, quit_item)
    assert controls.quit_requested.is_set()


@pytest.fixture
def mics(monkeypatch):
    """Every look for a microphone (each one re-reads the device list) and what it finds."""
    from app.desktop import audio

    found = {"answers": [], "looks": []}

    def fake_mic_available(device=None, *, refresh=False):
        found["looks"].append((device, refresh))
        return found["answers"].pop(0) if found["answers"] else True

    monkeypatch.setattr(audio, "mic_available", fake_mic_available)
    return found


def test_background_restarts_after_errors_and_quits(monkeypatch, tmp_path, mics):
    monkeypatch.setitem(sys.modules, "pystray", None)
    monkeypatch.setattr(background, "retry_delay", lambda attempt: 0)
    attempts = []

    async def fake_run(args, settings, controls=None, extra_status=None):
        attempts.append(1)
        if len(attempts) == 1:
            raise RuntimeError("no microphone yet")  # e.g. right after login
        extra_status("state", "idle")
        controls.quit()  # user clicks Quit in the tray
        await asyncio.sleep(3600)

    monkeypatch.setattr("app.desktop.__main__.run", fake_run)
    code = asyncio.run(asyncio.wait_for(run_background(parse_args(["--background"]), None, tmp_path / "j.log"), 5))
    assert code == 0 and len(attempts) == 2


def test_background_waits_instead_of_looping_on_setup_errors(monkeypatch, tmp_path):
    monkeypatch.setitem(sys.modules, "pystray", None)
    attempts = []

    async def fake_run(args, settings, controls=None, extra_status=None):
        attempts.append(1)
        asyncio.get_running_loop().call_later(0.1, controls.quit)
        return 1  # e.g. missing keys in .env

    monkeypatch.setattr("app.desktop.__main__.run", fake_run)
    code = asyncio.run(asyncio.wait_for(run_background(parse_args(["--background"]), None, tmp_path / "j.log"), 5))
    assert code == 0 and attempts == [1]


def test_background_waits_for_a_microphone_then_starts(monkeypatch, tmp_path, mics):
    from app.desktop import __main__ as desktop_main
    from app.desktop import audio

    monkeypatch.setitem(sys.modules, "pystray", None)
    monkeypatch.setattr(desktop_main, "MIC_POLL_SECONDS", 0)
    mics["answers"] = [False, False, True]  # headset connected on the third look
    attempts = []

    async def fake_run(args, settings, controls=None, extra_status=None):
        attempts.append(1)
        if len(attempts) == 1:
            raise audio.NoMicrophone("no microphone found")
        controls.quit()
        return 0

    monkeypatch.setattr("app.desktop.__main__.run", fake_run)
    monkeypatch.setattr(background, "retry_delay", lambda attempt: 0)
    code = asyncio.run(asyncio.wait_for(run_background(parse_args(["--background"]), None, tmp_path / "j.log"), 5))
    assert code == 0 and len(attempts) == 2
    assert mics["looks"] == [(None, True)] * 3  # re-reads the device list each time


def test_background_restarts_quietly_with_the_new_mic_when_the_old_one_goes_silent(monkeypatch, tmp_path, mics,
                                                                                  caplog):
    from app.desktop.__main__ import MicStopped

    monkeypatch.setitem(sys.modules, "pystray", None)
    monkeypatch.setattr(background, "retry_delay", lambda attempt: 0)
    attempts = []

    async def fake_run(args, settings, controls=None, extra_status=None):
        attempts.append(1)
        if len(attempts) == 1:
            assert mics["looks"] == []  # the first start uses the fresh list PortAudio just read
            raise MicStopped("the microphone stopped sending sound")  # headset unplugged
        assert mics["looks"] == [(None, True)]  # the restart re-read the devices first
        controls.quit()
        return 0

    monkeypatch.setattr("app.desktop.__main__.run", fake_run)
    with caplog.at_level(logging.INFO):
        code = asyncio.run(asyncio.wait_for(run_background(parse_args(["--background"]), None,
                                                           tmp_path / "j.log"), 5))
    assert code == 0 and len(attempts) == 2
    assert "stopped with an error" not in caplog.text and "Traceback" not in caplog.text


def _fake_sounddevice(default_input):
    class PortAudioError(Exception):
        pass

    calls = []

    def query_devices(device=None, kind=None):
        dev = default_input if device is None else device
        if dev == -1:
            raise PortAudioError("Error querying device -1")
        if isinstance(dev, str) and dev != "Headset":
            raise ValueError("No input device matching")
        return {"name": str(dev)}

    return types.SimpleNamespace(PortAudioError=PortAudioError, query_devices=query_devices, calls=calls,
                                 _terminate=lambda: calls.append("terminate"),
                                 _initialize=lambda: calls.append("initialize"))


def test_mic_available_spots_a_missing_default_microphone(monkeypatch):
    from app.desktop import audio

    sd = _fake_sounddevice(default_input=-1)
    monkeypatch.setitem(sys.modules, "sounddevice", sd)
    assert audio.mic_available() is False
    assert audio.mic_available("Headset") is True and audio.mic_available("Nope") is False
    assert sd.calls == []
    audio.mic_available(refresh=True)
    assert sd.calls == ["terminate", "initialize"]
    loop = asyncio.new_event_loop()
    try:
        with pytest.raises(audio.NoMicrophone):
            audio.MicInput(loop)
    finally:
        loop.close()

    monkeypatch.setitem(sys.modules, "sounddevice", _fake_sounddevice(default_input=3))
    assert audio.mic_available() is True


# ---- start with Windows ---------------------------------------------------------------


def test_shortcut_script_quotes_paths():
    script = autostart.shortcut_script(Path("C:/Users/O'Neil/Startup/Jarvis.lnk"), Path("C:/py/pythonw.exe"),
                                       Path("C:/Users/O'Neil/ai-agent"))
    assert "O''Neil" in script  # PowerShell single-quote escaping
    assert "'-m app.desktop --background'" in script and "$s.Save()" in script


def test_install_creates_shortcut_and_starts_jarvis(monkeypatch, tmp_path):
    monkeypatch.setenv("APPDATA", str(tmp_path))
    py = tmp_path / "venv" / "python.exe"
    py.parent.mkdir()
    py.write_text("")
    (py.parent / "pythonw.exe").write_text("")
    monkeypatch.setattr(autostart.sys, "executable", str(py))
    calls, started = [], []

    def fake_run(cmd, **kw):
        calls.append(cmd)
        Path(autostart.shortcut_path()).write_text("lnk")  # what PowerShell would do

    link = autostart.install(run=fake_run, popen=lambda cmd, **kw: started.append((cmd, kw)))
    assert link == tmp_path / "Microsoft/Windows/Start Menu/Programs/Startup/Jarvis.lnk"
    assert calls[0][0] == "powershell" and "pythonw.exe" in calls[0][-1]
    (cmd, kw), = started
    assert cmd[0].endswith("pythonw.exe") and cmd[1:] == ["-m", "app.desktop", "--background"]
    assert kw["cwd"] == str(autostart.PROJECT_DIR)
    assert autostart.status() is True
    assert autostart.uninstall() is True and not link.exists()
    assert autostart.uninstall() is False


def test_pythonw_falls_back_to_python(tmp_path):
    py = tmp_path / "python3"
    py.write_text("")
    assert autostart.pythonw(str(py)) == py
    (tmp_path / "pythonw.exe").write_text("")
    assert autostart.pythonw(str(py)) == tmp_path / "pythonw.exe"


def test_autostart_cli_is_windows_only(monkeypatch):
    monkeypatch.setattr(autostart.sys, "platform", "linux")
    assert autostart.main(["install"]) == 1


def test_ready_only_after_the_wake_word_model_is_loaded(monkeypatch):
    """The green icon / "Ready" must mean it can hear "hey Jarvis" (first run downloads the model)."""
    from app.config import Settings
    from app.desktop import __main__ as desktop
    from app.desktop.assistant import LocalAssistant

    events = []
    monkeypatch.setattr(desktop, "load_wake_detector", lambda settings: events.append("wake model loaded") or "det")

    async def fake_start(self):
        events.append("ready")

    async def fake_voice_loop(assistant, args, settings, controls=None, detector=None):
        events.append(f"listening with {detector}")
        raise asyncio.CancelledError

    monkeypatch.setattr(LocalAssistant, "start", fake_start)
    monkeypatch.setattr(desktop, "_voice_loop", fake_voice_loop)
    settings = Settings(deepgram_api_key="dg", use_firestore=False, brain_impl="app.brain.stub:StubBrain")
    args = parse_args(["--background", "--silent", "--no-offline"])
    with pytest.raises(asyncio.CancelledError):
        asyncio.run(desktop.run(args, settings))
    assert events == ["wake model loaded", "ready", "listening with det"]


def test_wake_word_model_loads_while_the_rest_starts(monkeypatch):
    """Right after login the wake model takes ~15 s: it loads alongside the brain, not after it."""
    import threading

    from app.config import Settings
    from app.desktop import __main__ as desktop
    from app.desktop.assistant import LocalAssistant

    loading = threading.Event()
    seen = {}

    def slow_wake(settings):
        loading.set()
        time.sleep(0.3)
        return "det"

    real_load_brain = desktop.load_brain

    def load_brain(settings):
        seen["wake loading while the brain was built"] = loading.wait(2)
        return real_load_brain(settings)

    async def fake_start(self):
        pass

    async def fake_voice_loop(assistant, args, settings, controls=None, detector=None):
        seen["detector"] = detector
        raise asyncio.CancelledError

    monkeypatch.setattr(desktop, "load_wake_detector", slow_wake)
    monkeypatch.setattr(desktop, "load_brain", load_brain)
    monkeypatch.setattr(LocalAssistant, "start", fake_start)
    monkeypatch.setattr(desktop, "_voice_loop", fake_voice_loop)
    settings = Settings(deepgram_api_key="dg", use_firestore=False, brain_impl="app.brain.stub:StubBrain")
    with pytest.raises(asyncio.CancelledError):
        asyncio.run(desktop.run(parse_args(["--background", "--silent", "--no-offline"]), settings))
    assert seen == {"wake loading while the brain was built": True, "detector": "det"}


def test_a_silent_microphone_restarts_jarvis_instead_of_leaving_it_deaf():
    """After sleep or a headset dropping, PortAudio stops calling back: no frames, ever. Raise, so Jarvis
    mode starts again with the microphone that's there now (it used to wait forever)."""
    import asyncio

    import pytest

    from app.desktop import __main__ as desktop

    class Mic:
        def __init__(self, frames):
            self.queue = asyncio.Queue()
            for f in frames:
                self.queue.put_nowait(f)

    async def go():
        assert await desktop.next_frame(Mic([b"x"]), limit=0.05) == b"x"
        with pytest.raises(desktop.MicStopped):
            await desktop.next_frame(Mic([]), limit=0.05)

    asyncio.run(go())


def test_the_voice_loop_closes_the_mic_when_it_stops(monkeypatch):
    import argparse
    import asyncio

    import pytest

    from app.desktop import __main__ as desktop
    from app.desktop import audio

    closed = []

    class FakeMic:
        def __init__(self, loop, device=None):
            self.queue = asyncio.Queue()

        def start(self):
            pass

        def close(self):
            closed.append(True)

    monkeypatch.setattr(audio, "MicInput", FakeMic)
    monkeypatch.setattr(desktop, "MIC_SILENT_LIMIT", 0.05)
    args = argparse.Namespace(input_device=None, mode="push-none")
    with pytest.raises(desktop.MicStopped):
        asyncio.run(desktop._voice_loop(object(), args, None, detector=object()))
    assert closed == [True]


def test_a_voice_pause_mutes_the_wake_word_then_ends(monkeypatch):
    import asyncio
    import time

    from app.desktop import __main__ as desktop
    from app.desktop import offline
    from app.desktop.assistant import State

    class Assistant:
        state = State.IDLE
        heard = 0

        async def on_wake(self):
            pass

        async def on_audio(self, frame):
            self.heard += 1

    clock = [1000.0]
    monkeypatch.setattr(time, "monotonic", lambda: clock[0])
    monkeypatch.setitem(desktop._paused, "until", 0.0)
    controls, assistant = Controls(), Assistant()
    frame = lambda: asyncio.run(desktop._handle_frame(b"x", assistant, None, controls, None))  # noqa: E731

    offline._pause["minutes"] = 20
    frame()
    assert controls.muted.is_set() and assistant.heard == 0
    clock[0] += 19 * 60
    frame()
    assert assistant.heard == 0
    clock[0] += 2 * 60
    frame()
    assert not controls.muted.is_set() and assistant.heard == 1  # listening again

    offline._pause["minutes"] = 20
    frame()
    controls.toggle_mute()  # Unmute from the tray ends it sooner
    frame()
    assert desktop._paused["until"] == 0.0 and assistant.heard == 2

    offline._pause["minutes"] = 5  # no tray (plain wake mode): still paused, then back
    monkeypatch.setitem(desktop._paused, "until", 0.0)
    asyncio.run(desktop._handle_frame(b"x", assistant, None, None, None))
    assert assistant.heard == 2
    clock[0] += 6 * 60
    asyncio.run(desktop._handle_frame(b"x", assistant, None, None, None))
    assert assistant.heard == 3


def test_the_widget_and_tray_are_told_about_a_pause(monkeypatch):
    import asyncio
    import time

    from app.desktop import __main__ as desktop
    from app.desktop import offline
    from app.desktop.assistant import State

    seen = []

    class Assistant:
        state = State.RESPONDING  # still saying "Okay, I won't listen..."

        def __init__(self):
            self._on_status = lambda kind, text: seen.append((kind, text))

        async def on_audio(self, frame):
            pass

    clock = [500.0]
    monkeypatch.setattr(time, "monotonic", lambda: clock[0])
    monkeypatch.setattr(desktop, "_paused", {"until": 0.0, "shown": False})
    controls, assistant = Controls(), Assistant()

    def frame():
        asyncio.run(desktop._handle_frame(b"x", assistant, None, controls, None))

    offline._pause["minutes"] = 10
    frame()
    assert seen[0][0] == "info" and seen[0][1].startswith("Not listening until ")
    assert ("state", "paused") not in seen  # it says "Ready" when the answer ends: show Paused after that
    assistant.state = State.IDLE
    frame()
    frame()
    assert seen.count(("state", "paused")) == 1
    clock[0] += 11 * 60
    frame()
    assert seen[-1] == ("state", "idle") and not controls.muted.is_set()
