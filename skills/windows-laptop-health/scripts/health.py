#!/usr/bin/env python3
# ruff: noqa: E501  (PowerShell and help text)
"""windows-laptop-health: why is this Windows laptop slow? One short report, most likely cause first.

    python health.py                 # the report, in plain English
    python health.py --json          # the same, for an agent to read
    python health.py --quick         # skip the folder sizes (a few seconds faster)

It only looks: memory, processor, disk space, the biggest folders, startup apps, battery health, days since the last
restart, power plan, virus protection and the kind of disk. Nothing is changed, closed or deleted, and no admin rights
are needed. Each finding comes with a safe next step the agent can offer.

Python 3.9+, standard library only (plus Windows' own PowerShell).
"""

from __future__ import annotations

import argparse
import json
import os
import platform
import re
import subprocess
import sys
import time
from datetime import datetime
from pathlib import Path

GB = 1024 ** 3
FOLDER_SECONDS = 12.0  # time for measuring folder sizes

# One PowerShell call, read-only, no admin rights: everything comes back as JSON.
PROBE = r"""
$ErrorActionPreference = 'SilentlyContinue'
$os = Get-CimInstance Win32_OperatingSystem
$cpu = Get-CimInstance Win32_Processor | Select-Object -First 1
$procs = Get-CimInstance Win32_PerfFormattedData_PerfProc_Process |
  Where-Object { $_.Name -notin '_Total','Idle' } |
  ForEach-Object { @{ name = ($_.Name -replace '#\d+$',''); cpu = [int]$_.PercentProcessorTime; mb = [int]($_.WorkingSetPrivate / 1MB) } }
$disks = Get-CimInstance Win32_LogicalDisk -Filter 'DriveType=3' | ForEach-Object { @{ drive = $_.DeviceID; size = [double]$_.Size; free = [double]$_.FreeSpace } }
$phys = Get-PhysicalDisk | ForEach-Object { @{ name = $_.FriendlyName; media = "$($_.MediaType)"; health = "$($_.HealthStatus)" } }
$bat = Get-CimInstance Win32_Battery | Select-Object -First 1
$design = (Get-CimInstance -Namespace root/wmi -ClassName BatteryStaticData | Select-Object -First 1).DesignedCapacity
$full = (Get-CimInstance -Namespace root/wmi -ClassName BatteryFullChargedCapacity | Select-Object -First 1).FullChargedCapacity
if (-not $design -and $bat) {  # without admin rights WMI often won't say; Windows' battery report will
  $t = Join-Path $env:TEMP "health-battery-$PID.xml"
  powercfg /batteryreport /xml /output $t | Out-Null
  if (Test-Path $t) { [xml]$x = Get-Content $t; $b = @($x.BatteryReport.Batteries.Battery)[0]; $design = $b.DesignCapacity; $full = $b.FullChargeCapacity; Remove-Item $t }
}
$sh = New-Object -ComObject Shell.Application
$places = @{ Downloads = $sh.Namespace('shell:Downloads').Self.Path; Documents = [Environment]::GetFolderPath('MyDocuments')
  Desktop = [Environment]::GetFolderPath('Desktop'); Videos = [Environment]::GetFolderPath('MyVideos')
  Pictures = [Environment]::GetFolderPath('MyPictures'); Music = [Environment]::GetFolderPath('MyMusic') }
$startup = Get-CimInstance Win32_StartupCommand | ForEach-Object { $_.Name }
$mp = Get-MpComputerStatus
$scheme = "$(powercfg /getactivescheme)"
$plan = $scheme -replace '^.*\((.*)\).*$','$1'
$plan_id = ([regex]'[0-9a-fA-F]{8}-[0-9a-fA-F-]{27}').Match($scheme).Value
$bin = 0; try { $bin = ($sh.Namespace(10).Items() | Measure-Object -Property Size -Sum).Sum } catch {}
@{
  computer = $env:COMPUTERNAME
  ram_total = [double]$os.TotalVisibleMemorySize * 1KB; ram_free = [double]$os.FreePhysicalMemory * 1KB
  booted = $os.LastBootUpTime.ToString('o'); cpu_load = [int]$cpu.LoadPercentage; cpu_name = "$($cpu.Name)".Trim()
  procs = @($procs); disks = @($disks); physical = @($phys); startup = @($startup)
  battery = if ($bat) { @{ percent = [int]$bat.EstimatedChargeRemaining; plugged = ($bat.BatteryStatus -eq 2); design = [double]$design; full = [double]$full } } else { $null }
  defender = if ($mp) { @{ on = [bool]$mp.RealTimeProtectionEnabled; days_old = [int]$mp.AntivirusSignatureAge } } else { $null }
  power_plan = "$plan".Trim(); power_plan_id = "$plan_id".ToLower(); recycle_bin = [double]$bin; places = $places
} | ConvertTo-Json -Depth 4 -Compress
"""

