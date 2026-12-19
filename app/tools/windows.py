# ruff: noqa: E501  (patterns and prompts)
"""Tabs, windows and virtual desktops (Jai Surya). Every action looks at the window in front before and after, and
says so when nothing changed: "done" is only for what really happened (19 Dec: "Okay, I've switched tabs" - no key
had been pressed at all).
"""

from __future__ import annotations

import asyncio
import re
from dataclasses import dataclass

from app.agents.base import Tool, params
from app.tools import _shell
from app.tools._shell import NOT_WINDOWS, is_windows

VK_TAB, VK_SHIFT, VK_CONTROL, VK_LWIN = 0x09, 0x10, 0x11, 0x5B
VK_LEFT, VK_RIGHT = 0x25, 0x27
CHANGE_WITHIN = 1.5  # seconds a window may take to show the change
TABBED = {"explorer.exe", "windowsterminal.exe", "notepad.exe", "code.exe", "cursor.exe"}  # tabs besides the browsers'
DESKTOP = {"Progman", "WorkerW"}  # the window classes of the empty desktop


@dataclass(frozen=True)
class Front:
    hwnd: int
    title: str
    kind: str  # the window's class

    def __bool__(self) -> bool:
        return bool(self.hwnd)


def _front() -> Front:
    import ctypes

    user32 = ctypes.windll.user32
    hwnd = user32.GetForegroundWindow() or 0
    name, title = ctypes.create_unicode_buffer(128), ctypes.create_unicode_buffer(512)
    user32.GetClassNameW(hwnd, name, 128)
    user32.GetWindowTextW(hwnd, title, 512)
    return Front(hwnd, title.value, name.value)


def _others(front: int) -> list[tuple[int, str]]:
    """The other open windows, the most recently used first (the order Alt+Tab shows them in)."""
    import ctypes
    from ctypes import wintypes

    user32, dwm = ctypes.windll.user32, ctypes.windll.dwmapi
    found: list[tuple[int, str]] = []

    @ctypes.WINFUNCTYPE(wintypes.BOOL, wintypes.HWND, wintypes.LPARAM)
    def each(hwnd, _):
        if hwnd == front or not user32.IsWindowVisible(hwnd) or user32.GetWindow(hwnd, 4):  # owned: a dialog
            return True
        if user32.GetWindowLongW(hwnd, -20) & 0x80:  # WS_EX_TOOLWINDOW: never in Alt+Tab (Jarvis's widget)
            return True
        hidden = ctypes.c_int(0)
        dwm.DwmGetWindowAttribute(wintypes.HWND(hwnd), 14, ctypes.byref(hidden), 4)  # cloaked: a sleeping Store app
        length = user32.GetWindowTextLengthW(hwnd)
        if hidden.value or not length:
            return True
        buf = ctypes.create_unicode_buffer(length + 1)
        user32.GetWindowTextW(hwnd, buf, length + 1)
        if buf.value != "Program Manager":
            found.append((hwnd, buf.value))
        return True

    user32.EnumWindows(each, 0)
    return found


def _shape(hwnd: int) -> tuple:
    """(minimised, maximised, left, top, right, bottom)."""
    import ctypes
    from ctypes import wintypes

    user32, box = ctypes.windll.user32, wintypes.RECT()
    user32.GetWindowRect(hwnd, ctypes.byref(box))
    return (bool(user32.IsIconic(hwnd)), bool(user32.IsZoomed(hwnd)), box.left, box.top, box.right, box.bottom)


def _show(hwnd: int, how: int) -> None:
    import ctypes

    ctypes.windll.user32.ShowWindow(hwnd, how)


def _desktops() -> tuple[int, bytes]:
    """(how many virtual desktops, which one is shown), from where Windows keeps them."""
    import winreg

    with winreg.OpenKey(winreg.HKEY_CURRENT_USER,
                        r"Software\Microsoft\Windows\CurrentVersion\Explorer\VirtualDesktops") as key:
        every = winreg.QueryValueEx(key, "VirtualDesktopIDs")[0]
        try:
            now = winreg.QueryValueEx(key, "CurrentVirtualDesktop")[0]
        except OSError:
            now = b""
    return len(every) // 16, bytes(now)


async def _press(*keys: int) -> None:
    from app.tools.keyboard import _send, chord

    await asyncio.to_thread(_send, chord(keys))


async def _until(changed, within: float = CHANGE_WITHIN) -> bool:
    loop = asyncio.get_running_loop()
    end = loop.time() + within
    while True:
        if await asyncio.to_thread(changed):
            return True
        if loop.time() >= end:
            return False
        await asyncio.sleep(0.1)


