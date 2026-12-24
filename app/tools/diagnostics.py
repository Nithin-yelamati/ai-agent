# ruff: noqa: E501  (PowerShell scripts and tables)
"""Is something wrong with this laptop? (Jai Surya)

    "check my laptop"            every check below, about 6 seconds, the problems said first with what to do, and a
                                 health score out of 100 (each problem -8, each note -3)
    "check the audio"            one part: security, apps, audio, files, devices, command prompt, updates, internet,
                                 speed (apps starting with Windows)
    "scan for viruses"           a Windows Defender quick scan in the background; the result is said when it's done
    "open bluetooth settings"    any page of Windows Settings, Device Manager, Windows Security...

The checks only read, and need no administrator rights. They never run what somebody says: a misheard word must not
change the laptop. What is found is worded, and fixed after a yes, by app/tools/doctor.py.
"""

from __future__ import annotations

import asyncio
import json
import logging
import os
import re
import subprocess
import time
from dataclasses import dataclass, field
from pathlib import Path

from app.agents.base import Tool, params
from app.tools import doctor
from app.tools._shell import NOT_WINDOWS, is_windows, known_folder, powershell
from app.tools.doctor import Problem as P

log = logging.getLogger(__name__)

ANNOUNCE: dict = {"say": None}  # Jarvis mode sets it to the brain's announce(text, language): a finished scan
CRASHES = 3  # an app that crashed this often in a week is a problem
OLD_SCAN_DAYS, OLD_SIGNATURES_DAYS = 14, 3
LOW_SPACE, LOW_SPACE_GB = 0.10, 10
LONG_UPTIME_DAYS = 14
STARTUP_MANY = 8  # apps starting with Windows: from this many the start is slow (as skills/windows-laptop-health)
# One number for the whole laptop, from what was found (only after "check my laptop", every part checked)
SCORE_PROBLEM, SCORE_NOTE = 8, 3  # about what skills/windows-laptop-health gives one finding


@dataclass
class Part:
    name: str
    problems: list[str] = field(default_factory=list)  # something to do
    notes: list[str] = field(default_factory=list)  # good to know
    details: dict = field(default_factory=dict)


async def _ask(script: str, timeout: float = 25) -> dict:
    """What the script's last object says, as a dict ({} if Windows didn't answer)."""
    out = await powershell("$ErrorActionPreference='SilentlyContinue';" + script, timeout=timeout)
    try:
        got = json.loads(out.stdout.strip() or "{}")
    except ValueError:
        log.debug("diagnostics: unreadable answer %r", out.stdout[:200])
        return {}
    return got if isinstance(got, dict) else {}


def _list(value) -> list:
    """PowerShell's JSON gives one item instead of a list of one."""
    return [] if value is None else value if isinstance(value, list) else [value]


def _times(n: int) -> str:
    return "once" if n == 1 else "twice" if n == 2 else f"{n} times"


# ---- the parts -------------------------------------------------------------------------------------------

_SECURITY = """$d = Get-MpComputerStatus;
@{ on = $d.RealTimeProtectionEnabled; mode = "$($d.AMRunningMode)"; signatures = $d.AntivirusSignatureAge;
   scan = [double][Math]::Min($d.QuickScanAge, $d.FullScanAge);
   firewall_off = @(Get-NetFirewallProfile | ? { "$($_.Enabled)" -eq 'False' } | % Name);
   others = @(Get-CimInstance -Namespace root/SecurityCenter2 -ClassName AntiVirusProduct | % displayName);
   found = @(Get-MpThreatDetection | ? { $_.InitialDetectionTime -gt (Get-Date).AddDays(-30) } |
             % { @{ name = (Get-MpThreat -ThreatID $_.ThreatID).ThreatName; fixed = $_.ActionSuccess } })
} | ConvertTo-Json -Depth 4 -Compress"""


