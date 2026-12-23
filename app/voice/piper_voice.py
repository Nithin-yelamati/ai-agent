"""Telugu and Hindi with no internet (Jai Surya): Piper's male voices on the laptop.

The last voice used to be Windows' own, which has no Telugu or Hindi on this laptop: with ElevenLabs out of credits
and the free online voice unreachable, a Telugu reply was skipped in silence. Piper (rhasspy/piper-voices) speaks
them offline, a sentence in well under a second on the laptop's CPU:

    te  venkatesh (male), AI4Bharat IndicVoices-R, CC BY 4.0
    hi  pratham (male), CC BY-NC-SA 4.0: fine for our own use, not for selling

English stays with Windows' male voice. The models (~64 MB each) are downloaded once, in the background, into
<data dir>/voices; until they are there, Windows' voice is used as before. PIPER_DOWNLOAD=off stops the download.
"""

from __future__ import annotations

import asyncio
import io
import logging
import os
import threading
import wave
from pathlib import Path

log = logging.getLogger(__name__)

BASE = "https://huggingface.co/rhasspy/piper-voices/resolve/main/"
VOICES = {
    "en": "en/en_US/ryan/medium/en_US-ryan-medium.onnx",
    "te": "te/te_IN/venkatesh/medium/te_IN-venkatesh-medium.onnx",
    "hi": "hi/hi_IN/pratham/medium/hi_IN-pratham-medium.onnx",
}
CHUNK = 4096
_download_lock = threading.Lock()


def voices_dir() -> Path:
    from app.tools._shell import data_dir

    return Path(data_dir()) / "voices"


def model_path(lang: str) -> Path:
    return voices_dir() / Path(VOICES[lang]).name


def ready(lang: str) -> bool:
    if lang not in VOICES:
        return False
    model = model_path(lang)
    return model.exists() and model.with_name(model.name + ".json").exists()


def _fetch(url: str, to: Path) -> None:
    import urllib.request

    part = to.with_name(to.name + ".part")
    with urllib.request.urlopen(url, timeout=60) as r, open(part, "wb") as f:  # noqa: S310 (fixed https URL)
        while block := r.read(1 << 16):
            f.write(block)
    part.replace(to)  # whole file or nothing: a broken download is never loaded


def download(langs=tuple(VOICES)) -> list[str]:
    """Fetch the voices that aren't here yet. Returns the languages now ready."""
    with _download_lock:
        voices_dir().mkdir(parents=True, exist_ok=True)
        for lang in langs:
            if ready(lang):
                continue
            model = model_path(lang)
            try:
                log.info("voice: downloading the offline %s voice (~64 MB, once)", lang)
                _fetch(BASE + VOICES[lang] + ".json", model.with_name(model.name + ".json"))
                _fetch(BASE + VOICES[lang], model)
            except Exception as exc:
                log.warning("voice: couldn't download the offline %s voice (%s); will try next start", lang, exc)
        return [lang for lang in langs if ready(lang)]


def download_in_background() -> None:
    if os.environ.get("PIPER_DOWNLOAD", "on").strip().lower() in ("off", "0", "false", "no"):
        return
    if all(ready(lang) for lang in VOICES):
        return
    threading.Thread(target=download, name="piper-download", daemon=True).start()


def available() -> bool:
    try:
        import piper_tts  # noqa: F401
    except ImportError:
        return False
    return True


class PiperSpeech:
    """text -> WAV bytes with the language's Piper voice (loaded on first use, one sentence at a time)."""

    def __init__(self) -> None:
        self._voices: dict = {}
        self._lock = threading.Lock()

    def wav(self, text: str, lang: str) -> bytes:
        from piper_tts import PiperVoice

        with self._lock:  # espeak-ng inside piper is one shared engine
            if lang not in self._voices:
                self._voices[lang] = PiperVoice.load(str(model_path(lang)))
            voice = self._voices[lang]
            out = io.BytesIO()
            with wave.open(out, "wb") as w:
                first = True
                for chunk in voice.synthesize(text):
                    if first:
                        w.setnchannels(1)
                        w.setsampwidth(2)
                        w.setframerate(chunk.sample_rate)
                        first = False
                    w.writeframes(chunk.audio_int16_bytes)
            return out.getvalue() if not first else b""


class OfflineVoice:
    """The voice on the laptop: Piper once its voices are downloaded, Windows' voice until then."""

    def quick(self, language: str) -> bool:
        """Can it speak this language at once (0.13 s)? If not yet, it gets ready in the background (1.5-5 s)."""
        lang = (language or "")[:2].lower()
        if not ready(lang):
            return False
        if lang in self.speech._voices:
            return True
        if lang not in self._loading:
            self._loading.add(lang)
            threading.Thread(target=self._load, args=(lang,), name="piper-load", daemon=True).start()
        return False

    def _load(self, lang: str) -> None:
        try:
            self.speech.wav("ok", lang)
        except Exception as exc:
            log.warning("voice: the offline %s voice didn't load (%s)", lang, exc)

    def __init__(self, rate: int, windows, speech: PiperSpeech | None = None, decode=None) -> None:
        if decode is None:
            from app.voice.windows_voice import wav_to_pcm as decode
        self.rate, self.windows, self.decode = rate, windows, decode
        self.speech = speech or PiperSpeech()
        self._loading: set[str] = set()

    def __getattr__(self, name):
        return getattr(self.windows, name)

    async def stream(self, text: str, language: str):
        lang = (language or "")[:2].lower()
        if not ready(lang):
            async for chunk in self.windows.stream(text, language):
                yield chunk
            return
        try:
            wav = await asyncio.to_thread(self.speech.wav, text, lang)
        except Exception as exc:  # a broken model file: Windows' voice rather than nothing
            log.warning("voice: the offline %s voice failed (%s)", lang, exc)
            async for chunk in self.windows.stream(text, language):
                yield chunk
            return
        pcm = self.decode(wav, self.rate) if wav else b""
        for i in range(0, len(pcm), CHUNK):
            yield pcm[i:i + CHUNK]
