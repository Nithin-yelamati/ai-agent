"""Hearing with no internet: Vosk speech recognition on the laptop, used when Deepgram can't be reached.

Deepgram (cloud) stays first: it is far more accurate. If connecting to it fails (no internet, outage),
the laptop's microphone goes to Vosk instead, so "hey Jarvis, volume 40" still works and the offline brain
(app/desktop/offline.py) answers. After a failure Deepgram is skipped for RETRY_AFTER seconds, so each
wake doesn't wait for another failed connection first.

Setup (once; about 40 MB per language):
    pip install vosk
    Download a small model from https://alphacephei.com/vosk/models and unzip it so the folder
    <data dir>/vosk/en (or hi, te...) holds its "am" and "conf" folders. Indian English:
    vosk-model-small-en-in-0.4; Hindi: vosk-model-small-hi-0.22.
Nothing changes until both are there.
"""

from __future__ import annotations

import asyncio
import json
import logging
import time
from pathlib import Path

from app.voice.stt import OnEvent, Transcript

log = logging.getLogger(__name__)

RETRY_AFTER = 60.0  # seconds to go straight to Vosk after Deepgram failed
CONNECT_TIMEOUT = 5.0

# The small models mishear numbers ("volume to forty" -> "volume three forty four day"). A second
# recognizer limited to the offline commands' words hears those right, but it also forces other speech into
# those words ("call mother" -> "copy louder"). So its answer is used only when the open recognizer's isn't
# a command the offline brain understands and its own is ("remind me to call Amma" keeps the open words).
_NUMBERS = ("zero one two three four five six seven eight nine ten eleven twelve thirteen fourteen fifteen "
            "sixteen seventeen eighteen nineteen twenty thirty forty fifty sixty seventy eighty ninety hundred")
COMMAND_WORDS = {"en": (
    "hey jarvis set the volume to turn it up down louder quieter mute pause play resume stop next previous "
    "song track open close switch chrome youtube brave edge calculator what's what is time date day today "
    "battery how much charging lock screen take a screenshot brightness brighter dimmer listening for minutes "
    "minute hour an half copy paste undo save remind me in at note to do add percent full and go back "
    "reload scroll zoom new tab " + _NUMBERS)}
UNKNOWN = "[unk]"


def pick_text(open_text: str, command_text: str, understood=None) -> str:
    """The command recognizer's words only when they are a command and the open recognizer's aren't."""
    if understood is None:
        from app.desktop.offline import understands as understood
    words = command_text.split()
    while words and words[0] == UNKNOWN:  # a sound before the command
        words.pop(0)
    command = " ".join(words)
    if UNKNOWN in words or not command or understood(open_text) or not understood(command):
        return open_text
    return command


def model_dir(language: str) -> Path | None:
    """<data dir>/vosk/<xx> for the language ("te-IN" -> te), else the English one, else None."""
    from app.tools._shell import data_dir

    base = data_dir() / "vosk"
    short = (language or "en").split("-")[0].lower()
    for name in dict.fromkeys([short if short != "multi" else "en", "en"]):
        path = base / name
        if (path / "am").is_dir() or (path / "conf").is_dir():
            return path
    return None


class VoskSTT:
    """STTProvider on the laptop. Models load once per language and are kept."""

    def __init__(self, load_model=None, make_recognizer=None) -> None:
        self._load_model = load_model or _vosk_model
        self._make_recognizer = make_recognizer or _vosk_recognizer
        self._models: dict[Path, object] = {}

    async def open(self, language: str, model: str, on_event: OnEvent, *, encoding: str = "linear16",
                   sample_rate: int = 16000, keyterms: list[str] | None = None) -> VoskSession:
        if encoding != "linear16":
            raise ValueError("offline speech recognition needs 16-bit PCM (the laptop microphone)")
        path = model_dir(language)
        if path is None:
            raise RuntimeError("no offline speech model (see app/voice/offline_stt.py)")
        if path not in self._models:
            self._models[path] = await asyncio.to_thread(self._load_model, path)
        recognizer = self._make_recognizer(self._models[path], sample_rate)
        words = COMMAND_WORDS.get(path.name)
        commands = self._make_recognizer(self._models[path], sample_rate, words) if words else None
        return VoskSession(recognizer, on_event, commands)


