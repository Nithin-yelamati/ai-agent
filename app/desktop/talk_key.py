"""Keyboard shortcuts from any app (Jai Surya): Ctrl+Alt+J does what "hey Jarvis" does; Ctrl+Alt+S stops everything
(the tray's "Stop everything now": speaking, running work, questions waiting for a yes). STOP_KEY changes or
switches off the second.

For a room too loud for the wake word, or a video saying "Jarvis". TALK_KEY in .env changes it ("ctrl+shift+space",
"f8", ...); TALK_KEY=off switches it off. Windows' RegisterHotKey: works whatever window is in front, and nothing
else on the keyboard is watched.
"""

from __future__ import annotations

import logging
import os
import sys
import threading
from collections.abc import Callable

log = logging.getLogger(__name__)

DEFAULT = "ctrl+alt+j"
MODIFIERS = {"alt": 0x1, "ctrl": 0x2, "control": 0x2, "shift": 0x4, "win": 0x8}
MOD_NOREPEAT = 0x4000  # holding the keys down doesn't repeat
NAMED = {"space": 0x20, "enter": 0x0D, "pause": 0x13, "insert": 0x2D, "home": 0x24, "end": 0x23}
WM_HOTKEY, WM_QUIT = 0x0312, 0x0012


def parse(spec: str) -> tuple[int, int] | None:
    """'ctrl+alt+j' -> (modifiers, virtual key); None if it can't be a shortcut."""
    parts = [p.strip().lower() for p in (spec or "").split("+") if p.strip()]
    if not parts:
        return None
    *mods, key = parts
    if any(m not in MODIFIERS for m in mods):
        return None
    if len(key) == 1 and key.isalnum():
        vk = ord(key.upper())
    elif key in NAMED:
        vk = NAMED[key]
    elif key.startswith("f") and key[1:].isdigit() and 1 <= int(key[1:]) <= 24:
        vk = 0x70 + int(key[1:]) - 1
    else:
        return None
    if not mods and not key.startswith("f"):  # a bare letter would steal it from typing
        return None
    mask = 0
    for m in mods:
        mask |= MODIFIERS[m]
    return mask | MOD_NOREPEAT, vk


STOP_DEFAULT = "ctrl+alt+s"  # "Stop everything now" from any window (STOP_KEY in .env; off = none)


def setting(name: str = "TALK_KEY", default: str = DEFAULT) -> str | None:
    spec = os.environ.get(name, default).strip()
    return None if spec.lower() in ("off", "0", "false", "no", "") else spec


def stop_setting() -> str | None:
    return setting("STOP_KEY", STOP_DEFAULT)


class TalkKey:
    """Calls `pressed` (from its own thread) each time the shortcut is pressed, until stop()."""

    def __init__(self, spec: str, pressed: Callable[[], None], hotkey_id: int = 1) -> None:
        self.spec, self.pressed, self.hotkey_id = spec, pressed, hotkey_id
        self._thread: threading.Thread | None = None
        self._thread_id = 0
        self.registered = threading.Event()
        self.failed = threading.Event()

    def start(self) -> TalkKey:
        keys = parse(self.spec)
        if sys.platform != "win32" or keys is None:
            if keys is None:
                log.warning("talk key %r isn't a shortcut I can use (e.g. ctrl+alt+j, f8)", self.spec)
            self.failed.set()
            return self
        self._thread = threading.Thread(target=self._run, args=keys, name="talk-key", daemon=True)
        self._thread.start()
        return self

    def _run(self, modifiers: int, vk: int) -> None:
        import ctypes
        from ctypes import wintypes

        user32, kernel32 = ctypes.windll.user32, ctypes.windll.kernel32
        self._thread_id = kernel32.GetCurrentThreadId()
        if not user32.RegisterHotKey(None, self.hotkey_id, modifiers, vk):
            log.warning("shortcut %s is taken by another program; choose another in .env (TALK_KEY / STOP_KEY)",
                        self.spec)
            self.failed.set()
            return
        log.info("shortcut: %s", self.spec)
        self.registered.set()
        msg = wintypes.MSG()
        try:
            while user32.GetMessageW(ctypes.byref(msg), None, 0, 0) > 0:
                if msg.message == WM_HOTKEY:
                    try:
                        self.pressed()
                    except Exception:
                        log.exception("talk key action failed")
        finally:
            user32.UnregisterHotKey(None, self.hotkey_id)

    def stop(self) -> None:
        if self._thread is not None and self._thread_id:
            import ctypes

            ctypes.windll.user32.PostThreadMessageW(self._thread_id, WM_QUIT, 0, 0)
            self._thread.join(timeout=2)
