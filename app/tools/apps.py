"""App tools (Jai Surya): open, close and switch between applications on Windows."""

from __future__ import annotations

import asyncio
import json
import os
import re
import shutil
from dataclasses import dataclass
from pathlib import Path

from app.agents.base import Tool, params
from app.tools import _pick
from app.tools._shell import NOT_WINDOWS, bring_to_front, is_windows, powershell, run


@dataclass(frozen=True)
class KnownApp:
    launch: tuple[str, ...]  # tried in order: "x.exe" (installed exe), "x:" (URI), else Start Menu name / PATH
    process: str  # image name used to close it


_VSCODE = KnownApp(("Code.exe", "Visual Studio Code", "code"), "Code.exe")
_CHROME = KnownApp(("chrome.exe", "Google Chrome"), "chrome.exe")
_EDGE = KnownApp(("msedge.exe", "Microsoft Edge"), "msedge.exe")
_EXPLORER = KnownApp(("explorer.exe",), "explorer.exe")
_CMD = KnownApp(("cmd.exe",), "cmd.exe")

# Spoken names -> how to start / stop them. Anything else is looked up by name.
KNOWN_APPS: dict[str, KnownApp] = {
    "vs code": _VSCODE, "vscode": _VSCODE, "visual studio code": _VSCODE, "code": _VSCODE,
    "chrome": _CHROME, "google chrome": _CHROME, "browser": _CHROME,
    "edge": _EDGE, "microsoft edge": _EDGE,
    "brave": KnownApp(("brave.exe", "Brave"), "brave.exe"),
    "firefox": KnownApp(("firefox.exe", "Firefox"), "firefox.exe"),
    "notepad": KnownApp(("notepad.exe",), "notepad.exe"),
    "calculator": KnownApp(("calculator:",), "CalculatorApp.exe"),
    "file explorer": _EXPLORER, "explorer": _EXPLORER, "files": _EXPLORER, "my computer": _EXPLORER,
    "settings": KnownApp(("ms-settings:",), "SystemSettings.exe"),
    "task manager": KnownApp(("Taskmgr.exe",), "Taskmgr.exe"),
    "paint": KnownApp(("mspaint.exe",), "mspaint.exe"),
    "word": KnownApp(("winword.exe", "Word"), "WINWORD.EXE"),
    "excel": KnownApp(("excel.exe", "Excel"), "EXCEL.EXE"),
    "powerpoint": KnownApp(("powerpnt.exe", "PowerPoint"), "POWERPNT.EXE"),
    "outlook": KnownApp(("outlook.exe", "Outlook"), "OUTLOOK.EXE"),
    "terminal": KnownApp(("wt.exe", "Terminal"), "WindowsTerminal.exe"),
    "command prompt": _CMD, "cmd": _CMD,
    "powershell": KnownApp(("powershell.exe",), "powershell.exe"),
    "spotify": KnownApp(("Spotify", "spotify:"), "Spotify.exe"),
    "whatsapp": KnownApp(("WhatsApp", "whatsapp:"), "WhatsApp.exe"),
    "camera": KnownApp(("microsoft.windows.camera:",), "WindowsCamera.exe"),
    "pycharm": KnownApp(("PyCharm", "pycharm64.exe"), "pycharm64.exe"),
}

# Never close these: it would kill the desktop, Windows itself, or the assistant.
PROTECTED = {"explorer.exe", "python.exe", "pythonw.exe", "py.exe", "svchost.exe", "csrss.exe",
             "winlogon.exe", "lsass.exe", "dwm.exe", "services.exe", "smss.exe", "system", "wininit.exe"}

# The app last opened or brought up, so "close it" / "switch to that" knows which one.
_last_app: dict[str, str | None] = {"name": None}
WHICH_APP = {"error": "Which app? Ask the owner."}


def _said_app(name: str) -> str | None:
    """The app the owner means: "it" / "that one" is the last one opened; None if there isn't one."""
    return _last_app["name"] if _pick.is_this_one(name) else name


