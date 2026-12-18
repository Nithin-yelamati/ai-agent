"""Floating desktop widget (Jai Surya): a small always-on-top window that shows what the
assistant heard, what it is doing, and what it said.

    python -m app.desktop --widget

It listens to the same status events as the console (LocalAssistant's on_status) and to the
agents' "tool ..." log lines, so it can show "Running open_app" while the agents work.
tkinter ships with Python, so there's nothing extra to install. Drag it anywhere; x hides it.
"""

from __future__ import annotations

import logging
import queue
import re
import threading

STATE_LABELS = {  # LocalAssistant State values -> what the widget shows
    "idle": ("Ready", "#6b7280"),
    "listening": ("Listening…", "#22c55e"),
    "responding": ("Working on it…", "#3b82f6"),
    "paused": ("Paused (not listening)", "#f59e0b"),
}
_TOOL_LOG = re.compile(r"tool agent=(?P<agent>\w+) tool=(?P<tool>\w+)")
MAX_CHARS = 180
EARLIER = 3  # how many earlier steps the "Earlier" line shows


def earlier(history: list[str], done: str) -> list[str]:
    """Add a finished step ("Done: open app") to the newest-first history; repeats move to the front."""
    step = done.removeprefix("Done: ")
    return [step, *[h for h in history if h != step]][:EARLIER]


def describe(kind: str, text: str) -> tuple[str, str] | None:
    """A status event -> (widget line, text), or None to ignore it. Pure, so it is unit-tested."""
    text = (text or "").strip()
    if kind == "state":
        return ("state", text)
    if kind in ("user", "hearing"):
        return ("heard", text[:MAX_CHARS])
    if kind == "assistant":
        return ("said", text[:MAX_CHARS])
    if kind == "error":
        return ("doing", f"Problem: {text}"[:MAX_CHARS])
    if kind == "info":
        return ("doing", text[:MAX_CHARS])
    if kind == "tool":
        return ("doing", f"Done: {text.replace('_', ' ')}")
    return None


class ToolLogHandler(logging.Handler):
    """Forwards the agent framework's 'tool agent=x tool=y took=...' log lines to the widget."""

    def __init__(self, widget: Widget) -> None:
        super().__init__(level=logging.INFO)
        self.widget = widget

    def emit(self, record: logging.LogRecord) -> None:
        m = _TOOL_LOG.search(record.getMessage())
        if m:
            self.widget.status("tool", m["tool"])


class _ToRootHandlers(logging.Handler):
    """Keeps WARNING+ lines from a non-propagating logger in the console as before."""

    def emit(self, record: logging.LogRecord) -> None:
        for handler in logging.getLogger().handlers:
            if record.levelno >= handler.level:
                handler.handle(record)


def watch_tool_logs(widget: Widget) -> None:
    base = logging.getLogger("app.agents.base")
    if not base.isEnabledFor(logging.INFO):
        # The console shows WARNING and up; the widget wants INFO tool lines without flooding it.
        root_level = logging.getLogger().getEffectiveLevel()
        base.setLevel(logging.INFO)
        base.propagate = False
        forward = _ToRootHandlers(level=root_level)
        base.addHandler(forward)
    base.addHandler(ToolLogHandler(widget))


HIDE_AFTER_MS = 3000  # auto_hide: gone this long after Jarvis is idle again
POSITION: tuple[int, int] | None = None  # (x, y) instead of the bottom-right corner (tests: off the screen)
BUSY = ("listening", "responding")


def widget_setting() -> str:
    """WIDGET in .env: auto (default: shown only while listening / answering), on (always), off."""
    import os

    value = os.environ.get("WIDGET", "auto").strip().lower()
    return value if value in ("auto", "on", "off") else "auto"


def _no_activate(hwnd: int) -> None:
    """Windows: the widget never takes the focus (typing goes on in the window in front) and has no taskbar button."""
    import sys

    if sys.platform != "win32" or not hwnd:
        return
    import ctypes

    gwl_exstyle, ws_ex_noactivate, ws_ex_toolwindow = -20, 0x08000000, 0x00000080
    user32 = ctypes.windll.user32
    user32.SetWindowLongW(hwnd, gwl_exstyle, user32.GetWindowLongW(hwnd, gwl_exstyle) | ws_ex_noactivate
                          | ws_ex_toolwindow)


def _show_quietly(root) -> None:
    """Show without activating (ShowWindow SW_SHOWNOACTIVATE), so the focus stays where the owner is typing."""
    import sys

    if sys.platform == "win32":
        import ctypes

        hwnd = ctypes.windll.user32.GetParent(root.winfo_id()) or root.winfo_id()
        ctypes.windll.user32.ShowWindow(hwnd, 4)  # SW_SHOWNOACTIVATE
        root.attributes("-topmost", True)
        return
    root.deiconify()


