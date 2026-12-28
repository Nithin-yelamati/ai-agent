"""Faster calls with Gemini Live (Nithin). Turned on with CALL_ENGINE=live.

The normal call path is Twilio audio -> speech-to-text -> brain (Gemini, text) -> text-to-speech -> Twilio,
which costs a few seconds per reply. Gemini Live takes the caller's audio and answers with audio in one
model, so replies start much sooner, and it handles "talking over" by itself.

Used for calls Jarvis makes FOR the owner ("call Hemanth and ask if he's free at 6"): the other person
only ever talks to a tool-less prompt, as in the normal task-call path. The owner's own calls (PIN,
laptop and tools) keep the normal path.

    Twilio Media Stream (8k mu-law) <-> LiveSession <-> Gemini Live (16k PCM in / 24k PCM out)

What's said in both directions comes back as text (transcriptions); those turns are saved like any
other call, so the summary to the owner, retries and reports work unchanged. If Gemini Live can't
start, the session saves mode=simple and closes; the TwiML's <Redirect> then carries the call on in
the normal way (app/voice/container.py).
"""

from __future__ import annotations

import asyncio
import base64
import logging
from dataclasses import dataclass, field
from typing import AsyncIterator, Awaitable, Callable, Protocol

from app.contracts import CallContext, Turn
from app.db.call_store import CallStore
from app.voice.calls import CallFinalizer, context_from_record
from app.voice.languages import Language, get_language
from app.voice.latency import ReplyClock
from app.voice.phone_audio import pcm24k_to_ulaw8k, ulaw8k_to_pcm16k
from app.voice.security import StreamTokens
from app.voice.twilio_rest import Telephony

log = logging.getLogger(__name__)

SendJson = Callable[[dict], Awaitable[None]]
MAX_CALL_SECONDS = 5 * 60  # a task call is a short chat; never run up a bill on a stuck line
HANGUP_GRACE_SECONDS = 6  # after end_call, wait at most this long for the goodbye to play
LANGUAGE_NAMES = {"en-IN": "English", "hi-IN": "Hindi", "te-IN": "Telugu"}

LIVE_TASK_INSTRUCTIONS = """You are {owner}'s AI assistant, on a phone call you made for {owner}.
The reason for the call: "{task}"

You speak out loud on a phone line. Speak {language} (the other person may mix in English; that's fine).
- Start by greeting them, saying you are {owner}'s AI assistant, and saying or asking the above.
- Keep it short and natural: one or two short sentences at a time, then let them talk.
- If they ask something back ("who is this?", "why?"), answer it (you are {owner}'s AI assistant; the
  reason is above), then gently come back to the question. A question back is not a refusal.
- If they want to tell {owner} something, listen, repeat it back briefly, and say you will pass it on.
- Don't share anything about {owner} beyond this task. Don't agree to anything on {owner}'s behalf
  (meetings, money, promises); say you will tell {owner}.
- The line can be noisy: if you didn't catch something, ask them to say it again.
- Once you have their answer, briefly confirm it and ask if there is anything else for {owner}.
- When they're done ("no", "that's all", goodbye), or clearly don't want to talk: thank them warmly in
  one sentence, then call end_call."""

KICKOFF = "The call has just connected and they said hello. Start now."

END_CALL_TOOL = {
    "name": "end_call",
    "description": "Hang up the phone call. Call it right after your goodbye sentence.",
}


# ---- what Gemini Live sends back ---------------------------------------------------------

@dataclass
class LiveAudio:
    pcm24k: bytes


@dataclass
class LiveText:
    role: str  # "user" (what they said) | "assistant" (what Jarvis said)
    text: str


@dataclass
class LiveToolCall:
    id: str
    name: str
    args: dict = field(default_factory=dict)  # the laptop's do_on_laptop(request=...) needs them


class LiveInterrupted:
    """They talked over Jarvis: stop playing what's queued."""


class LiveTurnDone:
    """Jarvis finished a reply."""


LiveEvent = LiveAudio | LiveText | LiveToolCall | LiveInterrupted | LiveTurnDone


class LiveConnection(Protocol):
    async def send_audio(self, pcm16k: bytes) -> None: ...
    async def send_text(self, text: str) -> None: ...
    async def send_tool_result(self, call_id: str, name: str, result: dict) -> None: ...
    def events(self) -> AsyncIterator[LiveEvent]: ...
    async def close(self) -> None: ...


class LiveConnector(Protocol):
    async def connect(self, system: str, language: str) -> LiveConnection: ...


# ---- the real thing: google-genai ---------------------------------------------------------

