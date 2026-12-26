"""Phone calls from the laptop: Jarvis's call web server + a free public address (Nithin).

While Jarvis phones someone ("call Hemanth and tell him I'm busy"), Twilio has to reach Jarvis:
it asks what to say (/voice/answer), streams the call audio (/voice/stream) and reports the end
(/voice/status). So when Twilio is set up, Jarvis also:

  1. runs the call routes (app/voice/routes.py only, nothing else) on 127.0.0.1:CALL_SERVER_PORT
  2. opens a free Cloudflare quick tunnel to them: https://<random>.trycloudflare.com
  3. uses that address as PUBLIC_BASE_URL for the calls it places

All in the Jarvis process, so the call it places and the call Twilio talks to are the same.
Nothing to start by hand. Needs cloudflared once:  winget install --id Cloudflare.cloudflared

- PUBLIC_BASE_URL already set to your own https address (named tunnel, server): no quick tunnel.
- CALL_SERVER=off: none of this (reminder calls still work: they need no server).
- Safety: Twilio's routes only accept requests signed with your Twilio auth token, so the tunnel
  is never opened with VALIDATE_TWILIO_SIGNATURE=false.
"""

from __future__ import annotations

import asyncio
import logging
import os
import re
import shutil
import sys
from pathlib import Path

log = logging.getLogger(__name__)

TUNNEL_URL = re.compile(r"https://[a-z0-9-]+\.trycloudflare\.com")
DEFAULT_PORT = 8765
PORT_TRIES = 10  # 8765..8774
TUNNEL_TIMEOUT = 40.0
WINDOWS_PATHS = (r"C:\Program Files (x86)\cloudflared\cloudflared.exe", r"C:\Program Files\cloudflared\cloudflared.exe")
INSTALL_HINT = "install it once with:  winget install --id Cloudflare.cloudflared  (then restart Jarvis)"


def wanted(settings) -> bool:
    """Is Twilio set up, and calls not turned off?"""
    if os.environ.get("CALL_SERVER", "auto").strip().lower() in {"off", "false", "0", "no"}:
        return False
    return bool(settings.twilio_account_sid and settings.twilio_auth_token and settings.twilio_phone_number)


def own_address(settings) -> str | None:
    """A real PUBLIC_BASE_URL the owner set up themselves (then no quick tunnel is needed)."""
    url = (settings.public_base_url or "").rstrip("/")
    if not url.startswith("https://") or "your-subdomain" in url or "trycloudflare.com" in url:
        return None
    return url


def port() -> int:
    try:
        return int(os.environ.get("CALL_SERVER_PORT") or DEFAULT_PORT)
    except ValueError:
        return DEFAULT_PORT


def find_cloudflared() -> str | None:
    found = shutil.which("cloudflared")
    if found:
        return found
    for path in WINDOWS_PATHS:
        if Path(path).exists():
            return path
    return None


def use_public_url(url: str) -> None:
    """Make every part of the call layer use `url` (settings are read once and cached)."""
    from app.config import get_settings
    from app.voice import container as voice

    os.environ["PUBLIC_BASE_URL"] = url
    get_settings.cache_clear()
    if voice.get_container.cache_info().currsize:  # already built: point its settings at it too
        c = voice.get_container()
        for holder in (c, c.outbound, c.simple):
            object.__setattr__(holder.settings, "public_base_url", url)  # frozen dataclass, same object


def call_app():
    """Only the Twilio call routes: the brain/contacts API is never put on the internet."""
    from fastapi import APIRouter, FastAPI

    from app.voice.routes import router

    # No /docs or /openapi.json on the internet, and only Twilio's /voice/... routes: /calls, /messages and
    # /owner/status stay off the tunnel even though they also need the API key.
    app = FastAPI(title="Jarvis calls", docs_url=None, redoc_url=None, openapi_url=None)
    calls = APIRouter()
    calls.routes.extend(r for r in router.routes if getattr(r, "path", "").startswith("/voice/"))
    app.include_router(calls)
    return app


