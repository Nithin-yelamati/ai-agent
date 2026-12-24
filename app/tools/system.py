"""System tools (Jai Surya): volume, brightness, lock, sleep, shut down / restart.

Volume uses the keyboard's volume keys (each press moves Windows volume by 2), so it needs
no extra packages. Wi-Fi and Bluetooth use the same radio switches as Windows' quick settings
(Windows.Devices.Radios), so no admin rights are needed.
"""

from __future__ import annotations

import asyncio
import logging

from app.agents.base import Tool, params
from app.tools._shell import NOT_WINDOWS, WINRT_AWAIT, is_windows, powershell, run

log = logging.getLogger(__name__)

VK_VOLUME_MUTE = 0xAD
VK_VOLUME_DOWN = 0xAE
VK_VOLUME_UP = 0xAF
KEYEVENTF_KEYUP = 0x2
VOLUME_STEP = 2  # percent per key press on Windows
SHUTDOWN_DELAY = 15  # seconds, so "cancel the shutdown" still works


def _press(vk: int, times: int) -> None:
    import ctypes

    user32 = ctypes.windll.user32
    for _ in range(times):
        user32.keybd_event(vk, 0, 0, 0)
        user32.keybd_event(vk, 0, KEYEVENTF_KEYUP, 0)


def _clamp(value: float, low: int = 0, high: int = 100) -> int:
    return max(low, min(high, round(value)))


async def _playing_app(change, *args) -> dict | None:
    """While another app plays sound (a video, music), its own volume is changed rather than the laptop's, so
    Jarvis's voice stays as loud (app/desktop/app_volume.py; None when nothing plays or pycaw is missing)."""
    try:
        from app.desktop import app_volume

        return await asyncio.to_thread(getattr(app_volume, change), *args)
    except Exception:
        return None


NO_MEDIA = {"error": "No video or music app is open (a browser, VLC, Media Player, Spotify), so I didn't change "
                    "the laptop's volume."}


def level_changed(what: str, by: int = 0, value: int | None = None) -> None:
    """So "increase it to 80%" right after is about this (app/desktop/plainly.py)."""
    from app.desktop import plainly

    plainly.level_changed(what, by=by, value=value)


