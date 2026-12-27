"""Call lifecycle shared by both voice modes: placing outbound calls and
finishing calls (summary + report back to the owner)."""

from __future__ import annotations

import asyncio
import datetime as dt
import logging
import os
import secrets
from collections.abc import Awaitable, Callable
from dataclasses import dataclass

from app.config import Settings
from app.contracts import Brain, CallContext, CallResult
from app.db.call_store import CallRecord, CallStore
from app.voice import latency
from app.voice.languages import Language, get_language
from app.voice.twilio_rest import Telephony
from app.voice.twiml import say_hangup_twiml

log = logging.getLogger(__name__)

NOT_CONNECTED = {"busy", "no-answer", "failed", "canceled"}
TERMINAL = NOT_CONNECTED | {"completed"}
RETRY_STATUSES = {"busy", "no-answer"}  # worth one more try; "failed" (bad number) and "canceled" aren't
MAX_ATTEMPTS = 2  # the call and one retry


def retry_minutes() -> int:
    """CALL_RETRY_MINUTES in .env: when nobody answers, try once more after this many minutes.
    Default 5; 0 or off = don't retry."""
    value = os.environ.get("CALL_RETRY_MINUTES", "5").strip().lower()
    if value in ("off", "no", "false"):
        return 0
    return int(value) if value.isdigit() else 5


def context_from_record(rec: CallRecord) -> CallContext:
    return CallContext(
        call_id=rec.call_id,
        direction=rec.direction,  # type: ignore[arg-type]
        language=rec.language,
        from_number=rec.from_number,
        to_number=rec.to_number,
        task=rec.task,
        purpose=rec.purpose,
    )


def resolve_mode(requested: str, lang: Language, settings: Settings) -> str:
    """Realtime needs streaming STT for the language and provider keys; else simple."""
    if requested == "realtime" and lang.stt_code and settings.realtime_available:
        return "realtime"
    return "simple"


@dataclass
class OutboundRequest:
    to: str  # E.164, e.g. +9198xxxxxxxx
    task: str  # what to ask / say
    language: str | None = None
    report_to: str | None = None  # defaults to OWNER_PHONE_NUMBER
    report_via: str = "sms"  # sms | call | telegram | none
    mode: str | None = None  # realtime | simple; default VOICE_MODE
    attempt: int = 0  # set by the retry after nobody answered


class OutboundService:
    def __init__(self, settings: Settings, store: CallStore, telephony: Telephony, voice_problem=None) -> None:
        self.settings = settings
        self.store = store
        self.telephony = telephony
        # async () -> "" if ElevenLabs can speak, else why not ("quota_exceeded: ..."). Set by the real
        # container only: tests never call ElevenLabs.
        self.voice_problem = voice_problem

    async def _mode(self, requested: str, lang, s: Settings) -> str:
        """Realtime speaks with ElevenLabs: with no credits left the caller would hear silence, so the
        call uses Twilio's own voice (simple mode) instead."""
        mode = resolve_mode(requested, lang, s)
        if mode == "realtime" and self.voice_problem is not None:
            problem = await self.voice_problem()
            if problem and ("quota" in problem or problem.startswith(("401", "402"))):
                log.warning("calls: ElevenLabs can't speak (%s); this call uses Twilio's voice", problem)
                return "simple"
        return mode

    async def _outbound_mode(self, req: OutboundRequest, lang, s: Settings) -> str:
        """CALL_ENGINE=live: a call with a task talks through Gemini Live (app/voice/live.py), unless
        this request asked for a mode itself."""
        if req.mode is None and req.task and getattr(s, "live_calls", False):
            return "live"
        return await self._mode(req.mode or s.voice_mode, lang, s)

    async def place_call(self, req: OutboundRequest) -> CallRecord:
        s = self.settings
        # CALL_LANGUAGE (Telugu by default) wins over the language the owner asked in: the person
        # being called hears it, whatever language the owner typed the request in.
        lang = get_language(getattr(s, "call_language", "") or req.language, s.default_language)
        call_id = "out_" + secrets.token_hex(8)
        rec = CallRecord(
            call_id=call_id,
            direction="outbound",
            to_number=req.to,
            from_number=s.twilio_phone_number,
            language=lang.code,
            mode=await self._outbound_mode(req, lang, s),
            task=req.task,
            report_to=req.report_to or s.owner_phone_number or None,
            report_via=req.report_via,
            attempt=req.attempt,
        )
        await self.store.create_call(rec)
        base = s.public_base_url
        sid = await self.telephony.create_call(
            req.to,
            url=f"{base}/voice/answer?cid={call_id}",
            status_callback=f"{base}/voice/status?cid={call_id}",
        )
        await self.store.update_call(call_id, twilio_sid=sid, status="queued")
        rec.twilio_sid, rec.status = sid, "queued"
        return rec