# If the full check takes too long (a busy or very slow laptop), this smaller one still answers.
BASIC_PROBE = r"""
$ErrorActionPreference = 'SilentlyContinue'
$os = Get-CimInstance Win32_OperatingSystem
$cpu = Get-CimInstance Win32_Processor | Select-Object -First 1
$disks = Get-CimInstance Win32_LogicalDisk -Filter 'DriveType=3' | ForEach-Object { @{ drive = $_.DeviceID; size = [double]$_.Size; free = [double]$_.FreeSpace } }
@{
  computer = $env:COMPUTERNAME
  ram_total = [double]$os.TotalVisibleMemorySize * 1KB; ram_free = [double]$os.FreePhysicalMemory * 1KB
  booted = $os.LastBootUpTime.ToString('o'); cpu_load = [int]$cpu.LoadPercentage; disks = @($disks)
} | ConvertTo-Json -Depth 3 -Compress
"""
POWER_SAVER = "a1841308-3334-4e3d-b9f9-be8fb5c5f2c7"  # the same on every Windows, whatever its language
SKIPPED_WHEN_BASIC = "the programs using memory, battery, startup apps, power plan and virus protection"

# How a running program is called in the report.
NAMES = {"chrome": "Chrome", "msedge": "Edge", "brave": "Brave", "firefox": "Firefox", "code": "VS Code", "teams": "Teams",
         "ms-teams": "Teams", "whatsapp": "WhatsApp", "discord": "Discord", "spotify": "Spotify", "explorer": "File Explorer",
         "msmpeng": "Windows Defender (virus scan)", "searchindexer": "Windows Search", "onedrive": "OneDrive",
         "python": "Python", "pythonw": "Python", "java": "Java", "node": "Node.js", "docker desktop": "Docker",
         "vmmem": "WSL / Docker (Linux)", "steam": "Steam", "zoom": "Zoom", "slack": "Slack", "outlook": "Outlook",
         "winword": "Word", "excel": "Excel", "powerpnt": "PowerPoint", "acrobat": "Acrobat", "idea64": "IntelliJ",
         "pycharm64": "PyCharm", "studio64": "Android Studio", "obs64": "OBS"}
SYSTEM = {"system", "registry", "memory compression", "smss", "csrss", "wininit", "services", "lsass", "svchost", "dwm",
          "fontdrvhost", "sihost", "ctfmon", "audiodg", "wmiprvse", "conhost", "powershell", "runtimebroker", "secure system"}


def run_probe(timeout: float = 60, script: str | None = None) -> dict:
    """What Windows says, as a dict. If the full check takes too long, a smaller one answers instead
    (marked "basic": True). Raises RuntimeError when PowerShell can't answer at all."""
    if os.name != "nt":
        raise RuntimeError("This skill is for Windows laptops.")
    if script is None:
        try:
            return run_probe(timeout, PROBE)
        except RuntimeError as exc:
            if "TimeoutExpired" not in str(exc):
                raise
            return dict(run_probe(30, BASIC_PROBE), basic=True)
    try:
        out = subprocess.run(["powershell", "-NoProfile", "-NonInteractive", "-ExecutionPolicy", "Bypass", "-Command", script],
                             capture_output=True, text=True, timeout=timeout, encoding="utf-8", errors="replace",
                             creationflags=getattr(subprocess, "CREATE_NO_WINDOW", 0))
    except (OSError, subprocess.TimeoutExpired) as exc:
        raise RuntimeError(f"PowerShell didn't answer ({type(exc).__name__}).") from None
    text = out.stdout.strip()
    try:
        return json.loads(text[text.index("{"):])
    except ValueError:
        raise RuntimeError("PowerShell's answer couldn't be read: " + (out.stderr or text)[:200].strip()) from None