async def security() -> Part:
    part = Part("virus protection", details=await _ask(_SECURITY))
    d = part.details
    if not d or d.get("on") is None:
        part.notes.append(P("no_defender"))
        return part
    passive = "passive" in str(d.get("mode")).lower()  # another antivirus does the watching
    if not d["on"] and not passive:
        part.problems.append(P("protection_off"))
    if (d.get("signatures") or 0) > OLD_SIGNATURES_DAYS and not passive:
        part.problems.append(P("signatures", days=d["signatures"]))
    if _list(d.get("firewall_off")):
        part.problems.append(P("firewall"))
    for threat in _list(d.get("found")):
        name = threat.get("name") or "something harmful"
        if threat.get("fixed"):
            part.notes.append(P("threat_fixed", name=name))
        else:
            part.problems.append(P("threat", name=name))
    age = d.get("scan")
    if age is not None and age > OLD_SCAN_DAYS and not passive:
        part.notes.append(P("old_scan", days=round(age)) if age < 3650 else P("never_scanned"))
    return part


_APPS = """$week = (Get-Date).AddDays(-7); $month = (Get-Date).AddDays(-30);
$o = Get-CimInstance Win32_OperatingSystem;
@{ crashes = @(Get-WinEvent -FilterHashtable @{LogName='Application'; ProviderName='Application Error','Application Hang'; StartTime=$week} |
               Group-Object { $_.Properties[0].Value } | Sort-Object Count -Descending | Select-Object -First 6 |
               % { @{ name = $_.Name; times = $_.Count } });
   stuck = @(Get-Process | ? { $_.MainWindowHandle -ne 0 -and -not $_.Responding } | % ProcessName);
   blue = @(Get-WinEvent -FilterHashtable @{LogName='System'; ProviderName='Microsoft-Windows-WER-SystemErrorReporting'; Id=1001; StartTime=$month}).Count;
   sudden = @(Get-WinEvent -FilterHashtable @{LogName='System'; ProviderName='Microsoft-Windows-Kernel-Power'; Id=41; StartTime=$month}).Count;
   memory = [Math]::Round(100 * (1 - $o.FreePhysicalMemory / $o.TotalVisibleMemorySize));
   biggest = @(Get-Process | Group-Object ProcessName | % { @{ name = $_.Name; mb = [Math]::Round(($_.Group | Measure-Object WorkingSet64 -Sum).Sum / 1MB) } } |
               Sort-Object { $_.mb } -Descending | Select-Object -First 3)
} | ConvertTo-Json -Depth 4 -Compress"""
# Windows puts its own Store apps to sleep: they "don't respond" without anything being wrong.
_SLEEPING = {"systemsettings", "applicationframehost", "textinputhost", "shellexperiencehost", "searchhost",
             "startmenuexperiencehost", "lockapp", "calculatorapp", "video.ui", "microsoft.photos", "photos"}


async def apps() -> Part:
    part = Part("apps", details=await _ask(_APPS))
    d = part.details
    for crash in _list(d.get("crashes")):
        if crash["times"] >= CRASHES:
            name = re.sub(r"\.exe$", "", crash["name"], flags=re.I)
            part.problems.append(P("crash", name=name, times=_times(crash["times"]), n=crash["times"]))
    stuck = sorted({n for n in _list(d.get("stuck")) if n.lower() not in _SLEEPING})
    if stuck:
        part.problems.append(P("stuck", names=" and ".join(stuck[:3]), are="is" if len(stuck) == 1 else "are",
                              list=stuck[:3]))
    blue, sudden = d.get("blue") or 0, d.get("sudden") or 0
    if blue:
        part.problems.append(P("blue", times=_times(blue), n=blue))
    elif sudden:
        part.notes.append(P("sudden", times=_times(sudden), n=sudden))
    memory = d.get("memory") or 0
    if memory >= 90:
        top = _list(d.get("biggest"))
        most = f" ({top[0]['name']} uses the most)" if top else ""
        part.problems.append(P("memory", percent=memory, most=most))
    return part


_AUDIO = """@{ stopped = @(Get-Service Audiosrv, AudioEndpointBuilder | ? Status -ne 'Running' | % DisplayName);
   broken = @(Get-PnpDevice -Class AudioEndpoint, MEDIA -PresentOnly | ? { $_.Status -ne 'OK' } | % FriendlyName);
   devices = @(Get-PnpDevice -Class AudioEndpoint -PresentOnly | % FriendlyName)
} | ConvertTo-Json -Depth 3 -Compress"""


