"""'Jarvis, check yourself': every check with fakes (no network, no microphone, no keys)."""

import asyncio
import sys
import time
import types

import pytest

from app.agents import limits
from app.agents.base import ToolCall
from app.agents.instant import instant_reply
from app.desktop import audio, offline
from app.tools import health


@pytest.fixture
def world(monkeypatch):
    """A laptop where everything works; tests break one thing at a time."""
    state = {"gemini": (200, 0.3), "deepgram": (200, 0.3), "online": True, "google": True,
             "mic": {"seconds_since_sound": 0.1, "loudest": 900}, "vosk": ["en"], "asked": []}
    settings = types.SimpleNamespace(gemini_api_key="g-key", deepgram_api_key="d-key", elevenlabs_api_key="e-key")
    from app.voice import free_voice

    monkeypatch.setattr(free_voice, "voice_state", {"refused_at": None, "reason": ""})
    state["voice"] = free_voice.voice_state
    monkeypatch.setattr("app.config.get_settings", lambda: settings)
    state["settings"] = settings

    def fake_get(url, headers):
        state["asked"].append((url, headers))
        return state["deepgram"] if "deepgram" in url else state["gemini"]

    monkeypatch.setattr(health, "_get", fake_get)

    class FakeOnline:
        async def __call__(self):
            return state["online"]

    monkeypatch.setattr(offline, "OnlineCheck", FakeOnline)
    monkeypatch.setattr(health, "_google_login", lambda: state["google"])
    monkeypatch.setattr(audio, "mic_stats", lambda: state["mic"])
    monkeypatch.setattr(audio, "default_input_name", lambda: "Headset Microphone")
    monkeypatch.setattr("app.voice.offline_stt.installed_models", lambda: state["vosk"])
    monkeypatch.setitem(__import__("sys").modules, "vosk", types.ModuleType("vosk"))
    return state


def check() -> dict:
    return asyncio.run(health.self_check())


def test_all_working(world):
    r = check()
    assert r["problems"] == [] and r["notes"] == []
    assert r["summary"] == ("Everything's working: microphone, internet, Gemini, Deepgram, offline listening in "
                            "English, Gmail and Calendar.")


def test_never_says_or_returns_a_key(world):
    r = check()
    assert "g-key" not in str(r) and "d-key" not in str(r)
    sent = dict((url.split("/")[2], h) for url, h in world["asked"])
    assert sent["generativelanguage.googleapis.com"] == {"x-goog-api-key": "g-key"}  # only to its own service
    assert sent["api.deepgram.com"] == {"Authorization": "Token d-key"}


@pytest.mark.parametrize("mic, said", [
    ({"seconds_since_sound": 15.0, "loudest": 0}, "Headset Microphone isn't sending any sound"),
    ({"seconds_since_sound": 0.1, "loudest": 2}, "almost silent: is it muted"),
])
def test_microphone_problems(world, mic, said):
    world["mic"] = mic
    r = check()
    assert len(r["problems"]) == 1 and said in r["problems"][0]
    assert r["summary"].startswith("1 problem: ") and "Working: internet, Gemini" in r["summary"]


def test_no_microphone_check_when_not_listening_by_voice(world):
    world["mic"] = None
    assert "microphone" not in check()["summary"]


def test_keys_refused_missing_or_unreachable(world):
    world["gemini"] = (400, 0.2)
    world["deepgram"] = (401, 0.2)
    r = check()
    assert "Google refused the Gemini key" in r["summary"] and "Deepgram refused its key" in r["summary"]
    assert r["summary"].startswith("2 problems: ")

    world["gemini"], world["deepgram"] = (0, 12.0), (403, 0.2)  # 403: a key that works but can't list projects
    r = check()
    assert r["problems"] == ["Gemini isn't answering"] and "Deepgram" in r["working"]

    world["settings"].gemini_api_key = ""
    world["settings"].deepgram_api_key = ""
    r = check()
    assert "there's no Gemini key" in r["problems"][0]
    assert "no Deepgram key, so I listen with the offline speech only" in r["notes"]


