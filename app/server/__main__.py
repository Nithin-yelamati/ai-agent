"""Jarvis's phone side, always on (Nithin): python -m app.server

Runs on a small always-on machine (a free cloud VM, an old laptop, a Raspberry Pi) so Telegram,
phone calls, reminders and routines keep working while the laptop is off or asleep:

* the brain, without the laptop agent (JARVIS_ROLE=server, see app/agents/coordinator.py);
* the call server and its Cloudflare tunnel (app/desktop/call_server.py), when Twilio is set up;
* the Telegram bot (texts and voice notes);
* the reminder runner (app/server/reminder_runner.py) and saved routines.

Only one copy may read the Telegram bot: set TELEGRAM_BOT=off in the laptop's .env once this runs.
Contacts and routines are shared with the laptop only through Firestore (USE_FIRESTORE=true).
See docs/SERVER_MODE.md.
"""

from __future__ import annotations

import asyncio
import logging
import os
import signal

log = logging.getLogger("jarvis.server")

HEARTBEAT_EVERY = 15 * 60  # seconds: one "still alive" line in the log


def check(settings) -> list[str]:
    """What's set up and what's missing, as lines for the start-up log (no secrets in them)."""
    from app.desktop import call_server
    from app.tools import telegram

    lines = [f"brain: {settings.brain_impl}"]
    if "stub" in settings.brain_impl.lower():
        lines.append("brain: the echo stub only! Set BRAIN_IMPL=app.agents.coordinator:CoordinatorBrain")
    lines.append("telegram: on" if telegram.token() and telegram.chat_id() else
                 "telegram: NOT set up (python -m app.tools.telegram)")
    lines.append("calls: on" if call_server.wanted(settings) else "calls: off (no TWILIO_* in .env)")
    lines.append("memory: Firestore (shared with the laptop)" if settings.use_firestore else
                 "memory: files on this machine only (set USE_FIRESTORE=true to share with the laptop)")
    return lines


async def _tell(text: str) -> None:
    """A start/stop message to the owner's Telegram (app/server/lifecycle.py); never fatal."""
    from app.server import lifecycle
    from app.tools import telegram

    log.info(text)
    if not lifecycle.wanted() or not (telegram.token() and telegram.chat_id()):
        return
    try:
        sent = await telegram.send_text(text)
        if "error" in sent:
            log.warning("start/stop message not sent: %s", sent["error"])
    except Exception as exc:
        log.warning("start/stop message not sent: %s", exc)


async def _heartbeat(stop: asyncio.Event) -> None:
    while not stop.is_set():
        try:
            await asyncio.wait_for(stop.wait(), timeout=HEARTBEAT_EVERY)
        except TimeoutError:
            log.info("still running")


async def main(stop: asyncio.Event | None = None) -> None:
    os.environ["JARVIS_ROLE"] = "server"  # before the brain is built: no laptop agent
    from app.brain import load_brain
    from app.config import get_settings
    from app.desktop import call_server
    from app.server import lifecycle, reminder_runner
    from app.tools import telegram

    settings = get_settings()
    stop = stop or asyncio.Event()
    loop = asyncio.get_running_loop()
    for sig in (signal.SIGINT, signal.SIGTERM):  # systemd stop / Ctrl+C: finish cleanly
        try:
            loop.add_signal_handler(sig, stop.set)
        except (NotImplementedError, RuntimeError):  # Windows, or not the main thread (tests)
            pass

    for line in check(settings):
        log.info(line)
    brain = load_brain(settings)
    if hasattr(brain, "start_routines"):
        try:
            brain.start_routines()
        except Exception as exc:
            log.warning("routines not started: %s", exc)

    tasks = [asyncio.create_task(reminder_runner.run_forever(stop)), asyncio.create_task(_heartbeat(stop))]
    if call_server.wanted(settings):
        await call_server.start_once(settings)
    if telegram.token() and telegram.chat_id():
        from app.tools.telegram_voice import brain_handle_text, serve

        tasks.append(asyncio.create_task(serve(settings, brain_handle_text(brain))))
    log.info("Jarvis server is running. Stop it with Ctrl+C (or: sudo systemctl stop jarvis).")
    await _tell(lifecycle.started())

    await stop.wait()
    log.info("stopping...")
    for task in tasks:
        task.cancel()
    await asyncio.gather(*tasks, return_exceptions=True)
    if call_server._running is not None:
        await call_server._running.stop()
    scheduler = getattr(brain, "scheduler", None)
    if scheduler is not None:
        try:
            await scheduler.stop()
        except Exception:
            pass
    await _tell(lifecycle.stopped())
    log.info("stopped")


if __name__ == "__main__":
    logging.basicConfig(level=os.environ.get("LOG_LEVEL", "INFO"),
                        format="%(asctime)s %(levelname)s %(name)s: %(message)s")
    try:
        from dotenv import load_dotenv

        load_dotenv()
    except ImportError:
        pass
    asyncio.run(main())
