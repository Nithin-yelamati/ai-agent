"""The talk key: a shortcut that does what "hey Jarvis" does."""

import sys
import time

import pytest

from app.desktop import talk_key


@pytest.mark.parametrize("spec, expected", [
    ("ctrl+alt+j", (0x2 | 0x1 | talk_key.MOD_NOREPEAT, ord("J"))),
    ("Ctrl + Shift + Space", (0x2 | 0x4 | talk_key.MOD_NOREPEAT, 0x20)),
    ("f8", (talk_key.MOD_NOREPEAT, 0x77)),
    ("win+alt+5", (0x8 | 0x1 | talk_key.MOD_NOREPEAT, ord("5"))),
])
def test_shortcuts_parse(spec, expected):
    assert talk_key.parse(spec) == expected


@pytest.mark.parametrize("spec", ["", "j", "ctrl+", "hyper+j", "ctrl+alt+tab tab", "f99"])
def test_unusable_shortcuts_are_refused(spec):
    assert talk_key.parse(spec) is None  # a bare letter would steal it from typing


def test_setting_and_off(monkeypatch):
    monkeypatch.delenv("TALK_KEY")
    assert talk_key.setting() == "ctrl+alt+j"
    monkeypatch.setenv("TALK_KEY", "off")
    assert talk_key.setting() is None


def test_a_bad_shortcut_fails_quietly():
    k = talk_key.TalkKey("j", lambda: None).start()
    assert k.failed.is_set() and not k.registered.is_set()
    k.stop()


@pytest.mark.skipif(sys.platform != "win32", reason="Windows hotkeys")
def test_real_shortcut_press_reaches_jarvis_and_can_be_registered_again():
    import ctypes

    hits = []
    k = talk_key.TalkKey("ctrl+alt+shift+f24", lambda: hits.append(1)).start()  # a key nothing else uses
    assert k.registered.wait(3)
    # what Windows sends when the shortcut is pressed; no key is really pressed while somebody may be typing
    assert ctypes.windll.user32.PostThreadMessageW(k._thread_id, talk_key.WM_HOTKEY, 1, 0)
    deadline = time.monotonic() + 3
    while not hits and time.monotonic() < deadline:
        time.sleep(0.05)
    k.stop()
    assert hits == [1]
    again = talk_key.TalkKey("ctrl+alt+shift+f24", lambda: None).start()
    assert again.registered.wait(3)
    again.stop()


def test_the_stop_key_setting(monkeypatch):
    monkeypatch.delenv("STOP_KEY", raising=False)
    assert talk_key.stop_setting() == "ctrl+alt+s"
    monkeypatch.setenv("STOP_KEY", "ctrl+shift+f12")
    assert talk_key.stop_setting() == "ctrl+shift+f12"
    monkeypatch.setenv("STOP_KEY", "off")
    assert talk_key.stop_setting() is None


@pytest.mark.skipif(sys.platform != "win32", reason="Windows hotkeys")
def test_the_stop_key_stops_everything_alongside_the_talk_key():
    """Both shortcuts at once (ids 1 and 2), and a press of the second sets the tray's stop."""
    import ctypes
    import threading

    stop_now = threading.Event()
    talk = talk_key.TalkKey("ctrl+alt+shift+f23", lambda: None).start()
    stop = talk_key.TalkKey("ctrl+alt+shift+f24", stop_now.set, hotkey_id=2).start()
    assert talk.registered.wait(3) and stop.registered.wait(3)
    assert ctypes.windll.user32.PostThreadMessageW(stop._thread_id, talk_key.WM_HOTKEY, 2, 0)  # no real key press
    assert stop_now.wait(3)
    talk.stop()
    stop.stop()