class GeminiLiveConnector:
    def __init__(self, api_key: str, model: str) -> None:
        self.api_key, self.model = api_key, model

    async def connect(self, system: str, language: str) -> LiveConnection:
        from google import genai
        from google.genai import types

        client = genai.Client(api_key=self.api_key)
        config = types.LiveConnectConfig(
            response_modalities=[types.Modality.AUDIO],
            system_instruction=system,
            input_audio_transcription=types.AudioTranscriptionConfig(),
            output_audio_transcription=types.AudioTranscriptionConfig(),
            tools=[types.Tool(function_declarations=[types.FunctionDeclaration(**END_CALL_TOOL)])],
        )
        manager = client.aio.live.connect(model=self.model, config=config)
        session = await manager.__aenter__()
        return _GeminiConnection(manager, session, types)


class _GeminiConnection:
    def __init__(self, manager, session, types) -> None:
        self._manager, self._session, self._types = manager, session, types

    async def send_audio(self, pcm16k: bytes) -> None:
        await self._session.send_realtime_input(
            audio=self._types.Blob(data=pcm16k, mime_type="audio/pcm;rate=16000"))

    async def send_text(self, text: str) -> None:
        await self._session.send_realtime_input(text=text)

    async def send_tool_result(self, call_id: str, name: str, result: dict) -> None:
        await self._session.send_tool_response(function_responses=[
            self._types.FunctionResponse(id=call_id, name=name, response=result)])

    async def events(self) -> AsyncIterator[LiveEvent]:
        while True:  # receive() ends after each model turn; the session goes on
            async for msg in self._session.receive():
                for event in translate(msg):
                    yield event

    async def close(self) -> None:
        await self._manager.__aexit__(None, None, None)


def translate(msg) -> list[LiveEvent]:
    """One google-genai LiveServerMessage -> our events (one message can carry several parts)."""
    out: list[LiveEvent] = []
    content = getattr(msg, "server_content", None)
    if content is not None:
        if getattr(content, "interrupted", False):
            out.append(LiveInterrupted())
        heard = getattr(content, "input_transcription", None)
        if heard is not None and getattr(heard, "text", None):
            out.append(LiveText("user", heard.text))
        turn = getattr(content, "model_turn", None)
        for part in getattr(turn, "parts", None) or []:
            blob = getattr(part, "inline_data", None)
            if blob is not None and blob.data:
                out.append(LiveAudio(blob.data))
        said = getattr(content, "output_transcription", None)
        if said is not None and getattr(said, "text", None):
            out.append(LiveText("assistant", said.text))
        if getattr(content, "turn_complete", False):
            out.append(LiveTurnDone())
    tool_call = getattr(msg, "tool_call", None)
    for call in getattr(tool_call, "function_calls", None) or []:
        out.append(LiveToolCall(call.id or "", call.name, dict(getattr(call, "args", None) or {})))
    return out


# ---- one phone call ----------------------------------------------------------------------

