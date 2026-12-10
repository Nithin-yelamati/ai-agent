"""Keyboard tools (Jai Surya): type text into whatever app is in front, and press safe shortcuts
(copy, paste, undo, save...).

Uses Windows SendInput with Unicode key events, so Telugu, Hindi and emoji type correctly
in any app, with no extra packages.
"""

from __future__ import annotations

import asyncio

from app.agents.base import Tool, params
from app.tools import _shell
from app.tools._shell import NOT_WINDOWS, is_windows

MAX_CHARS = 2000
VK_RETURN = 0x0D
VK_SHIFT = 0x10
VK_TAB = 0x09
KEYEVENTF_KEYUP = 0x2
KEYEVENTF_UNICODE = 0x4

KeyEvent = tuple[int, int, int]  # (virtual key, scan code / UTF-16 unit, flags)

VK_CONTROL, VK_ESCAPE = 0x11, 0x1B
# Shortcuts that work the same in almost every app. Deliberately no Enter (it could send a message)
# and no Alt+F4 / Ctrl+W (closing goes through close_app, which asks first).
SHORTCUTS: dict[str, tuple[int, ...]] = {
    "copy": (VK_CONTROL, ord("C")), "paste": (VK_CONTROL, ord("V")), "cut": (VK_CONTROL, ord("X")),
    "undo": (VK_CONTROL, ord("Z")), "redo": (VK_CONTROL, ord("Y")), "select_all": (VK_CONTROL, ord("A")),
    "save": (VK_CONTROL, ord("S")), "find": (VK_CONTROL, ord("F")), "escape": (VK_ESCAPE,),
}


def chord(keys: tuple[int, ...]) -> list[KeyEvent]:
    """Keys pressed in order, released in reverse: (vk, scan, flags) events for SendInput."""
    return [(k, 0, 0) for k in keys] + [(k, 0, KEYEVENTF_KEYUP) for k in reversed(keys)]


def key_events(text: str) -> list[KeyEvent]:
    """Text -> key down/up events.

    A new line is Shift+Enter: a line break in chat apps, browsers and editors, but never
    "send" (sending a message needs the user's yes, so typing must not do it by accident).
    """
    events: list[KeyEvent] = []
    for ch in text.replace("\r\n", "\n").replace("\r", "\n"):
        if ch == "\n":
            events += [(VK_SHIFT, 0, 0), (VK_RETURN, 0, 0), (VK_RETURN, 0, KEYEVENTF_KEYUP),
                       (VK_SHIFT, 0, KEYEVENTF_KEYUP)]
            continue
        if ch == "\t":
            events += [(VK_TAB, 0, 0), (VK_TAB, 0, KEYEVENTF_KEYUP)]
            continue
        data = ch.encode("utf-16-le")
        for i in range(0, len(data), 2):  # characters outside the BMP are two UTF-16 units
            unit = int.from_bytes(data[i:i + 2], "little")
            events += [(0, unit, KEYEVENTF_UNICODE), (0, unit, KEYEVENTF_UNICODE | KEYEVENTF_KEYUP)]
    return events


def _send(events: list[KeyEvent]) -> None:
    import ctypes
    from ctypes import wintypes

    ulong_ptr = ctypes.c_size_t

    class KEYBDINPUT(ctypes.Structure):
        _fields_ = [("wVk", wintypes.WORD), ("wScan", wintypes.WORD), ("dwFlags", wintypes.DWORD),
                    ("time", wintypes.DWORD), ("dwExtraInfo", ulong_ptr)]

    class MOUSEINPUT(ctypes.Structure):  # only here so the union has the right size
        _fields_ = [("dx", wintypes.LONG), ("dy", wintypes.LONG), ("mouseData", wintypes.DWORD),
                    ("dwFlags", wintypes.DWORD), ("time", wintypes.DWORD), ("dwExtraInfo", ulong_ptr)]

    class _InputUnion(ctypes.Union):
        _fields_ = [("ki", KEYBDINPUT), ("mi", MOUSEINPUT)]

    class INPUT(ctypes.Structure):
        _fields_ = [("type", wintypes.DWORD), ("u", _InputUnion)]

    input_keyboard = 1
    batch = 200
    for start in range(0, len(events), batch):
        chunk = events[start:start + batch]
        arr = (INPUT * len(chunk))(*[
            INPUT(type=input_keyboard, u=_InputUnion(ki=KEYBDINPUT(wVk=vk, wScan=scan, dwFlags=flags)))
            for vk, scan, flags in chunk
        ])
        sent = ctypes.windll.user32.SendInput(len(chunk), arr, ctypes.sizeof(INPUT))
        if sent != len(chunk):
            raise OSError("Windows blocked the typing (is an admin window in front?)")


def _window() -> str:
    """The window the keys went to, so the reply can say where ('' if Windows won't say)."""
    try:
        return _shell.foreground_title()[:80]
    except (AttributeError, OSError):  # not Windows, or no window in front
        return ""


def _done(out: dict) -> dict:
    if title := _window():
        out["window"] = title
    return out


async def type_text(text: str) -> dict:
    if not is_windows():
        return NOT_WINDOWS
    if not text:
        return {"error": "Nothing to type."}
    if len(text) > MAX_CHARS:
        return {"error": f"That's too long to type at once (max {MAX_CHARS} characters)."}
    await asyncio.sleep(0.3)  # let the target window settle after a switch_to_app
    await asyncio.to_thread(_send, key_events(text))
    return _done({"typed_characters": len(text)})


async def press_shortcut(shortcut: str) -> dict:
    if not is_windows():
        return NOT_WINDOWS
    name = (shortcut or "").strip().lower().replace(" ", "_").replace("-", "_")
    if name not in SHORTCUTS:
        return {"error": f"I can't press {shortcut!r}.", "can_press": list(SHORTCUTS)}
    await asyncio.sleep(0.2)  # let the target window settle after a switch_to_app
    await asyncio.to_thread(_send, chord(SHORTCUTS[name]))
    return _done({"pressed": name})


def get_tools() -> list[Tool]:
    return [
        Tool("type_text",
             "Type text into the app that is in front, as if typed on the keyboard (any language). "
             "It never presses Enter to send or submit; new lines become line breaks.",
             params(["text"], text={"type": "string", "description": "exactly what to type"}),
             type_text),
        Tool("press_shortcut",
             "Press a common shortcut in the app in front: copy, paste, cut, undo, redo, select_all, save, "
             "find or escape (e.g. 'copy this', 'undo that', 'save the file').",
             params(["shortcut"], shortcut={"type": "string", "enum": list(SHORTCUTS)}), press_shortcut),
    ]
