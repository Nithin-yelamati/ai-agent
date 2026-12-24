"""Phone audio conversions for Gemini Live calls (Nithin), with no numpy and no audioop.

Twilio Media Streams carry 8 kHz mu-law. Gemini Live takes 16 kHz 16-bit PCM and answers in
24 kHz 16-bit PCM (little-endian). A 20 ms phone frame is only 160 samples, so plain Python is
plenty fast; audioop is gone from Python 3.13.
"""

from __future__ import annotations

import sys
from array import array

_BIAS, _CLIP = 0x84, 32635


def _decode(byte: int) -> int:
    byte = ~byte & 0xFF
    sign, exponent, mantissa = byte & 0x80, (byte >> 4) & 0x07, byte & 0x0F
    sample = (((mantissa << 3) + _BIAS) << exponent) - _BIAS
    return -sample if sign else sample


def _encode(sample: int) -> int:
    sign = 0x80 if sample < 0 else 0
    sample = min(abs(sample), _CLIP) + _BIAS
    exponent = 7
    for exp in range(7, -1, -1):
        if sample & (0x4000 >> (7 - exp)):
            exponent = exp
            break
    mantissa = (sample >> (exponent + 3)) & 0x0F
    return ~(sign | (exponent << 4) | mantissa) & 0xFF


_DECODE = [_decode(b) for b in range(256)]
_ENCODE = bytes(_encode(s - 32768) for s in range(65536))  # index: sample + 32768


def _pcm(samples: list[int] | array) -> bytes:
    out = array("h", samples)
    if sys.byteorder != "little":
        out.byteswap()
    return out.tobytes()


def _samples(pcm: bytes) -> array:
    out = array("h")
    out.frombytes(pcm[: len(pcm) - len(pcm) % 2])
    if sys.byteorder != "little":
        out.byteswap()
    return out


def ulaw8k_to_pcm16k(ulaw: bytes) -> bytes:
    """Twilio -> Gemini: decode mu-law and double the rate (a midpoint between each pair)."""
    src = [_DECODE[b] for b in ulaw]
    out: list[int] = []
    for i, s in enumerate(src):
        nxt = src[i + 1] if i + 1 < len(src) else s
        out += (s, (s + nxt) // 2)
    return _pcm(out)


def pcm24k_to_ulaw8k(pcm: bytes) -> bytes:
    """Gemini -> Twilio: average each 3 samples (a cheap low-pass) and encode as mu-law.
    Gemini's chunks are not always a multiple of 3 samples; a 1-2 sample tail is dropped (<0.1 ms)."""
    s = _samples(pcm)
    return bytes(_ENCODE[(s[i] + s[i + 1] + s[i + 2]) // 3 + 32768] for i in range(0, len(s) - 2, 3))