# ---- tabs ------------------------------------------------------------------------------------------------

_TAB_KEYS = {"next": (VK_CONTROL, VK_TAB), "previous": (VK_CONTROL, VK_SHIFT, VK_TAB), "new": (VK_CONTROL, ord("T")),
             "close": (VK_CONTROL, ord("W")), "reopen": (VK_CONTROL, VK_SHIFT, ord("T"))}
_SAME_TAB = {"next": "Maybe it's the only tab.", "previous": "Maybe it's the only tab.",
             "reopen": "Maybe there's no closed tab to bring back."}


async def _window_with_tabs() -> bool:
    """A window that has tabs is in front (the browser is brought up when the one in front has none)."""
    from app.tools import browser

    if (await asyncio.to_thread(_shell.foreground_exe)).lower() in TABBED:
        return True
    return await browser._bring_browser_to_front(None) is not None


async def tab_control(action: str, number: int = 0) -> dict:
    if not is_windows():
        return NOT_WINDOWS
    if action == "go_to" and not 1 <= int(number or 0) <= 8:
        return {"error": "Which tab? I can go to tabs 1 to 8."}
    if action != "go_to" and action not in _TAB_KEYS:
        return {"error": f"I can do: {', '.join([*_TAB_KEYS, 'go_to'])}."}
    if not await _window_with_tabs():
        return {"error": "There's no window with tabs open."}
    before = await asyncio.to_thread(_front)
    await _press(*(_TAB_KEYS[action] if action != "go_to" else (VK_CONTROL, ord(str(int(number))))))
    if not await _until(lambda: _front() != before):
        why = _SAME_TAB.get(action) or (f"Maybe tab {number} is the one in front already, or there aren't that many."
                                        if action == "go_to" else "")
        return {"error": f"I pressed the keys, but the tab didn't change. {why}".strip()}
    now = await asyncio.to_thread(_front)
    return {"tab": action, "now_showing": now.title[:80], **({"number": int(number)} if action == "go_to" else {})}


def _matches(title: str, name: str) -> bool:
    plain = re.sub(r"[^\w]+", "", name.lower())
    return bool(plain) and plain in re.sub(r"[^\w]+", "", title.lower())


async def switch_tab_to(name: str) -> dict:
    """The browser tab with `name` in its title; if there's none, the app or window with that name."""
    if not is_windows():
        return NOT_WINDOWS
    from app.tools import apps, browser, uia

    name = (name or "").strip()
    if not name:
        return {"error": "Switch to which tab? Say a word from its name."}
    if await browser._bring_browser_to_front(None) is not None:
        before = await asyncio.to_thread(_front)
        got = await uia.window_elements()
        tabs = [e for e in got[1] if e.type == "TabItem"] if not isinstance(got, dict) else []
        hit = next((t for t in tabs if _matches(t.name, name)), None)
        if hit is not None:
            if _matches(before.title, name):
                return {"switched_to": before.title[:80], "already": True}
            await uia.press(hit)
            if await _until(lambda: _matches(_front().title, name) or _front() != before):
                return {"switched_to": (await asyncio.to_thread(_front)).title[:80]}
            return {"error": f"I found the {name} tab, but it didn't come to the front."}
    out = await apps.switch_to_app(name)
    return out if "switched_to" in out else {"error": f"There's no tab or window called {name}."}


# The biggest part of the window that can scroll, moved one page; prints where it was and where it is now (percent).
_SCROLL = """
$SP = [System.Windows.Automation.ScrollPattern]::Pattern
$can = New-Object System.Windows.Automation.PropertyCondition($A::IsScrollPatternAvailableProperty, $true)
$best = $null; $size = 0
foreach ($e in @($root) + @($root.FindAll([System.Windows.Automation.TreeScope]::Descendants, $can))) {
  try { $s = $e.GetCurrentPattern($SP); $r = $e.Current.BoundingRectangle
        if ($s.Current.VerticallyScrollable -and $r.Width * $r.Height -gt $size) { $best = $s; $size = $r.Width * $r.Height } } catch { } }
if (-not $best) { 'NOTHING'; exit }
$was = [Math]::Round($best.Current.VerticalScrollPercent, 1)
$best.ScrollVertical([System.Windows.Automation.ScrollAmount]::"Large$($env:ARG_WAY)")
Start-Sleep -Milliseconds 150
"$was $([Math]::Round($best.Current.VerticalScrollPercent, 1))"
"""


WHEEL_NOTCHES, WHEEL_SETTLE = 5, 0.5


