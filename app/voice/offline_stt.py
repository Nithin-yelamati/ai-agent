"""Hearing with no internet: Vosk speech recognition on the laptop, used when Deepgram can't be reached.

Deepgram (cloud) stays first: it is far more accurate. If connecting to it fails (no internet, outage),
the laptop's microphone goes to Vosk instead, so "hey Jarvis, volume 40" still works and the offline brain
(app/desktop/offline.py) answers. After a failure Deepgram is skipped for RETRY_AFTER seconds, so each
wake doesn't wait for another failed connection first.

Setup (once; about 40-60 MB per language):
    pip install vosk
    Download a small model from https://alphacephei.com/vosk/models and unzip it so the folder
    <data dir>/vosk/en (or hi, te...) holds its "am" and "conf" folders. Indian English:
    vosk-model-small-en-in-0.4; Hindi: vosk-model-small-hi-0.22; Telugu: vosk-model-small-te-0.42.
In auto language mode every installed language listens at once (MultiSession); the Telugu and Hindi
models are limited to their offline commands' words for the command check, like English.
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
# In a conversation already heard offline, try Deepgram again this soon (in the background, while Jarvis replies).
BACK_ONLINE_AFTER = 10.0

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


def command_words(language: str) -> str | None:
    """The words a model's second recognizer is limited to: the English list, or for Telugu / Hindi every word
    in their offline commands (app/desktop/offline.SPOKEN_FAST), so the two never drift apart."""
    if language in COMMAND_WORDS:
        return COMMAND_WORDS[language]
    script = {"te": "\u0c00-\u0c7f", "hi": "\u0900-\u097f"}.get(language)
    if script is None:
        return None
    import re

    from app.desktop.offline import SPOKEN_FAST

    words = {w.strip("\u200c") for pattern, _ in SPOKEN_FAST for w in re.findall(f"[{script}\u200c]+", pattern.pattern)}
    words = {w for w in words if len(w) > 1 and "\u200c" not in w}  # not "అన్‌" from "అన్‌?మ్యూట్"
    return " ".join(sorted(words)) or None


def understood_in(language: str):
    """Is this text an offline command? English: the offline commands; Telugu / Hindi: their spoken ones."""
    if language in ("te", "hi"):
        from app.desktop.offline import spoken_fast

        return lambda text: spoken_fast(text) is not None
    return None  # pick_text's default: app.desktop.offline.understands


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
        if (language or "").split("-")[0].lower() in ("multi", "auto", ""):
            languages = installed_models()
            if len(languages) > 1:  # English, Telugu, Hindi... all hear it; the one that's a command wins
                order = sorted(languages, key=lambda k: LANGUAGE_ORDER.index(k) if k in LANGUAGE_ORDER else 99)
                return await MultiSession.open(self, order, on_event, sample_rate)
        path = model_dir(language)
        if path is None:
            raise RuntimeError("no offline speech model (see app/voice/offline_stt.py)")
        return await self._session(path, on_event, sample_rate)

    async def _session(self, path: Path, on_event: OnEvent, sample_rate: int) -> VoskSession:
        if path not in self._models:
            kept = _CHECKER["model"] if path.name == "en" and self._load_model is _vosk_model else None
            self._models[path] = kept or await asyncio.to_thread(self._load_model, path)
        words = command_words(path.name)
        if path.name in COMMANDS_ONLY and words:
            # Offline, Telugu / Hindi are understood only as commands, so one recognizer limited to their words
            # is enough (11/11 and 10/10 on spoken commands, against 6/11 and 6/10 for the open one) and costs
            # far less than two. Other speech comes out as "[unk]", which is dropped.
            recognizer = self._make_recognizer(self._models[path], sample_rate, words)
            return VoskSession(recognizer, on_event, None, understood_in(path.name), drop_unknown=True)
        recognizer = self._make_recognizer(self._models[path], sample_rate)
        commands = self._make_recognizer(self._models[path], sample_rate, words) if words else None
        return VoskSession(recognizer, on_event, commands, understood_in(path.name))


COMMANDS_ONLY = ("te", "hi")  # languages whose offline model only listens for the offline commands' words


# Auto mode: which language's command wins when more than one model heard one (English first: its model
# rarely turns Telugu or Hindi into an English command; then the owner's Telugu).
LANGUAGE_ORDER = ["en", "te", "hi"]
MULTI_GRACE = 0.7  # seconds to wait for the other models' final words after the first one's


class MultiSession:
    """Several languages' models hear the same audio. Each ends its sentence on its own; once all have (or
    MULTI_GRACE after the first), the first text that is an offline command in its language is the one
    heard, else the first language's text. Partial words come from the first language only."""

    def __init__(self, on_event: OnEvent, languages: list[str], clock=None) -> None:
        self.on_event, self.languages = on_event, languages
        self.sessions: dict[str, VoskSession] = {}
        self._finals: dict[str, str] = {}
        self._decide: asyncio.Task | None = None
        self.closed = False

    @classmethod
    async def open(cls, stt: VoskSTT, languages: list[str], on_event: OnEvent, sample_rate: int) -> MultiSession:
        from app.tools._shell import data_dir

        self = cls(on_event, languages)
        for lang in languages:
            self.sessions[lang] = await stt._session(data_dir() / "vosk" / lang, self._heard(lang), sample_rate)
        return self

    def _heard(self, lang: str) -> OnEvent:
        async def on_event(event) -> None:
            if not isinstance(event, Transcript):
                return
            if not event.is_final:
                if lang == self.languages[0]:
                    await self.on_event(event)
                return
            self._finals[lang] = event.text
            if len(self._finals) == len(self.sessions):
                await self._choose()
            elif self._decide is None:
                self._decide = asyncio.ensure_future(self._choose_later())
        return on_event

    async def _choose_later(self) -> None:
        await asyncio.sleep(MULTI_GRACE)
        await self._choose()

    async def _choose(self) -> None:
        if self._decide is not None and self._decide is not asyncio.current_task():
            self._decide.cancel()
        self._decide = None
        finals, self._finals = self._finals, {}
        text = choose(finals, self.languages)
        if text and not self.closed:
            await self.on_event(Transcript(text, is_final=True, speech_final=True))

    async def send(self, audio: bytes) -> None:
        if not self.closed:
            await asyncio.gather(*(s.send(audio) for s in self.sessions.values()))

    async def close(self) -> None:
        self.closed = True
        if self._decide is not None:
            self._decide.cancel()
        for s in self.sessions.values():
            await s.close()


