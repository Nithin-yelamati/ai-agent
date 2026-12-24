"""Jarvis's own window: home, chat, activity, memory and permissions, performance (Jai Surya; master prompt phase 13).

    tray icon -> "Open Jarvis"      (or say "open your window")

A small page served by Jarvis itself and shown in Edge's app mode, so it looks like its own window (no tabs, no address
bar); any browser works too. It needs no extra package (FastAPI and uvicorn are already Jarvis's), and the voice
assistant keeps running exactly as before: the page is only another way in.

Safety:
- it listens on 127.0.0.1 only, so nothing outside the laptop can reach it;
- every request needs this run's secret (a new one each time Jarvis starts), in the page's address or the
  X-Jarvis-Token header, and the Host must be this laptop: a website open in the browser can't use it;
- keys are never shown, only whether each is set; risky actions still ask first, exactly as by voice.

PANEL=off in .env switches it off. PANEL_PORT changes the first port tried (default 8765).
"""

from __future__ import annotations

import asyncio
import logging
import os
import secrets
import shutil
import subprocess
import time
from pathlib import Path

from fastapi import FastAPI, HTTPException, Request
from fastapi.responses import HTMLResponse, JSONResponse

log = logging.getLogger(__name__)

PAGE = Path(__file__).with_name("panel_page.html")
FIRST_PORT = 8765
PORT_TRIES = 10
CHAT_TIMEOUT = 120.0
PERFORMANCE_FOR = 300.0  # seconds the benchmark numbers are kept before reading the log again
PERFORMANCE_DAYS = 7  # the version in use now, not older ones


