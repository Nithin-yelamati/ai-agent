"""Sets reminders off on the server (Nithin).

On the laptop, Windows Task Scheduler does this (app/tools/reminders.py + notify.ps1). A cloud
machine has no Task Scheduler, so the server checks reminders.json every few seconds instead:

* due now -> a Telegram message, plus a phone call when the reminder was set with "call me";
* one-offs are then forgotten; repeating ones remember when they last went off (`fired_at`);
* over LATE_AFTER late (the server was down) -> a "missed" message and no call: a 7 am
  "wake up" call at 11 am helps nobody.
"""

from __future__ import annotations

import asyncio
import logging
import time
from datetime import datetime, timedelta

from app.tools import reminders

log = logging.getLogger("jarvis.server.reminders")

CHECK_EVERY = 15  # seconds
LATE_AFTER = timedelta(minutes=30)
last_check: float | None = None  # time.monotonic() of the last good check, for /status


def next_due(item: dict) -> datetime:
    """When this reminder should next go off, counting the times it already did."""
    first = datetime.fromisoformat(item["at"])
    fired = item.get("fired_at")
    if item["repeat"] == "none" or not fired:
        return first
    return reminders.next_time(first, item["repeat"], datetime.fromisoformat(fired) + timedelta(seconds=1))


def due(now: datetime, items: dict) -> list[tuple[str, dict, datetime]]:
    """(id, item, when) for each reminder whose time has come, oldest first."""
    hits = [(item_id, item, next_due(item)) for item_id, item in items.items()]
    return sorted((h for h in hits if h[2] <= now), key=lambda h: h[2])


def message(item: dict, late: bool) -> str:
    what = item["text"] if item["kind"] == "reminder" else f"Alarm: {item['text']}"
    if late:
        return f"⏰ Missed while the server was down: {what}"
    return f"⏰ {what}"


async def _send_text(text: str) -> dict:
    from app.tools import telegram

    return await telegram.send_text(text)


async def _call_owner(script: dict) -> str:
    """Ring the owner and read the reminder out (Twilio). Returns the call id."""
    from app.config import get_settings
    from app.voice.twilio_rest import TwilioRest
    from app.voice.twiml import say_lines_twiml

    s = get_settings()
    rest = TwilioRest(s.twilio_account_sid, s.twilio_auth_token, s.twilio_phone_number)
    twiml = say_lines_twiml(script["lines"], voice=script["voice"], language=script["language"])
    return await rest.create_call(s.owner_phone_number, twiml=twiml)


async def fire(item: dict, late: bool) -> None:
    sent = await _send_text(message(item, late))
    if "error" in sent:
        log.warning("reminder message not sent: %s", sent["error"])
    if late or "call" not in item:
        return
    if not reminders.calls_ready():
        log.warning("reminder wanted a call but Twilio isn't set up")
        return
    try:
        await _call_owner(item["call"])
    except Exception as exc:  # no credit, number not verified, no internet...
        log.warning("reminder call failed: %s", exc)
        await _send_text(f"(I couldn't call you for this one: {exc})")


async def check_once(now: datetime | None = None) -> int:
    """Set off everything that is due; returns how many went off (missed ones included)."""
    now = now or reminders._now()
    data = reminders.STORE.load()
    hits = due(now, data["items"])
    for item_id, item, when in hits:
        late = now - when > LATE_AFTER
        try:
            await fire(item, late)
        except Exception:  # one bad reminder must not stop the others
            log.exception("reminder %s failed", item_id)
        # Saved after each one, so a crash halfway never sets the same reminder off twice.
        data = reminders.STORE.load()
        if item_id not in data["items"]:
            continue  # cancelled meanwhile
        if item["repeat"] == "none":
            data["items"].pop(item_id)
        else:
            data["items"][item_id]["fired_at"] = (now if late else when).isoformat()
        reminders.STORE.save(data)
    return len(hits)


async def run_forever(stop: asyncio.Event) -> None:
    log.info("reminder runner started (every %ss)", CHECK_EVERY)
    while not stop.is_set():
        global last_check
        try:
            await check_once()
            last_check = time.monotonic()
        except Exception:
            log.exception("reminder check failed")
        try:
            await asyncio.wait_for(stop.wait(), timeout=CHECK_EVERY)
        except TimeoutError:
            pass