def normalize(name: str) -> str:
    n = re.sub(r"\s+", " ", name.strip().lower())
    n = re.sub(r"^(the|my) ", "", n)
    n = re.sub(r" (app|application)$", "", n)
    # "Brave browser", "Chrome web browser" -> "brave", "chrome" (but "Tor Browser" stays itself)
    short = re.sub(r" (web )?browser$", "", n)
    return short if short != n and short in KNOWN_APPS else n


# "YouTube in Chrome", "Gmail on Brave browser": a website in a browser, not an app.
_SITE_IN_BROWSER = re.compile(r"^(?P<site>.+?) (?:in|on) (?:the )?(?P<browser>[a-z ]+?)(?: (?:web )?browser)?$", re.I)


# ---- finding an app ----------------------------------------------------------


def _app_paths(exe: str) -> str | None:
    """Look up an installed exe in the registry's App Paths (where chrome.exe, winword.exe... live)."""
    import winreg

    sub = rf"Software\Microsoft\Windows\CurrentVersion\App Paths\{exe}"
    for root in (winreg.HKEY_CURRENT_USER, winreg.HKEY_LOCAL_MACHINE):
        try:
            with winreg.OpenKey(root, sub) as key:
                value, _ = winreg.QueryValueEx(key, "")
                value = value.strip('"')
                if value and Path(value).exists():
                    return value
        except OSError:
            continue
    return None


def _start_menu_dirs() -> list[Path]:
    dirs = []
    for env in ("APPDATA", "PROGRAMDATA"):
        base = os.environ.get(env)
        if base:
            dirs.append(Path(base) / "Microsoft" / "Windows" / "Start Menu" / "Programs")
    return [d for d in dirs if d.is_dir()]


def _start_menu(name: str) -> str | None:
    """Best Start Menu shortcut for a name: exact title first, else the shortest title with all the words."""
    words = normalize(name).split()
    if not words:
        return None
    best: tuple[int, str] | None = None
    for folder in _start_menu_dirs():
        for link in folder.rglob("*"):
            if link.suffix.lower() not in (".lnk", ".url", ".appref-ms"):
                continue
            title = link.stem.lower()
            if "uninstall" in title or not all(w in title for w in words):
                continue
            score = 0 if title == " ".join(words) else len(title)
            if best is None or score < best[0]:
                best = (score, str(link))
    return best[1] if best else None


def _resolve(candidate: str) -> str | None:
    if candidate.endswith(":"):
        return candidate  # URI such as ms-settings: (opens Store apps)
    if candidate.lower().endswith(".exe"):
        return _app_paths(candidate) or shutil.which(candidate)
    return _start_menu(candidate) or shutil.which(candidate)


# An app is asked for by name. Folders or a colon mean a file path or a link (ms-msdt:, search-ms:...): those are
# how a downloaded program or a Windows handler would get started, so only known apps may use links.
_NOT_A_NAME = re.compile(r"[\\/:]|^\.|\.\.")


def find_app(name: str) -> str | None:
    """Spoken name -> something os.startfile can open (exe path, shortcut or URI), or None."""
    key = normalize(name)
    known = KNOWN_APPS.get(key)
    if known is None and _NOT_A_NAME.search(name.strip()):
        return None  # a path ("C:\\...\\Downloads\\setup.exe") or a link ("ms-msdt:"): never run as an app
    candidates = list(known.launch) if known else [name.strip(), f"{key.replace(' ', '')}.exe"]
    for candidate in candidates:
        target = _resolve(candidate)
        if target:
            return target
    return None


def _launch(target: str) -> None:
    os.startfile(target)  # Windows only; same as double-clicking it


def _launch_with(target: str, arguments: str) -> None:
    os.startfile(target, arguments=arguments)


# ---- tools --------------------------------------------------------------------


# Apps people open more of on purpose ("open notepad" = a new page): these always start a new window.
NEW_WINDOW_APPS = {"explorer.exe", "notepad.exe", "cmd.exe", "powershell.exe", "windowsterminal.exe",
                   "mspaint.exe", "calculatorapp.exe"}


async def _already_open(name: str) -> str | None:
    """If this (known) app already has a window, bring it to the front and return its title."""
    known = KNOWN_APPS.get(normalize(name))
    if known is None or known.process.lower() in NEW_WINDOW_APPS or not await _running(known.process):
        return None
    out = await switch_to_app(name)
    return out.get("switched_to")


