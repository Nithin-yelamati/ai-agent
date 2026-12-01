"""Answering calls when the owner is busy: availability switch + message taker.

Inbound call from someone else
  ├─ owner available → ring the owner's phone (FORWARD_TIMEOUT_SECONDS)
  │     └─ no answer / busy / failed → assistant takes a message
  └─ owner busy      → assistant takes a message straight away
Inbound call from the owner's own number
  ├─ OWNER_PIN set   → PinGate: say or type the PIN, then the assistant (phone tools only)
  └─ no OWNER_PIN    → treated like anyone else (caller ID can be faked)

Callers who aren't verified never reach the assistant (which can use the owner's
tools); they only get the message taker.
"""

from __future__ import annotations

import hmac
import re
import time
import unicodedata
from collections.abc import AsyncIterator
from dataclasses import asdict, dataclass

from app.contracts import HANGUP, Brain, BrainOutput, CallContext, CallResult, Turn
from app.voice.languages import get_language

STATUS_KEY = "owner_status"


@dataclass
class OwnerStatus:
    busy: bool = False
    until: float | None = None  # unix time; None = until switched off
    note: str = ""

    def is_busy(self, now: float | None = None) -> bool:
        if not self.busy:
            return False
        return self.until is None or (now or time.time()) < self.until


class Availability:
    """The owner's busy/available switch, stored in settings/owner_status."""

    def __init__(self, store) -> None:
        self.store = store

    async def get(self) -> OwnerStatus:
        data = await self.store.get_setting(STATUS_KEY) or {}
        return OwnerStatus(
            busy=bool(data.get("busy", False)), until=data.get("until"), note=data.get("note", "")
        )

    async def set(self, busy: bool, minutes: float | None = None, note: str = "") -> OwnerStatus:
        until = time.time() + minutes * 60 if busy and minutes else None
        status = OwnerStatus(busy=busy, until=until, note=note)
        await self.store.set_setting(STATUS_KEY, asdict(status))
        return status


def same_number(a: str | None, b: str | None) -> bool:
    """+91 98765 43210 == 09876543210 == 9876543210 (compares the last 10 digits)."""
    da, db = re.sub(r"\D", "", a or ""), re.sub(r"\D", "", b or "")
    return len(da) >= 10 and len(db) >= 10 and da[-10:] == db[-10:]


class MessageTaker:
    """A tiny, predictable 'brain' for message calls: greet, take the message, thank, hang up."""

    def __init__(self, owner_name: str) -> None:
        self.owner = owner_name

    async def opening(self, ctx: CallContext) -> AsyncIterator[BrainOutput]:
        yield get_language(ctx.language).message_greeting.format(owner=self.owner)

    async def respond(
        self, ctx: CallContext, history: list[Turn], user_text: str
    ) -> AsyncIterator[BrainOutput]:
        lang = get_language(ctx.language)
        said_before = any(t.role == "user" for t in history)
        if not said_before and len(user_text.split()) < 4:  # probably just their name
            yield lang.message_ask_more.format(owner=self.owner)
        else:
            yield lang.message_thanks.format(owner=self.owner)
            yield HANGUP

    async def summarize(self, ctx: CallContext, history: list[Turn]) -> CallResult:
        caller = ctx.from_number or "an unknown number"
        said = " ".join(t.text for t in history if t.role == "user").strip()
        if not said:
            return CallResult(summary=f"Missed call from {caller} (no message left).", outcome="no_message",
                              data={"caller": caller})
        return CallResult(summary=f"Message from {caller}: {said}", outcome="message",
                          data={"caller": caller, "message": said})


_DIGIT_WORDS = {
    # English (incl. what speech-to-text writes for spoken digits)
    "zero": "0", "oh": "0", "o": "0", "one": "1", "two": "2", "to": "2", "too": "2", "three": "3",
    "four": "4", "for": "4", "five": "5", "six": "6", "seven": "7", "eight": "8", "nine": "9",
    # Hindi
    "शून्य": "0", "एक": "1", "दो": "2", "तीन": "3", "चार": "4", "पांच": "5", "पाँच": "5",
    "छह": "6", "छः": "6", "सात": "7", "आठ": "8", "नौ": "9",
    # Telugu
    "సున్నా": "0", "ఒకటి": "1", "రెండు": "2", "మూడు": "3", "నాలుగు": "4", "ఐదు": "5",
    "ఆరు": "6", "ఏడు": "7", "ఎనిమిది": "8", "తొమ్మిది": "9",
}


