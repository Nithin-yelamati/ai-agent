"""Simple voice mode: turn-by-turn TwiML with Twilio's own speech recognition
(<Gather input="speech">) and voices (<Say>).

Needs only Twilio, so it is the fallback for languages without streaming STT
(Telugu for now) and handy for local testing. No barge-in, higher latency.
"""

from __future__ import annotations

import logging
import os
import time
from typing import AsyncIterator

from app.config import Settings
from app.contracts import HANGUP, Brain, BrainOutput, Turn
from app.db.call_store import CallStore
from app.voice.calls import context_from_record
from app.voice.languages import get_language
from app.voice.messages import PIN_PLACEHOLDER
from app.voice.twiml import gather_twiml, say_hangup_twiml

MAX_SILENT_PROMPTS = 2

log = logging.getLogger(__name__)


def speech_timeout() -> str:
    """CALL_SPEECH_TIMEOUT in .env: "auto" (default, fastest) or seconds of silence like 2, if
    people get cut off mid-sentence."""
    value = os.environ.get("CALL_SPEECH_TIMEOUT", "auto").strip().lower()
    return value if value == "auto" or value.isdigit() and value != "0" else "auto"


async def collect(chunks: AsyncIterator[BrainOutput]) -> tuple[str, bool]:
    parts: list[str] = []
    hangup = False
    async for chunk in chunks:
        if chunk is HANGUP:
            hangup = True
        else:
            parts.append(str(chunk))
    return "".join(parts).strip(), hangup


class SimpleFlow:
    def __init__(self, settings: Settings, store: CallStore, brain: Brain) -> None:
        self.settings = settings
        self.store = store
        self.brain = brain

    def _urls(self, call_id: str, silent: int) -> tuple[str, str]:
        base = self.settings.public_base_url
        return (
            f"{base}/voice/simple/turn?cid={call_id}",
            f"{base}/voice/simple/turn?cid={call_id}&silent={silent + 1}",
        )

    def _reply(self, call_id: str, language: str, text: str, hangup: bool, silent: int = 0,
               keypad: bool = False) -> str:
        lang = get_language(language)
        if hangup:
            return say_hangup_twiml(text, voice=lang.twilio_voice, language=lang.code)
        action, no_input = self._urls(call_id, silent)
        return gather_twiml(
            text, voice=lang.twilio_voice, language=lang.code, action_url=action, no_input_url=no_input,
            keypad=keypad, speech_timeout=speech_timeout(), hints=self.settings.owner_name,
        )

    async def start(self, call_id: str) -> str:
        rec = await self.store.get_call(call_id)
        if rec is None:
            lang = get_language(self.settings.default_language)
            return say_hangup_twiml(lang.error, voice=lang.twilio_voice, language=lang.code)
        await self.store.update_call(call_id, status="in-progress")
        try:
            text, hangup = await collect(self.brain.opening(context_from_record(rec)))
        except Exception:
            text, hangup = get_language(rec.language).error, True
        await self.store.add_turn(call_id, Turn(role="assistant", text=text))
        return self._reply(call_id, rec.language, text, hangup, keypad=rec.purpose == "verify")

    async def turn(self, call_id: str, speech: str | None, silent: int = 0) -> str:
        rec = await self.store.get_call(call_id)
        if rec is None:
            lang = get_language(self.settings.default_language)
            return say_hangup_twiml(lang.error, voice=lang.twilio_voice, language=lang.code)
        lang = get_language(rec.language)
        speech = (speech or "").strip()
        if not speech:
            if silent > MAX_SILENT_PROMPTS:
                return self._reply(call_id, rec.language, lang.goodbye, hangup=True)
            return self._reply(call_id, rec.language, lang.no_input, hangup=False, silent=silent,
                               keypad=rec.purpose == "verify")

        history = await self.store.get_turns(call_id)
        secret = rec.purpose == "verify"  # never store the PIN in the transcript
        await self.store.add_turn(call_id, Turn(role="user", text=PIN_PLACEHOLDER if secret else speech))
        ctx = context_from_record(rec)
        started = time.monotonic()
        try:
            text, hangup = await collect(self.brain.respond(ctx, history, speech))
        except Exception:
            log.exception("call %s: reply failed", call_id)
            text, hangup = lang.error, True
        log.info("call %s: heard %r, replied in %.1fs", call_id, speech, time.monotonic() - started)
        if text:
            await self.store.add_turn(call_id, Turn(role="assistant", text=text))
        # ctx.purpose changes from "verify" to "assistant" once the PIN is right
        return self._reply(call_id, rec.language, text or lang.no_input, hangup,
                           keypad=ctx.purpose == "verify")
