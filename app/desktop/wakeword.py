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


class OpenWakeWordDetector:
    def __init__(self, model: str = "hey_jarvis", threshold: float = 0.5, cooldown: float = 2.0) -> None:
        self.threshold = threshold
        self.cooldown = cooldown
        self._last = 0.0
        self._model = self._load(model)

    @staticmethod
    def _load(model: str):
        from openwakeword.model import Model

        try:
            return Model(wakeword_models=[model], inference_framework="onnx")
        except Exception:
            # first run: download the wake-word + feature models, then retry
            log.info("downloading wake-word model %r (first run only)", model)
            from openwakeword import utils

            utils.download_models(model_names=[model])
            return Model(wakeword_models=[model], inference_framework="onnx")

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
