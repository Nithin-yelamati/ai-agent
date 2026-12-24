"""Run the laptop assistant quietly in the background ("Jarvis" mode).

python -m app.desktop --background
  - no console window needed (start it with pythonw.exe), output goes to a log file
  - only one copy runs at a time (a second start exits quietly)
  - a small tray icon near the clock: shows the state, Mute / Unmute, Open log, Quit
  - if the mic or the internet isn't ready yet (right after login), it waits and retries

The tray icon needs `pystray` (requirements-desktop.txt). Without it everything else
still works; you just don't get the icon.
"""

from __future__ import annotations

import logging
import os
import socket
import sys
import threading
from collections.abc import Callable
from logging.handlers import RotatingFileHandler
from pathlib import Path

log = logging.getLogger("app.desktop.background")

SINGLE_INSTANCE_PORT = 47613  # any free local port; only used as a "Jarvis is running" lock
RETRY_SECONDS = (5, 15, 30, 60)  # waits between start attempts, then every 60 s


def data_dir() -> Path:
    """Where the log lives: %LOCALAPPDATA%/ai-agent on Windows, ~/.ai-agent elsewhere."""
    base = os.environ.get("LOCALAPPDATA")
    path = Path(base) / "ai-agent" if base else Path.home() / ".ai-agent"
    path.mkdir(parents=True, exist_ok=True)
    return path


def log_path() -> Path:
    return data_dir() / "jarvis.log"


class _LogWriter:
    """File-like object so print() keeps working under pythonw (where stdout is None)."""

    def __init__(self, logger: logging.Logger, level: int) -> None:
        self.logger = logger
        self.level = level
        self._buf = ""

    def write(self, text: str) -> int:
        self._buf += text
        while "\n" in self._buf:
            line, self._buf = self._buf.split("\n", 1)
            if line.strip():
                self.logger.log(self.level, line.rstrip())
        return len(text)

    def flush(self) -> None:
        if self._buf.strip():
            self.logger.log(self.level, self._buf.rstrip())
        self._buf = ""

    def isatty(self) -> bool:
        return False


def setup_logging(path: Path | None = None, verbose: bool = False) -> Path:
    """Send logging, print() and errors to a small rotating log file."""
    path = path or log_path()
    handler = RotatingFileHandler(path, maxBytes=1_000_000, backupCount=2, encoding="utf-8")
    from app.desktop.redact import RedactingFormatter

    handler.setFormatter(RedactingFormatter("%(asctime)s %(levelname)s %(name)s: %(message)s"))  # no secrets
    root = logging.getLogger()
    root.handlers[:] = [handler]
    root.setLevel(logging.DEBUG if verbose else logging.INFO)
    sys.stdout = _LogWriter(logging.getLogger("jarvis"), logging.INFO)
    # stderr is mostly progress bars (model downloads); real errors are logged with tracebacks
    sys.stderr = _LogWriter(logging.getLogger("jarvis"), logging.WARNING)
    return path


class SingleInstance:
    """Holds a local port while Jarvis runs, so a second copy can tell and exit."""

    def __init__(self, port: int = SINGLE_INSTANCE_PORT) -> None:
        self.port = port
        self._sock: socket.socket | None = None

    def acquire(self) -> bool:
        sock = socket.socket(socket.AF_INET, socket.SOCK_STREAM)
        if hasattr(socket, "SO_EXCLUSIVEADDRUSE"):  # Windows: don't let anyone share the port
            sock.setsockopt(socket.SOL_SOCKET, socket.SO_EXCLUSIVEADDRUSE, 1)
        try:
            sock.bind(("127.0.0.1", self.port))
            sock.listen(1)
        except OSError:
            sock.close()
            return False
        self._sock = sock
        return True

    def release(self) -> None:
        if self._sock is not None:
            self._sock.close()
            self._sock = None


def _open_panel() -> None:
    from app.desktop import panel

    if not panel.open_window():
        log.info("the Jarvis window isn't running (PANEL=off, or still starting)")


class Controls:
    """Shared between the tray (its own thread) and the assistant loop."""

    def __init__(self) -> None:
        self.muted = threading.Event()
        self.quit_requested = threading.Event()
        self.repair_sound = threading.Event()  # the tray's "Repair sound" (app/desktop/sound_repair.py)
        self.stop_now = threading.Event()  # the tray's "Stop everything now": speaking, running jobs, questions
        self.on_quit: Callable[[], None] | None = None  # set by the runner: cancels the loop

    def toggle_mute(self) -> bool:
        if self.muted.is_set():
            self.muted.clear()
        else:
            self.muted.set()
        return self.muted.is_set()

    def quit(self) -> None:
        self.quit_requested.set()
        if self.on_quit is not None:
            self.on_quit()


