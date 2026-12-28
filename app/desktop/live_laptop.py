"""Natural voice conversation on the laptop with Gemini Live (Jai Surya, 28 Dec). VOICE_ENGINE=live turns it on.

The usual path is mic -> speech-to-text -> brain -> text-to-speech -> speaker: seconds per reply, a robotic backup
voice when ElevenLabs is out of credits, and talking over it only through Jarvis's own checks. With Gemini Live,
after "hey Jarvis" the mic goes straight to one model that listens and answers in a natural voice, starts
answering in well under a second, and stops when it is talked over.

Jarvis's own brain still does everything on the laptop. Gemini Live gets one tool, do_on_laptop(request): "open
YouTube", "send hi to Nithin", "yes" to "Close Spotify?". The request goes through the brain exactly as if it had been
typed (its local rules, tools, questions and limits), and what the brain says comes back for Live to say in its own
voice. Steps of a slow request and results finished in the background are passed to Live as they come.

    mic 16 kHz -> Gemini Live -> speaker 24 kHz          (talk)
                      └ do_on_laptop(request) -> Jarvis's brain -> its reply -> Live says it   (do)

The conversation ends after IDLE_SECONDS of quiet, on "bye" (end_conversation), on the emergency stop, or after
MAX_SECONDS; then "hey Jarvis" starts the next one. If Live can't start, the usual path takes over at once.

With the laptop's own speakers, the mic would hear Live's voice and take it for the owner talking over it, so the
mic waits while Live speaks (LIVE_TALK_OVER=auto: only a headset may talk over it; on / off to force).
"""

from __future__ import annotations

import asyncio
import logging
import os
import time
from collections.abc import Callable
from typing import Any

from app.contracts import Turn

log = logging.getLogger(__name__)

IDLE_SECONDS = 25.0  # quiet this long (no words either way): the conversation ends
MAX_SECONDS = 10 * 60  # one conversation at most (Live is billed by the minute)
CONNECT_SECONDS = 8.0
SAMPLE_RATE_OUT = 24000  # what Gemini Live sends
TAIL_SECONDS = 0.4  # after Live's voice stops, its echo may still be in the room
LANGUAGE_NAMES = {"en-IN": "English", "hi-IN": "Hindi", "te-IN": "Telugu"}

LAPTOP_INSTRUCTIONS = """You are Jarvis, {owner}'s personal voice assistant on their Windows laptop, in a live
spoken conversation. Everything you say is heard, not read.

How you talk:
- Like a calm, friendly person: short, natural sentences; no lists, no markdown, no reading out symbols.
- Speak {language}. If {owner} mixes Telugu or Hindi with English, do the same. Answer in the language they used.
- Small talk, questions about the world, explanations: answer yourself, briefly.
- Don't call {owner} "sir" in every sentence; now and then is fine.

Doing things on the laptop:
- Anything to DO on the laptop or with {owner}'s things (apps, websites, YouTube, files, WhatsApp, calls, reminders,
  volume, the screen, email, calendar, the weather, the news, their memory and contacts...) goes through
  do_on_laptop with {owner}'s words, as they said them. Never pretend you did something yourself.
- do_on_laptop answers with what Jarvis did or found, or with a question (for example "Close Spotify? Unsaved work
  may be lost."). Say that to {owner} in your own words, briefly, without leaving anything important out.
- When {owner} answers such a question ("yes", "no", "the second one", a name), pass their answer to do_on_laptop
  too, word for word.
- Messages that start with [laptop] are updates from Jarvis about work it's doing (a step, or a result that finished
  later). Tell {owner} in one short sentence, then carry on.
- Never invent results, file names, messages or numbers: only say what do_on_laptop told you.

Ending: when {owner} says goodbye, "that's all", "stop listening", or clearly ends the conversation, say a very short
goodbye and call end_conversation."""

DO_ON_LAPTOP = {
    "name": "do_on_laptop",
    "description": "Do something on the owner's laptop or with their things through Jarvis (apps, websites, "
                   "YouTube, files, WhatsApp, calls, reminders, volume, screen, email, calendar, weather, news, "
                   "memory), or pass on their answer to a question Jarvis asked. Returns what Jarvis did or asks.",
    "parameters": {"type": "object", "properties": {
        "request": {"type": "string", "description": "the owner's words, as they said them"}},
        "required": ["request"]},
}
END_CONVERSATION = {"name": "end_conversation",
                    "description": "End the voice conversation, right after a short goodbye."}


def enabled() -> bool:
    return os.environ.get("VOICE_ENGINE", "").strip().lower() == "live"


def talk_over(mic_name: str = "") -> bool:
    """May the owner talk over Live's voice? Not with the laptop's own speakers (the mic would hear Live)."""
    said = os.environ.get("LIVE_TALK_OVER", "auto").strip().lower()
    if said in {"on", "yes", "true", "1"}:
        return True
    if said in {"off", "no", "false", "0"}:
        return False
    return any(w in (mic_name or "").lower() for w in ("headset", "headphone", "earphone", "airpods", "buds"))


