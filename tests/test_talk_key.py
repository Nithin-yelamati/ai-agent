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
