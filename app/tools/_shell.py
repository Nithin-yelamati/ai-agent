"""Small OS helpers shared by the laptop tools (Jai Surya).

Windows first: the owner's laptop runs Windows. On other systems the tools return a clear
error instead of crashing, and importing this module never needs Windows-only packages.
"""

from __future__ import annotations

import asyncio
import json
import os
import re
import subprocess
import sys
import threading
import uuid
from pathlib import Path

NOT_WINDOWS = {"error": "This only works on Windows for now."}
_NO_WINDOW = getattr(subprocess, "CREATE_NO_WINDOW", 0)  # don't flash a console window


def is_windows() -> bool:
    return sys.platform == "win32"


async def run(args: list[str], *, env: dict[str, str] | None = None,
              timeout: float = 15) -> subprocess.CompletedProcess:
    """Run a command in a thread (never blocks the event loop) and capture its output."""
    full_env = {**os.environ, **env} if env else None
    return await asyncio.to_thread(
        subprocess.run, args, capture_output=True, text=True, encoding="utf-8", errors="replace",
        timeout=timeout, env=full_env, creationflags=_NO_WINDOW,
    )


async def powershell(script: str, timeout: float = 15, **args: str) -> subprocess.CompletedProcess:
    """Run a PowerShell script. Values are passed as $env:ARG_<NAME>, never pasted into the
    script, so a name like "x'; Remove-Item ..." can't inject commands."""
    env = {f"ARG_{k.upper()}": str(v) for k, v in args.items()}
    script = "[Console]::OutputEncoding = [Text.Encoding]::UTF8;" + script  # Telugu/Hindi output
    return await run(["powershell", "-NoProfile", "-NonInteractive", "-Command", script],
                     env=env, timeout=timeout)


# Awaiting Windows Runtime (WinRT) calls from Windows PowerShell 5.1: prepend to a script, then
# `Await $operation ([ResultType])`. Used for OCR and the Wi-Fi / Bluetooth radios.
WINRT_AWAIT = (
    "Add-Type -AssemblyName System.Runtime.WindowsRuntime;"
    "$asTask = ([System.WindowsRuntimeSystemExtensions].GetMethods() | Where-Object { $_.Name -eq 'AsTask' "
    "-and $_.GetParameters().Count -eq 1 -and $_.GetParameters()[0].ParameterType.Name -eq 'IAsyncOperation`1' })[0];"
    "function Await($op, [Type]$type) { $t = $asTask.MakeGenericMethod($type).Invoke($null, @($op)); "
    "$t.Wait(-1) | Out-Null; $t.Result };"
)


def session_locked() -> bool:
    """True while Windows shows the lock screen (or the secure desktop). False if unknown / not Windows.
    The input desktop can't be switched to while locked, so SwitchDesktop on it fails."""
    if not is_windows():
        return False
    import ctypes

    user32 = ctypes.windll.user32
    desktop = user32.OpenInputDesktop(0, False, 0x0100)  # DESKTOP_SWITCHDESKTOP
    if not desktop:
        return True  # the input desktop is Winlogon's: locked, or a UAC prompt
    try:
        return not user32.SwitchDesktop(desktop)
    finally:
        user32.CloseDesktop(desktop)


def foreground_exe() -> str:
    """Executable name of the window in front, e.g. 'WhatsApp.exe' ('' if unknown)."""
    import ctypes
    from ctypes import wintypes

    user32, kernel32 = ctypes.windll.user32, ctypes.windll.kernel32
    pid = wintypes.DWORD()
    user32.GetWindowThreadProcessId(user32.GetForegroundWindow(), ctypes.byref(pid))
    handle = kernel32.OpenProcess(0x1000, False, pid.value)  # PROCESS_QUERY_LIMITED_INFORMATION
    if not handle:
        return ""
    try:
        buf = ctypes.create_unicode_buffer(1024)
        size = wintypes.DWORD(len(buf))
        if not kernel32.QueryFullProcessImageNameW(handle, 0, buf, ctypes.byref(size)):
            return ""
        return os.path.basename(buf.value)
    finally:
        kernel32.CloseHandle(handle)


def _window_exe(window: int) -> str:
    import ctypes
    from ctypes import wintypes

    user32, kernel32 = ctypes.windll.user32, ctypes.windll.kernel32
    pid = wintypes.DWORD()
    user32.GetWindowThreadProcessId(window, ctypes.byref(pid))
    handle = kernel32.OpenProcess(0x1000, False, pid.value)
    if not handle:
        return ""
    try:
        buf = ctypes.create_unicode_buffer(1024)
        size = wintypes.DWORD(len(buf))
        return os.path.basename(buf.value) if kernel32.QueryFullProcessImageNameW(
            handle, 0, buf, ctypes.byref(size)) else ""
    finally:
        kernel32.CloseHandle(handle)


