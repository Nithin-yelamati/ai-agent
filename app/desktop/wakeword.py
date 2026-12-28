"""Wake-word detection, fully offline (no API cost) with openWakeWord.

Built-in models include "hey_jarvis", "alexa", "hey_mycroft". A custom name
(e.g. "hey mama") needs a trained model file: pass its .onnx path as WAKE_WORD.
"""

from __future__ import annotations

import contextlib
import logging
import re
import sys
import time
import types
from collections import deque
from collections.abc import Callable
from typing import Protocol

log = logging.getLogger(__name__)


# The score often falls before "Jarvis" is said to its end ("hey jar-"): looked at once more, and again (19 Dec:
# turned
# down at 23:29:14.65, heard at 23:29:14.97; at 23:32:28 turned down, and said again 8 s later).
LOOK_AT = (1, 4, 7)  # frames after the score fell
# From this score on, the offline speech model is asked whether "jarvis" was said. 20 Dec: Jai had to shout it
# 3-4 times, at scores of 0.3-0.5. Measured with six Indian voices (200 clips: clean, quiet, far, noisy, through a
# headset) and 400 clips of
# other talk: from 0.3 on, 87% heard and 2 false wakes; from 0.06 on, 94% and 1.
LOOK_FROM = 0.06
WEAK = 0.3
STRONG, STEADY = 0.5, 4  # this many frames (80 ms each) at this score: certainly the wake word
KEEP_BYTES = 2 * 2 * 16000  # two seconds of 16-bit sound


# Given to the offline model as well, so "Hey Charles" isn't squeezed into "hey jarvis".
SOUNDS_LIKE_IT = ["hey charles", "charles is this", "just this", "service", "travis", "harvest", "nervous", "hey", "yes",  # noqa: E501
                  "the jar is", "java is", "java", "charger", "charging", "service is", "hey java", "hey job", "hey charge",  # noqa: E501
                  "hey service", "hey travis", "hey nervous", "hey raju", "what is", "this is", "hey john", "hey george"]  # noqa: E501
# "Jar-iss", as Jai says it (Deepgram wrote "Hey jarice", "Hey, Jairus"): the offline model has no such word and hears
# "hey jar is". 20 Dec: that was on the list above as NOT the wake word, and 7 of his 11 tries were turned down.
HIS_WAY = ["hey jar is", "hey jar his", "hey jar"]
_WAKE = re.compile(r"\bhey (?:jarvis|jar (?:is|his|jarvis)\b|jar$)")
AGAIN_WITHIN = 8.0  # seconds: nobody says something that sounds like it twice in a row unless they mean it


def _hear(pcm: bytes) -> str | None:
    """Which of these words the offline speech model hears; None when there's no such model."""
    from app.voice.offline_stt import hears

    return hears(pcm, ["hey jarvis", "jarvis", *HIS_WAY, *SOUNDS_LIKE_IT])


def is_wake(heard: str, peak: float, again: bool = False, strong: int = 0) -> bool:
    """Was it "hey Jarvis"? `peak`: the wake model's score; `strong`: how many frames were strong; `again`: something
    like it was turned down just before.

    28 Dec, from the log of 426 turned down: "jar is" at 0.80 was him, and so were the three with two strong frames
    said within 8 s of another ("" at 0.63 and 0.69, "is" at 0.97: he was still trying). The 11 others with two
    strong frames, on their own, are still turned down: nobody said it again after them."""
    if _WAKE.search(heard) or ("jarvis" in heard and peak >= WEAK):
        return True
    if heard.replace("[unk]", "").strip() in ("jar is", "jar his") and peak >= STRONG:
        return True
    if again and strong >= 2 and not any(w in heard for w in ("charles", "service", "travis", "harvest", "nervous")):
        return True
    return again and peak >= WEAK and heard.replace("[unk]", "").strip().startswith("hey")