class VoskSession:
    def __init__(self, recognizer, on_event: OnEvent, commands=None) -> None:
        self.recognizer, self.on_event, self.commands = recognizer, on_event, commands
        self._command_parts: list[str] = []
        self._lock = asyncio.Lock()  # FIFO: audio is recognised in the order it was sent
        self._partial = ""
        self.closed = False

    async def send(self, audio: bytes) -> None:
        if self.closed:
            return
        async with self._lock:
            ended = await asyncio.to_thread(self._accept, audio)
            if ended:
                text = json.loads(self.recognizer.Result()).get("text", "").strip()
                if self.commands is not None:
                    parts = [*self._command_parts, json.loads(self.commands.FinalResult()).get("text", "")]
                    self._command_parts = []
                    self.commands.Reset()
                    text = pick_text(text, " ".join(p for p in parts if p).strip())
                self._partial = ""
                if text:
                    await self.on_event(Transcript(text, is_final=True, speech_final=True))
                return
            partial = json.loads(self.recognizer.PartialResult()).get("partial", "").strip()
            if partial and partial != self._partial:
                self._partial = partial
                await self.on_event(Transcript(partial, is_final=False))

    def _accept(self, audio: bytes) -> bool:
        if self.commands is not None and self.commands.AcceptWaveform(audio):
            self._command_parts.append(json.loads(self.commands.Result()).get("text", ""))
        return self.recognizer.AcceptWaveform(audio)

    async def close(self) -> None:
        self.closed = True


class FallbackSTT:
    """Deepgram first; Vosk when Deepgram can't be reached."""

    def __init__(self, primary, offline, clock=time.monotonic) -> None:
        self.primary, self.offline, self.clock = primary, offline, clock
        self._skip_until = 0.0

    async def open(self, language: str, model: str, on_event: OnEvent, **kwargs):
        if self.primary is not None and self.clock() >= self._skip_until:
            try:
                return await asyncio.wait_for(self.primary.open(language, model, on_event, **kwargs),
                                              timeout=CONNECT_TIMEOUT)
            except Exception as exc:
                self._skip_until = self.clock() + RETRY_AFTER
                log.warning("speech-to-text: Deepgram unreachable (%s); listening offline for %d s",
                            (str(exc).splitlines() or [type(exc).__name__])[0][:120], RETRY_AFTER)
        return await self.offline.open(language, model, on_event, **kwargs)


def with_offline_stt(stt):
    """Wrap Deepgram with Vosk when vosk is installed and a model is in place; otherwise unchanged."""
    try:
        import vosk  # noqa: F401
    except ImportError:
        log.info("offline listening is off (pip install vosk, then a model: see app/voice/offline_stt.py)")
        return stt
    if not installed_models():
        log.info("offline listening is off: no Vosk model in <data dir>/vosk/<language>")
        return stt
    log.info("offline listening ready (%s)", ", ".join(installed_models()))
    return FallbackSTT(stt, VoskSTT())


def installed_models() -> list[str]:
    """Languages with a Vosk model in <data dir>/vosk/<xx>."""
    from app.tools._shell import data_dir

    base = data_dir() / "vosk"
    if not base.is_dir():
        return []
    return sorted(p.name for p in base.iterdir() if (p / "am").is_dir() or (p / "conf").is_dir())


def _vosk_model(path: Path):
    import vosk

    vosk.SetLogLevel(-1)
    return vosk.Model(str(path))


def _vosk_recognizer(model, sample_rate: int, words: str = ""):
    import vosk

    if words:
        return vosk.KaldiRecognizer(model, sample_rate, json.dumps([words, UNKNOWN]))
    return vosk.KaldiRecognizer(model, sample_rate)