def _wheel(box: tuple[int, int, int, int], across: float, notches: int) -> None:
    """Turn the mouse wheel over the window, then put the pointer back."""
    import ctypes
    import time
    from ctypes import wintypes

    user32, was = ctypes.windll.user32, wintypes.POINT()
    user32.GetCursorPos(ctypes.byref(was))
    left, top, right, bottom = box
    user32.SetCursorPos(int(left + across * (right - left)), int(top + 0.5 * (bottom - top)))
    for _ in range(abs(notches)):
        user32.mouse_event(0x0800, 0, 0, 120 if notches > 0 else -120, 0)
        time.sleep(0.03)
    time.sleep(0.1)
    user32.SetCursorPos(was.x, was.y)


_pointer: dict = {"at": None}  # where wheel_here() put the pointer


def wheel_here(box: tuple[int, int, int, int], notches: int) -> bool:
    """Turn the wheel over the page. The pointer is put there once; False when it was taken out of the window since."""
    import ctypes
    from ctypes import wintypes

    user32, at = ctypes.windll.user32, wintypes.POINT()
    user32.GetCursorPos(ctypes.byref(at))
    left, top, right, bottom = box
    inside = left < at.x < right and top + 0.2 * (bottom - top) < at.y < bottom  # below the tabs and the address bar
    if not inside:
        if _pointer["at"] == box:
            _pointer["at"] = None
            return False
        user32.SetCursorPos((left + right) // 2, int(top + 0.6 * (bottom - top)))
    _pointer["at"] = box
    user32.mouse_event(0x0800, 0, 0, 120 * notches, 0)
    return True


def _picture(box: tuple[int, int, int, int], across: float) -> bytes:
    """A small grey picture of the part that should move, to see if it did."""
    from PIL import ImageGrab

    left, top, right, bottom = box
    middle, half = left + across * (right - left), 0.25 * (right - left)
    area = (int(middle - half), int(top + 0.2 * (bottom - top)), int(middle + half), int(top + 0.8 * (bottom - top)))
    return ImageGrab.grab(bbox=area, all_screens=True).convert("L").resize((64, 64)).tobytes()


def _moved(before: bytes, after: bytes) -> bool:
    return sum(abs(a - b) for a, b in zip(before, after, strict=False)) > 2 * max(len(before), 1) / 2


async def _scroll_by_wheel(direction: str) -> dict:
    from app.tools import screen

    front = await asyncio.to_thread(_front)
    if not front or front.kind in DESKTOP:
        return {"error": "There's nothing to scroll in this window."}
    across = 0.65 if "whatsapp" in front.title.lower() else 0.5  # WhatsApp: the chat, not the list on the left
    try:
        box = await asyncio.to_thread(screen._window_box)
        before = await asyncio.to_thread(_picture, box, across)
        await asyncio.to_thread(_wheel, box, across, WHEEL_NOTCHES if direction == "up" else -WHEEL_NOTCHES)
        await asyncio.sleep(WHEEL_SETTLE)
        after = await asyncio.to_thread(_picture, box, across)
    except (LookupError, OSError, ImportError) as exc:
        return {"error": f"I couldn't scroll this window ({exc})."}
    if not _moved(before, after):
        return {"error": "It's at the top already." if direction == "up" else "It's at the bottom already."}
    return {"scrolled": direction}


async def scroll_window(direction: str = "down") -> dict:
    """Scroll the window in front by a page (File Explorer, Settings, any app; a browser has browser_control)."""
    if not is_windows():
        return NOT_WINDOWS
    from app.tools import uia

    try:
        out = await _shell.powershell(uia._HEAD + _SCROLL, timeout=15,
                                      way="Decrement" if direction == "up" else "Increment")
    except TimeoutError:
        return {"error": "The window took too long to answer."}
    said = (out.stdout.strip().splitlines() or [""])[-1].replace(",", ".").split()
    if len(said) != 2:  # WhatsApp and other web-made apps don't tell Windows what can scroll: the mouse wheel does it
        return await _scroll_by_wheel(direction)
    was, now = float(said[0]), float(said[1])
    if was == now:
        return {"error": "It's at the top already." if direction == "up" else "It's at the bottom already."}
    return {"scrolled": direction, "percent": now}


# ---- windows ----------------------------------------------------------------------------------------------

WINDOW_ACTIONS = ("switch", "minimize", "maximize", "restore", "snap_left", "snap_right", "show_desktop", "task_view",
                  "new_desktop", "next_desktop", "previous_desktop")


async def window_control(action: str) -> dict:
    if not is_windows():
        return NOT_WINDOWS
    if action not in WINDOW_ACTIONS:
        return {"error": f"I can do: {', '.join(WINDOW_ACTIONS)}."}
    front = await asyncio.to_thread(_front)
    if action == "switch":
        others = await asyncio.to_thread(_others, front.hwnd)
        if not others:
            return {"error": "There's no other window open."}
        hwnd, title = others[0]
        await asyncio.to_thread(_shell._bring_up, hwnd, title)
        if await _until(lambda: _front().hwnd == hwnd):
            return {"window": action, "now_showing": title[:80]}
        return {"error": f"Windows didn't let me bring up {title[:40]}."}
    if action == "show_desktop":
        if front.kind in DESKTOP:
            return {"window": action, "already": True}
        await _press(VK_LWIN, ord("D"))
        if await _until(lambda: _front().kind in DESKTOP or not _front()):
            return {"window": action}
        return {"error": "The windows didn't go away."}
    if action == "task_view":
        await _press(VK_LWIN, VK_TAB)
        if await _until(lambda: _front() != front):
            return {"window": action}
        return {"error": "Task view didn't open."}
    if action.endswith("_desktop"):
        return await _change_desktop(action)
    if not front or front.kind in DESKTOP:
        return {"error": "There's no window in front."}
    before = await asyncio.to_thread(_shape, front.hwnd)
    if action == "minimize":
        await asyncio.to_thread(_show, front.hwnd, 6)
        ok = await _until(lambda: _shape(front.hwnd)[0])
    elif action == "maximize":
        if before[1]:
            return {"window": action, "already": True, "which": front.title[:80]}
        await asyncio.to_thread(_show, front.hwnd, 3)
        ok = await _until(lambda: _shape(front.hwnd)[1])
    elif action == "restore":
        await asyncio.to_thread(_show, front.hwnd, 9)
        ok = await _until(lambda: _shape(front.hwnd) != before)
    else:
        await _press(VK_LWIN, VK_LEFT if action == "snap_left" else VK_RIGHT)
        ok = await _until(lambda: _shape(front.hwnd) != before)
    if not ok:
        return {"error": f"The window didn't change ({front.title[:40]})."}
    return {"window": action, "which": front.title[:80]}


async def _change_desktop(action: str) -> dict:
    try:
        before = await asyncio.to_thread(_desktops)
    except OSError:
        before = None
    arrow = {"next_desktop": VK_RIGHT, "previous_desktop": VK_LEFT}.get(action, ord("D"))
    await _press(VK_LWIN, VK_CONTROL, arrow)
    if before is None:
        return {"error": "I pressed the keys, but Windows didn't tell me whether the desktop changed."}
    if await _until(lambda: _desktops() != before):
        return {"window": action}
    return {"error": {"new_desktop": "A new desktop didn't open.", "next_desktop": "There's no desktop after this one.",
                      "previous_desktop": "There's no desktop before this one."}[action]}


def get_tools() -> list[Tool]:
    return [
        Tool("tab_control",
             "Tabs of the window in front (browser, File Explorer, Terminal): 'switch tab' / 'next tab' is next, 'previous "
             "tab', 'new tab', 'reopen the closed tab', 'tab 3' is go_to with number 3. Says if the tab didn't change.",
             params(["action"], action={"type": "string", "enum": ["next", "previous", "new", "reopen", "go_to"]},
                    number={"type": "integer", "description": "1-8, only for go_to"}), tab_control),
        Tool("close_tab", "Close the tab in front (browser, File Explorer, Terminal): 'close this tab'.", params(),
             close_tab, confirm="Close this tab?"),
        Tool("switch_tab_to",
             "Go to the browser tab with this name in its title ('switch to the Gmail tab', 'switch tab to YouTube'); an "
             "open app with that name if there's no such tab.",
             params(["name"], name={"type": "string", "description": "a word from the tab's title"}), switch_tab_to,
             timeout=40),
        Tool("scroll_window", "Scroll the window in front by a page when it isn't a browser: File Explorer, Settings, a "
             "document. For a web page use browser_control.",
             params(direction={"type": "string", "enum": ["down", "up"]}), scroll_window),
        Tool("window_control",
             "The window in front and virtual desktops: switch (like Alt+Tab, 'switch window', 'switch back'), minimize, "
             "maximize, restore, snap_left, snap_right, show_desktop, task_view, new_desktop, next_desktop, "
             "previous_desktop. For a named app use switch_to_app.",
             params(["action"], action={"type": "string", "enum": list(WINDOW_ACTIONS)}), window_control),
    ]


async def close_tab() -> dict:
    return await tab_control("close")