def _levels() -> dict:
    """The speaker and microphone Windows uses now: name, volume and whether it's muted."""
    from comtypes import CLSCTX_ALL
    from pycaw.pycaw import IAudioEndpointVolume

    from app.desktop.app_volume import _com

    out: dict = {}
    for key, get in (("speaker", "GetSpeakers"), ("microphone", "GetMicrophone")):
        try:
            device = getattr(_com(), get)()
            if device is None:
                out[key] = None
                continue
            volume = getattr(device, "EndpointVolume", None)
            if volume is None:  # the microphone comes as Windows' bare device
                volume = device.Activate(IAudioEndpointVolume._iid_, CLSCTX_ALL, None).QueryInterface(IAudioEndpointVolume)
            out[key] = {"name": getattr(device, "FriendlyName", "") or "", "muted": bool(volume.GetMute()),
                        "level": round(volume.GetMasterVolumeLevelScalar() * 100)}
        except Exception as exc:  # no such device
            log.debug("diagnostics: %s: %s", key, exc)
            out[key] = None
    return out


async def audio() -> Part:
    from app.desktop.audio import speaker_works
    from app.tools import health

    devices, levels, heard, plays = await asyncio.gather(
        _ask(_AUDIO), asyncio.to_thread(_levels), health._microphone(), asyncio.to_thread(speaker_works),
        return_exceptions=True)
    part = Part("audio", details={**(devices if isinstance(devices, dict) else {}),
                                  **(levels if isinstance(levels, dict) else {})})
    d = part.details
    for name in _list(d.get("stopped")):
        part.problems.append(P("audio_service", name=name))
    for name in _list(d.get("broken")):
        part.problems.append(P("audio_driver", name=name))
    speaker, mic = d.get("speaker"), d.get("microphone")
    if isinstance(levels, dict):
        if speaker is None:
            part.problems.append(P("no_speaker"))
        elif plays is False and not _list(d.get("stopped")):
            part.problems.append(P("speaker_dead"))
        elif speaker["muted"]:
            part.problems.append(P("muted"))
        elif speaker["level"] <= 5:
            part.problems.append(P("quiet", level=speaker["level"]))
        if mic is None:
            part.problems.append(P("no_mic"))
        elif mic["muted"]:
            part.problems.append(P("mic_muted"))
        elif mic["level"] <= 10:
            part.problems.append(P("mic_low", level=mic["level"]))
    if isinstance(heard, tuple) and heard[1] is False:
        part.problems.append(P("mic_silent", why=heard[2]))
    return part


_FILES = """@{ disks = @(Get-PhysicalDisk | % { @{ name = $_.FriendlyName; health = "$($_.HealthStatus)" } });
   drives = @(Get-Volume | ? { $_.DriveLetter -and "$($_.DriveType)" -eq 'Fixed' } |
              % { @{ letter = "$($_.DriveLetter)"; health = "$($_.HealthStatus)"; free = $_.SizeRemaining; size = $_.Size } });
   errors = @(Get-WinEvent -FilterHashtable @{LogName='System'; ProviderName='disk','Ntfs','Microsoft-Windows-Ntfs'; Level=1,2; StartTime=(Get-Date).AddDays(-30)}).Count
} | ConvertTo-Json -Depth 4 -Compress"""
FOLDERS = ("desktop", "documents", "downloads", "pictures", "videos", "music")


def _folder_problems() -> list[str]:
    """The owner's own folders: there, and can be opened?"""
    out = []
    for name in FOLDERS:
        path = known_folder(name)
        if path is None:
            continue
        try:
            with os.scandir(path) as entries:
                next(entries, None)
        except FileNotFoundError:
            out.append(P("folder_missing", name=name.title(), path=path))
        except OSError:
            out.append(P("folder_closed", name=name.title(), path=path))
    return out


async def files_and_drives() -> Part:
    found, folders = await asyncio.gather(_ask(_FILES), asyncio.to_thread(_folder_problems), return_exceptions=True)
    part = Part("files and drives", details=found if isinstance(found, dict) else {})
    d = part.details
    for disk in _list(d.get("disks")):
        if disk["health"] not in ("Healthy", "Unknown", ""):
            part.problems.append(P("disk", name=disk["name"], health=disk["health"]))
    for drive in _list(d.get("drives")):
        if drive["health"] not in ("Healthy", "Unknown", ""):
            part.problems.append(P("drive", letter=drive["letter"]))
        free, size = drive.get("free") or 0, drive.get("size") or 0
        if size and (free / size < LOW_SPACE or free < LOW_SPACE_GB * 1e9) and size > 20e9:
            temp = 0.0
            if drive["letter"].upper() == (os.environ.get("SystemDrive") or "C:")[0].upper():
                temp = round(await asyncio.to_thread(doctor.old_temp) / 1e9, 1)
            part.problems.append(P("full", letter=drive["letter"], gb=f"{free / 1e9:.0f}", temp=temp))
    if (d.get("errors") or 0) >= 3:
        part.problems.append(P("disk_errors", n=d["errors"]))
    if isinstance(folders, list):
        part.problems += folders
    return part


