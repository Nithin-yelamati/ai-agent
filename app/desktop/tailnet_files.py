"""Big files to the phone through Tailscale (Jai Surya, 28 Dec).

Telegram bots can send up to 50 MB; a video is often more. For those, Jarvis sends a link instead:

    http://100.x.y.z:8767/f/<random key>/<file name>

It is served from the laptop, on its Tailscale address only, so it opens only on devices signed in to the owner's
own Tailscale network (the phone with the Tailscale app on), never from the internet. Each link is for one file,
made when Jarvis offers it, and stops working after LINK_DAYS (or when the file is gone). Videos can be watched
while they load (range requests). Nothing else on the laptop can be reached through it.

TAILNET_FILES=off in .env turns it off.
"""

from __future__ import annotations

import ipaddress
import json
import logging
import os
import secrets
import shutil
import subprocess
import time
from pathlib import Path
from urllib.parse import quote

log = logging.getLogger(__name__)

PORT = int(os.environ.get("TAILNET_FILES_PORT", "8767"))
LINK_DAYS = 7
TAILNET = ipaddress.ip_network("100.64.0.0/10")  # Tailscale's addresses
STATE: dict = {"address": None}


def enabled() -> bool:
    return os.environ.get("TAILNET_FILES", "on").strip().lower() not in {"off", "false", "0", "no"}


def _links_file() -> Path:
    from app.tools._shell import data_dir

    return data_dir() / "phone_links.json"


def _load() -> dict:
    try:
        return json.loads(_links_file().read_text(encoding="utf-8"))
    except (OSError, ValueError):
        return {}


def _save(links: dict) -> None:
    try:
        path = _links_file()
        path.parent.mkdir(parents=True, exist_ok=True)
        path.write_text(json.dumps(links), encoding="utf-8")
    except OSError:
        log.debug("couldn't save the phone links", exc_info=True)


def tailscale_address(run=subprocess.run) -> str | None:
    """The laptop's Tailscale IPv4 address, if Tailscale is on and signed in."""
    exe = shutil.which("tailscale") or r"C:\Program Files\Tailscale\tailscale.exe"
    try:
        out = run([exe, "ip", "-4"], capture_output=True, text=True, timeout=10,
                  creationflags=getattr(subprocess, "CREATE_NO_WINDOW", 0))
    except (OSError, subprocess.SubprocessError):
        return None
    for line in (out.stdout or "").split():
        try:
            if ipaddress.ip_address(line.strip()) in TAILNET:
                return line.strip()
        except ValueError:
            continue
    return None


def link_for(path: Path, now: float | None = None) -> str | None:
    """A link to this one file, or None when the server isn't running (Tailscale off)."""
    address = STATE["address"]
    if not address:
        return None
    now = time.time() if now is None else now
    links = {k: v for k, v in _load().items() if v.get("until", 0) > now}  # old ones go
    key = secrets.token_urlsafe(18)
    links[key] = {"path": str(path), "until": now + LINK_DAYS * 86400}
    _save(links)
    return f"http://{address}:{PORT}/f/{key}/{quote(path.name)}"


def lookup(key: str, now: float | None = None) -> Path | None:
    entry = _load().get(key)
    now = time.time() if now is None else now
    if not entry or entry.get("until", 0) <= now:
        return None
    from app.tools import telegram_files

    path = Path(entry["path"])
    return path if path.is_file() and telegram_files.may_show(path) else None


def app():
    from fastapi import FastAPI, HTTPException
    from fastapi.responses import FileResponse

    web = FastAPI(docs_url=None, redoc_url=None, openapi_url=None)

    @web.get("/f/{key}/{name}")
    async def one_file(key: str, name: str):
        path = lookup(key)
        if path is None:
            raise HTTPException(status_code=404, detail="This link has expired or the file is gone.")
        return FileResponse(path, filename=path.name)

    return web


async def serve() -> None:
    """Runs until cancelled, on the Tailscale address only; does nothing when Tailscale is off."""
    import asyncio

    if not enabled():
        return
    address = await asyncio.to_thread(tailscale_address)
    if not address:
        log.info("phone links: Tailscale isn't on, so files over 50 MB can't be linked")
        return
    import uvicorn

    STATE["address"] = address
    log.info("phone links: big files are linked through Tailscale (port %s)", PORT)
    config = uvicorn.Config(app(), host=address, port=PORT, log_level="warning", access_log=False)
    try:
        await uvicorn.Server(config).serve()
    finally:
        STATE["address"] = None