def folder_size(path: Path, deadline: float) -> tuple[int, bool]:
    """(bytes, finished in time), without following links."""
    total, stack = 0, [str(path)]
    while stack:
        if time.monotonic() > deadline:
            return total, False
        try:
            with os.scandir(stack.pop()) as entries:
                for e in entries:
                    try:
                        if e.is_dir(follow_symlinks=False):
                            stack.append(e.path)
                        elif e.is_file(follow_symlinks=False):
                            total += e.stat(follow_symlinks=False).st_size
                    except OSError:
                        continue
        except OSError:
            continue
    return total, True


def big_folders(seconds: float = FOLDER_SECONDS, where: dict | None = None) -> list[dict]:
    """The usual places that fill a disk, biggest first. `where`: where Windows keeps each one (often moved to D:)."""
    home = Path.home()
    places = {name: Path((where or {}).get(name) or home / name)
              for name in ("Downloads", "Videos", "Pictures", "Documents", "Desktop", "Music")}
    places["Temporary files"] = Path(os.environ.get("TEMP", home / "AppData/Local/Temp"))
    out, end = [], time.monotonic() + seconds
    per = seconds / len(places)
    for name, path in places.items():
        if path.is_dir():
            size, done = folder_size(path, min(end, time.monotonic() + per * 2))
            out.append({"name": name, "path": str(path), "gb": round(size / GB, 1), "complete": done})
    return sorted(out, key=lambda f: -f["gb"])


def _gb(n: float) -> str:
    return f"{n / GB:.1f} GB"


def _program(name: str) -> str:
    key = name.lower().removesuffix(".exe")
    return NAMES.get(key, name[:1].upper() + name[1:])


def programs(procs: list[dict]) -> list[dict]:
    """Running programs, each name once (Chrome's 30 processes are one Chrome), heaviest first."""
    grouped: dict[str, dict] = {}
    for p in procs or []:
        name = re.sub(r"#\d+$", "", str(p.get("name", "")))  # Windows calls the 2nd Chrome "chrome#1"
        key = name.lower()
        if not key or key in SYSTEM:
            continue
        g = grouped.setdefault(key, {"name": _program(name), "mb": 0, "cpu": 0, "count": 0})
        g["mb"] += int(p.get("mb") or 0)
        g["cpu"] += int(p.get("cpu") or 0)
        g["count"] += 1
    return sorted(grouped.values(), key=lambda g: -g["mb"])


