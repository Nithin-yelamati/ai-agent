"""Gemini Live on the laptop (app/desktop/live_laptop.py), with a fake Live connection and a fake brain: nothing
real is connected, played or recorded."""

from __future__ import annotations

import asyncio
import types

import pytest

from app.desktop import live_laptop
from app.desktop.live_laptop import LaptopLive, resample, talk_over
from app.voice.live import LiveAudio, LiveInterrupted, LiveText, LiveToolCall, LiveTurnDone


class FakeConn:
    def __init__(self, events=()):
        self.audio, self.texts, self.results, self.closed = [], [], [], False
        self.queue: asyncio.Queue = asyncio.Queue()
        for e in events:
            self.queue.put_nowait(e)

    async def send_audio(self, pcm):
        self.audio.append(pcm)

    async def send_text(self, text):
        self.texts.append(text)

    async def send_tool_result(self, call_id, name, result):
        self.results.append((call_id, name, result))

    async def events(self):
        while True:
            event = await self.queue.get()
            if event is None:
                return
            yield event

    async def close(self):
        self.closed = True


class FakeConnector:
    def __init__(self, conn=None, fail=False):
        self.conn, self.fail, self.systems = conn or FakeConn(), fail, []

    async def connect(self, system, language):
        self.systems.append(system)
        if self.fail:
            raise ConnectionError("404 no such model")
        return self.conn


class FakeOutput:
    sample_rate = 24000
    tail_seconds = 0.0

    def __init__(self):
        self.played, self.stops = [], 0

    def play(self, pcm):
        self.played.append(pcm)

    def stop(self):
        self.stops += 1

    async def drain(self):
        return None


class FakeBrain:
    def __init__(self, replies):
        self.replies, self.asked = replies, []

    async def respond(self, ctx, history, text):
        self.asked.append(text)
        for r in self.replies.get(text, ["Done."]):
            yield r


def _assistant(brain=None):
    from app.desktop.assistant import AssistantOptions, LocalAssistant
    from app.voice.languages import get_language

    out = FakeOutput()
    a = LocalAssistant(brain=brain or FakeBrain({}), stt=None, tts=None, output=out, language=get_language("en-IN"),
                       options=AssistantOptions(stt_language="en-IN", stt_model="nova-3", beeps=False))
    return a, out


async def _settle():
    for _ in range(20):
        await asyncio.sleep(0)


def test_off_unless_asked(monkeypatch):
    monkeypatch.delenv("VOICE_ENGINE", raising=False)
    assert not live_laptop.enabled()
    monkeypatch.setenv("VOICE_ENGINE", "live")
    assert live_laptop.enabled()


@pytest.mark.parametrize("setting, mic, allowed", [
    ("auto", "Headset Microphone (Realtek(R) Audio)", True), ("auto", "Microphone Array (AMD Audio Device)", False),
    ("on", "Microphone Array", True), ("off", "Headset Microphone", False)])
def test_talking_over_it_only_with_a_headset(monkeypatch, setting, mic, allowed):
    monkeypatch.setenv("LIVE_TALK_OVER", setting)
    assert talk_over(mic) is allowed


def test_a_wake_starts_live_and_the_mic_goes_to_it():
    async def go():
        a, out = _assistant()
        conn = FakeConn()
        a.live = LaptopLive(a, FakeConnector(conn), owner="Jai Surya")
        await a.on_wake([b"after-wake"])
        assert a.live.active and a.state.value == "listening"
        await a.on_audio(b"frame")
        await a.live.stop("test")
        return conn, a

    conn, a = asyncio.run(go())
    assert conn.audio == [b"after-wake", b"frame"] and conn.closed and a.state.value == "idle"


def test_if_live_cant_start_the_usual_path_answers():
    async def go():
        a, _ = _assistant()
        a.live = LaptopLive(a, FakeConnector(fail=True))
        started = await a._start_live(None)
        again = await a.live.start()  # failed a moment ago: not tried on every wake
        return started, again, a.live.active

    assert asyncio.run(go()) == (False, False, False)


def test_live_voice_is_played_and_stopped_when_talked_over():
    async def go():
        a, out = _assistant()
        conn = FakeConn([LiveAudio(b"\x00\x01" * 2400), LiveInterrupted()])
        a.live = LaptopLive(a, FakeConnector(conn))
        await a.live.start()
        await _settle()
        await a.live.stop()
        return out

    out = asyncio.run(go())
    assert out.played == [b"\x00\x01" * 2400] and out.stops >= 1


def test_with_the_laptop_speakers_the_mic_waits_while_live_speaks(monkeypatch):
    monkeypatch.setenv("LIVE_TALK_OVER", "off")
    now = [100.0]

    async def go():
        a, _ = _assistant()
        conn = FakeConn([LiveAudio(b"\x00\x00" * 24000)])  # one second of Live's voice
        a.live = LaptopLive(a, FakeConnector(conn), clock=lambda: now[0])
        await a.live.start()
        await _settle()
        await a.live.feed(b"echo of Live")  # while it speaks: not sent
        now[0] += 1.0 + live_laptop.TAIL_SECONDS + 0.1
        await a.live.feed(b"the owner")
        await a.live.stop()
        return conn

    assert asyncio.run(go()).audio == [b"the owner"]


