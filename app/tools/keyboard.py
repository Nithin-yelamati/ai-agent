"""Keyboard tools (Jai Surya): type text into whatever app is in front, press safe shortcuts
(copy, paste, undo, save, next field...), and read or set the clipboard.

Uses Windows SendInput with Unicode key events, so Telugu, Hindi and emoji type correctly
in any app, with no extra packages.
"""

from __future__ import annotations

import asyncio

from app.agents.base import Tool, params
from app.tools import _shell
from app.tools._shell import NOT_WINDOWS, is_windows, powershell

MAX_CHARS = 2000
MAX_CLIPBOARD = 20000  # set by copy_to_clipboard
MAX_READ = 4000  # returned by read_clipboard
VK_RETURN = 0x0D
VK_SHIFT = 0x10
VK_TAB = 0x09
VK_BACK = 0x08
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
    # moving between the boxes of a form in any app or page
    "next_field": (VK_TAB,), "previous_field": (VK_SHIFT, VK_TAB),
}
GET_CLIPBOARD = "Get-Clipboard -Raw"
SET_CLIPBOARD = "Set-Clipboard -Value $env:ARG_TEXT"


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


# Command windows: there Shift+Enter is Enter, so a typed line break would run a command unasked.
TERMINALS = {"cmd.exe", "powershell.exe", "pwsh.exe", "windowsterminal.exe", "wt.exe", "conhost.exe",
             "openconsole.exe", "bash.exe", "wsl.exe", "mintty.exe", "putty.exe", "alacritty.exe",
             "wezterm-gui.exe", "git-bash.exe", "ubuntu.exe", "kitty.exe"}


def _in_terminal() -> bool:
    try:
        return _shell.foreground_exe().lower() in TERMINALS
    except (AttributeError, OSError):  # not Windows, or no window in front
        return False


def _done(out: dict) -> dict:
    if title := _window():
        out["window"] = title
    return out


# What Jarvis typed and nobody sent yet, in the window it went to: "remove that" takes back exactly this.
_typed: dict = {"hwnd": 0, "text": ""}


def _hwnd() -> int:
    from app.tools import windows

    try:
        return windows._front().hwnd
    except (AttributeError, OSError):  # not Windows
        return 0


def unsent(hwnd: int) -> str:
    return _typed["text"] if hwnd and _typed["hwnd"] == hwnd else ""


def forget_typed() -> None:
    _typed.update(hwnd=0, text="")


async def clear_typed_text() -> dict:
    """Take back what was typed and not sent. In WhatsApp the whole message box; elsewhere only what Jarvis typed:
    selecting all would wipe the owner's document."""
    if not is_windows():
        return NOT_WINDOWS
    hwnd = await asyncio.to_thread(_hwnd)
    text = unsent(hwnd)
    if "whatsapp" in (await asyncio.to_thread(_shell.foreground_exe)).lower():
        events = chord(SHORTCUTS["select_all"]) + chord((VK_BACK,))
    elif text:
        events = chord((VK_BACK,)) * len(text)
    else:
        return {"error": "Nothing I typed is waiting in this window, so I removed nothing."}
    await asyncio.to_thread(_send, events)
    forget_typed()
    return _done({"removed": "what was typed", **({} if text else {"emptied": True})})


async def type_text(text: str) -> dict:
    if not is_windows():
        return NOT_WINDOWS
    if not text:
        return {"error": "Nothing to type."}
    if len(text) > MAX_CHARS:
        return {"error": f"That's too long to type at once (max {MAX_CHARS} characters)."}
    await asyncio.sleep(0.3)  # let the target window settle after a switch_to_app
    if ("\n" in text or "\r" in text) and _in_terminal():
        return {"error": "The window in front is a command line, where a new line runs a command. I typed "
                         "nothing. I can type one line without pressing Enter, if the owner wants that."}
    hwnd = await asyncio.to_thread(_hwnd)
    await asyncio.to_thread(_send, key_events(text))
    _typed.update(hwnd=hwnd, text=unsent(hwnd) + text)
    return _done({"typed_characters": len(text)})


async def press_shortcut(shortcut: str) -> dict:
    if not is_windows():
        return NOT_WINDOWS
    name = (shortcut or "").strip().lower().replace(" ", "_").replace("-", "_")
    if name not in SHORTCUTS:
        return {"error": f"I can't press {shortcut!r}.", "can_press": list(SHORTCUTS)}
    await asyncio.sleep(0.2)  # let the target window settle after a switch_to_app
    if name == "paste" and _in_terminal():  # each pasted line would run as a command
        copied = await powershell(GET_CLIPBOARD)
        if copied.returncode != 0 or "\n" in (copied.stdout or "").strip("\r\n"):
            return {"error": "The window in front is a command line and what's copied has several lines; pasting "
                             "would run each one. I didn't paste. The owner can paste it themselves."}
    await asyncio.to_thread(_send, chord(SHORTCUTS[name]))
    return _done({"pressed": name})


async def read_clipboard() -> dict:
    if not is_windows():
        return NOT_WINDOWS
    out = await powershell(GET_CLIPBOARD)
    if out.returncode != 0:
        return {"error": "Windows didn't let me read the clipboard."}
    text = (out.stdout or "").rstrip("\r\n")
    if not text.strip():
        return {"text": "", "note": "Nothing is copied (or it's a picture, not text)."}
    return {"text": text[:MAX_READ], "truncated": len(text) > MAX_READ}


async def copy_to_clipboard(text: str) -> dict:
    if not is_windows():
        return NOT_WINDOWS
    if not text:
        return {"error": "Nothing to copy."}
    if len(text) > MAX_CLIPBOARD:
        return {"error": f"That's too long to copy (max {MAX_CLIPBOARD} characters)."}
    out = await powershell(SET_CLIPBOARD, text=text)
    if out.returncode != 0:
        return {"error": "Windows didn't let me use the clipboard."}
    return {"copied_characters": len(text), "note": "Paste it with press_shortcut paste."}


def get_tools() -> list[Tool]:
    return [
        Tool("type_text",
             "Type text into the app that is in front, as if typed on the keyboard (any language). "
             "It never presses Enter to send or submit; new lines become line breaks.",
             params(["text"], text={"type": "string", "description": "exactly what to type"}),
             type_text),
        Tool("clear_typed_text",
             "Remove what was typed in the app in front and not sent yet ('delete the message', 'remove what you "
             "typed', 'clear the box'). A message already sent can't be removed.", params(), clear_typed_text),
        Tool("press_shortcut",
             "Press a common shortcut in the app in front: copy, paste, cut, undo, redo, select_all, save, "
             "find, escape, or next_field / previous_field (Tab / Shift+Tab, to move between form boxes).",
             params(["shortcut"], shortcut={"type": "string", "enum": list(SHORTCUTS)}), press_shortcut),
        Tool("read_clipboard",
             "Read the text the owner copied ('what did I copy?', 'summarise what I copied', or to move it on).",
             params(), read_clipboard),
        Tool("copy_to_clipboard",
             "Put text on the clipboard, e.g. an answer to paste somewhere else ('copy that answer').",
             params(["text"], text={"type": "string"}), copy_to_clipboard),
    ]