async def open_app(name: str, new_window: bool = False) -> dict:
    if not is_windows():
        return NOT_WINDOWS
    if not new_window and (title := await _already_open(name)):  # "open Chrome" when it's open: that one
        from app.tools import browser

        if key := browser.browser_key(normalize(name)):
            browser._last_browser["name"] = key
        _last_app["name"] = name
        return {"opened": name, "already_open": True, "window": title}
    target = await asyncio.to_thread(find_app, name)
    if target is None:
        from app.tools import browser

        m = _SITE_IN_BROWSER.match(name.strip())
        if m and browser.browser_key(m["browser"]):  # "YouTube in Chrome": open the site in that browser
            return await browser.open_website(m["site"], browser=m["browser"])
        return {"error": f"I couldn't find an app called {name!r} on this laptop."}
    from app.tools import browser, profiles

    key = browser.browser_key(normalize(name))
    folder = profiles.remembered(key) if key else None
    if folder:  # "open Chrome" after "use my Work profile": that profile again
        await asyncio.to_thread(_launch_with, target, browser.launch_arguments("", folder))
    else:
        await asyncio.to_thread(_launch, target)
    if key:  # "open Brave": websites and videos go there next
        browser._last_browser["name"] = key
    _last_app["name"] = name
    return {"opened": name}


async def list_open_apps() -> dict:
    if not is_windows():
        return NOT_WINDOWS
    script = ("Get-Process | Where-Object { $_.MainWindowTitle } | "
              "Select-Object -First 15 ProcessName, MainWindowTitle | ConvertTo-Json -Compress")
    out = await powershell(script)
    rows = json.loads(out.stdout or "[]")
    rows = [rows] if isinstance(rows, dict) else rows
    return {"apps": [{"app": r["ProcessName"], "window": r["MainWindowTitle"][:80]} for r in rows]}


async def _running(image: str) -> bool:
    out = await run(["tasklist", "/FI", f"IMAGENAME eq {image}", "/FO", "CSV", "/NH"])
    return image.lower() in out.stdout.lower()


async def _process_by_description(key: str) -> str | None:
    """The exe of an open app whose own description is the name said ("Microsoft Teams" -> ms-teams.exe).
    Not window titles: "close report" mustn't close every Word window."""
    script = ("$q = $env:ARG_QUERY.ToLower();"
              "$p = Get-Process | Where-Object { $_.MainWindowTitle -and $_.Description -and "
              "$_.Description.ToLower() -eq $q } | Select-Object -First 1;"
              "if ($p) { $p.ProcessName }")
    out = await powershell(script, query=key)
    found = out.stdout.strip()
    return f"{found}.exe" if found and re.fullmatch(r"[\w.\- ]+", found) else None


# Store apps: the window belongs to ApplicationFrameHost.exe, so taskkill without /F reaches no window and still
# says "SUCCESS" (24 Dec: "Closed Settings" three times, the window stayed). Their window is closed by its title.
FRAMED = {"systemsettings.exe": "Settings", "calculatorapp.exe": "Calculator"}


def _framed_window(title: str) -> int | None:
    """The Store app's window with exactly this title (Windows only)."""
    from app.tools._shell import _window_exe
    from app.tools.windows import _others

    for hwnd, text in _others(0):
        if text.strip() == title and _window_exe(hwnd).lower().endswith("applicationframehost.exe"):
            return hwnd
    return None


def _close_window(hwnd: int) -> None:
    import ctypes

    ctypes.windll.user32.PostMessageW(hwnd, 0x0010, 0, 0)  # WM_CLOSE: like clicking X


async def _close_framed(name: str, title: str) -> dict:
    hwnd = await asyncio.to_thread(_framed_window, title)
    if hwnd is None:
        return {"error": f"{name} isn't open."}
    await asyncio.to_thread(_close_window, hwnd)
    for _ in range(10):  # up to 2 s
        await asyncio.sleep(0.2)
        if await asyncio.to_thread(_framed_window, title) is None:
            return {"closed": name}
    return {"error": f"{name} didn't close."}