@contextlib.contextmanager
def _without_training(skip: bool):
    """openWakeWord also imports its voice training, and with it scikit-learn and scipy: 2.7 of the 3.5 s it takes to
    start, and ~65 MB, for something only used with a verifier. An empty module stands in while it is imported."""
    name = "openwakeword.custom_verifier_model"
    if not skip or "openwakeword" in sys.modules:
        yield
        return
    empty = types.ModuleType(name)
    empty.train_custom_verifier = None
    sys.modules[name] = empty
    try:
        yield
    finally:
        if sys.modules.get(name) is empty:
            del sys.modules[name]  # whoever wants to train gets the real one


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
                 verifier: str | None = None, verifier_threshold: float = 0.3,
                 confirm: Callable[[bytes], bool | None] | None = None) -> None:
        self.threshold = threshold
        self._from = min(threshold, LOOK_FROM)
        self.cooldown = cooldown
        self._last = 0.0
        self._since = 0  # frames since the score fell
        self._heard_as, self._turned_down = "", float("-inf")  # by the offline model, and when it said no
        self._peak, self._strong = 0.0, 0  # of the sound being listened to now
        self._after: list[bytes] = []  # the frames since its best moment
        self.said_after: list[bytes] = []  # "hey Jarvis, open...": what was already said when it woke
        self._heard: deque[bytes] = deque()  # the last two seconds
        self.confirm = confirm
        self.verified = False
        self._model = self._load(model, verifier, verifier_threshold)

    def _load(self, model: str, verifier: str | None, verifier_threshold: float):
        with _without_training(not verifier):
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
        """True when "hey Jarvis" was said.

        A clear one scores high for 6-8 frames in a row; talk that only sounds like it ("Hey Charles is this yours", a
        word on TV) does for 1-3 (measured 19 Dec). So STEADY strong frames are enough, and anything less is listened to
        once more by the offline speech model, which must hear "jarvis" in it."""
        import numpy as np

        scores = self._model.predict(np.frombuffer(frame, dtype=np.int16))
        score = max(scores.values()) if scores else 0.0
        self._heard.append(frame)
        while sum(map(len, self._heard)) > KEEP_BYTES:
            self._heard.popleft()
        now = time.monotonic()
        if now - self._last < self.cooldown:
            return False
        if score >= self._from:
            if score >= self._peak:
                self._peak, self._after = score, []
            else:
                self._after.append(frame)
            self._since = 0
            self._strong += score >= max(STRONG, self.threshold)
            return self._strong >= STEADY and self._woken(now, "steady")
        if not self._peak:
            return False
        self._after.append(frame)
        self._since += 1
        if self._since not in LOOK_AT:
            return False
        sound = b"".join(self._heard)
        if self.confirm is not None:
            heard = self.confirm(sound)
        elif (said := _hear(sound)) is None:
            heard = None
        else:
            self._heard_as = said
            heard = is_wake(said, self._peak, again=now - self._turned_down < AGAIN_WITHIN,
                            strong=self._strong)
        if heard is None:  # no offline model here: as before, but never for one weak moment
            heard = self._peak >= STRONG and self._strong >= 2
            if not heard:
                self._since = LOOK_AT[-1]
        if heard:
            return self._woken(now, "checked")
        if self._since < LOOK_AT[-1]:
            return False
        if self._peak >= 0.2:
            log.info("wake word: sounded like it (%.2f, %d strong) but wasn't said; heard %r", self._peak, self._strong,
                     self._heard_as)
        if self._peak >= WEAK:
            self._turned_down = now
        self._peak, self._strong, self._after = 0.0, 0, []
        return False

    def _woken(self, now: float, how: str) -> bool:
        log.info("wake word: heard, %s (%.2f, %d strong) %r", how, self._peak, self._strong, self._heard_as)
        self._heard_as, self._turned_down = "", float("-inf")
        self._last, self.said_after = now, self._after
        self._peak, self._strong, self._after = 0.0, 0, []
        self._heard.clear()
        self._model.reset()  # clear its rolling buffer so one phrase triggers once
        return True
