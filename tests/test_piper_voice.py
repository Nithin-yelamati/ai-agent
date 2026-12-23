"""The offline voice (app/voice/piper_voice.py): Piper for Telugu and Hindi once downloaded, Windows' voice for
the rest. Fake voices and a temp folder: no model is loaded or downloaded."""

from __future__ import annotations

import asyncio

import pytest

from app.voice import piper_voice


class Windows:
    def __init__(self) -> None:
        self.said = []

    async def stream(self, text, language):
        self.said.append((text, language))
        yield b"windows"


class Speech:
    def __init__(self, fail=False) -> None:
        self.said, self.fail = [], fail

    def wav(self, text, lang):
        if self.fail:
            raise RuntimeError("broken model")
        self.said.append((text, lang))
        return b"RIFF-fake"


def heard(voice, text, language):
    async def go():
        return b"".join([c async for c in voice.stream(text, language)])
    return asyncio.run(go())


@pytest.fixture
def folder(tmp_path, monkeypatch):
    monkeypatch.setattr(piper_voice, "voices_dir", lambda: tmp_path)
    return tmp_path


def downloaded(folder, lang):
    model = folder / piper_voice.model_path(lang).name
    model.write_bytes(b"onnx")
    model.with_name(model.name + ".json").write_text("{}")


def test_telugu_and_hindi_use_piper_once_downloaded_english_stays_windows(folder):
    windows, speech = Windows(), Speech()
    voice = piper_voice.OfflineVoice(16000, windows, speech, decode=lambda wav, rate: b"\x01\x00" * 3000)
    # not downloaded yet: Windows' voice, as before (it skips Telugu rather than mumble it)
    assert heard(voice, "సరే సర్", "te-IN") == b"windows" and not speech.said
    downloaded(folder, "te")
    downloaded(folder, "hi")
    pcm = heard(voice, "సరే సర్", "te-IN")
    assert len(pcm) == 6000 and speech.said == [("సరే సర్", "te")]
    heard(voice, "ठीक है", "hi-IN")
    assert speech.said[-1] == ("ठीक है", "hi")
    assert heard(voice, "Okay sir.", "en-IN") == b"windows" and windows.said[-1] == ("Okay sir.", "en-IN")


def test_a_broken_model_falls_back_to_windows_and_half_a_download_isnt_ready(folder):
    downloaded(folder, "te")
    windows = Windows()
    voice = piper_voice.OfflineVoice(16000, windows, Speech(fail=True), decode=lambda wav, rate: wav)
    assert heard(voice, "సరే", "te-IN") == b"windows"
    model = piper_voice.model_path("hi")
    model.write_bytes(b"onnx")  # no .json yet: still downloading
    assert not piper_voice.ready("hi") and not piper_voice.ready("en")


def test_download_fetches_only_whats_missing_whole_files_only_and_can_be_switched_off(folder, monkeypatch):
    fetched = []

    def fetch(url, to):
        fetched.append(url.rsplit("/", 1)[1])
        if url.endswith("pratham-medium.onnx"):
            raise OSError("network down")
        to.write_bytes(b"x")

    monkeypatch.setattr(piper_voice, "_fetch", fetch)
    downloaded(folder, "te")
    downloaded(folder, "en")
    assert piper_voice.download() == ["en", "te"]  # these were there already; hi failed and isn't half-ready
    assert fetched == ["hi_IN-pratham-medium.onnx.json", "hi_IN-pratham-medium.onnx"]
    started = []
    monkeypatch.setattr(piper_voice.threading, "Thread", lambda **k: started.append(k) or type(
        "T", (), {"start": lambda self: None})())
    piper_voice.download_in_background()
    assert not started  # PIPER_DOWNLOAD=off in tests
    monkeypatch.setenv("PIPER_DOWNLOAD", "on")
    piper_voice.download_in_background()
    assert started and started[0]["target"] is piper_voice.download
    downloaded(folder, "hi")
    started.clear()
    piper_voice.download_in_background()
    assert not started  # everything is here


def test_the_laptop_voice_chain_ends_with_the_offline_voice(monkeypatch):
    from app.voice import free_voice

    pytest.importorskip("miniaudio")
    pytest.importorskip("edge_tts")
    pytest.importorskip("piper_tts")
    monkeypatch.setattr("sys.platform", "win32")
    chain = free_voice.with_free_voice(object(), 16000)
    last = chain.backup.backup if isinstance(chain.backup, free_voice.LaptopVoice) else chain.backup
    assert isinstance(last, piper_voice.OfflineVoice)