STATE_TEXT = {
    "idle": "Jarvis: say \"hey Jarvis\"",
    "listening": "Jarvis: listening...",
    "responding": "Jarvis: answering...",
    "muted": "Jarvis: muted",
    "starting": "Jarvis: starting...",
    "error": "Jarvis: problem (see log)",
}
STATE_COLOR = {
    "idle": (76, 175, 80), "listening": (33, 150, 243), "responding": (255, 152, 0),
    "muted": (120, 120, 120), "starting": (120, 120, 120), "error": (229, 57, 53),
}


def _icon_image(state: str):
    from PIL import Image, ImageDraw

    img = Image.new("RGBA", (64, 64), (0, 0, 0, 0))
    draw = ImageDraw.Draw(img)
    draw.ellipse((4, 4, 60, 60), fill=STATE_COLOR.get(state, STATE_COLOR["idle"]))
    draw.ellipse((22, 22, 42, 42), fill=(255, 255, 255))
    return img


class Tray:
    """Tray icon near the clock. Does nothing if pystray isn't installed."""

    def __init__(self, controls: Controls, log_file: Path) -> None:
        self.controls = controls
        self.log_file = log_file
        self.state = "starting"
        self._icon = None

    @property
    def available(self) -> bool:
        return self._icon is not None

    def start(self) -> Tray:
        try:
            import pystray
            from PIL import Image  # noqa: F401  (pystray draws the icon with Pillow)
        except Exception as exc:  # optional extra
            log.info("no tray icon (%s); install pystray for one", exc)
            return self

        def mute_text(_item) -> str:
            return "Unmute" if self.controls.muted.is_set() else "Mute (stop listening)"

        def on_mute(icon, _item) -> None:
            muted = self.controls.toggle_mute()
            self.set_state("muted" if muted else "idle")

        menu = pystray.Menu(
            pystray.MenuItem(lambda _i: STATE_TEXT.get(self.state, "Jarvis"), None, enabled=False),
            pystray.MenuItem("Open Jarvis", lambda icon, item: _open_panel()),
            pystray.MenuItem("Stop everything now", lambda icon, item: self.controls.stop_now.set()),
            pystray.MenuItem(mute_text, on_mute),
            pystray.MenuItem("Repair sound", lambda icon, item: self.controls.repair_sound.set()),
            pystray.MenuItem("Open log", lambda icon, item: _open_file(self.log_file)),
            pystray.MenuItem("Quit Jarvis", lambda icon, item: self.controls.quit()),
        )
        self._icon = pystray.Icon("jarvis", _icon_image(self.state), STATE_TEXT[self.state], menu)
        self._icon.run_detached()
        return self

    def set_state(self, state: str) -> None:
        if self.controls.muted.is_set() and state != "error":
            state = "muted"
        if state == self.state:
            return
        self.state = state
        if self._icon is not None:
            try:
                self._icon.icon = _icon_image(state)
                self._icon.title = STATE_TEXT.get(state, "Jarvis")
                self._icon.update_menu()
            except Exception:  # never let the icon break the assistant
                log.debug("tray update failed", exc_info=True)

    def notify(self, message: str) -> None:
        if self._icon is not None:
            try:
                self._icon.notify(message, "Jarvis")
            except Exception:
                log.debug("tray notify failed", exc_info=True)

    def on_status(self, kind: str, text: str) -> None:
        """Assistant status callback: keeps the icon in sync."""
        if kind == "state":
            self.set_state(text)
        elif kind == "error":
            self.set_state("error")

    def stop(self) -> None:
        if self._icon is not None:
            try:
                self._icon.stop()
            except Exception:
                pass
            self._icon = None


def _open_file(path: Path) -> None:
    try:
        if sys.platform == "win32":
            os.startfile(path)  # noqa: S606 - opens the log in Notepad
        else:
            import subprocess

            subprocess.Popen(["xdg-open" if sys.platform != "darwin" else "open", str(path)])
    except Exception:
        log.warning("could not open %s", path, exc_info=True)


def retry_delay(attempt: int) -> int:
    """Seconds to wait before start attempt number `attempt` (1-based)."""
    return RETRY_SECONDS[min(attempt - 1, len(RETRY_SECONDS) - 1)]