def findings(data: dict, folders: list[dict], cores: int | None = None, now: datetime | None = None) -> tuple[list, list]:
    """([{"problem", "why", "do"}], [what is fine]) — problems most likely to slow the laptop first."""
    problems, fine = [], []
    cores = cores or os.cpu_count() or 1
    apps = programs(data.get("procs", []))
    total, free = float(data.get("ram_total") or 0), float(data.get("ram_free") or 0)
    used = 1 - free / total if total else 0
    heavy = ", ".join(f"{a['name']} {a['mb'] / 1024:.1f} GB" for a in apps[:3] if a["mb"] >= 300)
    if used >= 0.85:
        problems.append({"weight": 90, "problem": f"Memory is nearly full: {_gb(total - free)} of {_gb(total)} in use ({used:.0%}).",
                         "why": f"Biggest: {heavy}." if heavy else "Many programs are open.",
                         "do": "Close programs or browser tabs you aren't using; a restart frees memory too."})
    else:
        fine.append(f"memory ({used:.0%} used)")
    cpu = int(data.get("cpu_load") or 0)
    busy = sorted((a for a in apps if a["cpu"] / cores >= 15), key=lambda a: -a["cpu"])
    if cpu >= 80 or busy:
        who = ", ".join(f"{a['name']} ({a['cpu'] / cores:.0f}%)" for a in busy[:3])
        problems.append({"weight": 80 if cpu >= 80 else 50, "problem": f"The processor is busy: {cpu}% right now.",
                         "why": f"Using it most: {who}." if who else "Several programs share it.",
                         "do": "If one program shouldn't be that busy, close it (save your work first). Windows Defender and "
                               "Windows Search are busy for a while after updates; that passes."})
    else:
        fine.append(f"processor ({cpu}%)")
    for d in data.get("disks", []):
        size, left = float(d.get("size") or 0), float(d.get("free") or 0)
        if not size:
            continue
        if left / size < 0.10 or left < 10 * GB:
            system = str(d.get("drive", "")).upper().startswith(os.environ.get("SystemDrive", "C:").upper())
            big = ", ".join(f"{f['name']} {f['gb']:g} GB" for f in folders[:3] if f["gb"] >= 1)
            bin_gb = float(data.get("recycle_bin") or 0) / GB
            extra = f" The Recycle Bin holds {bin_gb:.1f} GB." if bin_gb >= 0.5 else ""
            problems.append({"weight": 85 if system else 40,
                             "problem": f"Drive {d['drive']} is almost full: {_gb(left)} free of {_gb(size)}.",
                             "why": (f"Biggest folders: {big}." if big else "") + extra,
                             "do": "Free some space: empty the Recycle Bin, move videos to another drive, clear old "
                                   "downloads (ask the owner before deleting anything)."})
        else:
            fine.append(f"space on {d['drive']} ({_gb(left)} free)")
    hdd = [p for p in data.get("physical", []) if str(p.get("media")).upper() == "HDD"]
    sick = [p for p in data.get("physical", []) if str(p.get("health")) not in ("Healthy", "", "None", "0")]
    if sick:
        problems.append({"weight": 95, "problem": f"Windows says a disk isn't healthy: {sick[0].get('name')}.",
                         "why": "A failing disk is slow and can lose files.", "do": "Back up important files now."})
    if hdd:
        problems.append({"weight": 30, "problem": "Windows runs from a spinning hard disk, not an SSD.",
                         "why": "Hard disks are many times slower to start programs.", "do": "An SSD upgrade helps most."})
    booted = data.get("booted")
    if booted:
        try:
            days = ((now or datetime.now().astimezone()) - datetime.fromisoformat(str(booted)[:26] + str(booted)[-6:]
                                                                                 if len(str(booted)) > 32 else str(booted))).days
        except ValueError:
            days = 0
        if days >= 7:
            problems.append({"weight": 45, "problem": f"It hasn't restarted for {days} days.",
                             "why": "Programs and updates leave memory in use over time.", "do": "Restart it once."})
        else:
            fine.append(f"restarted {days} day{'s' * (days != 1)} ago")
    start = [s for s in data.get("startup", []) if s]
    if len(start) >= 8:
        problems.append({"weight": 35, "problem": f"{len(start)} programs start with Windows.",
                         "why": "Starting: " + ", ".join(start[:6]) + ("..." if len(start) > 6 else "."),
                         "do": "Turn off the ones you don't need: Task Manager, Startup apps (or Settings, Apps, Startup)."})
    bat = data.get("battery") or {}
    if bat.get("design") and bat.get("full"):
        health = bat["full"] / bat["design"]
        if health < 0.7:
            problems.append({"weight": 25, "problem": f"The battery holds only {health:.0%} of what it did when new.",
                             "why": "Batteries wear out; it runs out sooner.", "do": "Consider a battery replacement."})
        else:
            fine.append(f"battery health ({min(health, 1):.0%})")
    plan = str(data.get("power_plan") or "")
    if "saver" in plan.lower() or str(data.get("power_plan_id") or "").lower() == POWER_SAVER:
        problems.append({"weight": 40, "problem": "The power plan is Power saver.", "why": "It slows the processor on purpose.",
                         "do": "Choose Balanced in Settings, System, Power."})
    defender = data.get("defender")
    if defender and not defender.get("on"):
        problems.append({"weight": 60, "problem": "Windows Defender's real-time protection is off.",
                         "why": "Malware also slows a laptop down.", "do": "Turn it on in Windows Security."})
    elif defender and defender.get("days_old", 0) > 7:
        problems.append({"weight": 20, "problem": f"Virus definitions are {defender['days_old']} days old.",
                         "why": "Windows Update hasn't run lately.", "do": "Run Windows Update."})
    elif defender:
        fine.append("virus protection")
    problems.sort(key=lambda p: -p["weight"])
    return [dict({k: v for k, v in p.items() if k != "weight"}, points=round(p["weight"] / 3)) for p in problems], fine


