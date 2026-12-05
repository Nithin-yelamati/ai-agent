"""Wake word verifier trained on our voices (GAIA plan item 9): recording, training, loading."""

import os
import sys
import types
import wave

import pytest

from app.desktop import voice_training as vt
from app.desktop.wakeword import OpenWakeWordDetector, model_key


@pytest.fixture(autouse=True)
def data(monkeypatch, tmp_path):
    monkeypatch.setenv("AGENT_DATA_DIR", str(tmp_path))
    return tmp_path


def silence(seconds: float) -> bytes:
    return b"\x00\x00" * int(seconds * vt.RATE)


def test_record_session_saves_wav_clips_and_redo_works():
    answers = iter(["", "", "r", ""] + [""] * 30)  # 2 clips, redo the 2nd, then the rest
    lines = []
    saved = vt.record_session("Nithin Y", silence, ask=lambda prompt: next(answers), say=lines.append,
                              countdown=0)
    assert saved == {"positive": len(vt.POSITIVE_PROMPTS),
                     "negative": len(vt.NEGATIVE_PROMPTS) + len(vt.BACKGROUND_PROMPTS)}
    positives, negatives, speakers = vt.collect()
    assert speakers == ["nithin_y"] and len(negatives) == saved["negative"]
    assert len(positives) == saved["positive"]  # the redone clip overwrote, no extra file
    with wave.open(positives[0]) as w:
        assert (w.getframerate(), w.getnchannels(), w.getsampwidth()) == (16000, 1, 2)
        assert w.getnframes() == int(vt.POSITIVE_SECONDS * vt.RATE)


def test_quit_early_and_speaker_name_rules():
    answers = iter(["", "q"])
    saved = vt.record_session("hemanth", silence, ask=lambda p: next(answers), say=lambda s: None, countdown=0)
    assert saved == {"positive": 1, "negative": 0}
    with pytest.raises(ValueError):
        vt.clean_speaker("  !! ")


def test_train_uses_everyones_clips():
    for who in ("nithin", "surya"):
        vt.record_session(who, silence, ask=lambda p: "", say=lambda s: None, countdown=0)
    calls = []
    out = vt.train("hey_jarvis", trainer=lambda **kw: calls.append(kw))
    kw = calls[0]
    assert out == vt.verifier_path() and kw["output_path"] == str(out)
    assert len(kw["positive_reference_clips"]) == 2 * len(vt.POSITIVE_PROMPTS)
    assert all("/positive/" in p.replace("\\", "/") for p in kw["positive_reference_clips"])
    assert all("/negative/" in p.replace("\\", "/") for p in kw["negative_reference_clips"])


def test_train_gives_openwakeword_a_full_os_path(tmp_path, monkeypatch):
    """openWakeWord names the model by splitting on os.sep: a relative 'a/b.onnx' broke on Windows."""
    model = tmp_path / "resources" / "models" / "hey_jarvis_v0.1.onnx"
    model.parent.mkdir(parents=True)
    model.write_bytes(b"x")
    monkeypatch.chdir(tmp_path)
    vt.record_session("nithin", silence, ask=lambda p: "", say=lambda s: None, countdown=0)
    calls = []
    vt.train("resources/models/hey_jarvis_v0.1.onnx", trainer=lambda **kw: calls.append(kw))
    name = calls[0]["model_name"]
    assert name == str(model) and name.split(os.sep)[-1] == "hey_jarvis_v0.1.onnx"
    assert calls[0]["inference_framework"] == "onnx"


def test_train_needs_clips():
    with pytest.raises(SystemExit, match="at least 3"):
        vt.train(trainer=lambda **kw: None)


def test_resolve_verifier(data):
    assert vt.resolve_verifier("auto") is None  # not trained yet
    vt.verifier_path().write_bytes(b"x")
    assert vt.resolve_verifier("auto") == str(vt.verifier_path())
    assert vt.resolve_verifier("") == str(vt.verifier_path())
    assert vt.resolve_verifier("off") is None
    assert vt.resolve_verifier(str(data / "missing.pkl")) is None


class FakeModel:
    made = []
    fail_with_verifier = False

    def __init__(self, wakeword_models, inference_framework, **kw):
        if kw and FakeModel.fail_with_verifier:
            raise ValueError("bad verifier")
        FakeModel.made.append(kw)
        self.models = {"hey_jarvis_v0.1": object()}

    def predict(self, audio):
        return {"hey_jarvis_v0.1": 0.0}


@pytest.fixture
def fake_oww(monkeypatch):
    pkg, mod = types.ModuleType("openwakeword"), types.ModuleType("openwakeword.model")
    mod.Model = FakeModel
    pkg.model = mod
    monkeypatch.setitem(sys.modules, "openwakeword", pkg)
    monkeypatch.setitem(sys.modules, "openwakeword.model", mod)
    FakeModel.made, FakeModel.fail_with_verifier = [], False


def test_detector_keys_the_verifier_by_the_loaded_model_name(fake_oww):
    d = OpenWakeWordDetector("hey_jarvis", verifier="/x/wake_verifier.pkl", verifier_threshold=0.25)
    assert d.verified
    assert FakeModel.made[-1] == {"custom_verifier_models": {"hey_jarvis_v0.1": "/x/wake_verifier.pkl"},
                                  "custom_verifier_threshold": 0.25}


def test_detector_falls_back_to_stock_model_if_the_verifier_fails(fake_oww):
    FakeModel.fail_with_verifier = True
    d = OpenWakeWordDetector("hey_jarvis", verifier="/x/broken.pkl")
    assert not d.verified and isinstance(d._model, FakeModel)  # stock model, no verifier kwargs
    assert FakeModel.made == [{}]


def test_model_key():
    assert model_key("hey_jarvis") == "hey_jarvis"
    assert model_key("C:\\models\\hey_mama.onnx") == "hey_mama"