SW_RESTORE = 9
VK_MENU = 0x12
KEYEVENTF_KEYUP = 0x2


def bring_to_front(process: str = "", title: str = "") -> str:
    """Bring an open window to the front: its program ('whatsapp' matches WhatsApp.Root.exe) or words of its
    title. Asked from a background program, Windows often only flashes the taskbar button (18 Dec: WhatsApp
    never came up, so nothing was typed); restoring it and tapping Alt first lets Windows hand it the front.
    Returns the window's title, or '' if there's no such window or it didn't come up."""
    found = find_window(process, title)
    return _bring_up(*found) if found else ""


def find_window(process: str = "", title: str = "") -> tuple[int, str] | None:
    """The first visible main window of `process` (part of its exe name) or with `title` in its title."""
    if sys.platform != "win32" or not (process or title):
        return None
    import ctypes
    from ctypes import wintypes

    user32 = ctypes.windll.user32
    process, title = process.lower(), title.lower()
    found: list[tuple[int, str]] = []

    @ctypes.WINFUNCTYPE(wintypes.BOOL, wintypes.HWND, wintypes.LPARAM)
    def each(window, _):
        if not user32.IsWindowVisible(window) or user32.GetWindow(window, 4):  # GW_OWNER: a dialog's owner
            return True
        length = user32.GetWindowTextLengthW(window)
        if not length:
            return True
        buf = ctypes.create_unicode_buffer(length + 1)
        user32.GetWindowTextW(window, buf, length + 1)
        name = buf.value
        if (title and title in name.lower()) or (process and process in _window_exe(window).lower()):
            found.append((window, name))
            return False
        return True

    user32.EnumWindows(each, 0)
    return found[0] if found else None


def _bring_up(window: int, name: str) -> str:
    import ctypes

    user32 = ctypes.windll.user32
    if user32.IsIconic(window):
        user32.ShowWindow(window, SW_RESTORE)
    user32.keybd_event(VK_MENU, 0, 0, 0)  # an Alt tap: Windows then lets this program set the front window
    user32.keybd_event(VK_MENU, 0, KEYEVENTF_KEYUP, 0)
    user32.SetForegroundWindow(window)
    user32.BringWindowToTop(window)
    return name if user32.GetForegroundWindow() == window else ""


def foreground_title() -> str:
    """Title of the window in front, e.g. 'Compose Mail - Gmail - Brave' ('' if unknown)."""
    import ctypes

    user32 = ctypes.windll.user32
    window = user32.GetForegroundWindow()
    buf = ctypes.create_unicode_buffer(512)
    user32.GetWindowTextW(window, buf, len(buf))
    return buf.value


def home() -> Path:
    return Path.home()


# Folder names people say -> folders in the user's profile.
KNOWN_FOLDERS = ("desktop", "documents", "downloads", "pictures", "music", "videos")


# Windows' own ids for the folders an owner can move (this laptop keeps Documents, Pictures, Videos and Downloads on
# D:\). Asking Windows finds them wherever they are; guessing C:\Users\<me>\Pictures saved screenshots elsewhere.
_FOLDER_IDS = {
    "desktop": "{B4BFCC3A-DB2C-424C-B029-7FE99A87C641}", "documents": "{FDD39AD0-238F-46AF-ADB4-6C85480369C7}",
    "downloads": "{374DE290-123F-4565-9164-39C4925E467B}", "pictures": "{33E28130-4E1E-4676-835A-98395C3BC3BB}",
    "music": "{4BD8D571-6D19-48D3-BE97-422220080E43}", "videos": "{18989B1D-99B5-455B-841C-AB7C74E4DDFC}",
}


def _windows_folder(key: str) -> Path | None:
    """Where Windows keeps this folder (SHGetKnownFolderPath), or None."""
    if not is_windows() or key not in _FOLDER_IDS:
        return None
    import ctypes
    import uuid as _uuid
    from ctypes import wintypes

    class GUID(ctypes.Structure):
        _fields_ = [("data", ctypes.c_ubyte * 16)]

    guid = GUID()
    ctypes.memmove(ctypes.byref(guid), _uuid.UUID(_FOLDER_IDS[key]).bytes_le, 16)
    out = ctypes.c_wchar_p()
    try:
        if ctypes.windll.shell32.SHGetKnownFolderPath(ctypes.byref(guid), wintypes.DWORD(0), None,
                                                      ctypes.byref(out)) != 0:
            return None
        path = Path(out.value) if out.value else None
    finally:
        ctypes.windll.ole32.CoTaskMemFree(out)
    return path if path and path.is_dir() else None


