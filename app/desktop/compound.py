# ruff: noqa: E501  (patterns and prompts)
"""Two commands said in one breath, done one after the other (Jai Surya).

    split("Open downloads. Scroll.", knows)  ->  ["Open downloads", "Scroll"]

Only split when every part is a command the laptop knows by itself: "remind me to buy milk and eggs" or "search for
salt and pepper" stay whole ("eggs" and "pepper" aren't commands). 19 Dec log: "Open downloads. Scroll." looked for an
app called "downloads. Scroll".
"""

from __future__ import annotations

import re
from collections.abc import Callable

_JOIN = re.compile(
    r"\s*[.!?।]+\s+|\s*[,;]\s*(?:and\s+then\s+|and\s+|then\s+)?|\s+(?:and then|and also|after that|then|and|also|"
    r"aur phir|aur|phir|uske baad|mariyu|taruvata|tarvata|tarvatha)\s+"
    r"|\s+(?:మరియు|ఆ తర్వాత|ఆ తరువాత|తర్వాత|తరువాత|ఆపై|అలాగే|और फिर|उसके बाद|और|फिर)\s+", re.IGNORECASE)
# "క్రోమ్ ఓపెన్ చేసి స్క్రోల్ చెయ్యి", "chrome open chesi scroll cheyyi", "क्रोम खोलकर ...": "having opened X, do Y".
_HAVING = [(re.compile(r"చేసి\s+"), "చెయ్యి\n"), (re.compile(r"\bchesi\s+", re.I), "cheyyi\n"), (re.compile(r"खोलकर\s+|खोल कर\s+|खोलके\s+"), "खोलो\n"),
           (re.compile(r"\bkholke\s+|\bkhol kar\s+", re.I), "kholo\n"), (re.compile(r"करके\s+"), "करो\n"), (re.compile(r"\bkarke\s+", re.I), "karo\n")]
# These take the rest of the sentence as their own words.
_FREE_TEXT = re.compile(
    r"\b(?:remind|reminder|note|remember|type|write|send|message|text|tell|search|google|look up|play|add|email|say)\b"
    r"|గుర్తు|నోట్|టైప్|పంపు|మెసేజ్|వెతుకు|సెర్చ్|याद|नोट|टाइप|भेज|मैसेज|खोज|सर्च", re.IGNORECASE)
MOST = 4
_ONLY_FILLER = re.compile(r"(?:(?:ok|okay|alright|so|now|well|jarvis|sir|please|సరే|ఓకే|ఇప్పుడు|ठीक है|अब)[\s,]*)+", re.I)


def pieces(text: str) -> list[str]:
    text = text.strip()
    for pattern, with_verb in _HAVING:
        text = pattern.sub(with_verb, text)
    out = [p.strip(" .,!?।") for line in text.split("\n") for p in _JOIN.split(line)]
    return [p for p in out if p and not _ONLY_FILLER.fullmatch(p)] or [p for p in out if p]


def split(text: str, knows: Callable[[str], bool]) -> list[str]:
    """The commands in order, or [] if this is one command (or any part isn't one the laptop knows)."""
    said = pieces(text)
    parts = [p for i, p in enumerate(said) if not i or p.lower() != said[i - 1].lower()]
    if len(parts) == 1 < len(said):  # "Open Nithin home chat. Open Nithin home chat."
        return parts if knows(parts[0]) else []
    if not 2 <= len(parts) <= MOST:
        return []
    if _FREE_TEXT.search(parts[0]) and not re.search(r"[.!?।]\s", text):  # "note call amma and lock the laptop"
        return []
    return parts if all(knows(p) for p in parts) else []
