"""Jarvis keeps talking on the laptop when ElevenLabs can't (free credits used up, no key...).

ElevenLabs is tried first (Jarvis's own voice). If it refuses before saying anything, the sentence
is spoken with the free voice instead: Microsoft's neural voices through edge-tts (male: Telugu
Mohan, English Prabhat, Hindi Madhur; app/tools/telegram_voice.EdgeVoice), decoded from MP3 to the
PCM the laptop speaker plays (the miniaudio package). After a refusal ElevenLabs is skipped for a
while, so every sentence doesn't wait for another "401" first.
"""

from __future__ import annotations

import array
import asyncio
import hashlib
import logging
import re
import time
from collections import OrderedDict

log = logging.getLogger(__name__)

PREPARE_EVERY = 1.0  # seconds between the sentences fetched in the background
CHUNK = 4096  # bytes of PCM per piece handed to the speaker
# Why ElevenLabs last refused (for "Jarvis, check yourself"); empty while it speaks.
voice_state: dict = {"refused_at": None, "reason": ""}
NO_CREDITS_SECONDS = 24 * 3600.0  # its credits are used up: asking every 10 minutes only delays a reply by a second
SKIP_SECONDS = 600.0  # after ElevenLabs refuses, use the free voice for 10 minutes before trying again


def mp3_to_pcm(mp3: bytes, rate: int) -> bytes:
    """16-bit mono PCM at `rate` (what LOCAL_TTS_SAMPLE_RATE speakers play)."""
    import miniaudio

    decoded = miniaudio.decode(mp3, output_format=miniaudio.SampleFormat.SIGNED16, nchannels=1, sample_rate=rate)
    return decoded.samples.tobytes()


QUIET = 200  # 16-bit samples below this are silence
KEEP_BEFORE, KEEP_AFTER = 0.04, 0.2  # seconds of silence left around a sentence