def test_slow_answer_is_a_note_not_a_problem(world):
    world["deepgram"] = (200, 9.4)
    r = check()
    assert r["problems"] == [] and "Deepgram" not in r["working"]
    assert r["notes"] == ["Deepgram works but took 9 seconds to answer: the internet is slow"]
    assert r["summary"].endswith("Also: Deepgram works but took 9 seconds to answer: the internet is slow.")


def test_a_hanging_request_is_cut_off(world, monkeypatch):
    monkeypatch.setattr(health, "TIMEOUT", 0.2)
    monkeypatch.setattr(health, "_get", lambda url, headers: time.sleep(1) or (200, 1.0))

    async def timed():
        start = time.monotonic()
        result = await health.self_check()
        return result, time.monotonic() - start

    r, took = asyncio.run(timed())  # (asyncio.run itself then waits for the abandoned thread)
    assert took < 0.9
    assert "Gemini isn't answering" in r["problems"]


def test_voice_says_when_elevenlabs_credit_ran_out(world):
    import datetime as dt

    world["voice"].update(refused_at=dt.datetime(2026, 12, 14, 21, 5),
                          reason="ElevenLabs refused (401) quota_exceeded: You have 0 credits remaining")
    r = check()
    assert r["problems"] == []  # it still talks, with the free voice
    assert "the ElevenLabs credit is used up (at 21:05), so I speak with the free voice" in r["notes"]
    world["voice"].update(refused_at=dt.datetime(2026, 12, 14, 21, 5), reason="ElevenLabs refused (401) unauthorized")
    assert "ElevenLabs refused the key (at 21:05)" in check()["notes"][0]
    world["settings"].elevenlabs_api_key = ""
    assert "no ElevenLabs key, so I speak with the free voice" in check()["notes"]


def test_offline_google_and_limits(world):
    world["online"] = False
    world["google"] = False
    world["vosk"] = []
    for _ in range(limits.LIMITS["calls"]):
        assert limits.check("place_call") is None
    r = check()
    assert "no internet: only the offline commands work" in r["problems"]
    assert any("sign-in expired: run python -m app.tools.google" in p for p in r["problems"])
    assert "I've reached this hour's limit for calls" in r["problems"]
    assert "offline listening has no language model" in r["notes"]

    world["google"] = None
    assert "Gmail and Calendar aren't connected" in check()["notes"]


def test_one_check_crashing_doesnt_stop_the_rest(world, monkeypatch):
    def boom():
        raise RuntimeError("bad token file")

    monkeypatch.setattr(health, "_google_login", boom)
    r = check()
    assert "I couldn't check the Gmail and Calendar sign-in" in r["problems"]
    assert "Gemini" in r["working"]


def test_mic_stats_from_frames(monkeypatch):
    monkeypatch.setattr(audio, "_levels", audio.deque(maxlen=125))
    assert audio.mic_stats() is None
    now = time.monotonic()
    audio._levels.extend([(now - 30, 5000), (now - 1, 40), (now - 0.2, 12)])  # the 5000 is too old to count
    stats = audio.mic_stats()
    assert stats["loudest"] == 40 and stats["seconds_since_sound"] < 1


def test_mic_callback_records_the_loudest_sample(monkeypatch):
    monkeypatch.setattr(audio, "_levels", audio.deque(maxlen=125))
    mic = audio.MicInput.__new__(audio.MicInput)
    mic._loop = types.SimpleNamespace(call_soon_threadsafe=lambda *a: None)
    frame = (b"\x10\x00" + b"\x00\x80" + b"\x05\x00")  # 16, -32768, 5
    mic._callback(frame, 3, None, None)
    assert audio._levels[-1][1] == 32768


