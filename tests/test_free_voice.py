"""The laptop keeps talking when ElevenLabs refuses (app/voice/free_voice.py)."""

import asyncio

import pytest

from app.voice import free_voice as fv


class Voice:
    def __init__(self, *chunks, fail=None, fail_after=False):
        self.chunks, self.fail, self.fail_after, self.calls = chunks, fail, fail_after, 0

    async def stream(self, text, language):
        self.calls += 1
        if self.fail and not self.fail_after:
            raise RuntimeError(self.fail)
        for c in self.chunks:
            yield c
        if self.fail and self.fail_after:
            raise RuntimeError(self.fail)


def say(voice, text="hello", language="en-IN"):
    async def go():
        return b"".join([c async for c in voice.stream(text, language)])
    return asyncio.run(go())


def test_elevenlabs_first():
    eleven, free = Voice(b"el"), Voice(b"free")
    assert say(fv.LaptopVoice(eleven, free)) == b"el" and free.calls == 0


def test_free_voice_when_elevenlabs_refuses_then_skips_it_for_a_while():
    now = [100.0]
    eleven, free = Voice(fail="401 Unauthorized"), Voice(b"free")
    voice = fv.LaptopVoice(eleven, free, clock=lambda: now[0])
    assert say(voice) == b"free"
    assert say(voice) == b"free" and eleven.calls == 1  # not asked again right away
    now[0] += fv.SKIP_SECONDS + 1
    say(voice)
    assert eleven.calls == 2  # tried again later (credits may be back)


def test_used_up_credits_are_not_asked_about_every_ten_minutes():
    now = [100.0]
    eleven, free = Voice(fail="401 quota_exceeded: You have 0 credits remaining"), Voice(b"free")
    voice = fv.LaptopVoice(eleven, free, clock=lambda: now[0])
    say(voice)
    now[0] += 3600
    assert say(voice) == b"free" and eleven.calls == 1
    now[0] += fv.NO_CREDITS_SECONDS
    say(voice)
    assert eleven.calls == 2


def test_half_a_sentence_out_is_not_repeated_by_the_other_voice():
    voice = fv.LaptopVoice(Voice(b"half", fail="reset", fail_after=True), Voice(b"free"))
    with pytest.raises(RuntimeError):
        say(voice)


def test_free_voice_as_pcm_chunks():
    pcm = fv.FreeVoicePCM(16000, voice=Voice(b"mp3-a", b"mp3-b"), decode=lambda mp3, rate: b"x" * 10000)
    chunks = []

    async def go():
        async for c in pcm.stream("hi", "te-IN"):
            chunks.append(c)

    asyncio.run(go())
    assert [len(c) for c in chunks] == [fv.CHUNK, fv.CHUNK, 10000 - 2 * fv.CHUNK]


def test_other_attributes_come_from_elevenlabs():
    class Eleven(Voice):
        languages = ["en-IN", "te-IN"]

    assert fv.LaptopVoice(Eleven(b""), Voice(b"")).languages == ["en-IN", "te-IN"]


async def collect(stream):
    return [c async for c in stream]


def test_windows_voice_talks_when_both_online_voices_fail():
    from app.voice.windows_voice import WindowsVoice

    asked = []

    async def speak(text, language):
        asked.append((text, language))
        return b"" if language == "te-IN" else b"WAV"

    offline = WindowsVoice(24000, speak=speak, decode=lambda wav, rate: b"\x01\x00" * 3000)
    voice = fv.LaptopVoice(Voice(fail=True), fv.LaptopVoice(Voice(fail=True), offline))
    out = asyncio.run(collect(voice.stream("Volume set to 40.", "en-IN")))
    assert b"".join(out) == b"\x01\x00" * 3000 and len(out) == 2  # 6000 bytes in 4096-byte chunks
    assert asyncio.run(collect(voice.stream("సరే.", "te-IN"))) == []  # no Telugu voice: silent, no error
    assert asyncio.run(collect(voice.stream("సరే.", "te-IN"))) == []
    assert asyncio.run(collect(voice.stream("Done.", "en-IN")))
    assert [a[1] for a in asked] == ["en-IN", "te-IN", "te-IN", "en-IN"]


