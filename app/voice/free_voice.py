"""Jarvis keeps talking on the laptop when ElevenLabs can't (free credits used up, no key...).

ElevenLabs is tried first (Jarvis's own voice). If it refuses before saying anything, the sentence
is spoken with the free voice instead: Microsoft's neural voices through edge-tts (male: Telugu
Mohan, English Prabhat, Hindi Madhur; app/tools/telegram_voice.EdgeVoice), decoded from MP3 to the
PCM the laptop speaker plays (the miniaudio package). After a refusal ElevenLabs is skipped for a
while, so every sentence doesn't wait for another "401" first.
"""

from __future__ import annotations

import logging
import time

log = logging.getLogger(__name__)

CHUNK = 4096  # bytes of PCM per piece handed to the speaker
# Why ElevenLabs last refused (for "Jarvis, check yourself"); empty while it speaks.
voice_state: dict = {"refused_at": None, "reason": ""}
SKIP_SECONDS = 600.0  # after ElevenLabs refuses, use the free voice for 10 minutes before trying again


def mp3_to_pcm(mp3: bytes, rate: int) -> bytes:
    """16-bit mono PCM at `rate` (what LOCAL_TTS_SAMPLE_RATE speakers play)."""
    import miniaudio

    decoded = miniaudio.decode(mp3, output_format=miniaudio.SampleFormat.SIGNED16, nchannels=1, sample_rate=rate)
    return decoded.samples.tobytes()


class FreeVoicePCM:
    """The free voice as PCM for the laptop speaker."""

    def __init__(self, rate: int, voice=None, decode=mp3_to_pcm) -> None:
        if voice is None:
            from app.tools.telegram_voice import EdgeVoice

            voice = EdgeVoice()
        self.rate, self.voice, self.decode = rate, voice, decode

    async def stream(self, text: str, language: str):
        mp3 = b"".join([chunk async for chunk in self.voice.stream(text, language)])
        pcm = self.decode(mp3, self.rate)
        for i in range(0, len(pcm), CHUNK):
            yield pcm[i:i + CHUNK]


class LaptopVoice:
    """ElevenLabs first, the free voice when it refuses. Same interface as ElevenLabsTTS."""

    def __init__(self, primary, backup, clock=time.monotonic) -> None:
        self.primary, self.backup, self.clock = primary, backup, clock
        self._skip_until = 0.0

    def __getattr__(self, name):  # anything else the assistant asks the voice (e.g. languages)
        return getattr(self.primary, name)

    async def stream(self, text: str, language: str):
        if self.primary is not None and self.clock() >= self._skip_until:
            spoke = False
            try:
                async for chunk in self.primary.stream(text, language):
                    spoke = True
                    yield chunk
                voice_state.update(refused_at=None, reason="")
                return
            except Exception as exc:
                if spoke or self.backup is None:
                    raise  # half a sentence already out (or no backup): nothing better to do
                self._skip_until = self.clock() + SKIP_SECONDS
                import datetime as dt

                voice_state.update(refused_at=dt.datetime.now(), reason=str(exc))
                log.warning("voice: ElevenLabs failed (%s); using the free voice for the next %d min",
                            (str(exc).splitlines() or [type(exc).__name__])[0], SKIP_SECONDS // 60)
        if self.backup is None:
            raise RuntimeError("no voice available")
        async for chunk in self.backup.stream(text, language):
            yield chunk


def with_free_voice(tts, rate: int):
    """Wrap the laptop's ElevenLabs voice with the free one, if edge-tts and miniaudio are installed, and
    both with Windows' own voice (app/voice/windows_voice.py), which still talks with no internet."""
    import sys

    try:
        import miniaudio  # noqa: F401
    except ImportError:
        log.warning("voice: no backup voices (pip install edge-tts miniaudio)")
        return tts
    offline = None
    if sys.platform == "win32":
        from app.voice.windows_voice import WindowsVoice

        offline = WindowsVoice(rate)
    try:
        import edge_tts  # noqa: F401
    except ImportError:
        log.warning("voice: no free online backup voice (pip install edge-tts)")
        return LaptopVoice(tts, offline) if offline else tts
    free = LaptopVoice(FreeVoicePCM(rate), offline) if offline else FreeVoicePCM(rate)
    return LaptopVoice(tts, free)