class Panel:
    """What the page talks to. attach() is called each time the voice assistant (re)starts."""

    def __init__(self) -> None:
        self.token = secrets.token_urlsafe(24)
        self.assistant = None
        self.brain = None
        self.controls = None
        self.port: int | None = None
        self.history: list = []
        self._server = None
        self._task: asyncio.Task | None = None
        self._performance: tuple[float, dict] | None = None

    @property
    def url(self) -> str | None:
        return f"http://127.0.0.1:{self.port}/?t={self.token}" if self.port else None

    def real_brain(self):
        from app.desktop.__main__ import _unwrap

        return _unwrap(self.brain) if self.brain is not None else None

    # ---- what the page asks for ------------------------------------------------------------------------

    def status(self) -> dict:
        from app.agents import ai_usage
        from app.brain import memory_settings

        state = getattr(getattr(self.assistant, "state", None), "value", "starting")
        muted = bool(self.controls is not None and self.controls.muted.is_set())
        return {"state": "muted" if muted and state == "idle" else state, "muted": muted,
                "language": getattr(getattr(self.assistant, "ctx", None), "language", ""),
                "ai_today": ai_usage.day_summary()["providers"],
                "memory": {"on": memory_settings.is_on(), "keep_days": memory_settings.keep_days()},
                "keys": keys_set()}

    def stop(self) -> dict:
        if self.controls is None or getattr(self.controls, "stop_now", None) is None:
            return {"error": "Jarvis isn't listening yet."}
        self.controls.stop_now.set()  # the same as the tray's "Stop everything now"
        return {"stopped": True}

    def mute(self) -> dict:
        if self.controls is None:
            return {"error": "Jarvis isn't listening yet."}
        return {"muted": self.controls.toggle_mute()}

    async def chat(self, text: str) -> dict:
        from app.contracts import HANGUP, CallContext, Turn

        text = (text or "").strip()[:2000]
        if not text:
            return {"error": "Type something first."}
        if self.brain is None:
            return {"error": "Jarvis is still starting. Try again in a moment."}
        language = getattr(getattr(self.assistant, "ctx", None), "language", "en-IN") or "en-IN"
        ctx = CallContext("panel", "local", language, "", "")
        log.info("You (typed in the window): %s", text)
        said: list[str] = []

        async def run() -> None:
            async for out in self.brain.respond(ctx, list(self.history), text):
                if out is not HANGUP and isinstance(out, str):
                    said.append(out)

        try:
            await asyncio.wait_for(run(), CHAT_TIMEOUT)
        except TimeoutError:
            said.append("That took too long, so I stopped.")
        reply = " ".join(s.strip() for s in said if s.strip()) or "Done."
        log.info("Assistant (in the window): %s", reply)
        self.history = [*self.history, Turn("user", text), Turn("assistant", reply)][-40:]
        return {"reply": reply}

    async def activity(self, hours: float = 24) -> dict:
        from app.agents import activity

        return await activity.recent_activity(hours=hours)

    async def memory(self) -> dict:
        from app.brain import memory_settings

        brain = self.real_brain()
        mem = getattr(brain, "memory", None)
        if mem is None:
            return {"error": "Memory isn't available in this Jarvis."}
        user = getattr(brain, "user_id", "owner")
        facts = await mem.facts(user)
        return {"on": memory_settings.is_on(), "keep_days": memory_settings.keep_days(),
                "facts": [{"id": f.id, "text": f.text, "saved": time.strftime("%d %b %Y", time.localtime(f.created_at))}
                          for f in sorted(facts, key=lambda f: -f.created_at)]}

    async def memory_choice(self, on: bool | None, keep_days: int | None) -> dict:
        from app.brain import memory_settings

        if keep_days is not None and not 0 <= int(keep_days) <= 3650:
            return {"error": "Days must be 0 to 3650 (0 = until you say forget)."}
        return await asyncio.to_thread(memory_settings.set_choice, on, keep_days)

    async def edit_fact(self, fact_id: str, text: str) -> dict:
        from app.brain.memory import Fact, holds_secret

        text = (text or "").strip()
        if not text:
            return {"error": "Type the fact, or use Forget to remove it."}
        if holds_secret(text):
            return {"error": "I don't keep passwords, PINs, OTPs or card or Aadhaar numbers."}
        brain = self.real_brain()
        mem = getattr(brain, "memory", None)
        if mem is None:
            return {"error": "Memory isn't available in this Jarvis."}
        user = getattr(brain, "user_id", "owner")
        found = [f for f in await mem.store.list_facts(user) if f.id == fact_id]
        if not found:
            return {"error": "That fact isn't there any more."}
        await mem.store.save_fact(user, Fact(text=text, id=fact_id, created_at=found[0].created_at))
        return {"changed": text}

    def settings(self) -> dict:
        from app.agents import ai_usage, backup_llm
        from app.desktop import talk_key
        from app.voice import free_voice

        providers = ["gemini" if keys_set().get("GEMINI_API_KEY") else None,
                     *[p.name for p in backup_llm.providers_from_env()]]
        today = ai_usage.day_summary()["providers"]
        return {"language": getattr(getattr(self.assistant, "ctx", None), "language", ""),
                "languages": {"en-IN": "English", "te-IN": "Telugu", "hi-IN": "Hindi"},
                "voice": "fast" if free_voice._choice.get("fast") else "normal",
                "providers": [{"name": p, "today": today.get(p, {}).get("calls", 0),
                               "cap": ai_usage.caps().get(p), "limit": ai_usage.limits().get(p)}
                              for p in providers if p],
                "talk_key": talk_key.setting(), "stop_key": talk_key.stop_setting(),
                "window_port": self.port}

    async def set_language(self, code: str) -> dict:
        if code not in ("en-IN", "te-IN", "hi-IN"):
            return {"error": "English, Telugu or Hindi."}
        choose = getattr(self.assistant, "choose_language", None)
        if not callable(choose):
            return {"error": "Jarvis isn't listening yet."}
        choose(code)
        return {"language": code}

    async def set_voice(self, fast: bool) -> dict:
        from app.voice.free_voice import choose_voice

        return await choose_voice(bool(fast))

    async def forget(self, fact_id: str) -> dict:
        brain = self.real_brain()
        mem = getattr(brain, "memory", None)
        if mem is None:
            return {"error": "Memory isn't available in this Jarvis."}
        user = getattr(brain, "user_id", "owner")
        found = [f for f in await mem.store.list_facts(user) if f.id == fact_id]
        if not found:
            return {"error": "That fact isn't there any more."}
        await mem.store.delete_fact(user, fact_id)
        return {"forgot": found[0].text}

    async def export(self) -> dict:
        brain = self.real_brain()
        mem = getattr(brain, "memory", None)
        if mem is None:
            return {"error": "Memory isn't available in this Jarvis."}
        from app.brain.memory import memory_tools

        tool = next(t for t in memory_tools(mem, getattr(brain, "user_id", "owner")) if t.name == "export_memory")
        return await tool.handler()

    def tools(self) -> dict:
        from app.agents import groups, risk

        asks = asks_first()
        return {"groups": [{"name": g.name, "does": g.does, "highest_risk": groups.highest_risk(g),
                            "tools": [{"name": t, "risk": risk.level(t), "asks_first": t in asks}
                                      for t in sorted(g.tools, key=lambda t: (-risk.level(t), t))]}
                           for g in groups.GROUPS],
                "levels": {1: "only reads", 2: "easy to take back", 3: "leaves the laptop", 4: "destructive"}}

    async def health(self) -> dict:
        """'Check my laptop' from the window: the same read-only check as by voice, with its score and fixes."""
        from app.tools import diagnostics

        out = await diagnostics.check_laptop("all")
        return {k: out[k] for k in ("summary", "problems", "notes", "fine", "score", "fixes_available", "error")
                if k in out}

    async def fix(self) -> dict:
        """The fixes for what the last check found: the window's button is the yes (it asks again on screen)."""
        from app.tools import doctor

        return await doctor.fix_laptop()

    async def performance(self) -> dict:
        if self._performance and time.monotonic() - self._performance[0] < PERFORMANCE_FOR:
            return self._performance[1]
        import datetime as dt

        from app.desktop import benchmark, day_report

        since = (dt.date.today() - dt.timedelta(days=PERFORMANCE_DAYS)).isoformat()

        def measure() -> dict:
            files = [f for f in day_report.log_files() if f.exists()]
            report = benchmark.measure(files, since)[0] if files else {"requests": 0}
            return {**report, "days": PERFORMANCE_DAYS}

        report = await asyncio.to_thread(measure)
        self._performance = (time.monotonic(), report)
        return report

    # ---- the server -------------------------------------------------------------------------------------

    async def attach(self, assistant, brain, controls) -> str | None:
        self.assistant, self.brain, self.controls = assistant, brain, controls
        if not enabled():
            return None
        if self._server is None:
            await self._serve()
        return self.url

    async def _serve(self) -> None:
        import uvicorn

        from app.desktop.call_server import _quietly

        first = int(os.environ.get("PANEL_PORT", "") or FIRST_PORT)
        for candidate in range(first, first + PORT_TRIES):
            server = uvicorn.Server(uvicorn.Config(make_app(self, candidate), host="127.0.0.1", port=candidate,
                                                   log_level="warning"))
            task = asyncio.create_task(_quietly(server.serve()))
            for _ in range(50):
                if server.started or task.done():
                    break
                await asyncio.sleep(0.1)
            if server.started:
                self._server, self._task, self.port = server, task, candidate
                log.info("Jarvis window: http://127.0.0.1:%s (tray: Open Jarvis)", candidate)
                return
        log.warning("Jarvis window: no free port from %s, so the window is off this time", first)

    async def close(self) -> None:
        if self._server is not None:
            self._server.should_exit = True
            if self._task is not None:
                await asyncio.gather(self._task, return_exceptions=True)
            self._server = self._task = None
            self.port = None