def test_a_laptop_request_goes_through_jarvis_brain_and_back():
    async def go():
        brain = FakeBrain({"open YouTube": ["Opening YouTube in Chrome."]})
        a, _ = _assistant(brain)
        conn = FakeConn([LiveText("user", "open YouTube"),
                         LiveToolCall("c1", "do_on_laptop", {"request": "open YouTube"})])
        a.live = LaptopLive(a, FakeConnector(conn))
        await a.live.start()
        await _settle()
        await a.live.stop()
        return brain, conn, a

    brain, conn, a = asyncio.run(go())
    assert brain.asked == ["open YouTube"]
    assert conn.results == [("c1", "do_on_laptop", {"jarvis_says": "Opening YouTube in Chrome."})]
    assert [t.text for t in a.history if t.role == "assistant"][-1] == "Opening YouTube in Chrome."


def test_a_yes_to_jarvis_question_goes_to_the_brain_too():
    async def go():
        brain = FakeBrain({"close spotify": ["Close Spotify? Unsaved work may be lost."], "yes": ["Closed Spotify."]})
        a, _ = _assistant(brain)
        conn = FakeConn([LiveToolCall("1", "do_on_laptop", {"request": "close spotify"}),
                         LiveToolCall("2", "do_on_laptop", {"request": "yes"})])
        a.live = LaptopLive(a, FakeConnector(conn))
        await a.live.start()
        await _settle()
        await a.live.stop()
        return conn

    results = [r[2]["jarvis_says"] for r in asyncio.run(go()).results]
    assert results == ["Close Spotify? Unsaved work may be lost.", "Closed Spotify."]


def test_background_steps_and_results_are_said_by_live():
    async def go():
        a, _ = _assistant()
        conn = FakeConn()
        a.live = LaptopLive(a, FakeConnector(conn))
        await a.live.start()
        a.announce("Playing lofi music.", "en-IN")
        await _settle()
        queued = len(a._announcements)
        await a.live.stop()
        return conn, queued

    conn, queued = asyncio.run(go())
    assert conn.texts == ["[laptop] Playing lofi music."] and queued == 0


def test_what_was_said_is_kept_in_the_history():
    async def go():
        a, _ = _assistant()
        conn = FakeConn([LiveText("user", "how are "), LiveText("user", "you?"), LiveText("assistant", "I'm good."),
                         LiveTurnDone()])
        a.live = LaptopLive(a, FakeConnector(conn))
        await a.live.start()
        await _settle()
        await a.live.stop()
        return a

    turns = [(t.role, t.text) for t in asyncio.run(go()).history]
    assert turns == [("user", "how are you?"), ("assistant", "I'm good.")]


def test_goodbye_ends_the_conversation(monkeypatch):
    monkeypatch.setattr(live_laptop.asyncio, "sleep", _no_sleep)

    async def go():
        a, _ = _assistant()
        conn = FakeConn([LiveToolCall("1", "end_conversation", {})])
        a.live = LaptopLive(a, FakeConnector(conn))
        await a.live.start()
        for _ in range(50):
            await _real_sleep(0)
        return a, conn

    a, conn = asyncio.run(go())
    assert not a.live.active and conn.closed and a.state.value == "idle"


_real_sleep = asyncio.sleep


async def _no_sleep(seconds):
    await _real_sleep(0)


def test_quiet_ends_the_conversation():
    now = [0.0]

    async def go():
        a, _ = _assistant()
        a.live = LaptopLive(a, FakeConnector(FakeConn()), clock=lambda: now[0], idle_seconds=5)
        await a.live.start()
        now[0] += 6
        await a.live._quiet_watch()
        return a

    a = asyncio.run(go())
    assert not a.live.active and a.state.value == "idle"


def test_the_emergency_stop_ends_it():
    async def go():
        a, _ = _assistant()
        a.live = LaptopLive(a, FakeConnector(FakeConn()))
        await a.live.start()
        await a.emergency_stop()
        return a

    assert not asyncio.run(go()).live.active


def test_the_instructions_name_the_owner_and_language():
    async def go():
        a, _ = _assistant()
        connector = FakeConnector(FakeConn())
        a.live = LaptopLive(a, connector, owner="Jai Surya")
        await a.live.start()
        await a.live.stop()
        return connector.systems[0]

    system = asyncio.run(go())
    assert "Jai Surya" in system and "Speak English" in system and "do_on_laptop" in system


def test_resampling_keeps_the_length_right():
    pcm = (b"\x10\x00" * 2400)  # 0.1 s at 24 kHz
    out = resample(pcm, 24000, 48000)
    assert len(out) == len(pcm) * 2 and resample(pcm, 24000, 24000) == pcm


def test_tool_calls_carry_their_arguments():
    from app.voice.live import translate

    msg = types.SimpleNamespace(server_content=None, tool_call=types.SimpleNamespace(function_calls=[
        types.SimpleNamespace(id="7", name="do_on_laptop", args={"request": "open YouTube"})]))
    assert translate(msg)[0].args == {"request": "open YouTube"}