def choose(finals: dict[str, str], languages: list[str]) -> str:
    """The text that was heard: the first language (in order) whose words are one of its offline commands,
    else the first language's words, else whatever any model heard."""
    from app.desktop.offline import understands

    for lang in languages:
        text = finals.get(lang, "")
        check = understood_in(lang) or understands
        if text and check(text):
            return text
    return finals.get(languages[0]) or next((t for t in finals.values() if t), "")


class VoskSession:
    def __init__(self, recognizer, on_event: OnEvent, commands=None, understood=None, drop_unknown=False) -> None:
        self.recognizer, self.on_event, self.commands = recognizer, on_event, commands
        self.understood, self.drop_unknown = understood, drop_unknown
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
                if self.drop_unknown:
                    text = " ".join(w for w in text.split() if w != UNKNOWN)
                if self.commands is not None:
                    parts = [*self._command_parts, json.loads(self.commands.FinalResult()).get("text", "")]
                    self._command_parts = []
                    self.commands.Reset()
                    text = pick_text(text, " ".join(p for p in parts if p).strip(), self.understood)
                self._partial = ""
                if text:
                    await self.on_event(Transcript(text, is_final=True, speech_final=True))
                return
            partial = json.loads(self.recognizer.PartialResult()).get("partial", "").strip()
            if self.drop_unknown:
                partial = " ".join(w for w in partial.split() if w != UNKNOWN)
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
        self._offline_session, self._offline_since = None, 0.0

    def should_reopen(self, session) -> bool:
        """Is this the offline session, and time to try Deepgram again? One session lasts a whole conversation
        (18 Dec: one timeout, and 'open WhatsApp' was heard as 'trap', 'oh pedro'... until the end of it).
        Yes means the next open() tries Deepgram first."""
        if self.primary is None or session is None or session is not self._offline_session \
                or self.clock() - self._offline_since < BACK_ONLINE_AFTER:
            return False
        self._skip_until = 0.0
        return True

    async def open(self, language: str, model: str, on_event: OnEvent, **kwargs):
        if self.primary is not None and self.clock() >= self._skip_until:
            try:
                return await asyncio.wait_for(self.primary.open(language, model, on_event, **kwargs),
                                              timeout=CONNECT_TIMEOUT)
            except Exception as exc:
                self._skip_until = self.clock() + RETRY_AFTER
                log.warning("speech-to-text: Deepgram unreachable (%s); listening offline for %d s",
                            (str(exc).splitlines() or [type(exc).__name__])[0][:120], RETRY_AFTER)
        session = await self.offline.open(language, model, on_event, **kwargs)
        self._offline_session, self._offline_since = session, self.clock()
        return session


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


_CHECKER: dict = {"model": None, "off": False}  # the English model, kept for short checks (the wake word)


def hears(pcm: bytes, phrases: list[str]) -> str | None:
    """Which of these phrases the offline model hears in 16 kHz sound ('' for none); None if it isn't installed."""
    if _CHECKER["off"]:
        return None
    try:
        import vosk

        if _CHECKER["model"] is None:
            path = model_dir("en")
            if path is None or path.name != "en":
                raise RuntimeError("no English model")
            _CHECKER["model"] = _vosk_model(path)
        recognizer = vosk.KaldiRecognizer(_CHECKER["model"], 16000, json.dumps([*phrases, UNKNOWN]))
        recognizer.AcceptWaveform(pcm)
        return json.loads(recognizer.FinalResult()).get("text", "")
    except Exception as exc:
        log.info("no offline check of the wake word: %s", exc)
        _CHECKER["off"] = True
        return None


def _vosk_recognizer(model, sample_rate: int, words: str = ""):
    import vosk

    if words:
        # ensure_ascii=False: Vosk doesn't decode "\u0c35" escapes, so Telugu / Hindi words would all be "missing"
        return vosk.KaldiRecognizer(model, sample_rate, json.dumps([words, UNKNOWN], ensure_ascii=False))
    return vosk.KaldiRecognizer(model, sample_rate)