def known_folder(name: str) -> Path | None:
    """'downloads', 'my documents', 'Desktop' -> the real folder: where Windows keeps it (even moved to another
    drive), else OneDrive's copy or the one in the home folder."""
    key = name.strip().lower().removeprefix("my ").strip()
    if key not in KNOWN_FOLDERS:
        return None
    if (found := _windows_folder(key)) is not None:
        return found
    for base in (home() / "OneDrive", home()):
        path = base / key.capitalize()
        if path.is_dir():
            return path
    return None


# ---- the assistant's own small files (reminders, notes, Google login) -------------


DRIVE_FIXED = 3  # GetDriveTypeW: a disk in the laptop (not a USB stick, CD or network share)


def fixed_drives() -> list[Path]:
    """C:\\, D:\\... the laptop's own disks."""
    if sys.platform != "win32":
        return [Path("/")]
    import ctypes

    kind = ctypes.windll.kernel32.GetDriveTypeW
    return [Path(d) for d in os.listdrives() if kind(d) == DRIVE_FIXED]


# 'D drive', 'D:', 'డి డ్రైవ్', 'डी ड्राइव' -> D:\
_LETTER_SAID = {"సి": "c", "డి": "d", "ఇ": "e", "ఎఫ్": "f", "జి": "g", "सी": "c", "डी": "d", "ई": "e", "एफ": "f",
                "जी": "g", "see": "c", "dee": "d"}
_DRIVE = re.compile(r"^(?:the |my )?(?:(?P<colon>[a-z]):[\\/]?|(?P<said>[a-z]|\S+)\s*(?:drive|డ్రైవ్|ड्राइव)"
                    r"(?:\s*(?:లో|में|मे))?)$", re.IGNORECASE)


def drive(name: str) -> Path | None:
    m = _DRIVE.match((name or "").strip())
    if not m:
        return None
    letter = m["colon"] or m["said"]
    letter = _LETTER_SAID.get(letter.lower(), letter.lower())
    if len(letter) != 1 or not letter.isalpha():
        return None
    root = Path(f"{letter.upper()}:\\") if sys.platform == "win32" else Path("/")
    return root if root.is_dir() else None


def data_dir() -> Path:
    """Where the laptop tools keep their data: AGENT_DATA_DIR, default ~/.ai-agent."""
    path = Path(os.environ.get("AGENT_DATA_DIR") or home() / ".ai-agent")
    path.mkdir(parents=True, exist_ok=True)
    return path


def new_id() -> str:
    return uuid.uuid4().hex[:6]


class JsonStore:
    """A small JSON file, read and written whole. Writes are atomic, so a crash never leaves
    half a file. Fine for hundreds of items; it is per laptop, not shared. On Windows it is sealed
    (app/tools/sealed.py): only the owner's Windows account can read it."""

    _lock = threading.Lock()

    def __init__(self, name: str, default: dict | None = None) -> None:
        self.name = name
        self.default = default or {}

    @property
    def path(self) -> Path:
        return data_dir() / self.name

    def load(self) -> dict:
        from app.tools import sealed

        try:
            return json.loads(sealed.unseal(self.path.read_text(encoding="utf-8")))
        except ValueError:  # damaged, or sealed by another Windows account (sealed.Unreadable)
            self._keep_broken_copy()
        except OSError:
            pass
        return json.loads(json.dumps(self.default))  # fresh copy

    def _keep_broken_copy(self) -> None:
        """A damaged file would be overwritten by the next save, losing everything in it: keep it
        as <name>.broken-<time> so it can be fixed by hand."""
        import time

        try:
            os.replace(self.path, self.path.with_name(f"{self.path.name}.broken-{int(time.time())}"))
        except OSError:
            pass

    def save(self, data: dict) -> None:
        with self._lock:
            tmp = self.path.with_suffix(".tmp")
            from app.tools import sealed

            tmp.write_text(sealed.seal(json.dumps(data, ensure_ascii=False, indent=1)), encoding="utf-8")
            os.replace(tmp, self.path)