def spoken_digits(text: str) -> str:
    """'one two 3 4' / '1234' / 'ఒకటి రెండు మూడు నాలుగు' / keypad '1234#' -> '1234'."""
    out: list[str] = []
    for token in re.split(r"[\s,.\-]+", text.lower()):
        if not token:
            continue
        if token in _DIGIT_WORDS:
            out.append(_DIGIT_WORDS[token])
            continue
        for ch in token:  # digits in any script, e.g. '१२३४'
            d = unicodedata.digit(ch, None)
            if d is not None:
                out.append(str(d))
    return "".join(out)


def valid_pin(pin: str) -> bool:
    return pin.isascii() and pin.isdigit() and 4 <= len(pin) <= 8


PIN_PLACEHOLDER = "[PIN]"  # what gets stored in the transcript instead of the PIN


class PinGate:
    """Brain for calls from the owner's number until they prove it's them.

    Correct PIN -> the call becomes a normal "assistant" call (persisted, so both voice
    modes pick it up). Too many wrong attempts -> hang up and warn the owner by SMS.
    """

    purpose_after = "assistant"

    def __init__(self, owner_name: str, pin: str, store, max_attempts: int = 3) -> None:
        self.owner = owner_name
        self.pin = pin
        self.store = store
        self.max_attempts = max_attempts

    async def opening(self, ctx: CallContext) -> AsyncIterator[BrainOutput]:
        yield get_language(ctx.language).pin_prompt.format(owner=self.owner)

    async def respond(
        self, ctx: CallContext, history: list[Turn], user_text: str
    ) -> AsyncIterator[BrainOutput]:
        lang = get_language(ctx.language)
        attempts = sum(1 for t in history if t.role == "user") + 1
        if self.pin and hmac.compare_digest(spoken_digits(user_text), self.pin):
            ctx.purpose = self.purpose_after
            await self.store.update_call(ctx.call_id, purpose=self.purpose_after, report_to=None)
            yield lang.pin_ok
        elif attempts >= self.max_attempts:
            yield lang.pin_locked
            yield HANGUP
        else:
            yield lang.pin_wrong

    async def summarize(self, ctx: CallContext, history: list[Turn]) -> CallResult:
        tries = sum(1 for t in history if t.role == "user")
        if tries == 0:
            summary = f"Call from your number ({ctx.from_number}) ended before the PIN was given."
        else:
            summary = (f"Warning: someone called from your number ({ctx.from_number}) and gave a "
                       f"wrong PIN {tries} time(s). If it wasn't you, your number may be spoofed.")
        return CallResult(summary=summary, outcome="pin_failed", data={"attempts": tries})


class RoutingBrain:
    """Picks the brain for each call by its purpose:

    message -> MessageTaker, verify -> PinGate, everything else -> the main brain.
    """

    def __init__(self, main: Brain, message_taker: MessageTaker, pin_gate: PinGate | None = None) -> None:
        self.main = main
        self.message_taker = message_taker
        self.pin_gate = pin_gate

    def _pick(self, ctx: CallContext) -> Brain:
        if ctx.purpose == "message":
            return self.message_taker
        if ctx.purpose == "verify":
            return self.pin_gate or self.message_taker
        return self.main

    def opening(self, ctx: CallContext) -> AsyncIterator[BrainOutput]:
        return self._pick(ctx).opening(ctx)

    def respond(self, ctx: CallContext, history: list[Turn], user_text: str) -> AsyncIterator[BrainOutput]:
        return self._pick(ctx).respond(ctx, history, user_text)

    async def summarize(self, ctx: CallContext, history: list[Turn]) -> CallResult:
        return await self._pick(ctx).summarize(ctx, history)

    def __getattr__(self, name: str):
        # expose the main brain's extras (e.g. .memory for contact key terms)
        if name in {"main", "message_taker", "pin_gate"}:
            raise AttributeError(name)
        return getattr(self.main, name)