def test_windows_voice_is_in_the_chain_on_windows(monkeypatch):
    import sys

    from app.voice.windows_voice import WindowsVoice

    pytest.importorskip("miniaudio")
    monkeypatch.setattr(sys, "platform", "win32")
    voice = fv.with_free_voice(Voice(), 24000)
    assert isinstance(voice, fv.LaptopVoice)
    chain, last = [voice], voice
    while isinstance(last, fv.LaptopVoice):
        last = last.backup
        chain.append(last)
    from app.voice.piper_voice import OfflineVoice, available

    last = chain[-1]  # Piper for Telugu and Hindi, around Windows' voice (when piper-tts is installed)
    assert isinstance(last.windows if available() else last, WindowsVoice)
    assert isinstance(last, OfflineVoice) == available()


def test_laptop_voice_remembers_why_elevenlabs_refused_until_it_speaks_again():
    import asyncio

    from app.voice import free_voice

    class Refuses:
        fail = True

        async def stream(self, text, language):
            if self.fail:
                raise RuntimeError("ElevenLabs refused (401) quota_exceeded: 0 credits")
            yield b"eleven"

    class Free:
        async def stream(self, text, language):
            yield b"free"

    now = [0.0]
    primary = Refuses()
    voice = free_voice.LaptopVoice(primary, Free(), clock=lambda: now[0])
    free_voice.voice_state.update(refused_at=None, reason="")

    async def say():
        return [c async for c in voice.stream("hi", "en-IN")]

    assert asyncio.run(say()) == [b"free"]
    assert "quota_exceeded" in free_voice.voice_state["reason"] and free_voice.voice_state["refused_at"]
    primary.fail = False
    now[0] = free_voice.NO_CREDITS_SECONDS + 1
    assert asyncio.run(say()) == [b"eleven"]
    assert free_voice.voice_state == {"refused_at": None, "reason": ""}


def test_the_free_voice_gets_a_second_try_before_windows_voice():
    import asyncio

    from app.voice import free_voice

    class Flaky:
        calls = 0

        async def stream(self, text, language):
            Flaky.calls += 1
            if Flaky.calls == 1:
                raise RuntimeError("The service finished the request without sending any audio.")
            yield b"free"

    class Windows:
        async def stream(self, text, language):
            yield b"windows"  # (it can't speak Telugu: that's why the free voice gets a second try)

    voice = free_voice.LaptopVoice(Flaky(), Windows(), name="the free voice", skip=60.0, retries=1)

    async def say():
        return b"".join([c async for c in voice.stream("సరే సర్", "te-IN")])

    assert asyncio.run(say()) == b"free" and Flaky.calls == 2


def test_used_up_credits_are_remembered_over_a_restart():
    def eleven(key):
        voice = Voice(fail="401 quota_exceeded: You have 0 credits remaining")
        voice._key = key
        return voice

    first, after_restart, new_key = eleven("k1"), eleven("k1"), eleven("k2")
    assert say(fv.LaptopVoice(first, Voice(b"free"))) == b"free" and first.calls == 1
    assert say(fv.LaptopVoice(after_restart, Voice(b"free"))) == b"free" and after_restart.calls == 0
    say(fv.LaptopVoice(new_key, Voice(b"free")))
    assert new_key.calls == 1  # another account: asked


def test_another_refusal_isnt_kept():
    busy, after_restart = Voice(fail="500 try later"), Voice(b"el")
    busy._key = after_restart._key = "k1"
    say(fv.LaptopVoice(busy, Voice(b"free")))
    assert say(fv.LaptopVoice(after_restart, Voice(b"free"))) == b"el"
