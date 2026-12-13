"""Hearing with no internet: Vosk takes over when Deepgram can't be reached (fake recognizer, no model)."""

import asyncio
import json
import sys
import types

import pytest

from app.tools._shell import data_dir
from app.voice import offline_stt
from app.voice.stt import Transcript


def run(coro):
    return asyncio.run(coro)


def install_model(name="en"):
    (data_dir() / "vosk" / name / "am").mkdir(parents=True)


class FakeRecognizer:
    """Says "volume" while audio comes in, then "volume forty" when a frame marked END arrives."""

    def __init__(self, model, rate):
        self.model, self.rate, self.heard = model, rate, b""

    def AcceptWaveform(self, audio):
        self.heard += audio
        return audio == b"END"

    def Result(self):
        return json.dumps({"text": "volume forty"})

    def PartialResult(self):
        return json.dumps({"partial": "volume" if self.heard else ""})


def vosk(loads):
    return offline_stt.VoskSTT(load_model=lambda path: loads.append(path) or "model",
                               make_recognizer=FakeRecognizer)


def test_vosk_session_turns_audio_into_transcripts():
    install_model()
    events, loads = [], []

    async def on_event(e):
        events.append(e)

    async def go():
        stt = vosk(loads)
        session = await stt.open("en-IN", "", on_event, encoding="linear16", sample_rate=16000)
        for frame in (b"a", b"b", b"END"):
            await session.send(frame)
        await session.close()
        await session.send(b"after close")  # ignored
        await stt.open("en-IN", "", on_event)  # the model is loaded once
    run(go())
    assert events == [Transcript("volume", is_final=False), Transcript("volume forty", True, True)]
    assert loads == [data_dir() / "vosk" / "en"]


def test_model_for_the_language_else_english():
    assert offline_stt.model_dir("te-IN") is None
    install_model("en")
    assert offline_stt.model_dir("te-IN").name == "en"
    assert offline_stt.model_dir("multi").name == "en"
    install_model("te")
    assert offline_stt.model_dir("te-IN").name == "te"
    assert offline_stt.installed_models() == ["en", "te"]


def test_no_model_is_a_clear_error():
    async def on_event(e):
        pass

    with pytest.raises(RuntimeError, match="no offline speech model"):
        run(vosk([]).open("en-IN", "", on_event))
    install_model()
    with pytest.raises(ValueError):  # phone calls send mu-law: not for Vosk
        run(vosk([]).open("en-IN", "", on_event, encoding="mulaw", sample_rate=8000))


class Deepgram:
    def __init__(self, fail=None, hang=False):
        self.fail, self.hang, self.opened = fail, hang, 0

    async def open(self, language, model, on_event, **kwargs):
        self.opened += 1
        if self.hang:
            await asyncio.sleep(30)
        if self.fail:
            raise OSError(self.fail)
        return "deepgram session"


class Offline:
    def __init__(self):
        self.opened = 0

    async def open(self, language, model, on_event, **kwargs):
        self.opened += 1
        return "vosk session"


def test_deepgram_first_then_vosk_when_it_cant_be_reached(monkeypatch):
    clock = [0.0]
    deepgram, offline = Deepgram(fail="getaddrinfo failed"), Offline()
    stt = offline_stt.FallbackSTT(deepgram, offline, clock=lambda: clock[0])
    assert run(stt.open("en-IN", "nova-3", None)) == "vosk session"
    assert run(stt.open("en-IN", "nova-3", None)) == "vosk session"
    assert deepgram.opened == 1  # skipped for a while: no waiting for another failure on each wake
    clock[0] += offline_stt.RETRY_AFTER + 1
    deepgram.fail = None
    assert run(stt.open("en-IN", "nova-3", None)) == "deepgram session"

    monkeypatch.setattr(offline_stt, "CONNECT_TIMEOUT", 0.05)
    hanging = offline_stt.FallbackSTT(Deepgram(hang=True), Offline())
    assert run(hanging.open("en-IN", "nova-3", None)) == "vosk session"


def test_only_switched_on_when_vosk_and_a_model_are_there(monkeypatch):
    deepgram = Deepgram()
    monkeypatch.setitem(sys.modules, "vosk", None)  # not installed
    assert offline_stt.with_offline_stt(deepgram) is deepgram
    monkeypatch.setitem(sys.modules, "vosk", types.ModuleType("vosk"))
    assert offline_stt.with_offline_stt(deepgram) is deepgram  # no model yet
    install_model()
    wrapped = offline_stt.with_offline_stt(deepgram)
    assert isinstance(wrapped, offline_stt.FallbackSTT) and wrapped.primary is deepgram