def score(problems: list) -> tuple[int, str]:
    """A health score out of 100 and a word for it. Each finding takes off points by how much it slows
    the laptop (a full memory or a failing disk about 30, many startup apps about 12)."""
    value = max(0, 100 - sum(p.get("points", 10) for p in problems))
    word = "good" if value >= 90 else "OK" if value >= 75 else "needs some care" if value >= 50 else "struggling"
    return value, word


def report(data: dict, folders: list[dict], problems: list, fine: list, now: datetime | None = None) -> str:
    when = (now or datetime.now()).strftime("%d %b %Y, %H:%M")
    lines = [f"Laptop health: {data.get('computer') or platform.node()}, {when}", ""]
    value, word = score(problems)
    count = f"{len(problems)} thing{'s' * (len(problems) != 1)} to look at" if problems else "nothing to fix"
    short = " from a short check only" if data.get("basic") else ""
    lines += [f"Health score: {value}/100 ({word}){short}, {count}.", ""]
    if problems:
        lines.append("Why it may be slow (most likely first):")
        for n, p in enumerate(problems, 1):
            lines += [f"  {n}. {p['problem']}", *([f"     {p['why']}"] if p.get("why") else []), f"     What to do: {p['do']}"]
    else:
        lines.append("Nothing looks wrong: memory, processor, disk space and the rest are fine.")
    apps = programs(data.get("procs", []))[:5]
    if apps:
        lines += ["", "Using the most memory: " + ", ".join(f"{a['name']} {a['mb'] / 1024:.1f} GB" for a in apps if a["mb"] >= 100)]
    if folders:
        lines.append("Biggest folders: " + ", ".join(f"{f['name']} {f['gb']:g} GB{'+' * (not f['complete'])}" for f in folders[:5]))
    if fine:
        lines += ["", "Fine: " + ", ".join(fine) + "."]
    if data.get("basic"):
        lines += ["", f"Windows was slow to answer, so a shorter check ran: {SKIPPED_WHEN_BASIC} weren't checked. "
                      "Run it again in a few minutes for the full report."]
    lines += ["", "Nothing was changed. Ask before closing programs or deleting files."]
    return "\n".join(lines)


def main(argv: list[str] | None = None) -> int:
    p = argparse.ArgumentParser(description="Why is this Windows laptop slow? A read-only health report.")
    p.add_argument("--json", action="store_true", help="print JSON for an agent")
    p.add_argument("--quick", action="store_true", help="skip measuring folder sizes")
    args = p.parse_args(argv)
    for stream in (sys.stdout, sys.stderr):
        try:
            stream.reconfigure(errors="replace")
        except (AttributeError, ValueError):
            pass
    try:
        data = run_probe()
    except RuntimeError as exc:
        print(f"health: {exc}", file=sys.stderr)
        return 1
    folders = [] if args.quick else big_folders(where=data.get("places"))
    problems, fine = findings(data, folders)
    if args.json:
        value, word = score(problems)
        print(json.dumps({"computer": data.get("computer"), "score": value, "score_word": word, "basic": bool(data.get("basic")),
                          "problems": problems, "fine": fine, "folders": folders,
                          "top_memory": programs(data.get("procs", []))[:8]}, indent=2))
    else:
        print(report(data, folders, problems, fine))
    return 0


if __name__ == "__main__":
    sys.exit(main())
