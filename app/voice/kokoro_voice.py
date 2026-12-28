"""Kokoro: a more natural English voice made on the laptop, for laptops fast enough for it (Jai Surya, 28 Dec).

    KOKORO_VOICE=on          (or a voice's name: am_michael, bm_george, bm_lewis, am_adam ...). Off by default.
    pip install kokoro-onnx

Free, no key, no internet (the model is Apache 2.0; kokoro-onnx brings in phonemizer and espeak-ng, which are GPL, as
Piper does). It is heavy: on Jai's laptop (Ryzen 5 7520U) "Finding lofi music on YouTube." took 2.6 s to make at best,
Piper about 0.1 s. A voice that answers 2.5 s late feels broken, so it is timed first, in the background, and used only
if it makes speech at least twice as fast as it is spoken. Until then, and on a slower laptop, Piper speaks as before.
The model (88 MB) and its voices (27 MB) are downloaded once, only when it's switched on.
"""

from __future__ import annotations

import io
import logging
import os
import threading
import time
import wave
from pathlib import Path

from app.voice.piper_voice import PiperSpeech, _fetch, voices_dir

log = logging.getLogger(__name__)

BASE = "https://github.com/thewh1teagle/kokoro-onnx/releases/download/model-files-v1.0/"
FILES = ("kokoro-v1.0.int8.onnx", "voices-v1.0.bin")
DEFAULT = "am_michael"
FAST = 0.5  # seconds of work for a second of speech, at most
TRY = "Finding some music on YouTube."


def chosen() -> str:
    """The voice's name, or '' when it's off."""
    value = os.environ.get("KOKORO_VOICE", "").strip()
    if value.lower() in ("", "off", "0", "false", "no"):
        return ""
    return DEFAULT if value.lower() in ("on", "1", "true", "yes") else value


def _load():
    from kokoro_onnx import Kokoro

    paths = [Path(voices_dir()) / name for name in FILES]
    for path in paths:
        if not path.exists():
            path.parent.mkdir(parents=True, exist_ok=True)
            log.info("voice: downloading Kokoro (%s, once)", path.name)
            _fetch(BASE + path.name, path)
    return Kokoro(*map(str, paths))


def to_wav(samples, rate: int) -> bytes:
    import numpy as np

    out = io.BytesIO()
    with wave.open(out, "wb") as w:
        w.setnchannels(1)
        w.setsampwidth(2)
        w.setframerate(rate)
        w.writeframes((np.clip(samples, -1, 1) * 32767).astype("<i2").tobytes())
    return out.getvalue()


class KokoroFirst(PiperSpeech):
    """Piper's voices, with Kokoro for English once it has shown it's fast enough here."""

    def __init__(self, voice: str = DEFAULT, load=_load, clock=time.perf_counter) -> None:
        super().__init__()
        self.voice, self._load_model, self._clock = voice, load, clock
        self.model = None  # set only when it's fast enough

    def try_in_background(self) -> None:
        threading.Thread(target=self.try_it, name="kokoro-try", daemon=True).start()

    def try_it(self) -> bool:
        try:
            model = self._load_model()
            model.create("Ready.", voice=self.voice, lang="en-us")  # the first one is always slow
            best = float("inf")
            for _ in range(2):  # the laptop may be busy starting up
                began = self._clock()
                samples, rate = model.create(TRY, voice=self.voice, lang="en-us")
                best = min(best, (self._clock() - began) / max(len(samples) / rate, 0.1))
        except Exception as exc:
            log.warning("voice: Kokoro can't be used (%s); Piper speaks", exc)
            return False
        if best > FAST:
            log.info("voice: Kokoro is too slow here (%.1f s for 1 s of speech); Piper speaks", best)
            return False
        log.info("voice: Kokoro speaks English (%s, %.2f s for 1 s of speech)", self.voice, best)
        self.model = model
        return True

    def wav(self, text: str, lang: str) -> bytes:
        if lang == "en" and self.model is not None:
            try:
                with self._lock:
                    samples, rate = self.model.create(text, voice=self.voice, lang="en-us")
                return to_wav(samples, rate)
            except Exception as exc:
                log.warning("voice: Kokoro failed (%s); Piper speaks", exc)
                self.model = None
        return super().wav(text, lang)


def speech() -> PiperSpeech:
    """What OfflineVoice speaks with: plain Piper unless KOKORO_VOICE is on."""
    voice = chosen()
    if not voice:
        return PiperSpeech()
    first = KokoroFirst(voice)
    first.try_in_background()
    return first