_DEVICES = """@{ broken = @(Get-PnpDevice -PresentOnly | ? { $_.Status -ne 'OK' } | % { @{ name = $_.FriendlyName; kind = $_.Class } })
} | ConvertTo-Json -Depth 3 -Compress"""


async def devices() -> Part:
    part = Part("devices", details=await _ask(_DEVICES))
    for x in _list(part.details.get("broken"))[:4]:
        part.problems.append(P("device", name=x.get("name") or x.get("kind") or "a device"))
    return part


async def command_prompt() -> Part:
    """Command Prompt and PowerShell start and answer, and nothing starts along with them."""
    part = Part("command prompt")

    def run() -> subprocess.CompletedProcess:
        return subprocess.run(["cmd", "/d", "/c", "echo jarvis-ok"], capture_output=True, text=True, timeout=10,  # noqa: S603, S607
                              creationflags=getattr(subprocess, "CREATE_NO_WINDOW", 0))

    try:
        out = await asyncio.to_thread(run)
        if "jarvis-ok" not in out.stdout:
            part.problems.append(P("cmd_silent"))
    except (OSError, subprocess.SubprocessError):
        part.problems.append(P("cmd_dead"))
    part.details = await _ask("""@{ ok = 'yes'; autorun = @('HKCU','HKLM' | % {
        (Get-ItemProperty "${_}:\\Software\\Microsoft\\Command Processor").AutoRun } | ? { $_ }) } | ConvertTo-Json -Compress""")
    if part.details.get("ok") != "yes":
        part.problems.append(P("powershell"))
    if started := _list(part.details.get("autorun")):  # rare, and a place where bad programs hide
        part.notes.append(P("autorun", what=str(started[0])[:60]))
    return part


_UPDATES = """$o = Get-CimInstance Win32_OperatingSystem;
@{ restart = (Test-Path 'HKLM:\\SOFTWARE\\Microsoft\\Windows\\CurrentVersion\\WindowsUpdate\\Auto Update\\RebootRequired');
   days = [Math]::Floor(((Get-Date) - $o.LastBootUpTime).TotalDays) } | ConvertTo-Json -Compress"""


async def updates() -> Part:
    part = Part("updates", details=await _ask(_UPDATES))
    if part.details.get("restart"):
        part.problems.append(P("restart"))
    elif (part.details.get("days") or 0) >= LONG_UPTIME_DAYS:
        part.notes.append(P("uptime", days=part.details["days"]))
    return part


_SPEED = """@{ startup = @(Get-CimInstance Win32_StartupCommand | % Name | Select-Object -Unique) } | ConvertTo-Json -Compress"""


async def speed() -> Part:
    """What makes the start slow: many apps starting with Windows. Read only. (A full memory is the apps part's.)"""
    part = Part("speed", details=await _ask(_SPEED))
    started = [s for s in _list(part.details.get("startup")) if s]
    if len(started) >= STARTUP_MANY:
        part.problems.append(P("startup", n=len(started)))
    return part


def score(parts: list[Part]) -> int:
    """100 = nothing found; each problem costs SCORE_PROBLEM, each note SCORE_NOTE (never below 0)."""
    problems = sum(len(p.problems) for p in parts)
    notes = sum(len(p.notes) for p in parts)
    return max(0, 100 - SCORE_PROBLEM * problems - SCORE_NOTE * notes)


async def internet() -> Part:
    from app.tools import health

    part, got = Part("internet"), await health._internet()
    if got and got[1] is False:
        part.problems.append(P("internet", why=got[2]))
    return part


PARTS = {"security": security, "apps": apps, "audio": audio, "files": files_and_drives, "devices": devices,
         "command prompt": command_prompt, "updates": updates, "internet": internet, "speed": speed}
