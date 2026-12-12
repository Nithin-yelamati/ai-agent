"""Mask card and Aadhaar numbers before outside text leaves the laptop (Jai Surya).

Whatever read_screen, read_page, read_clipboard, read_email... bring back is sent to the AI service.
The screen or a page can show a full card number or an Aadhaar number; the assistant never needs
them, so they are masked first (last 4 digits kept, so "the card ending 4242" still makes sense).

Only numbers that really are one are masked: card numbers must pass the Luhn check, Aadhaar
numbers the Verhoeff check. Phone numbers, order IDs and amounts are left alone.
"""

from __future__ import annotations

import re
from typing import Any

# 13-19 digits, optionally in groups split by spaces or dashes (4242 4242 4242 4242)
_CARD = re.compile(r"(?<![\d-])(?:\d[ -]?){12,18}\d(?![\d-])")
# 12 digits written 4-4-4, never starting with 0 or 1 (12 digits run together are usually a phone number)
_AADHAAR = re.compile(r"(?<![\d-])[2-9]\d{3}[ -]\d{4}[ -]\d{4}(?![\d-])")

_V_D = [[0, 1, 2, 3, 4, 5, 6, 7, 8, 9], [1, 2, 3, 4, 0, 6, 7, 8, 9, 5], [2, 3, 4, 0, 1, 7, 8, 9, 5, 6],
        [3, 4, 0, 1, 2, 8, 9, 5, 6, 7], [4, 0, 1, 2, 3, 9, 5, 6, 7, 8], [5, 9, 8, 7, 6, 0, 4, 3, 2, 1],
        [6, 5, 9, 8, 7, 1, 0, 4, 3, 2], [7, 6, 5, 9, 8, 2, 1, 0, 4, 3], [8, 7, 6, 5, 9, 3, 2, 1, 0, 4],
        [9, 8, 7, 6, 5, 4, 3, 2, 1, 0]]
_V_P = [[0, 1, 2, 3, 4, 5, 6, 7, 8, 9], [1, 5, 7, 6, 2, 8, 3, 0, 9, 4], [5, 8, 0, 3, 7, 9, 6, 1, 4, 2],
        [8, 9, 1, 6, 0, 4, 3, 5, 2, 7], [9, 4, 5, 3, 1, 2, 6, 8, 7, 0], [4, 2, 8, 6, 5, 7, 3, 9, 0, 1],
        [2, 7, 9, 3, 8, 0, 6, 4, 1, 5], [7, 0, 4, 6, 9, 1, 3, 2, 5, 8]]


def luhn_ok(digits: str) -> bool:
    total = 0
    for i, ch in enumerate(reversed(digits)):
        n = int(ch)
        if i % 2:
            n = n * 2 - 9 if n > 4 else n * 2
        total += n
    return total % 10 == 0


def verhoeff_ok(digits: str) -> bool:
    c = 0
    for i, ch in enumerate(reversed(digits)):
        c = _V_D[c][_V_P[i % 8][int(ch)]]
    return c == 0


def _digits(text: str) -> str:
    return re.sub(r"\D", "", text)


def _mask_card(m: re.Match) -> str:
    d = _digits(m.group(0))
    if 13 <= len(d) <= 19 and len(set(d)) > 1 and luhn_ok(d):
        return f"[card number ending {d[-4:]}]"
    return m.group(0)


def _mask_aadhaar(m: re.Match) -> str:
    d = _digits(m.group(0))
    if len(d) == 12 and verhoeff_ok(d):
        return f"[Aadhaar number ending {d[-4:]}]"
    return m.group(0)


def mask_text(text: str) -> str:
    return _AADHAAR.sub(_mask_aadhaar, _CARD.sub(_mask_card, text))


def mask(value: Any) -> Any:
    """mask_text on every string inside a tool result (dicts and lists too)."""
    if isinstance(value, str):
        return mask_text(value)
    if isinstance(value, dict):
        return {k: mask(v) for k, v in value.items()}
    if isinstance(value, list):
        return [mask(v) for v in value]
    return value
