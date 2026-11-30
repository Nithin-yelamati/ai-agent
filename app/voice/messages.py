"""Answering calls when the owner is busy: availability switch + message taker.

Inbound call from someone else
  ├─ owner available → ring the owner's phone (FORWARD_TIMEOUT_SECONDS)
  │     └─ no answer / busy / failed → assistant takes a message
  └─ owner busy      → assistant takes a message straight away
Inbound call from the owner's own number → the normal assistant.

Callers who aren't the owner never reach the full assistant (which can use
the owner's tools); they only get the message taker.
"""

from __future__ import annotations

import re
import time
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


class RoutingBrain:
    """Sends message calls to the MessageTaker and everything else to the main brain."""

    def __init__(self, main: Brain, message_taker: MessageTaker) -> None:
        self.main = main
        self.message_taker = message_taker

    def _pick(self, ctx: CallContext) -> Brain:
        return self.message_taker if ctx.purpose == "message" else self.main

    def opening(self, ctx: CallContext) -> AsyncIterator[BrainOutput]:
        return self._pick(ctx).opening(ctx)

    def respond(self, ctx: CallContext, history: list[Turn], user_text: str) -> AsyncIterator[BrainOutput]:
        return self._pick(ctx).respond(ctx, history, user_text)

    async def summarize(self, ctx: CallContext, history: list[Turn]) -> CallResult:
        return await self._pick(ctx).summarize(ctx, history)