async def _close_site_tab(name: str) -> dict | None:
    """'Close YouTube': its browser tab, never the whole browser (26 Dec: it asked "Close Chrome?"). None if
    it isn't a website."""
    from app.tools import browser, windows

    if not browser.known_site(name):
        return None
    found = await windows.switch_tab_to(name)
    if "switched_to" not in found or not await asyncio.to_thread(browser._foreground_browser):
        return None  # no such tab: the usual way (an app by that name, or "isn't running")
    closed = await windows.close_tab()
    return {"closed": f"the {name} tab"} if not closed.get("error") else closed


async def close_app(name: str) -> dict:
    if not is_windows():
        return NOT_WINDOWS
    if (name := _said_app(name)) is None:
        return WHICH_APP
    key = normalize(name)
    known = KNOWN_APPS.get(key)
    image = known.process if known else f"{key.replace(' ', '')}.exe"
    if image.lower() in PROTECTED:
        return {"error": f"I won't close {name}: Windows or the assistant needs it."}
    if known is None and (tab := await _close_site_tab(name)) is not None:
        return tab
    if image.lower() in FRAMED:
        out = await _close_framed(name, FRAMED[image.lower()])
        if "closed" in out and _last_app["name"] == name:
            _last_app["name"] = None
        return out
    if not await _running(image):
        found = None if known else await _process_by_description(key)
        if found is None:
            return {"error": f"{name} isn't running."}
        image = found  # "Microsoft Teams" runs as ms-teams.exe
        if image.lower() in PROTECTED:
            return {"error": f"I won't close {name}: Windows or the assistant needs it."}
    # No /F: asks the app to close like clicking X, so it can offer to save work.
    out = await run(["taskkill", "/IM", image])
    if out.returncode != 0:
        return {"error": f"Couldn't close {name}: {(out.stderr or out.stdout).strip()[:200]}"}
    if _last_app["name"] == name:  # it's gone now: a later "close it" mustn't mean it
        _last_app["name"] = None
    return {"closed": name}


async def switch_to_app(name: str) -> dict:
    if not is_windows():
        return NOT_WINDOWS
    if (name := _said_app(name)) is None:
        return WHICH_APP
    key = normalize(name)
    known = KNOWN_APPS.get(key)
    process = (known.process if known else key.replace(" ", "")).lower().removesuffix(".exe")
    # from this program first: Windows often refuses a hidden PowerShell's AppActivate (the taskbar just flashes)
    title = await asyncio.to_thread(bring_to_front, process, key)
    if title:
        _last_app["name"] = name
        return {"switched_to": title[:80]}
    script = (
        "$q = $env:ARG_QUERY.ToLower(); $p = $env:ARG_PROCESS;"
        "$w = Get-Process | Where-Object { $_.MainWindowTitle -and "
        "($_.ProcessName.ToLower() -eq $p -or $_.MainWindowTitle.ToLower().Contains($q)) } | Select-Object -First 1;"
        "if ($w) { (New-Object -ComObject WScript.Shell).AppActivate($w.Id) | Out-Null; $w.MainWindowTitle }"
    )
    out = await powershell(script, query=key, process=process)
    title = out.stdout.strip()
    if not title:
        return {"error": f"There's no open window for {name}."}
    _last_app["name"] = name
    return {"switched_to": title[:80]}


def get_tools() -> list[Tool]:
    return [
        Tool("open_app",
             "Open (start) an application by name, e.g. 'VS Code', 'Chrome', 'Notepad', 'Spotify', 'Settings'. "
             "If it's already open, its window comes to the front instead of a second copy.",
             params(["name"], name={"type": "string", "description": "app name as the user said it"},
                    new_window={"type": "boolean", "description": "only if the owner asks for a new window"}),
             open_app),
        Tool("close_app",
             "Close a running application by name, e.g. 'Chrome'. The app may ask to save unsaved work.",
             params(["name"], name={"type": "string", "description": "'it' = the app just opened"}),
             close_app,
             confirm="Close {name}? Unsaved work may be lost."),
        Tool("switch_to_app",
             "Bring an already open app or window to the front, e.g. 'Chrome', 'WhatsApp', or a word "
             "from the window title.",
             params(["name"], name={"type": "string"}), switch_to_app),
        Tool("list_open_apps",
             "List the apps that have a window open right now, with their window titles.",
             params(), list_open_apps),
    ]