class CallFinalizer:
    """Runs exactly once per call, whichever of (stream closed, status webhook) comes first."""

    def __init__(self, store: CallStore, brain: Brain, telephony: Telephony,
                 retry_call: Callable[[CallRecord], Awaitable[object]] | None = None,
                 clock: Callable[[], dt.datetime] = dt.datetime.now) -> None:
        self.store = store
        self.brain = brain
        self.telephony = telephony
        self.retry_call = retry_call  # places the same call again (set by the container)
        self.clock = clock
        self._retries: set[asyncio.Task] = set()

    def _should_retry(self, rec: CallRecord, status: str) -> bool:
        return (self.retry_call is not None and retry_minutes() > 0 and status in RETRY_STATUSES
                and rec.direction == "outbound" and rec.purpose == "assistant" and bool(rec.task)
                and rec.attempt + 1 < MAX_ATTEMPTS)

    def _retry_later(self, rec: CallRecord) -> dt.datetime:
        minutes = retry_minutes()

        async def again() -> None:
            await asyncio.sleep(minutes * 60)
            try:
                await self.retry_call(rec)
            except Exception:
                log.exception("retrying the call to %s failed", rec.to_number)

        task = asyncio.get_running_loop().create_task(again(), name=f"retry-{rec.call_id}")
        self._retries.add(task)
        task.add_done_callback(self._retries.discard)
        return self.clock() + dt.timedelta(minutes=minutes)

    async def finalize(self, call_id: str, status: str = "completed") -> CallResult | None:
        if not await self.store.claim_finalize(call_id):
            return None
        rec = await self.store.get_call(call_id)
        if rec is None:
            return None
        turns = await self.store.get_turns(call_id)
        if status in NOT_CONNECTED and not turns:
            summary = f"Call to {rec.to_number} was not answered ({status})."
            if self._should_retry(rec, status):
                at = self._retry_later(rec)
                summary += f" I'll try once more at {at:%H:%M}."
            elif rec.attempt:
                summary = f"Call to {rec.to_number} was not answered again ({status}), so I stopped trying."
            result = CallResult(summary=summary, outcome=status)
        else:
            try:
                result = await self.brain.summarize(context_from_record(rec), turns)
            except Exception:
                log.exception("summarize failed for %s", call_id)
                result = CallResult(summary="Call ended but the summary failed.", outcome="failed")
        waited = latency.summarize(turns)
        if waited:
            result.data = {**result.data, "reply_delay": waited}
        await self.store.save_result(call_id, result)
        await self.store.update_call(call_id, status=status)
        await self._report(rec, result)
        return result

    async def _report(self, rec: CallRecord, result: CallResult) -> None:
        if rec.report_via == "telegram":  # free, and it reaches the phone wherever the owner is
            from app.tools import telegram

            line = latency.report_line(result.data.get("reply_delay"), rec.mode)
            sent = await telegram.send_text(f"📞 {result.summary}" + (f"\n{line}" if line else ""))
            if "error" in sent:
                log.warning("telegram report failed for %s: %s", rec.call_id, sent["error"])
            return
        if not rec.report_to or rec.report_via == "none":
            return
        try:
            if rec.report_via == "call":
                lang = get_language(rec.language)
                await self.telephony.create_call(
                    rec.report_to,
                    twiml=say_hangup_twiml(result.summary, voice=lang.twilio_voice, language=lang.code),
                )
            else:
                await self.telephony.send_sms(rec.report_to, result.summary)
        except Exception:
            log.exception("report back failed for %s", rec.call_id)
