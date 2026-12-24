"""Phone audio for Gemini Live calls (Nithin)."""

import math
from array import array

from app.voice import phone_audio as pa


def test_mu_law_round_trip_is_close():
    for sample in (0, 1, -1, 100, -100, 1000, -5000, 20000, -32768, 32767):
        back = pa._DECODE[pa._ENCODE[sample + 32768]]
        assert abs(back - sample) <= max(16, abs(sample) // 16), sample  # mu-law is ~4% steps


def test_silence_is_0xff():
    assert pa._ENCODE[32768] == 0xFF and pa._DECODE[0xFF] == 0


def test_twilio_frame_becomes_twice_as_many_pcm_samples():
    frame = bytes([0xFF] * 160)  # 20 ms of phone silence
    pcm = pa.ulaw8k_to_pcm16k(frame)
    assert len(pcm) == 160 * 2 * 2 and set(pcm) == {0}


def test_upsampling_puts_the_midpoint_between_samples():
    a, b = pa._ENCODE[1000 + 32768], pa._ENCODE[3000 + 32768]
    out = array("h")
    out.frombytes(pa.ulaw8k_to_pcm16k(bytes([a, b])))
    assert out[0] == pa._DECODE[a] and out[1] == (pa._DECODE[a] + pa._DECODE[b]) // 2


def test_gemini_audio_becomes_a_third_as_many_phone_bytes():
    tone = array("h", (int(8000 * math.sin(2 * math.pi * 440 * i / 24000)) for i in range(2400)))  # 100 ms
    ulaw = pa.pcm24k_to_ulaw8k(tone.tobytes())
    assert len(ulaw) == 800
    back = [pa._DECODE[b] for b in ulaw]
    assert max(back) > 6000 and min(back) < -6000  # the tone survives


def test_odd_chunks_do_not_crash():
    assert pa.pcm24k_to_ulaw8k(b"\x01") == b""
    assert len(pa.pcm24k_to_ulaw8k(bytes(10))) == 1  # 5 samples -> 1 phone sample