SAY_AT_MOST = 4


def _say(parts: list[Part], failed: list[str], everything: bool) -> str:
    """The result, in the language of the request (doctor.LANGUAGE), with the fixes offered at the end."""
    t, said = doctor.text, doctor.said
    problems = [p for part in parts for p in part.problems]
    notes = [n for part in parts for n in part.notes]
    fine = [doctor.part_name(part.name) for part in parts if not part.problems]
    if not problems:
        out = ("" if not fine else t("fine", what=", ".join(fine)) if everything
               else t("part_fine", what=doctor.JOIN[doctor.index()].join(fine)))
    else:
        shown = problems[:SAY_AT_MOST]
        out = t("one") + " " if len(problems) == 1 else t("many", n=len(problems)) + " "
        out += " ".join(f"{n}: {said(p)}." if len(problems) > 1 else f"{said(p)}." for n, p in enumerate(shown, 1))
        if len(problems) > len(shown):
            out += " " + t("more", n=len(problems) - len(shown))
        if fine and everything:
            out += " " + t("others_fine", what=", ".join(fine).capitalize() if not doctor.index() else ", ".join(fine),
                           are="is" if len(fine) == 1 else "are")
    if notes:
        out += " " + t("also", what="; ".join(said(n) for n in notes[:2]))
    if failed:
        out += " " + t("unchecked", what=doctor.JOIN[doctor.index()].join(doctor.part_name(f) for f in failed))
    if everything and not failed:
        out += " " + t("score", score=score(parts))
    question = doctor.ask([*problems, *notes])
    return f"{out} {question}".strip()


async def check_laptop(what: str = "all") -> dict:
    if not is_windows():
        return NOT_WINDOWS
    name = (what or "all").strip().lower()
    if name not in PARTS and name != "all":
        return {"error": f"I can check: all, {', '.join(PARTS)}."}
    wanted = list(PARTS) if name == "all" else [name]
    started = time.monotonic()
    got = await asyncio.gather(*(PARTS[w]() for w in wanted), return_exceptions=True)
    parts, failed = [], []
    for w, g in zip(wanted, got, strict=True):
        if isinstance(g, BaseException):
            log.warning("diagnostics: %s failed: %r", w, g)
            failed.append(w)
        else:
            parts.append(g)
    log.info("diagnostics: %s in %.1f s", name, time.monotonic() - started)
    return {"summary": _say(parts, failed, name == "all"), "problems": [p for x in parts for p in x.problems],
            "notes": [n for x in parts for n in x.notes], "fine": [x.name for x in parts if not x.problems],
            "ok": not any(x.problems for x in parts),
            **({"score": score(parts)} if name == "all" and not failed else {}),
            "fixes_available": [doctor.FIXES[key].do[0].format(**words) for key, words in doctor.WAITING["fixes"]]}


# ---- the virus scan ---------------------------------------------------------------------------------------

_scan: dict = {"process": None}
SCAN_WITHIN = 3 * 3600


def _scanner() -> Path | None:
    exe = Path(os.environ.get("ProgramFiles", r"C:\Program Files")) / "Windows Defender" / "MpCmdRun.exe"
    return exe if exe.exists() else None


async def scan_for_viruses(folder: str = "") -> dict:
    """Start Windows Defender's scan and come back at once; the result is announced when it's finished."""
    if not is_windows():
        return NOT_WINDOWS
    exe = _scanner()
    if exe is None:
        return {"error": "Windows Defender isn't on this laptop."}
    if _scan["process"] is not None and _scan["process"].poll() is None:
        return {"scanning": True, "already": True, "summary": "The virus scan is still running. I'll tell you when it's done."}
    command = [str(exe), "-Scan", "-ScanType", "1"]
    if folder:
        path = known_folder(folder.strip().lower())
        if path is None or not path.exists():
            return {"error": f"I can scan the whole laptop, or your {', '.join(FOLDERS)} folder."}
        command = [str(exe), "-Scan", "-ScanType", "3", "-File", str(path)]
    process = subprocess.Popen(  # noqa: S603 (Windows' own scanner, fixed arguments)
        command, stdout=subprocess.DEVNULL, stderr=subprocess.DEVNULL, stdin=subprocess.DEVNULL,
        creationflags=getattr(subprocess, "CREATE_NO_WINDOW", 0) | getattr(subprocess, "BELOW_NORMAL_PRIORITY_CLASS", 0))
    _scan["process"] = process
    _scan["task"] = asyncio.ensure_future(_tell_when_done(process, folder))
    where = f"your {folder} folder" if folder else "the laptop"
    return {"scanning": True, "summary": f"Scanning {where} for viruses. It takes a few minutes; I'll tell you when it's done."}


