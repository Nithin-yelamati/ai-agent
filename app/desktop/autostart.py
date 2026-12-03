"""Start Jarvis automatically when you log in to Windows.

    python -m app.desktop.autostart install     # add to Startup and start it now
    python -m app.desktop.autostart uninstall   # remove from Startup (and stop it)
    python -m app.desktop.autostart status

It puts a "Jarvis" shortcut in your Startup folder that runs
    pythonw.exe -m app.desktop --background
inside this project folder (so it finds your .env). pythonw has no console window.
"""

from __future__ import annotations

import os
import subprocess
import sys
from pathlib import Path

SHORTCUT_NAME = "Jarvis.lnk"
PROJECT_DIR = Path(__file__).resolve().parents[2]  # .../ai-agent
ARGS = "-m app.desktop --background"


def startup_dir() -> Path:
    appdata = os.environ.get("APPDATA")
    if not appdata:
        raise RuntimeError("APPDATA is not set: autostart is for Windows")
    return Path(appdata) / "Microsoft" / "Windows" / "Start Menu" / "Programs" / "Startup"


def shortcut_path() -> Path:
    return startup_dir() / SHORTCUT_NAME


def pythonw(python: str | None = None) -> Path:
    """pythonw.exe next to the current python (same venv / install), else python itself."""
    exe = Path(python or sys.executable)
    candidate = exe.with_name("pythonw.exe")
    return candidate if candidate.exists() else exe


def _ps_quote(value: str) -> str:
    return "'" + value.replace("'", "''") + "'"


def shortcut_script(link: Path, target: Path, workdir: Path) -> str:
    """PowerShell that writes the .lnk (WScript.Shell COM, built into Windows)."""
    return (
        f"$s = (New-Object -ComObject WScript.Shell).CreateShortcut({_ps_quote(str(link))}); "
        f"$s.TargetPath = {_ps_quote(str(target))}; $s.Arguments = {_ps_quote(ARGS)}; "
        f"$s.WorkingDirectory = {_ps_quote(str(workdir))}; "
        "$s.Description = 'Jarvis voice assistant'; $s.WindowStyle = 7; $s.Save()"
    )


def _powershell(script: str, run=subprocess.run) -> None:
    run(["powershell", "-NoProfile", "-NonInteractive", "-Command", script], check=True,
        capture_output=True, text=True)


def install(start_now: bool = True, run=subprocess.run, popen=subprocess.Popen) -> Path:
    if not (PROJECT_DIR / ".env").exists():
        print(f"Warning: no .env in {PROJECT_DIR}. Jarvis needs your keys there.")
    link = shortcut_path()
    link.parent.mkdir(parents=True, exist_ok=True)
    target = pythonw()
    _powershell(shortcut_script(link, target, PROJECT_DIR), run=run)
    print(f"Jarvis will start when you log in ({link}).")
    if start_now:
        flags = getattr(subprocess, "DETACHED_PROCESS", 0) | getattr(subprocess, "CREATE_NEW_PROCESS_GROUP", 0)
        popen([str(target), *ARGS.split()], cwd=str(PROJECT_DIR), creationflags=flags, close_fds=True)
        print("Jarvis is starting now: look for the round icon near the clock, then say \"hey Jarvis\".")
    return link


def uninstall() -> bool:
    link = shortcut_path()
    if link.exists():
        link.unlink()
        print("Jarvis will no longer start when you log in.")
        print("If it's running now, right-click its icon near the clock and choose Quit Jarvis.")
        return True
    print("Jarvis wasn't set to start automatically.")
    return False


def status() -> bool:
    on = shortcut_path().exists()
    print("Starts with Windows: " + ("yes" if on else "no"))
    return on


def main(argv: list[str] | None = None) -> int:
    argv = sys.argv[1:] if argv is None else argv
    if sys.platform != "win32":
        print("Autostart is set up for Windows only.")
        return 1
    command = argv[0] if argv else "status"
    if command == "install":
        install(start_now="--no-start" not in argv)
    elif command == "uninstall":
        uninstall()
    elif command == "status":
        status()
    else:
        print(__doc__)
        return 1
    return 0


if __name__ == "__main__":
    sys.exit(main())