def trim(pcm: bytes, rate: int) -> bytes:
    """Without the silence the free voice puts around every sentence: 0.15 s before and 0.9-1.3 s after (measured
    19 Dec), during which Jarvis seemed deaf."""
    samples = array.array("h", pcm[:len(pcm) // 2 * 2])
    first = next((i for i, s in enumerate(samples) if abs(s) > QUIET), None)
    if first is None:
        return pcm
    last = next(i for i in range(len(samples) - 1, -1, -1) if abs(samples[i]) > QUIET)
    return samples[max(0, first - int(rate * KEEP_BEFORE)):last + 1 + int(rate * KEEP_AFTER)].tobytes()


START_WITH = 6000  # bytes of mp3 (1 s of speech) before it begins to play
UNSURE_END = 0.1  # seconds at the end of an unfinished piece that may still change
REMEMBER, REMEMBER_UP_TO = 150, 90  # sentences kept in memory, and how long (characters) one may be


def ready_phrases(language: str) -> list[str]:
    """Jarvis's own fixed sentences in this language: nothing the owner said, so they may be kept on disk."""
    from app.agents.instant import DONE
    from app.desktop import whatsapp_local, window_words, workplace

    i = {"te": 1, "hi": 2}.get(language[:2], 0)
    said = [entry[i] for table in (workplace.SAY, whatsapp_local.SAY, window_words.SAYS) for entry in table.values()]
    said += [DONE[language]] if language in DONE else [
        "Done.", "Okay.", "Turned it up.", "Turned it down.", "Scrolled.", "Opening WhatsApp.", "Opening Chrome.",
        "Opening YouTube.", "Opening downloads.", "Checking.", "Yes or no?"]
    sentences = [s for text in said for s in re.split(r"(?<=[.!?।])\s+", text)]  # they are spoken one by one
    return list(dict.fromkeys(s for s in sentences if "{" not in s))


class FreeVoicePCM:
    """The free voice as PCM for the laptop speaker. Getting a sentence takes 0.9-2 s, so one said before comes from
    memory, and Jarvis's fixed ones from disk (fetched once, in the background, after the first reply)."""

    def __init__(self, rate: int, voice=None, decode=mp3_to_pcm, phrases=None) -> None:
        if voice is None:
            from app.voice.edge_stream import EdgeStream

            voice, phrases = EdgeStream(), phrases or ready_phrases
        self.rate, self.voice, self.decode, self.phrases = rate, voice, decode, phrases
        self._said: OrderedDict[tuple[str, str], bytes] = OrderedDict()
        self._prepared: dict[str, asyncio.Task] = {}

    @staticmethod
    def _file(text: str, language: str):
        from app.voice.piper_voice import voices_dir

        return voices_dir() / "phrases" / f"{language}-{hashlib.sha256(text.encode()).hexdigest()[:20]}.mp3"

    def _ready(self, text: str, language: str) -> bytes:
        if (text, language) in self._said:
            self._said.move_to_end((text, language))
            return self._said[text, language]
        if self.phrases is not None and text in self.phrases(language):
            try:
                return self._file(text, language).read_bytes()
            except OSError:
                pass
        return b""

    def _beginning(self, mp3: bytes) -> bytes:
        """The sound so far, from the first loud moment, without its last bit (a frame that isn't whole yet). The same
        bytes the whole sentence begins with, so what follows joins without a click."""
        try:
            pcm = self.decode(mp3, self.rate)
        except Exception:  # cut in an unlucky place: wait for all of it
            return b""
        samples = array.array("h", pcm[:len(pcm) // 2 * 2])
        first = next((i for i, s in enumerate(samples) if abs(s) > QUIET), None)
        if first is None:
            return b""
        return samples[max(0, first - int(self.rate * KEEP_BEFORE)):len(samples) - int(self.rate * UNSURE_END)
                       ].tobytes()

    async def _fetch(self, text: str, language: str) -> bytes:
        return b"".join([chunk async for chunk in self.voice.stream(text, language)])

    async def _prepare(self, language: str) -> None:
        for text in self.phrases(language):
            path = self._file(text, language)
            if path.exists():
                continue
            try:
                await asyncio.sleep(PREPARE_EVERY)
                if mp3 := await self._fetch(text, language):
                    path.parent.mkdir(parents=True, exist_ok=True)
                    part = path.with_suffix(".part")
                    part.write_bytes(mp3)
                    part.replace(path)
            except Exception as exc:  # offline, or the service is busy: after the next start
                log.debug("voice: couldn't prepare a sentence: %s", exc)
                return

    def warm(self) -> None:
        """Get the connection ready: a sentence is coming soon."""
        ready = getattr(self.voice, "warm", None)
        if callable(ready):
            ready()

    async def stream(self, text: str, language: str):
        mp3, out = self._ready(text, language), 0
        if not mp3:
            got = bytearray()
            async for chunk in self.voice.stream(text, language):
                got += chunk
                if not out and len(got) >= START_WITH:  # enough to begin; the rest comes faster than it plays
                    begin = self._beginning(bytes(got))
                    out = len(begin)
                    for i in range(0, out, CHUNK):
                        yield begin[i:i + CHUNK]
            mp3 = bytes(got)
        pcm = trim(self.decode(mp3, self.rate), self.rate)[out:]
        if len(text) <= REMEMBER_UP_TO:
            self._said[text, language] = mp3
            while len(self._said) > REMEMBER:
                self._said.popitem(last=False)
        if self.phrases is not None and language not in self._prepared:
            self._prepared[language] = asyncio.create_task(self._prepare(language))
        for i in range(0, len(pcm), CHUNK):
            yield pcm[i:i + CHUNK]


SLOW_AGAIN = 600.0  # seconds
PATIENCE, SLOW_SECONDS = 1.6, 20.0  # 19 Dec: the online voice usually starts in 0.5-1.6 s, but once took 14.7


def _choice_file():
    from app.tools._shell import JsonStore

    return JsonStore("voice_choice.json", {"fast": False})


_choice: dict = {"fast": None}


def fast_voice() -> bool:
    """"Use the fast voice": the laptop's own voice first, always."""
    if _choice["fast"] is None:
        try:
            _choice["fast"] = bool(_choice_file().load().get("fast"))
        except Exception:
            _choice["fast"] = False
    return _choice["fast"]


async def choose_voice(fast: bool) -> dict:
    _choice["fast"] = bool(fast)
    await asyncio.to_thread(_choice_file().save, {"fast": bool(fast)})
    return {"voice": "fast" if fast else "normal"}


# "No credits" survives a restart: 18-19 Dec each of 25 starts asked again, and the first sentence waited 2 s for it.
def _credits_file():
    from app.tools._shell import JsonStore

    return JsonStore("voice_credits.json", {})


def _account_id(key: str) -> str:
    return hashlib.sha256(key.encode()).hexdigest()[:12] if key else ""


def _no_credits_left(key: str) -> float:
    """Seconds still to leave this ElevenLabs account alone (0: ask it). A new key is asked at once."""
    if not key:
        return 0.0
    try:
        saved = _credits_file().load()
        left = float(saved.get("until", 0)) - time.time() if saved.get("account") == _account_id(key) else 0.0
    except Exception:
        return 0.0
    return min(max(left, 0.0), NO_CREDITS_SECONDS)


def _note_no_credits(key: str, seconds: float) -> None:
    if key:
        try:
            _credits_file().save({"account": _account_id(key), "until": time.time() + seconds})
        except OSError:
            log.debug("couldn't note that the credits are used up", exc_info=True)


class LaptopVoice:
    """A voice and its backup: ElevenLabs then the free voice, or the free voice then Windows' own.

    `name` is what the log calls the first voice. After it fails, the backup speaks for `skip` seconds.
    `retries`: tries of the first voice before the backup (the free voice now and then sends nothing once;
    Windows' voice can't speak Telugu, so falling back at once left replies silent, 18 Dec log)."""

    def __init__(self, primary, backup, clock=time.monotonic, *, name: str = "ElevenLabs",
                 skip: float = SKIP_SECONDS, retries: int = 0, patience: float = 0.0) -> None:
        self._slow_at = float("-inf")
        self.patience = patience  # seconds for the first sound, when the backup can speak at once (0: wait)
        self.primary, self.backup, self.clock = primary, backup, clock
        self.name, self.skip, self.retries = name, skip, retries
        self._account = getattr(primary, "_key", "") if name == "ElevenLabs" else ""
        self._skip_until = self.clock() + left if (left := _no_credits_left(self._account)) else 0.0

    def warm(self) -> None:
        """Get the voice that will speak ready (only the free one has something to prepare)."""
        voice = self.backup if self.primary is None or self.clock() < self._skip_until else self.primary
        ready = getattr(type(voice), "warm", None)
        if ready is not None:
            ready(voice)

    def __getattr__(self, name):  # anything else the assistant asks the voice (e.g. languages)
        return getattr(self.primary, name)

    async def _in_time(self, text: str, language: str):
        """The first voice's sound; TimeoutError when its beginning takes longer than `patience`."""
        sound = self.primary.stream(text, language)
        try:
            yield await asyncio.wait_for(anext(sound), self.patience)
        except StopAsyncIteration:
            return
        async for chunk in sound:
            yield chunk

    async def stream(self, text: str, language: str):
        quick = getattr(type(self.backup), "quick", None) if self.patience else None
        at_once = quick is not None and quick(self.backup, language)
        if at_once and fast_voice():
            async for chunk in self.backup.stream(text, language):
                yield chunk
            return
        other = self.name == "ElevenLabs" and fast_voice()  # the fast voice was asked for: it's further down
        if self.primary is not None and self.clock() >= self._skip_until and not other:
            for attempt in range(self.retries + 1):
                spoke = False
                try:
                    async for chunk in (self._in_time if at_once else self.primary.stream)(text, language):
                        spoke = True
                        yield chunk
                    if self.name == "ElevenLabs":
                        voice_state.update(refused_at=None, reason="")
                    return
                except Exception as exc:
                    if spoke or self.backup is None:
                        raise  # half a sentence already out (or no backup): nothing better to do
                    if at_once and isinstance(exc, TimeoutError):
                        # the rest of this answer in the same voice; slow again soon after: the line is bad for a while
                        often = self.clock() - self._slow_at < SLOW_AGAIN
                        self._slow_at = self.clock()
                        self._skip_until = self.clock() + (SLOW_AGAIN if often else SLOW_SECONDS)
                        log.info("voice: %s was slow to start; the laptop's own voice speaks", self.name)
                        break
                    if attempt < self.retries:
                        log.info("voice: %s sent nothing; trying once more", self.name)
                        continue
                    skip = NO_CREDITS_SECONDS if "quota_exceeded" in str(exc) else self.skip
                    self._skip_until = self.clock() + skip
                    if skip == NO_CREDITS_SECONDS:
                        _note_no_credits(self._account, skip)
                    if self.name == "ElevenLabs":
                        import datetime as dt

                        voice_state.update(refused_at=dt.datetime.now(), reason=str(exc))
                    log.warning("voice: %s failed (%s); using the backup voice for %d s", self.name,
                                (str(exc).splitlines() or [type(exc).__name__])[0], skip)
        if self.backup is None:
            raise RuntimeError("no voice available")
        async for chunk in self.backup.stream(text, language):
            yield chunk


def with_free_voice(tts, rate: int):
    """Wrap the laptop's ElevenLabs voice with the free one, if edge-tts and miniaudio are installed, and
    both with the offline voice: Windows' own (app/voice/windows_voice.py) for English, Piper's for Telugu and
    Hindi (app/voice/piper_voice.py), which still talk with no internet."""
    import sys

    try:
        import miniaudio  # noqa: F401
    except ImportError:
        log.warning("voice: no backup voices (pip install edge-tts miniaudio)")
        return tts
    offline = None
    if sys.platform == "win32":
        from app.voice import kokoro_voice, piper_voice
        from app.voice.windows_voice import WindowsVoice

        offline = WindowsVoice(rate)
        if piper_voice.available():  # Telugu and Hindi offline too (Windows has only English here)
            offline = piper_voice.OfflineVoice(rate, offline, speech=kokoro_voice.speech())
            piper_voice.download_in_background()
    try:
        import edge_tts  # noqa: F401
    except ImportError:
        log.warning("voice: no free online backup voice (pip install edge-tts)")
        return LaptopVoice(tts, offline) if offline else tts
    free = (LaptopVoice(FreeVoicePCM(rate), offline, name="the free voice", skip=60.0, retries=1, patience=PATIENCE)
            if offline else FreeVoicePCM(rate))
    return LaptopVoice(tts, free)