async def set_volume(level: int, target: str = "") -> dict:
    if not is_windows():
        return NOT_WINDOWS
    level = _clamp(level)
    if target == "video":  # "the video's volume": only the browser / player, never the laptop
        app = await _playing_app("set_media", level)
        if app:
            level_changed("video volume", value=level)
        return {"volume": app["volume"], "app": ", ".join(app["apps"])} if app else NO_MEDIA
    level_changed("volume", value=level)
    app = await _playing_app("set_playing", level) if target != "laptop" else None
    if app:
        return {"volume": app["volume"], "app": ", ".join(app["apps"])}
    # We can't read the current level without extra packages, so go to 0 and count up.
    await asyncio.to_thread(_press, VK_VOLUME_DOWN, 100 // VOLUME_STEP)
    await asyncio.to_thread(_press, VK_VOLUME_UP, level // VOLUME_STEP)
    return {"volume": level - level % VOLUME_STEP}


async def change_volume(by: int, target: str = "") -> dict:
    if not is_windows():
        return NOT_WINDOWS
    by = _clamp(by, -100, 100)
    if target == "video":
        app = await _playing_app("change_media", by)
        if not app:
            return NO_MEDIA
        level_changed("video volume", by=by)
        if app["at_max"] and by > 0:  # the video is at 100% already: louder can only come from the laptop
            await asyncio.to_thread(_press, VK_VOLUME_UP, max(by // VOLUME_STEP, 1))
            return {"changed_by": by, "volume": 100, "app": ", ".join(app["apps"]), "laptop_up": True}
        return {"changed_by": by, "volume": app["volume"], "app": ", ".join(app["apps"])}
    level_changed("volume", by=by)
    app = await _playing_app("change_playing", by) if target != "laptop" else None
    if app and not app["at_max"]:  # already at 100% and asked for louder: the laptop's volume goes up instead
        return {"changed_by": by, "volume": app["volume"], "app": ", ".join(app["apps"])}
    presses = abs(by) // VOLUME_STEP
    if presses:
        await asyncio.to_thread(_press, VK_VOLUME_UP if by > 0 else VK_VOLUME_DOWN, presses)
    return {"changed_by": presses * VOLUME_STEP * (1 if by > 0 else -1)}


UNMUTE_TO = 30  # "unmute" with the volume at 0 brings back nothing: the volume comes up to this too (24 Dec)


def _speaker_mute(mute: bool | None) -> dict | None:
    """Mute or unmute Windows' speaker for real, reading what it is now; None if it can't be read (no pycaw)."""
    from app.desktop.app_volume import _com

    try:
        utilities = _com()
        device = utilities.GetSpeakers() if utilities is not None else None
        volume = getattr(device, "EndpointVolume", None)
        if volume is None:
            return None
        muted, level = bool(volume.GetMute()), round(volume.GetMasterVolumeLevelScalar() * 100)
        want = (not muted) if mute is None else bool(mute)
        if want != muted:
            volume.SetMute(1 if want else 0, None)
        raised = not want and level <= 5
        if raised:
            volume.SetMasterVolumeLevelScalar(UNMUTE_TO / 100, None)
            level = UNMUTE_TO
        return {"toggled_mute": True, "muted": want, "volume": level, "raised": raised}
    except Exception:
        return None


async def toggle_mute(mute: bool | None = None) -> dict:
    """mute: True mutes, False unmutes, None switches. 24 Dec: "unmute it" pressed the mute key while the sound
    was on, so it muted the laptop, and with the volume at 0 there was nothing to hear anyway."""
    if not is_windows():
        return NOT_WINDOWS
    if (state := await asyncio.to_thread(_speaker_mute, mute)) is not None:
        if state["raised"]:
            level_changed("volume", value=state["volume"])
        return state
    await asyncio.to_thread(_press, VK_VOLUME_MUTE, 1)
    return {"toggled_mute": True}


async def set_brightness(level: int) -> dict:
    if not is_windows():
        return NOT_WINDOWS
    level = _clamp(level)
    script = ("$m = Get-CimInstance -Namespace root/WMI -ClassName WmiMonitorBrightnessMethods "
              "-ErrorAction SilentlyContinue | Select-Object -First 1;"
              "if (-not $m) { 'unsupported'; exit }"
              "Invoke-CimMethod -InputObject $m -MethodName WmiSetBrightness "
              "-Arguments @{Timeout=1; Brightness=[byte]$env:ARG_LEVEL} | Out-Null; 'ok'")
    out = await powershell(script, level=str(level))
    if "ok" not in out.stdout:
        return {"error": "This screen's brightness can't be changed from here (external monitor?)."}
    level_changed("brightness", value=level)
    return {"brightness": level}


async def get_brightness() -> int | None:
    """The laptop screen's brightness now (0-100), or None if it can't be read (external monitor)."""
    script = ("$b = Get-CimInstance -Namespace root/WMI -ClassName WmiMonitorBrightness "
              "-ErrorAction SilentlyContinue | Select-Object -First 1; if ($b) { $b.CurrentBrightness }")
    out = await powershell(script)
    text = out.stdout.strip()
    return int(text) if text.isdigit() else None


async def change_brightness(by: int) -> dict:
    if not is_windows():
        return NOT_WINDOWS
    # read and set in one PowerShell: starting it twice made "reduce the brightness" take 1.2 s (18 Dec log)
    script = ("$b = Get-CimInstance -Namespace root/WMI -ClassName WmiMonitorBrightness "
              "-ErrorAction SilentlyContinue | Select-Object -First 1;"
              "$m = Get-CimInstance -Namespace root/WMI -ClassName WmiMonitorBrightnessMethods "
              "-ErrorAction SilentlyContinue | Select-Object -First 1;"
              "if (-not $b -or -not $m) { 'unsupported'; exit }"
              "$to = [Math]::Max(0, [Math]::Min(100, $b.CurrentBrightness + [int]$env:ARG_BY));"
              "Invoke-CimMethod -InputObject $m -MethodName WmiSetBrightness "
              "-Arguments @{Timeout=1; Brightness=[byte]$to} | Out-Null; $to")
    out = await powershell(script, by=str(_clamp(by, -100, 100)))
    level = out.stdout.strip()
    if not level.isdigit():
        return {"error": "This screen's brightness can't be changed from here (external monitor?)."}
    level_changed("brightness", by=by)
    return {"brightness": int(level)}


def _lock() -> bool:
    import ctypes

    return bool(ctypes.windll.user32.LockWorkStation())  # 0 = Windows said no (e.g. a work policy)


async def lock_screen() -> dict:
    if not is_windows():
        return NOT_WINDOWS
    if not await asyncio.to_thread(_lock):
        return {"error": "Windows didn't let me lock the laptop; press Windows+L instead."}
    return {"locked": True}


def _suspend() -> None:
    import ctypes

    ctypes.windll.powrprof.SetSuspendState(False, True, False)  # sleep, not hibernate


async def sleep_computer() -> dict:
    if not is_windows():
        return NOT_WINDOWS
    # Start sleeping after we've replied, so the answer still gets spoken.
    asyncio.get_running_loop().call_later(3, _suspend)
    return {"sleeping_in_seconds": 3}


async def _shutdown(flag: str, done: str) -> dict:
    if not is_windows():
        return NOT_WINDOWS
    out = await run(["shutdown", flag, "/t", str(SHUTDOWN_DELAY)])
    if out.returncode != 0:
        return {"error": (out.stderr or out.stdout).strip()[:200] or "shutdown failed"}
    return {done: True, "in_seconds": SHUTDOWN_DELAY, "cancel_with": "cancel_shutdown"}


async def shutdown_computer() -> dict:
    return await _shutdown("/s", "shutting_down")


async def restart_computer() -> dict:
    return await _shutdown("/r", "restarting")


async def cancel_shutdown() -> dict:
    if not is_windows():
        return NOT_WINDOWS
    out = await run(["shutdown", "/a"])
    if out.returncode != 0:
        return {"error": "There was no shutdown or restart to cancel."}
    return {"cancelled": True}


RADIOS = WINRT_AWAIT + r"""
[Windows.Devices.Radios.Radio,Windows.System.Devices,ContentType=WindowsRuntime] | Out-Null
Await ([Windows.Devices.Radios.Radio]::RequestAccessAsync()) ([Windows.Devices.Radios.RadioAccessStatus]) | Out-Null
$all = Await ([Windows.Devices.Radios.Radio]::GetRadiosAsync()) `
  ([System.Collections.Generic.IReadOnlyList[Windows.Devices.Radios.Radio]])
$r = $all | Where-Object { "$($_.Kind)" -eq $env:ARG_KIND } | Select-Object -First 1
if (-not $r) { 'missing'; exit }
if ($env:ARG_STATE) {
  $res = Await ($r.SetStateAsync($env:ARG_STATE)) ([Windows.Devices.Radios.RadioAccessStatus])
  "$res"
} else { "$($r.State)" }
"""
WIFI_OFF_DELAY = 8  # seconds: the reply needs the internet before Wi-Fi goes off
_background: set[asyncio.Task] = set()  # asyncio only keeps weak references to tasks: hold them until done


def _keep(coro) -> asyncio.Task:
    """Run `coro` in the background without it being garbage-collected half way; log if it fails."""
    task = asyncio.ensure_future(coro)
    _background.add(task)

    def done(t: asyncio.Task) -> None:
        _background.discard(t)
        if not t.cancelled() and t.exception() is not None:
            log.warning("background switch failed: %s", t.exception())

    task.add_done_callback(done)
    return task


async def _radio(kind: str, state: str = "") -> str:
    out = await powershell(RADIOS, kind=kind, state=state)
    lines = out.stdout.strip().splitlines()
    return lines[-1].strip() if lines else "error"


async def _switch(kind: str, label: str, on: bool) -> dict:
    if not is_windows():
        return NOT_WINDOWS
    result = await _radio(kind, "On" if on else "Off")
    if result == "missing":
        return {"error": f"This laptop has no {label}."}
    if result != "Allowed":
        return {"error": f"Windows didn't let me switch {label} ({result})."}
    return {label: "on" if on else "off"}


async def set_bluetooth(on: bool) -> dict:
    return await _switch("Bluetooth", "Bluetooth", on)


async def set_wifi(on: bool) -> dict:
    if on or not is_windows():
        return await _switch("WiFi", "Wi-Fi", on)
    # Turning Wi-Fi off cuts the assistant off too, so do it after the reply has been spoken.
    asyncio.get_running_loop().call_later(WIFI_OFF_DELAY, lambda: _keep(_switch("WiFi", "Wi-Fi", False)))
    return {"Wi-Fi": f"turning off in {WIFI_OFF_DELAY} seconds"}


async def radio_status() -> dict:
    if not is_windows():
        return NOT_WINDOWS
    wifi, bluetooth = await asyncio.gather(_radio("WiFi"), _radio("Bluetooth"))
    return {"wifi": wifi.lower(), "bluetooth": bluetooth.lower()}


def _power_status() -> tuple[int, int, int, int]:
    """(AC line 0/1/255, battery flag, percent 0-100/255, seconds left or -1) from Windows."""
    import ctypes
    from ctypes import wintypes

    class SystemPowerStatus(ctypes.Structure):
        _fields_ = [("ac", ctypes.c_ubyte), ("flag", ctypes.c_ubyte), ("percent", ctypes.c_ubyte),
                    ("saver", ctypes.c_ubyte), ("seconds", wintypes.DWORD), ("full_seconds", wintypes.DWORD)]

    st = SystemPowerStatus()
    if not ctypes.windll.kernel32.GetSystemPowerStatus(ctypes.byref(st)):
        raise OSError("GetSystemPowerStatus failed")
    seconds = -1 if st.seconds == 0xFFFFFFFF else int(st.seconds)
    return st.ac, st.flag, st.percent, seconds


def describe_power(ac: int, flag: int, percent: int, seconds: int) -> dict:
    if flag == 128 or percent == 255:  # no system battery: a desktop PC
        return {"battery": False, "note": "This computer has no battery; it runs on mains power."}
    out = {"battery": True, "percent": int(percent), "plugged_in": ac == 1, "charging": bool(flag & 8)}
    if ac != 1 and seconds > 0:
        h, m = divmod(seconds // 60, 60)
        out["time_left"] = f"{h} h {m} min" if h else f"{m} min"
    if ac != 1 and percent <= 20:
        out["note"] = "The battery is low: plug in the charger soon."
    return out


async def battery_status() -> dict:
    if not is_windows():
        return NOT_WINDOWS
    try:
        return describe_power(*await asyncio.to_thread(_power_status))
    except OSError:
        return {"error": "Windows didn't say how the battery is."}


def _fixed_drives() -> list[str]:
    """C:\\, D:\\... (internal disks only: no USB sticks, DVDs or network drives)."""
    import ctypes
    import string

    mask = ctypes.windll.kernel32.GetLogicalDrives()
    roots = [f"{letter}:\\" for i, letter in enumerate(string.ascii_uppercase) if mask >> i & 1]
    return [r for r in roots if ctypes.windll.kernel32.GetDriveTypeW(r) == 3]  # DRIVE_FIXED


def _gb(n: int) -> float:
    return round(n / 1024 ** 3, 1)


def describe_disk(root: str, total: int, free: int) -> dict:
    out = {"drive": root.rstrip("\\"), "free_gb": _gb(free), "total_gb": _gb(total),
           "free_percent": round(100 * free / total) if total else 0}
    if total and free / total < 0.1:
        out["note"] = "Less than 10% free: Windows slows down and updates can fail. Clearing Downloads helps."
    return out


async def disk_space() -> dict:
    if not is_windows():
        return NOT_WINDOWS
    import shutil

    def read() -> list[dict]:
        drives = []
        for root in _fixed_drives():
            try:
                usage = shutil.disk_usage(root)
            except OSError:
                continue
            drives.append(describe_disk(root, usage.total, usage.free))
        return drives

    drives = await asyncio.to_thread(read)
    return {"drives": drives} if drives else {"error": "Windows didn't list any drives."}


USAGE = r"""
$cpu = (Get-CimInstance Win32_Processor | Measure-Object -Property LoadPercentage -Average).Average
$os = Get-CimInstance Win32_OperatingSystem
$top = Get-Process | Group-Object ProcessName | ForEach-Object {
  [pscustomobject]@{ name = $_.Name; mb = [math]::Round(($_.Group | Measure-Object WorkingSet64 -Sum).Sum / 1MB) }
} | Sort-Object mb -Descending | Select-Object -First 6
ConvertTo-Json -Compress -Depth 3 @{ cpu = $cpu; free_kb = $os.FreePhysicalMemory;
  total_kb = $os.TotalVisibleMemorySize; top = @($top) }
"""
# Process names -> what people call them
_FRIENDLY = {"msedge": "Edge", "chrome": "Chrome", "brave": "Brave", "firefox": "Firefox", "code": "VS Code",
             "msedgewebview2": "apps' web views", "explorer": "File Explorer", "pythonw": "Jarvis (Python)",
             "python": "Python", "whatsapp": "WhatsApp", "teams": "Teams", "ms-teams": "Teams",
             "memory compression": "Windows memory compression", "msmpeng": "Windows Defender"}


def describe_usage(data: dict) -> dict:
    total, free = float(data.get("total_kb") or 0), float(data.get("free_kb") or 0)
    used = round(100 * (1 - free / total)) if total else None
    top = [{"app": _FRIENDLY.get(str(p.get("name", "")).lower(), p.get("name")), "memory_mb": int(p.get("mb") or 0)}
           for p in data.get("top") or []]
    out = {"cpu_percent": int(data.get("cpu") or 0), "memory_used_percent": used, "biggest_apps": top}
    hints = []
    if out["cpu_percent"] >= 85:
        hints.append("the processor is almost fully busy")
    if used is not None and used >= 85:
        hints.append("memory is nearly full; closing a big app or browser tabs helps")
    if hints:
        out["note"] = "; ".join(hints).capitalize() + "."
    return out


async def system_usage() -> dict:
    if not is_windows():
        return NOT_WINDOWS
    import json

    out = await powershell(USAGE, timeout=20)
    try:
        return describe_usage(json.loads(out.stdout))
    except (ValueError, TypeError):
        return {"error": "Windows didn't say how busy the laptop is."}


TARGET = {"type": "string", "enum": ["", "video", "laptop"],
          "description": "video = only the video / music app; laptop = the whole laptop; empty = usual"}


def get_tools() -> list[Tool]:
    percent = {"type": "integer", "description": "0 to 100"}
    return [
        Tool("system_usage", "How busy the laptop is: processor and memory use, and the apps using the most memory "
             "('why is my laptop slow?', 'what's using my RAM?'). Read-only: it never closes anything.",
             params(), system_usage, timeout=30),
        Tool("disk_space", "Free space on each of the laptop's drives ('how much space is left?', 'is my C drive "
             "full?').", params(), disk_space),
        Tool("battery_status", "How much battery is left, whether it's charging, and about how long it lasts "
             "('how much charge do I have?').", params(), battery_status),
        Tool("set_volume", "Set the volume to a level from 0 to 100, e.g. 'volume 30'. target=video when the owner "
             "says video / YouTube / song / music / the player (only that app's volume); target=laptop for the "
             "laptop / system volume; leave it empty otherwise.",
             params(["level"], level=percent, target=TARGET), set_volume),
        Tool("change_volume",
             "Turn the volume up or down by an amount: positive is louder, negative is quieter. "
             "Use about 20 for a plain 'louder' / 'quieter', about 10 for 'a little' (కొంచెం, thoda, zara) and "
             "about 40 for 'a lot' (బాగా, చాలా, bahut). target=video when the owner says video / YouTube / song / "
             "music (only that app); target=laptop for the laptop / system volume.",
             params(["by"], by={"type": "integer", "description": "-100 to 100"}, target=TARGET), change_volume),
        Tool("toggle_mute", "Mute or unmute the laptop's speakers. mute=true mutes, mute=false unmutes ('unmute', "
             "'sound on'; it also turns the volume up if it is at 0); leave it out to switch.",
             params(mute={"type": "boolean"}), toggle_mute),
        Tool("set_brightness", "Set the laptop screen brightness from 0 to 100.",
             params(["level"], level=percent), set_brightness),
        Tool("change_brightness",
             "Make the screen brighter or dimmer by an amount: positive is brighter, negative is dimmer. "
             "Use about 20 for a plain 'brighter' / 'dimmer', about 10 for 'a little' (కొంచెం, thoda, zara) and "
             "about 40 for 'a lot' (బాగా, చాలా, bahut).",
             params(["by"], by={"type": "integer", "description": "-100 to 100"}), change_brightness),
        Tool("lock_screen", "Lock the laptop (shows the sign-in screen). Nothing is closed.",
             params(), lock_screen),
        Tool("sleep_computer", "Put the laptop to sleep a few seconds from now.", params(), sleep_computer,
             confirm="Put the laptop to sleep?"),
        Tool("shutdown_computer",
             f"Shut down the laptop in {SHUTDOWN_DELAY} seconds (cancel_shutdown stops it). Unsaved work is lost.",
             params(), shutdown_computer, confirm="Shut down the laptop? Unsaved work will be lost."),
        Tool("restart_computer",
             f"Restart the laptop in {SHUTDOWN_DELAY} seconds (cancel_shutdown stops it). Unsaved work is lost.",
             params(), restart_computer, confirm="Restart the laptop? Unsaved work will be lost."),
        Tool("cancel_shutdown", "Cancel a shutdown or restart that hasn't happened yet.",
             params(), cancel_shutdown),
        Tool("set_wifi",
             "Turn Wi-Fi on or off. Off disconnects the internet, so the assistant stops working "
             "online until Wi-Fi is back on.",
             params(["on"], on={"type": "boolean"}), set_wifi,
             confirm="Change Wi-Fi (on = {on})? Turning it off also disconnects me from the internet."),
        Tool("set_bluetooth", "Turn Bluetooth on or off.", params(["on"], on={"type": "boolean"}),
             set_bluetooth),
        Tool("radio_status", "Is Wi-Fi on? Is Bluetooth on?", params(), radio_status),
    ]