async def _tell_when_done(process, folder: str) -> str:
    started = time.monotonic()
    while process.poll() is None and time.monotonic() - started < SCAN_WITHIN:
        await asyncio.sleep(2)
    code, minutes = process.poll(), max(1, round((time.monotonic() - started) / 60))
    if code == 0:
        text = f"The virus scan is done: nothing found. It took {minutes} minute{'s' * (minutes != 1)}."
    elif code == 2:
        text = "The virus scan found something. Open Windows Security to see it: say 'open virus settings'."
    else:
        text = "The virus scan didn't finish. Open Windows Security and start it there."
    log.info("virus scan%s: code %s, %d min", f" of {folder}" if folder else "", code, minutes)
    if ANNOUNCE["say"] is not None:
        ANNOUNCE["say"](text, "en-IN")
    return text


# ---- Windows Settings --------------------------------------------------------------------------------------

SETTINGS = {  # what's said -> the page ("ms-settings:" is the start page)
    "settings": "ms-settings:", "bluetooth": "ms-settings:bluetooth", "devices": "ms-settings:connecteddevices",
    "wifi": "ms-settings:network-wifi", "network": "ms-settings:network-status", "internet": "ms-settings:network-status",
    "vpn": "ms-settings:network-vpn", "hotspot": "ms-settings:network-mobilehotspot",
    "airplane mode": "ms-settings:network-airplanemode", "display": "ms-settings:display",
    "brightness": "ms-settings:display", "screen": "ms-settings:display", "night light": "ms-settings:nightlight",
    "sound": "ms-settings:sound", "audio": "ms-settings:sound", "volume mixer": "ms-settings:apps-volume",
    "microphone": "ms-settings:privacy-microphone", "camera": "ms-settings:privacy-webcam",
    "location": "ms-settings:privacy-location", "privacy": "ms-settings:privacy", "notifications": "ms-settings:notifications",
    "focus": "ms-settings:quiethours", "power": "ms-settings:powersleep", "battery": "ms-settings:batterysaver",
    "sleep": "ms-settings:powersleep", "storage": "ms-settings:storagesense", "apps": "ms-settings:appsfeatures",
    "default apps": "ms-settings:defaultapps", "startup apps": "ms-settings:startupapps",
    "update": "ms-settings:windowsupdate", "windows update": "ms-settings:windowsupdate",
    "recovery": "ms-settings:recovery", "troubleshoot": "ms-settings:troubleshoot", "activation": "ms-settings:activation",
    "about": "ms-settings:about", "system": "ms-settings:about", "date and time": "ms-settings:dateandtime",
    "language": "ms-settings:regionlanguage", "keyboard": "ms-settings:keyboard", "typing": "ms-settings:typing",
    "mouse": "ms-settings:mousetouchpad", "touchpad": "ms-settings:devices-touchpad", "printers": "ms-settings:printers",
    "usb": "ms-settings:usb", "accounts": "ms-settings:yourinfo", "password": "ms-settings:signinoptions",
    "sign in": "ms-settings:signinoptions", "lock screen": "ms-settings:lockscreen", "background": "ms-settings:personalization-background",
    "wallpaper": "ms-settings:personalization-background", "theme": "ms-settings:themes", "colors": "ms-settings:colors",
    "taskbar": "ms-settings:taskbar", "start menu": "ms-settings:personalization-start", "fonts": "ms-settings:fonts",
    "accessibility": "ms-settings:easeofaccess", "gaming": "ms-settings:gaming-gamebar", "speech": "ms-settings:speech",
    "clipboard": "ms-settings:clipboard", "multitasking": "ms-settings:multitasking", "projecting": "ms-settings:project",
    "virus": "windowsdefender://threat/", "security": "windowsdefender:", "windows security": "windowsdefender:",
    "firewall": "windowsdefender://network/", "device manager": "devmgmt.msc", "control panel": "control.exe",
    "disk cleanup": "cleanmgr.exe", "disk management": "diskmgmt.msc", "services": "services.msc",
    "event viewer": "eventvwr.msc",
}
_ALSO = {"wi-fi": "wifi", "wi fi": "wifi", "blue tooth": "bluetooth", "speaker": "sound", "speakers": "sound", "mic": "microphone",
         "updates": "update", "printer": "printers", "touch pad": "touchpad", "antivirus": "virus", "virus protection": "virus",
         "defender": "security", "windows defender": "security", "volume": "sound", "account": "accounts", "themes": "theme",
         "color": "colors", "date": "date and time", "time": "date and time", "region": "language", "font": "fonts",
         "notification": "notifications", "app": "apps", "startup": "startup apps", "energy": "power", "pc": "about",
         "laptop": "about", "computer": "about", "windows": "settings", "main": "settings", "personalization": "background"}