async def read_tunnel_url(lines, timeout: float = TUNNEL_TIMEOUT) -> str | None:
    """The https://....trycloudflare.com address cloudflared prints, or None."""
    async def scan() -> str | None:
        async for raw in lines:
            text = raw.decode(errors="replace") if isinstance(raw, bytes) else str(raw)
            found = TUNNEL_URL.search(text)
            if found:
                return found.group(0)
        return None

    try:
        return await asyncio.wait_for(scan(), timeout)
    except TimeoutError:
        return None


async def _quietly(coro) -> None:
    """uvicorn ends with SystemExit when it can't listen: keep that inside its own task."""
    try:
        await coro
    except SystemExit:
        pass


class CallServer:
    """Start once when Jarvis starts; stop when it quits."""

    def __init__(self) -> None:
        self.url: str | None = None
        self._server = None
        self._server_task: asyncio.Task | None = None
        self._tunnel = None
        self._drain: asyncio.Task | None = None
        self.port = port()

    async def start(self, settings) -> str | None:
        if not wanted(settings):
            return None
        if not settings.validate_twilio_signature:
            log.warning("calls: VALIDATE_TWILIO_SIGNATURE is off, so the call server stays off the internet")
            return None
        await self._serve()
        if self._server is None:
            return None
        url = own_address(settings) or await self._open_tunnel()
        if url:
            use_public_url(url)
            self.url = url
            log.info("calls: Twilio reaches Jarvis at %s", url)
        return url

    async def _serve(self) -> None:
        """Start the call routes on the first free port from CALL_SERVER_PORT (another Jarvis may
        hold it). A port that can't be used never stops Jarvis: uvicorn exits with SystemExit."""
        import uvicorn

        for candidate in range(port(), port() + PORT_TRIES):
            config = uvicorn.Config(call_app(), host="127.0.0.1", port=candidate, log_level="warning")
            server = uvicorn.Server(config)
            task = asyncio.create_task(_quietly(server.serve()))
            for _ in range(50):  # until it listens (or gave up)
                if server.started or task.done():
                    break
                await asyncio.sleep(0.1)
            if server.started:
                self._server, self._server_task, self.port = server, task, candidate
                return
            log.warning("calls: port %s is busy (another Jarvis running?), trying the next one", candidate)
        log.warning("calls: no free port for the call server; calls won't work in this Jarvis")

    async def _open_tunnel(self) -> str | None:
        exe = find_cloudflared()
        if exe is None:
            log.warning("calls: cloudflared isn't installed, so Jarvis can't take part in calls yet; %s",
                        INSTALL_HINT)
            return None
        flags = 0x08000000 if sys.platform == "win32" else 0  # CREATE_NO_WINDOW: no black window
        self._tunnel = await asyncio.create_subprocess_exec(
            exe, "tunnel", "--no-autoupdate", "--url", f"http://127.0.0.1:{self.port}",
            stdout=asyncio.subprocess.PIPE, stderr=asyncio.subprocess.STDOUT, creationflags=flags)
        url = await read_tunnel_url(self._tunnel.stdout)
        if url is None:
            log.warning("calls: the Cloudflare tunnel didn't give an address (no internet?)")
            return None
        self._drain = asyncio.create_task(self._keep_reading())  # a full pipe would stall cloudflared
        return url

    async def _keep_reading(self) -> None:
        try:
            async for _ in self._tunnel.stdout:
                pass
        except Exception:
            pass

    async def stop(self) -> None:
        if self._tunnel is not None and self._tunnel.returncode is None:
            self._tunnel.terminate()
        if self._drain is not None:
            self._drain.cancel()
        if self._server is not None:
            self._server.should_exit = True
        if self._server_task is not None:
            try:
                await asyncio.wait_for(self._server_task, 5)
            except Exception:
                log.debug("local call server did not stop within 5s", exc_info=True)


_running: CallServer | None = None


async def start_once(settings) -> CallServer | None:
    """Jarvis restarts its assistant loop after errors: the server and tunnel start only once."""
    global _running
    if _running is None:
        server = CallServer()
        try:
            await server.start(settings)
        except Exception:
            log.exception("calls: couldn't start the call server")
        _running = server
    return _running
