"""Wake-word detection, fully offline (no API cost) with openWakeWord.

Built-in models include "hey_jarvis", "alexa", "hey_mycroft". A custom name
(e.g. "hey mama") needs a trained model file: pass its .onnx path as WAKE_WORD.
"""

from __future__ import annotations

import logging
import time
from typing import Protocol

log = logging.getLogger(__name__)


class WakeWordDetector(Protocol):
    def process(self, frame: bytes) -> bool: ...


def model_key(model: str) -> str:
    """The name openWakeWord reports scores under: "hey_jarvis" for "hey_jarvis" or ".../hey_jarvis_v0.1.onnx"."""
    stem = model.replace("\\", "/").rsplit("/", 1)[-1]
    return stem.rsplit(".", 1)[0] if stem.endswith((".onnx", ".tflite")) else stem


class OpenWakeWordDetector:
    """verifier: a .pkl trained on our own voices (app/desktop/voice_training.py); after the model
    hears the wake word, it checks the voice is one of ours. None = the stock model only."""

    def __init__(self, model: str = "hey_jarvis", threshold: float = 0.5, cooldown: float = 2.0,
                 verifier: str | None = None, verifier_threshold: float = 0.3) -> None:
        self.threshold = threshold
        self.cooldown = cooldown
        self._last = 0.0
        self.verified = False
        self._model = self._load(model, verifier, verifier_threshold)

    def _load(self, model: str, verifier: str | None, verifier_threshold: float):
        from openwakeword.model import Model

        def make(verifier_key: str | None = None):
            kwargs = {}
            if verifier_key:
                kwargs = {"custom_verifier_models": {verifier_key: verifier},
                          "custom_verifier_threshold": verifier_threshold}
            return Model(wakeword_models=[model], inference_framework="onnx", **kwargs)

        try:
            stock = make()  # stock model first: downloads it on the very first run if needed
        except Exception:
            log.info("downloading wake-word model %r (first run only)", model)
            from openwakeword import utils

            utils.download_models(model_names=[model])
            stock = make()
        if verifier:
            # the verifier is keyed by the loaded model's own name (e.g. "hey_jarvis_v0.1")
            names = list(getattr(stock, "models", {}) or [])
            key = names[0] if len(names) == 1 else model_key(model)
            try:
                loaded = make(key)
                self.verified = True
                log.info("wake word: using the voice verifier %s", verifier)
                return loaded
            except Exception:
                log.exception("couldn't load the voice verifier %s; using the stock wake word", verifier)
        return stock

    def process(self, frame: bytes) -> bool:
        import numpy as np

        scores = self._model.predict(np.frombuffer(frame, dtype=np.int16))
        score = max(scores.values()) if scores else 0.0
        now = time.monotonic()
        if score >= self.threshold and now - self._last >= self.cooldown:
            self._last = now
            self._model.reset()  # clear its rolling buffer so one phrase triggers once
            return True
        return False