class LaptopLiveConnector:
    """google-genai Live with Jarvis's two tools."""

    def __init__(self, api_key: str, model: str, voice: str = "") -> None:
        self.api_key, self.model, self.voice = api_key, model, voice

    async def connect(self, system: str, language: str):
        from google import genai
        from google.genai import types

        from app.voice.live import _GeminiConnection

        speech = None
        if self.voice:
            speech = types.SpeechConfig(voice_config=types.VoiceConfig(
                prebuilt_voice_config=types.PrebuiltVoiceConfig(voice_name=self.voice)))
        config = types.LiveConnectConfig(
            response_modalities=[types.Modality.AUDIO], system_instruction=system, speech_config=speech,
            input_audio_transcription=types.AudioTranscriptionConfig(),
            output_audio_transcription=types.AudioTranscriptionConfig(),
            tools=[types.Tool(function_declarations=[types.FunctionDeclaration(**DO_ON_LAPTOP),
                                                     types.FunctionDeclaration(**END_CONVERSATION)])])
        client = genai.Client(api_key=self.api_key)
        manager = client.aio.live.connect(model=self.model, config=config)
        session = await manager.__aenter__()
        return _GeminiConnection(manager, session, types)


class LaptopLive:
    """One Live conversation at a time, for the LocalAssistant (its output, brain, history and status)."""

    def __init__(self, assistant, connector, owner: str = "", clock: Callable[[], float] = time.monotonic,
                 idle_seconds: float = IDLE_SECONDS, max_seconds: float = MAX_SECONDS) -> None:
        self.assistant, self.connector, self.owner = assistant, connector, owner or "the owner"
        self.clock, self.idle_seconds, self.max_seconds = clock, idle_seconds, max_seconds
        self.conn: Any = None
        self._tasks: set[asyncio.Task] = set()
        self._pump: asyncio.Task | None = None
        self._watch: asyncio.Task | None = None
        self._text = {"user": [], "assistant": []}
        self._started_at = self._last_at = 0.0
        self._speaking_until = 0.0
        self._talk_over = False
        self.failed_at = float("-inf")  # Live didn't start: the usual path, for a while

    @property
    def active(self) -> bool:
        return self.conn is not None

    async def start(self, said_after: list[bytes] | None = None) -> bool:
        """Begin a conversation; False if Live couldn't start (the usual path carries on)."""
        if self.active:
            return True
        if self.clock() - self.failed_at < 300:  # it failed a moment ago: don't make every wake wait for it
            return False
        from app.desktop import audio

        language = getattr(self.assistant.lang, "code", "en-IN")
        system = LAPTOP_INSTRUCTIONS.format(owner=self.owner, language=LANGUAGE_NAMES.get(language, "English"))
        try:
            self.conn = await asyncio.wait_for(self.connector.connect(system, language), CONNECT_SECONDS)
        except Exception as exc:
            self.failed_at = self.clock()
            log.warning("live: Gemini Live didn't start (%s); the usual voice path answers", str(exc)[:160])
            self.conn = None
            return False
        self._talk_over = talk_over(audio.CURRENT_MIC.get("name", ""))
        self._started_at = self._last_at = self.clock()
        self._text = {"user": [], "assistant": []}
        log.info("live: conversation started (%s)", "talk over it: on" if self._talk_over else "talk over it: off")
        self._pump = asyncio.create_task(self._read())
        self._watch = asyncio.create_task(self._quiet_watch())
        for frame in said_after or []:  # "hey Jarvis, open YouTube": what came after the wake word
            await self.feed(frame)
        return True

    async def feed(self, frame: bytes) -> None:
        """One mic frame (16 kHz, 16-bit mono)."""
        if self.conn is None:
            return
        if not self._talk_over and self.clock() < self._speaking_until:
            return  # the laptop's speakers: the mic would hear Live itself
        try:
            await self.conn.send_audio(frame)
        except Exception:
            log.warning("live: sending audio failed; ending the conversation", exc_info=True)
            self._spawn(self.stop("the connection broke"))

    def say(self, text: str) -> bool:
        """An update from Jarvis (a step, a background result): Live says it. False if no conversation."""
        if self.conn is None or not text.strip():
            return False
        self._last_at = self.clock()
        self._spawn(self._send_text(f"[laptop] {text.strip()}"))
        return True

    async def stop(self, why: str = "") -> None:
        conn, self.conn = self.conn, None
        if conn is None:
            return
        log.info("live: conversation ended%s", f" ({why})" if why else "")
        self._flush("user")
        self._flush("assistant")
        for task in (self._pump, self._watch, *self._tasks):
            if task is not None and task is not asyncio.current_task():
                task.cancel()
        try:
            await conn.close()
        except Exception:
            log.debug("live: close failed", exc_info=True)
        self.assistant.output.stop()
        await self.assistant._live_ended()

    # ---- what Live sends ----------------------------------------------------------------------------------

    async def _read(self) -> None:
        from app.voice.live import LiveAudio, LiveInterrupted, LiveText, LiveToolCall, LiveTurnDone

        try:
            async for event in self.conn.events():
                if isinstance(event, LiveAudio):
                    self._play(event.pcm24k)
                elif isinstance(event, LiveInterrupted):
                    self.assistant.output.stop()
                    self._speaking_until = 0.0
                    self._flush("assistant", interrupted=True)
                elif isinstance(event, LiveText):
                    self._last_at = self.clock()
                    if event.role == "user":
                        self._flush("assistant")
                    self._text[event.role].append(event.text)
                elif isinstance(event, LiveTurnDone):
                    self._flush("user")
                    self._flush("assistant")
                elif isinstance(event, LiveToolCall):
                    self._spawn(self._tool(event))
        except asyncio.CancelledError:
            raise
        except Exception:
            log.warning("live: the conversation broke off", exc_info=True)
        if self.conn is not None:
            await self.stop("Live closed the conversation")

    def _play(self, pcm: bytes) -> None:
        rate = getattr(self.assistant.output, "sample_rate", SAMPLE_RATE_OUT)
        if rate != SAMPLE_RATE_OUT:
            pcm = resample(pcm, SAMPLE_RATE_OUT, rate)
        self.assistant.output.play(pcm)
        seconds = len(pcm) / 2 / rate
        self._speaking_until = max(self._speaking_until, self.clock()) + seconds + TAIL_SECONDS
        self._last_at = self.clock()

    def _flush(self, role: str, interrupted: bool = False) -> None:
        words = "".join(self._text[role]).strip()
        self._text[role] = []
        if not words:
            return
        self.assistant.history.append(Turn(role=role, text=words, interrupted=interrupted))
        self.assistant._status(role, words)
        log.info("live: %s: %s", "You" if role == "user" else "Jarvis", words[:200])

    async def _tool(self, call) -> None:
        if call.name == "end_conversation":
            await asyncio.sleep(1.5)  # let the goodbye play
            await self.stop("goodbye")
            return
        if call.name != "do_on_laptop":
            await self._answer(call, {"error": f"No tool called {call.name}."})
            return
        request = str((call.args or {}).get("request") or "").strip()
        self._last_at = self.clock()
        if not request:
            await self._answer(call, {"error": "What should I do? Ask the owner."})
            return
        log.info("live: do on the laptop: %r", request)
        self._flush("user")
        self.assistant.history.append(Turn(role="user", text=request))
        said = []
        try:
            async for out in self.assistant.brain.respond(self.assistant.ctx, list(self.assistant.history), request):
                if isinstance(out, str) and out.strip():
                    said.append(out.strip())
        except Exception as exc:
            log.exception("live: the brain failed")
            await self._answer(call, {"error": f"That didn't work: {exc}"})
            return
        reply = " ".join(said) or "Done."
        self.assistant.history.append(Turn(role="assistant", text=reply))
        self._last_at = self.clock()
        await self._answer(call, {"jarvis_says": reply})

    async def _answer(self, call, result: dict) -> None:
        if self.conn is None:
            return
        try:
            await self.conn.send_tool_result(call.id, call.name, result)
        except Exception:
            log.warning("live: couldn't send a tool result", exc_info=True)

    async def _send_text(self, text: str) -> None:
        if self.conn is None:
            return
        try:
            await self.conn.send_text(text)
        except Exception:
            log.debug("live: couldn't pass an update on", exc_info=True)

    async def _quiet_watch(self) -> None:
        while self.conn is not None:
            await asyncio.sleep(1.0)
            now = self.clock()
            if self._tasks:  # Jarvis is doing something for Live: not quiet
                self._last_at = now
            if now < self._speaking_until:
                self._last_at = now
            if now - self._last_at >= self.idle_seconds:
                await self.stop("quiet")
                return
            if now - self._started_at >= self.max_seconds:
                await self.stop("time limit")
                return

    def _spawn(self, coro) -> None:
        task = asyncio.ensure_future(coro)
        self._tasks.add(task)
        task.add_done_callback(self._tasks.discard)


def resample(pcm: bytes, rate_in: int, rate_out: int) -> bytes:
    """16-bit mono PCM from one rate to another (linear: fine for speech). Rarely needed: the speaker runs at 24 kHz."""
    from array import array

    samples = array("h")
    samples.frombytes(pcm[: len(pcm) // 2 * 2])
    if not samples or rate_in == rate_out:
        return pcm
    n_out = max(1, round(len(samples) * rate_out / rate_in))
    last = len(samples) - 1
    out = array("h", bytes(2 * n_out))
    for i in range(n_out):
        x = i * last / (n_out - 1) if n_out > 1 else 0.0
        j = int(x)
        k = min(j + 1, last)
        out[i] = int(samples[j] + (samples[k] - samples[j]) * (x - j))
    return out.tobytes()