@pytest.mark.parametrize("said", ["Jarvis, check yourself.", "hey jarvis are you working?", "run a self check",
                                  "is everything okay", "health check"])
def test_spoken_check_runs_at_once_without_ai(world, said):
    assert asyncio.run(offline.handle(said, fast_only=True)).startswith("Everything's working")


def test_reply_is_the_summary_in_english_and_left_to_the_llm_in_telugu():
    call = ToolCall(id="1", name="self_check", args={})
    result = {"summary": "Everything's working: internet.", "working": ["internet"], "problems": [], "notes": []}
    assert instant_reply([(call, result)], "en-IN") == "Everything's working: internet."
    assert instant_reply([(call, result)], "te-IN") is None  # not a fixed "done": Gemini says it in Telugu


def test_self_check_is_a_laptop_tool_and_a_fast_one():
    from app.agents.coordinator import FAST_TOOLS
    from app.agents.laptop import laptop_tools

    tool = next(t for t in laptop_tools() if t.name == "self_check")
    assert not getattr(tool, "confirm", None) and "self_check" in FAST_TOOLS


def test_a_last_mic_frame_after_the_loop_closed_is_dropped_quietly(monkeypatch):
    monkeypatch.setattr(audio, "_levels", audio.deque(maxlen=125))
    loop = asyncio.new_event_loop()
    loop.close()
    mic = audio.MicInput.__new__(audio.MicInput)
    mic._loop = loop
    mic._callback(b"\x01\x00", 1, None, None)  # used to raise "Event loop is closed" in PortAudio's thread


# ---- the mic through WASAPI in speech mode --------------------------------------------------------------------


def _fake_sd_with_wasapi(opened):
    class Settings:
        def __init__(self, auto_convert=False):
            self._streaminfo = types.SimpleNamespace(streamCategory=0)

    devices = [{"index": 0, "name": "Microphone Array (2- AMD Audio ", "hostapi": 0, "max_input_channels": 2},
               {"index": 1, "name": "Microphone Array (2- AMD Audio Device)", "hostapi": 1, "max_input_channels": 2}]

    def query_devices(device=None, kind=None):
        if device is None and kind == "input":
            return devices[0]
        if device is None:
            return devices
        return devices[device]

    def stream(**kw):
        opened.append(kw)
        return types.SimpleNamespace(start=lambda: None)

    return types.SimpleNamespace(query_hostapis=lambda: [{"name": "MME"}, {"name": "Windows WASAPI"}],
                                 query_devices=query_devices, WasapiSettings=Settings, RawInputStream=stream,
                                 PortAudioError=RuntimeError)


def test_mic_opens_through_wasapi_in_speech_mode(monkeypatch):
    opened = []
    sd = _fake_sd_with_wasapi(opened)
    monkeypatch.setitem(sys.modules, "sounddevice", sd)
    monkeypatch.delenv("MIC_MODE", raising=False)
    assert audio.wasapi_input() == 1  # the same mic, matched by the start of MME's cut-off name
    audio._open_stream(sd, None, lambda *a: None)
    assert opened[-1]["device"] == 1 and opened[-1]["extra_settings"]._streaminfo.streamCategory == 9
    monkeypatch.setenv("MIC_MODE", "normal")
    audio._open_stream(sd, None, lambda *a: None)
    assert opened[-1]["device"] is None and "extra_settings" not in opened[-1]


def test_mic_falls_back_to_the_plain_way(monkeypatch):
    opened = []
    sd = _fake_sd_with_wasapi(opened)
    real = sd.RawInputStream

    def picky(**kw):
        if "extra_settings" in kw:
            raise RuntimeError("Invalid device")
        return real(**kw)

    sd.RawInputStream = picky
    monkeypatch.delenv("MIC_MODE", raising=False)
    audio._open_stream(sd, None, lambda *a: None)
    assert opened[-1]["device"] is None  # speech mode failed: opened as before
