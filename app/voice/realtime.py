"""Realtime voice mode: Twilio Media Stream <-> STT -> Brain -> TTS.

One RealtimeSession per call WebSocket. Features:
- streams the brain's reply sentence by sentence (speaks before the LLM finishes)
- barge-in: if the caller talks over the assistant, playback is cleared
- the brain can yield HANGUP to end the call once its reply has played
"""

from __future__ import annotations

import asyncio
import base64
import logging
from typing import AsyncIterator, Awaitable, Callable

from app.contracts import HANGUP, Brain, BrainOutput, CallContext, Turn
from app.db.call_store import CallStore
from app.voice.calls import CallFinalizer, context_from_record
from app.voice.languages import Language, get_language
from app.voice.latency import ReplyClock
from app.voice.messages import PIN_PLACEHOLDER
from app.voice.security import StreamTokens
from app.voice.stt import STTEvent, STTProvider, STTSession, Transcript, UtteranceEnd
from app.voice.text import SentenceChunker
from app.voice.tts import TTSProvider
from app.voice.twilio_rest import Telephony

log = logging.getLogger(__name__)

SendJson = Callable[[dict], Awaitable[None]]
DTMF_PAUSE_SECONDS = 2.5


class RealtimeSession:
    def __init__(
        self,
        *,
        brain: Brain,
        stt: STTProvider,
        tts: TTSProvider,
        store: CallStore,
        telephony: Telephony,
        tokens: StreamTokens,
        finalizer: CallFinalizer,
        send: SendJson,
    ) -> None:
        self.brain, self.stt, self.tts = brain, stt, tts
        self.store, self.telephony, self.tokens = store, telephony, tokens
        self.finalizer = finalizer
        self._send = send

        self.ctx: CallContext | None = None
        self.lang: Language | None = None
        self.stream_sid: str | None = None
        self.twilio_sid: str | None = None
        self.history: list[Turn] = []

        self._stt: STTSession | None = None
        self._speaking: asyncio.Task | None = None
        self._user_buffer: list[str] = []
        self._clock = ReplyClock()  # how long the caller waits for each reply (app/voice/latency.py)
        self._reply_delay: float | None = None
        self._pending_marks: set[str] = set()
        self._mark_seq = 0
        self._hangup_requested = False
        self._dtmf = ""
        self._dtmf_timer: asyncio.Task | None = None
        self._hung_up = False
        self._closed = False

    # ---- Twilio messages -------------------------------------------------

    async def handle(self, msg: dict) -> None:
        event = msg.get("event")
        if event == "start":
            await self._on_start(msg["start"])
        elif event == "media" and self._stt is not None:
            await self._stt.send(base64.b64decode(msg["media"]["payload"]))
        elif event == "dtmf":
            await self._on_dtmf(str(msg.get("dtmf", {}).get("digit", "")))
        elif event == "mark":
            self._pending_marks.discard(msg.get("mark", {}).get("name"))
            await self._maybe_hangup()
        elif event == "stop":
            await self.close()

    async def _on_start(self, start: dict) -> None:
        call_id = self.tokens.consume(start.get("customParameters", {}).get("token"))
        if call_id is None:
            raise PermissionError("invalid or expired stream token")
        rec = await self.store.get_call(call_id)
        if rec is None:
            raise PermissionError(f"unknown call {call_id}")
        self.ctx = context_from_record(rec)
        self.lang = get_language(rec.language)
        self.stream_sid = start["streamSid"]
        self.twilio_sid = start.get("callSid") or rec.twilio_sid
        await self.store.update_call(call_id, status="in-progress", twilio_sid=self.twilio_sid)
        self._stt = await self.stt.open(self.lang.stt_code or "en", self.lang.stt_model, self._on_stt)
        self._start_reply(self.brain.opening(self.ctx))

    # ---- caller speech ---------------------------------------------------

    async def _on_stt(self, event: STTEvent) -> None:
        if isinstance(event, Transcript):
            text = event.text.strip()
            if text and self.is_speaking:
                await self._barge_in()
            if event.is_final and text:
                self._user_buffer.append(text)
            if event.speech_final:
                await self._end_user_turn()
        elif isinstance(event, UtteranceEnd):
            await self._end_user_turn()

    async def _end_user_turn(self) -> None:
        if not self._user_buffer or self.ctx is None or self._hangup_requested:
            self._user_buffer.clear()
            return
        text = " ".join(self._user_buffer)
        self._user_buffer.clear()
        await self._submit(text)

    async def _submit(self, text: str) -> None:
        assert self.ctx is not None
        earlier = list(self.history)
        secret = self.ctx.purpose == "verify"  # never store the PIN in the transcript
        await self._record(Turn(role="user", text=PIN_PLACEHOLDER if secret else text))
        await self._cancel_speaking()
        self._clock.heard()
        self._start_reply(self.brain.respond(self.ctx, earlier, text))

    # ---- keypad (DTMF) -----------------------------------------------------

    async def _on_dtmf(self, digit: str) -> None:
        """Keypad presses: collected until '#' or a 2.5 s pause, then handled like speech."""
        if self.ctx is None or self._hangup_requested:
            return
        if self._dtmf_timer is not None:
            self._dtmf_timer.cancel()
        if digit == "#":
            await self._flush_dtmf()
            return
        self._dtmf += digit
        self._dtmf_timer = asyncio.create_task(self._dtmf_pause())

    async def _dtmf_pause(self) -> None:
        await asyncio.sleep(DTMF_PAUSE_SECONDS)
        self._dtmf_timer = None
        await self._flush_dtmf()

    async def _flush_dtmf(self) -> None:
        digits, self._dtmf = self._dtmf, ""
        if digits and not self._closed:
            await self._submit(digits)

    # ---- assistant speech ------------------------------------------------

    @property
    def is_speaking(self) -> bool:
        busy = self._speaking is not None and not self._speaking.done()
        return busy or bool(self._pending_marks)

    def _start_reply(self, chunks: AsyncIterator[BrainOutput]) -> None:
        self._speaking = asyncio.create_task(self._speak(chunks))

    async def _speak(self, chunks: AsyncIterator[BrainOutput]) -> None:
        chunker = SentenceChunker()
        spoken: list[str] = []
        hangup = False
        try:
            try:
                async for chunk in chunks:
                    if chunk is HANGUP:
                        hangup = True
                        continue
                    for sentence in chunker.feed(str(chunk)):
                        await self._say(sentence)
                        spoken.append(sentence)
                rest = chunker.flush()
                if rest:
                    await self._say(rest)
                    spoken.append(rest)
            except asyncio.CancelledError:
                if spoken:
                    await self._record(Turn(role="assistant", text=" ".join(spoken), interrupted=True,
                                            delay=self._take_delay()))
                raise
            except Exception:
                log.exception("reply failed")
                assert self.lang is not None
                await self._say(self.lang.error)
                spoken.append(self.lang.error)
        finally:
            await _aclose(chunks)
        if spoken:
            await self._record(Turn(role="assistant", text=" ".join(spoken), delay=self._take_delay()))
        if hangup:
            self._hangup_requested = True
            await self._maybe_hangup()

    def _take_delay(self) -> float | None:
        delay, self._reply_delay = self._reply_delay, None
        return delay

    async def _say(self, text: str) -> None:
        assert self.lang is not None
        async for audio in self.tts.stream(text, self.lang.code):
            delay = self._clock.first_sound()
            if delay is not None:
                self._reply_delay = delay
            await self._send({
                "event": "media",
                "streamSid": self.stream_sid,
                "media": {"payload": base64.b64encode(audio).decode()},
            })
        self._mark_seq += 1
        name = f"m{self._mark_seq}"
        self._pending_marks.add(name)
        await self._send({"event": "mark", "streamSid": self.stream_sid, "mark": {"name": name}})

    async def _barge_in(self) -> None:
        await self._cancel_speaking()
        self._pending_marks.clear()
        await self._send({"event": "clear", "streamSid": self.stream_sid})

    async def _cancel_speaking(self) -> None:
        task, self._speaking = self._speaking, None
        if task and not task.done():
            task.cancel()
            try:
                await task
            except asyncio.CancelledError:
                pass

    async def _maybe_hangup(self) -> None:
        """Hang up once the goodbye has finished playing on the phone."""
        if not self._hangup_requested or self._hung_up or self._pending_marks:
            return
        if self._speaking is not None and not self._speaking.done() and self._speaking is not asyncio.current_task():
            return
        self._hung_up = True
        if self.twilio_sid:
            try:
                await self.telephony.hangup(self.twilio_sid)
            except Exception:
                log.exception("hangup failed")

    # ---- bookkeeping -----------------------------------------------------

    async def _record(self, turn: Turn) -> None:
        self.history.append(turn)
        if self.ctx is not None:
            await self.store.add_turn(self.ctx.call_id, turn)

    async def wait_idle(self) -> None:
        """Wait for the current reply to finish (used by tests)."""
        if self._speaking is not None:
            await asyncio.gather(self._speaking, return_exceptions=True)

    async def close(self) -> None:
        if self._closed:
            return
        self._closed = True
        if self._dtmf_timer is not None:
            self._dtmf_timer.cancel()
        await self._cancel_speaking()
        if self._stt is not None:
            try:
                await self._stt.close()
            except Exception:
                log.exception("closing STT failed")
        if self.ctx is not None:
            await self.finalizer.finalize(self.ctx.call_id, "completed")


async def _aclose(gen: object) -> None:
    aclose = getattr(gen, "aclose", None)
    if aclose is not None:
        try:
            await aclose()
        except Exception:
            pass