class LiveSession:
    """Same shape as RealtimeSession (handle / close), for calls in mode "live"."""

    def __init__(self, *, connector: LiveConnector, store: CallStore, telephony: Telephony,
                 tokens: StreamTokens, finalizer: CallFinalizer, send: SendJson, owner: str,
                 max_seconds: float = MAX_CALL_SECONDS, hangup_grace: float = HANGUP_GRACE_SECONDS) -> None:
        self.connector, self.store, self.telephony = connector, store, telephony
        self.tokens, self.finalizer, self._send = tokens, finalizer, send
        self.owner, self.max_seconds, self.hangup_grace = owner, max_seconds, hangup_grace
        self.ctx: CallContext | None = None
        self.lang: Language | None = None
        self.stream_sid: str | None = None
        self.twilio_sid: str | None = None
        self.history: list[Turn] = []
        self._conn: LiveConnection | None = None
        self._pump: asyncio.Task | None = None
        self._timers: list[asyncio.Task] = []
        self._text = {"user": [], "assistant": []}
        self._clock = ReplyClock()
        self._reply_delay: float | None = None
        self._pending_marks: set[str] = set()
        self._mark_seq = 0
        self._hangup_requested = False
        self._hung_up = False
        self._closed = False
        self.fell_back = False

    # ---- Twilio messages -------------------------------------------------

    async def handle(self, msg: dict) -> None:
        event = msg.get("event")
        if event == "start":
            await self._on_start(msg["start"])
        elif event == "media" and self._conn is not None and not self._hangup_requested:
            ulaw = base64.b64decode(msg["media"]["payload"])
            try:
                await self._conn.send_audio(ulaw8k_to_pcm16k(ulaw))
            except Exception:
                log.exception("live: sending audio failed")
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
        system = LIVE_TASK_INSTRUCTIONS.format(
            owner=self.owner, task=self.ctx.task or "",
            language=LANGUAGE_NAMES.get(self.lang.code, self.lang.code))
        try:
            self._conn = await asyncio.wait_for(self.connector.connect(system, self.lang.code), timeout=10)
            await self._conn.send_text(KICKOFF)
        except Exception as exc:
            log.warning("live: Gemini Live didn't start (%s); this call carries on the normal way", exc)
            await self._fall_back()
            return
        self._pump = asyncio.create_task(self._read_events())
        self._timers.append(asyncio.create_task(self._time_limit()))

    async def _fall_back(self) -> None:
        """Save mode=simple and end the stream: the TwiML's <Redirect> picks the call up again."""
        assert self.ctx is not None
        self.fell_back = True
        if self._conn is not None:
            try:
                await self._conn.close()
            except Exception:
                pass
            self._conn = None
        await self.store.update_call(self.ctx.call_id, mode="simple")
        self._closed = True  # no finalize: the call isn't over, it continues in simple mode
        raise StreamDone()

    # ---- Gemini Live events ----------------------------------------------

    async def _read_events(self) -> None:
        assert self._conn is not None
        try:
            async for event in self._conn.events():
                await self._on_event(event)
        except asyncio.CancelledError:
            raise
        except Exception:
            log.exception("live: the Gemini Live connection broke")
            await self._flush_text()
            self._hangup_requested = True
            await self._hang_up_now()

    async def _on_event(self, event: LiveEvent) -> None:
        if isinstance(event, LiveAudio):
            delay = self._clock.first_sound()
            if delay is not None:
                self._reply_delay = delay
            await self._play(pcm24k_to_ulaw8k(event.pcm24k))
        elif isinstance(event, LiveText):
            if event.role == "user":
                await self._flush_role("assistant")  # they spoke: what Jarvis said before is a turn
                self._clock.heard()
            self._text[event.role].append(event.text)
        elif isinstance(event, LiveInterrupted):
            self._pending_marks.clear()
            await self._send({"event": "clear", "streamSid": self.stream_sid})
        elif isinstance(event, LiveTurnDone):
            await self._flush_text()
            await self._mark()
        elif isinstance(event, LiveToolCall):
            if event.name == "end_call":
                self._hangup_requested = True
                try:
                    assert self._conn is not None
                    await self._conn.send_tool_result(event.id, event.name, {"ok": True})
                except Exception:
                    pass
                self._timers.append(asyncio.create_task(self._hang_up_after(self.hangup_grace)))
                await self._mark()
                await self._maybe_hangup()

    async def _play(self, ulaw: bytes) -> None:
        if ulaw:
            await self._send({"event": "media", "streamSid": self.stream_sid,
                              "media": {"payload": base64.b64encode(ulaw).decode()}})

    async def _mark(self) -> None:
        self._mark_seq += 1
        name = f"m{self._mark_seq}"
        self._pending_marks.add(name)
        await self._send({"event": "mark", "streamSid": self.stream_sid, "mark": {"name": name}})

    # ---- transcript ------------------------------------------------------

    async def _flush_role(self, role: str) -> None:
        text = "".join(self._text[role]).strip()
        self._text[role] = []
        if text and self.ctx is not None:
            delay = None
            if role == "assistant":
                delay, self._reply_delay = self._reply_delay, None
            turn = Turn(role=role, text=" ".join(text.split()), delay=delay)
            self.history.append(turn)
            await self.store.add_turn(self.ctx.call_id, turn)

    async def _flush_text(self) -> None:
        await self._flush_role("user")  # their words came before Jarvis's answer
        await self._flush_role("assistant")

    # ---- ending ----------------------------------------------------------

    async def _maybe_hangup(self) -> None:
        """Hang up once the goodbye has finished playing on the phone."""
        if self._hangup_requested and not self._pending_marks:
            await self._hang_up_now()

    async def _hang_up_after(self, seconds: float) -> None:
        await asyncio.sleep(seconds)
        await self._hang_up_now()

    async def _time_limit(self) -> None:
        await asyncio.sleep(self.max_seconds)
        log.warning("live: call %s hit the %ss limit", self.ctx and self.ctx.call_id, self.max_seconds)
        self._hangup_requested = True
        await self._hang_up_now()

    async def _hang_up_now(self) -> None:
        if self._hung_up:
            return
        self._hung_up = True
        if self.twilio_sid:
            try:
                await self.telephony.hangup(self.twilio_sid)
            except Exception:
                log.exception("live: hangup failed")

    async def wait_idle(self) -> None:
        """Let queued events play out (used by tests)."""
        if self._pump is not None:
            await asyncio.gather(self._pump, return_exceptions=True)

    async def close(self) -> None:
        if self._closed:
            return
        self._closed = True
        for task in [*self._timers, self._pump]:
            if task is not None and task is not asyncio.current_task() and not task.done():
                task.cancel()
        if self._conn is not None:
            try:
                await self._conn.close()
            except Exception:
                log.exception("live: closing Gemini Live failed")
        await self._flush_text()
        if self.ctx is not None:
            await self.finalizer.finalize(self.ctx.call_id, "completed")


class StreamDone(Exception):
    """Raised from handle() to end the media stream without an error (the call goes on in simple mode)."""