class Widget:
    """Runs tkinter in its own thread; status() is safe to call from any thread.

    auto_hide: hidden while Jarvis is idle; it appears as Jarvis starts listening ("Listening…") and stays while
    it answers, then hides HIDE_AFTER_MS later. So the owner sees that Jarvis heard the wake word without
    looking for the tray icon."""

    def __init__(self, auto_hide: bool = False) -> None:
        self.auto_hide = auto_hide
        self._events: queue.Queue[tuple[str, str]] = queue.Queue()
        self._thread = threading.Thread(target=self._run, name="widget", daemon=True)
        self._ready = threading.Event()
        self.available = True

    def start(self) -> Widget:
        self._thread.start()
        self._ready.wait(5)
        if self.available:
            watch_tool_logs(self)
        return self

    def status(self, kind: str, text: str) -> None:
        line = describe(kind, text)
        if line:
            self._events.put(line)

    def __call__(self, kind: str, text: str) -> None:  # usable directly as on_status
        self.status(kind, text)

    # ---- tkinter side (widget thread only) -------------------------------------------

    def _run(self) -> None:
        try:
            import tkinter as tk
        except ImportError:
            self.available = False
            self._ready.set()
            return
        try:
            root = tk.Tk()
        except tk.TclError:  # no display
            self.available = False
            self._ready.set()
            return
        bg, fg, dim = "#111827", "#f9fafb", "#9ca3af"
        root.overrideredirect(True)
        root.attributes("-topmost", True)
        root.attributes("-alpha", 0.92)
        root.configure(bg=bg)
        width, height = 340, 168
        x = root.winfo_screenwidth() - width - 24
        y = root.winfo_screenheight() - height - 72
        if POSITION is not None:
            x, y = POSITION
        root.geometry(f"{width}x{height}+{x}+{y}")
        root.update_idletasks()
        self._root = root
        try:
            import ctypes

            _no_activate(ctypes.windll.user32.GetParent(root.winfo_id()) or root.winfo_id())
        except Exception:  # not Windows
            pass
        if self.auto_hide:
            root.withdraw()
        hide = {"job": None}

        top = tk.Frame(root, bg=bg)
        top.pack(fill="x", padx=10, pady=(8, 2))
        dot = tk.Label(top, text="●", fg=STATE_LABELS["idle"][1], bg=bg, font=("Segoe UI", 12))
        dot.pack(side="left")
        state = tk.Label(top, text="Starting…", fg=fg, bg=bg, font=("Segoe UI Semibold", 10))
        state.pack(side="left", padx=6)
        close = tk.Label(top, text="×", fg=dim, bg=bg, font=("Segoe UI", 12), cursor="hand2")
        close.pack(side="right")
        close.bind("<Button-1>", lambda e: root.withdraw())

        def row(label: str) -> tk.Label:
            w = tk.Label(root, text="", fg=fg, bg=bg, anchor="w", justify="left", wraplength=width - 24,
                         font=("Segoe UI", 9))
            tk.Label(root, text=label, fg=dim, bg=bg, anchor="w", font=("Segoe UI", 8)).pack(fill="x", padx=12)
            w.pack(fill="x", padx=12)
            return w

        rows = {"heard": row("You"), "doing": row("Doing"), "said": row("Assistant")}
        history: list[str] = []
        past = tk.Label(root, text="", fg=dim, bg=bg, anchor="w", justify="left", wraplength=width - 24,
                        font=("Segoe UI", 8))
        past.pack(fill="x", padx=12, pady=(4, 0))

        drag = {"x": 0, "y": 0}

        def start_drag(e):
            drag["x"], drag["y"] = e.x, e.y

        def on_drag(e):
            root.geometry(f"+{root.winfo_x() + e.x - drag['x']}+{root.winfo_y() + e.y - drag['y']}")

        for w in (root, top, state, dot):
            w.bind("<Button-1>", start_drag)
            w.bind("<B1-Motion>", on_drag)

        def pump() -> None:
            while True:
                try:
                    kind, text = self._events.get_nowait()
                except queue.Empty:
                    break
                if kind == "state":
                    label, colour = STATE_LABELS.get(text, (text.title(), dim))
                    state.config(text=label)
                    dot.config(fg=colour)
                    if text == "listening":
                        if rows["doing"].cget("text").startswith("Done: "):
                            history[:] = earlier(history, rows["doing"].cget("text"))
                            past.config(text="Earlier: " + " · ".join(history))
                        rows["heard"].config(text="")
                        rows["doing"].config(text="")
                    if self.auto_hide:  # shown only while Jarvis is busy, then gone a moment after
                        if hide["job"] is not None:
                            root.after_cancel(hide["job"])
                            hide["job"] = None
                        if text in BUSY:
                            _show_quietly(root)
                        else:
                            hide["job"] = root.after(HIDE_AFTER_MS, root.withdraw)
                    else:
                        _show_quietly(root)
                else:
                    if kind == "doing" and rows["doing"].cget("text").startswith("Done: "):
                        history[:] = earlier(history, rows["doing"].cget("text"))
                        past.config(text="Earlier: " + " · ".join(history))
                    rows[kind].config(text=text)
            root.after(100, pump)

        self._ready.set()
        root.after(100, pump)
        root.mainloop()


def tee(*callbacks):
    """One on_status callback that calls several (console printer + widget)."""

    def call(kind: str, text: str) -> None:
        for cb in callbacks:
            cb(kind, text)

    return call
