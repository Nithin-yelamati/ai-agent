"""Picking from a list the owner just heard (Jai Surya): "the second one", "2nd", "number 3", "the last one".

Shared by every tool that reads out a list and then gets a follow-up (emails, files, ...), so they all
understand the same ways of saying it.
"""

from __future__ import annotations

import re

ORDINALS = {"first": 1, "second": 2, "third": 3, "fourth": 4, "fifth": 5, "sixth": 6, "seventh": 7,
            "eighth": 8, "ninth": 9, "tenth": 10, "one": 1, "two": 2, "three": 3, "four": 4, "five": 5}
THIS_ONE = {"", "that", "this", "it"}  # "open that one" / "open it": the one just used or the only one
_LEADING = re.compile(r"^(?:open|play|read|show|pick|take|use|the|number|no\.?|item|option|email|mail|file)\s+")
_TRAILING = re.compile(r"\s+(?:one|email|mail|file|result|item|option)$")


def plain(said: str) -> str:
    """'Open the second one.' -> 'second'; 'number 3' -> '3'; 'that one' -> 'that'."""
    text = re.sub(r"[.,!?]+$", "", (said or "").strip().lower())
    for _ in range(3):  # "open the number 2 file"
        text = _LEADING.sub("", text)
    if text not in ORDINALS:  # "the second one" -> "second", but a bare "one" stays 1
        text = _TRAILING.sub("", text)
    return text.strip()


LAST = -1


def position(said: str) -> int | None:
    """1, 2, 3... for a position ("second", "2nd", "number 3"), LAST for "the last one", None otherwise."""
    text = plain(said)
    if text == "last":
        return LAST
    if text in ORDINALS:
        return ORDINALS[text]
    if m := re.fullmatch(r"(\d{1,2})(?:st|nd|rd|th)?", text):
        return int(m[1])
    return None


def which_number(said: str, count: int) -> int | None:
    """The 1-based position the owner meant in a list of `count`; None if it isn't a position or is
    past the end of the list."""
    n = position(said)
    if n == LAST:
        n = count
    return n if n is not None and 0 < n <= count else None


def is_this_one(said: str) -> bool:
    return plain(said) in THIS_ONE