def settings_page(name: str) -> str | None:
    """The page meant by "the bluetooth settings", "Wi-Fi", "windows update"...; None if there's no such page."""
    said = " ".join(name.lower().split())
    short = " ".join(re.sub(r"\b(?:the|my|settings?|page|menu|options?)\b", " ", said).split())
    for x in (said, short, re.sub(r"^windows ", "", short)):
        x = _ALSO.get(x, x)
        if x in SETTINGS:
            return x
    return "settings" if short in ("", "windows") else None


async def open_settings(page: str = "") -> dict:
    if not is_windows():
        return NOT_WINDOWS
    name = settings_page(page or "")
    if name is None:
        return {"error": f"I don't know a '{page}' settings page. Some I can open: sound, bluetooth, wifi, display, battery, "
                         "storage, apps, update, privacy, virus."}
    try:
        await asyncio.to_thread(os.startfile, SETTINGS[name])
    except OSError as exc:
        return {"error": f"Windows didn't open it ({exc.strerror or exc})."}
    return {"opened": "Settings" if name == "settings" else name if name in _TOOLS else f"{name} settings"}


_TOOLS = {"device manager", "control panel", "disk cleanup", "disk management", "services", "event viewer", "windows security"}


def get_tools() -> list[Tool]:
    return [
        Tool("check_laptop",
             "Diagnose this laptop and say what's wrong and what to do: 'check my laptop', 'run diagnostics', 'any viruses?', "
             "'is my audio / microphone working', 'any problem with my apps / files / folders / drives / command prompt', "
             "'why do I wait so long when Windows starts' (speed: apps starting with Windows). 'all' ends with a health "
             "score. "
             "Read-only: say its summary as it is; it ends with the fixes it offers. For Jarvis's own health use "
             "self_check.",
             params(what={"type": "string", "enum": ["all", *PARTS], "description": "one part, or all (default)"}),
             check_laptop, timeout=60),
        Tool("fix_laptop",
             "Fix what check_laptop found, after the owner's yes ('fix the problems', 'repair it'): unmute, update virus "
             "definitions, close a frozen app, refresh the internet, clear old temporary files, turn the firewall on.",
             params(), doctor.fix_laptop, confirm="Shall I fix what I can on this laptop?", timeout=120),
        Tool("scan_for_viruses",
             "Start a Windows Defender virus scan in the background ('scan for viruses', 'scan my downloads'); Jarvis says "
             "the result when it's finished.",
             params(folder={"type": "string", "enum": list(FOLDERS), "description": "only this folder; leave out for a "
                            "quick scan of the laptop"}), scan_for_viruses),
        Tool("open_settings",
             "Open a page of Windows Settings or a Windows tool so the owner can change it: sound, microphone, bluetooth, "
             "wifi, display, battery, storage, apps, startup apps, update, privacy, camera, keyboard, mouse, printers, vpn, "
             "virus, firewall, device manager, control panel... To change volume, brightness, Wi-Fi or Bluetooth itself, "
             "use those tools.",
             params(page={"type": "string", "description": "e.g. sound, bluetooth; empty for the start page"}), open_settings),
    ]


if __name__ == "__main__":  # python -m app.tools.diagnostics [part]
    import sys

    print(json.dumps(asyncio.run(check_laptop(" ".join(sys.argv[1:]) or "all")), indent=1, ensure_ascii=False))