def enabled() -> bool:
    return os.environ.get("PANEL", "on").strip().lower() not in ("off", "0", "false", "no")


def keys_set() -> dict[str, bool]:
    """Whether each key is filled in .env: never the key itself."""
    names = ("GEMINI_API_KEY", "GROQ_API_KEY", "DEEPGRAM_API_KEY", "ELEVENLABS_API_KEY", "TELEGRAM_BOT_TOKEN",
             "TWILIO_ACCOUNT_SID")
    return {n: bool(os.environ.get(n, "").strip()) for n in names}


def asks_first() -> set[str]:
    import importlib
    import pkgutil

    import app.tools

    names = set()
    for m in pkgutil.iter_modules(app.tools.__path__, "app.tools."):
        module = importlib.import_module(m.name)
        if hasattr(module, "get_tools"):
            names |= {t.name for t in module.get_tools() if t.confirm}
    return names | {"forget_everything", "delete_contact", "place_call", "send_sms"}


def make_app(panel: Panel, port: int) -> FastAPI:
    app = FastAPI(title="Jarvis", docs_url=None, redoc_url=None, openapi_url=None)
    hosts = {f"127.0.0.1:{port}", f"localhost:{port}", "testserver"}

    def allowed(request: Request, token: str | None) -> None:
        if request.headers.get("host", "") not in hosts:
            raise HTTPException(403, "not from this laptop")
        if not token or not secrets.compare_digest(token, panel.token):
            raise HTTPException(403, "this window's key is missing or old: open it again from the tray")

    @app.get("/", response_class=HTMLResponse)
    async def page(request: Request, t: str = "") -> HTMLResponse:
        allowed(request, t)
        html = PAGE.read_text(encoding="utf-8").replace("__TOKEN__", panel.token)
        policy = ("default-src 'self'; style-src 'self' 'unsafe-inline'; script-src 'self' 'unsafe-inline'; "
                  "frame-ancestors 'none'")
        return HTMLResponse(html, headers={"Cache-Control": "no-store", "X-Frame-Options": "DENY",
                                           "Content-Security-Policy": policy})

    async def body(request: Request) -> dict:
        try:
            data = await request.json()
        except ValueError:
            return {}
        return data if isinstance(data, dict) else {}

    def guard(request: Request) -> None:
        allowed(request, request.headers.get("x-jarvis-token"))

    @app.get("/api/status")
    async def status(request: Request):
        guard(request)
        return panel.status()

    @app.post("/api/stop")
    async def stop(request: Request):
        guard(request)
        return panel.stop()

    @app.post("/api/mute")
    async def mute(request: Request):
        guard(request)
        return panel.mute()

    @app.post("/api/chat")
    async def chat(request: Request):
        guard(request)
        return await panel.chat(str((await body(request)).get("text", "")))

    @app.get("/api/activity")
    async def activity(request: Request, hours: float = 24):
        guard(request)
        return await panel.activity(hours)

    @app.get("/api/memory")
    async def memory(request: Request):
        guard(request)
        return await panel.memory()

    @app.post("/api/memory/choice")
    async def memory_choice(request: Request):
        guard(request)
        data = await body(request)
        on = data.get("on")
        days = data.get("keep_days")
        return await panel.memory_choice(on if isinstance(on, bool) else None,
                                         int(days) if isinstance(days, int | float) else None)

    @app.put("/api/memory/{fact_id}")
    async def edit_fact(request: Request, fact_id: str):
        guard(request)
        return await panel.edit_fact(fact_id, str((await body(request)).get("text", "")))

    @app.get("/api/settings")
    async def settings(request: Request):
        guard(request)
        return panel.settings()

    @app.post("/api/settings/language")
    async def set_language(request: Request):
        guard(request)
        return await panel.set_language(str((await body(request)).get("language", "")))

    @app.post("/api/settings/voice")
    async def set_voice(request: Request):
        guard(request)
        return await panel.set_voice(bool((await body(request)).get("fast")))

    @app.delete("/api/memory/{fact_id}")
    async def forget(request: Request, fact_id: str):
        guard(request)
        return await panel.forget(fact_id)

    @app.post("/api/memory/export")
    async def export(request: Request):
        guard(request)
        return await panel.export()

    @app.get("/api/tools")
    async def tools(request: Request):
        guard(request)
        return panel.tools()

    @app.post("/api/health")
    async def health(request: Request):
        guard(request)
        return await panel.health()

    @app.post("/api/health/fix")
    async def fix(request: Request):
        guard(request)
        return await panel.fix()

    @app.get("/api/updates")
    async def updates_check(request: Request):
        guard(request)
        from app.desktop import updates

        return await updates.check_for_updates()

    @app.post("/api/updates")
    async def updates_apply(request: Request):
        guard(request)
        from app.desktop import updates

        return await updates.update_jarvis()

    @app.get("/api/performance")
    async def performance(request: Request):
        guard(request)
        return await panel.performance()

    @app.exception_handler(Exception)
    async def failed(request: Request, exc: Exception):  # never a stack trace in the window
        log.exception("Jarvis window: %s failed", request.url.path)
        return JSONResponse({"error": "That didn't work; the details are in Jarvis's log."}, status_code=500)

    return app


PANEL = Panel()


def edge() -> str | None:
    found = shutil.which("msedge")
    if found:
        return found
    for base in (os.environ.get("PROGRAMFILES(X86)"), os.environ.get("PROGRAMFILES"), os.environ.get("LOCALAPPDATA")):
        if base and (path := Path(base) / "Microsoft" / "Edge" / "Application" / "msedge.exe").is_file():
            return str(path)
    return None


def open_window(url: str | None = None) -> bool:
    """Show the window: Edge in app mode (no tabs or address bar), else the default browser."""
    url = url or PANEL.url
    if not url:
        return False
    if (exe := edge()) is not None:
        subprocess.Popen([exe, f"--app={url}", "--window-size=1100,780"],  # noqa: S603
                         creationflags=getattr(subprocess, "CREATE_NO_WINDOW", 0))
        return True
    import webbrowser

    return webbrowser.open(url)


async def open_jarvis_window() -> dict:
    """The tool: 'open your window', 'show the Jarvis app'."""
    if not PANEL.url:
        return {"error": "My window is off (PANEL=off in .env) or still starting."}
    await asyncio.to_thread(open_window)
    return {"opened": "the Jarvis window"}
