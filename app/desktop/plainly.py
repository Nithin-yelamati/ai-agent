# ruff: noqa: E501  (tables of words)
"""The same simple command, said another way (Jai Surya).

    plainly("Ok. Ink... Unmute the video.", knows)                  ->  "Unmute the video"
    plainly("Now play the second video that showing in the YouTube", knows)  ->  "play the second video"
    plainly("ఇంక్రీజ్ ద వాల్యూమ్", knows)                              ->  "increase the volume"
    plainly("Increase it to 80%", knows, level="brightness")        ->  "brightness to 80"

On 18-19 Dec half of the owner's simple commands still went to the AI (1-3 s, and one of the day's free requests),
mostly for a false start, a few words too many, or English written in Telugu letters. Nothing is guessed here: another
way of saying it only counts when the laptop knows that command as it stands (`knows`), and no word is changed.
"""

from __future__ import annotations

import re
import time
from collections.abc import Callable

_I = re.IGNORECASE

# English words as the speech-to-text writes them in Telugu and Hindi letters. All of a sentence's words must be here.
_ENGLISH = {
    "go": "గో गो", "to": "టు టూ टू", "the": "ద ది ధ द दी", "a": "ఎ ए", "back": "బ్యాక్ बैक", "forward": "ఫార్వర్డ్ फॉरवर्ड",
    "reload": "రీలోడ్ रीलोड", "refresh": "రిఫ్రెష్ रिफ्रेश", "page": "పేజ్ పేజీ पेज", "scroll": "స్క్రోల్ స్క్రోలింగ్ स्क्रॉल स्क्रोल",
    "up": "అప్ अप", "down": "డౌన్ डाउन", "increase": "ఇంక్రీజ్ ఇంక్రీస్ इंक्रीज इंक्रीस", "decrease": "డిక్రీజ్ డిక్రీస్ डिक्रीज डिक्रीस",
    "reduce": "రెడ్యూస్ रिड्यूस", "volume": "వాల్యూమ్ वॉल्यूम", "sound": "సౌండ్ साउंड", "brightness": "బ్రైట్నెస్ ब्राइटनेस",
    "video": "వీడియో वीडियो", "youtube": "యూట్యూబ్ यूट्यूब", "next": "నెక్స్ట్ नेक्स्ट", "previous": "ప్రీవియస్ प्रीवियस",
    "last": "లాస్ట్ लास्ट", "play": "ప్లే प्ले", "pause": "పాజ్ पॉज पॉज़", "stop": "స్టాప్ स्टॉप", "mute": "మ్యూట్ म्यूट",
    "unmute": "అన్మ్యూట్ अनम्यूट", "percent": "పర్సెంట్ परसेंट", "screenshot": "స్క్రీన్షాట్ स्क्रीनशॉट", "take": "టేక్ टेक",
    "minimize": "మినిమైజ్ मिनिमाइज", "maximize": "మాక్సిమైజ్ मैक्सिमाइज", "window": "విండో विंडो", "tab": "టాబ్ ట్యాబ్ टैब",
    "switch": "స్విచ్ स्विच", "new": "న్యూ न्यू", "open": "ఓపెన్ ओपन", "close": "క్లోజ్ क्लोज", "song": "సాంగ్ सॉन्ग",
    "first": "ఫస్ట్ फर्स्ट", "second": "సెకండ్ सेकंड", "third": "థర్డ్ थर्ड", "lock": "లాక్ लॉक", "screen": "స్క్రీన్ स्क्रीन",
    "laptop": "ల్యాప్టాప్ లాప్టాప్ लैपटॉप", "this": "దిస్ दिस", "turn": "టర్న్ टर्न", "full": "ఫుల్ फुल", "set": "సెట్ सेट",
    "zoom": "జూమ్ ज़ूम जूम", "in": "ఇన్ इन", "out": "అవుట్ आउट", "copy": "కాపీ कॉपी", "paste": "పేస్ట్ पेस्ट", "undo": "అండు अनडू",
    "whatsapp": "వాట్సాప్ వాట్సప్ व्हाट्सएप व्हाट्सऐप", "chrome": "క్రోమ్ क्रोम", "brave": "బ్రేవ్ ब्रेव", "now": "నౌ नाउ",
}


def _key(word: str) -> str:
    return word.replace("\u200c", "").replace("\u200d", "").replace("\u093c", "").lower()


_LATIN = {_key(w): english for english, words in _ENGLISH.items() for w in words.split()}

_FILLER = re.compile(r"(?:(?:ok|okay|alright|all right|so|now|well|and|then|yes|yeah|no|hey|jarvis|sir|please|"
                     r"సరే|ఓకే|ఇప్పుడు|జార్విస్|ठीक है|अब|जार्विस)(?=[\s,.!]|$)[\s,.!]*)+", _I)
# "... that's showing on the page", "... you see here": which one, not what to do.
_WHICH_ONE = re.compile(
    r"\s+(?:(?:that|which)(?:'s| is| are| was)?\s+(?:(?:now|currently|there)\s+)?(?:showing|shown|shows|opened|open|playing|visible|on)\b|"
    r"(?:that\s+)?(?:you|i|we)\s+(?:can\s+)?see\b|(?:on|in|from)\s+(?:the\s+|this\s+)?(?:youtube|page|screen)$).*$", _I)
_OF_THE_VIDEO = re.compile(r"\b(volume|sound)\s+(?:of|on|for|in)\s+(?:the\s+|this\s+|my\s+)?(video|youtube(?:\s+video)?|song|music|movie)\b", _I)
_LEVEL = re.compile(
    r"(?:(?:bring|turn|put|set|make|take|increase|decrease|reduce|raise|lower)\s+(?:(?:it|that)\s+)?(?:(?:up|down|back)\s+)?(?:to|at)\s+)?"
    r"(\d{1,3})\s*(?:%|percent|పర్సెంట్|परसेंट|प्रतिशत)", _I)

LEVEL_FOR = 90.0  # seconds "increase it to 80%" still means what was changed last
_level = {"what": "", "at": float("-inf"), "by": 0, "before": None}
_values: dict[str, int] = {}  # what each was last set to, as far as it's known


def level_changed(what: str, clock=time.monotonic, *, by: int = 0, value: int | None = None) -> None:
    """'volume', 'video volume' or 'brightness' was just changed by so much, or to so much (app/tools/system.py)."""
    _level.update(what=what, at=clock(), by=by, before=_values.get(what))
    if value is None:
        _values.pop(what, None)
    else:
        _values[what] = value


def put_back() -> tuple[str, float] | None:
    """(the command that takes the last change back, when that change was); '' when it isn't known what it was before."""
    what, at = _level["what"], _level["at"]
    if not what or time.monotonic() - at > LEVEL_FOR:
        return None
    if by := _level.get("by"):
        if what == "brightness":
            return ("dimmer" if by > 0 else "brighter"), at
        return f"{what} {'down' if by > 0 else 'up'}", at
    before = _level.get("before")
    return (f"{what} to {before}" if before is not None else ""), at


def last_level(clock=time.monotonic) -> str:
    return _level["what"] if clock() - _level["at"] <= LEVEL_FOR else ""


def _in_english(text: str) -> str:
    """English words in Telugu or Hindi letters, or '' if any word is something else."""
    out, native = [], False
    for word in re.sub(r"[,.!?।]+", " ", text).split():
        if word.isascii():
            out.append(word)
        elif english := _LATIN.get(_key(word)) or _LATIN.get(re.sub("(?:ని|ను)$", "", _key(word))):
            out.append(english)
            native = True
        else:
            return ""
    return " ".join(out) if native else ""


def _said_twice(text: str) -> str:
    words = re.sub(r"[,.!?।]+", " ", text).split()
    half = len(words) // 2
    if half >= 2 and len(words) == 2 * half and [w.lower() for w in words[:half]] == [w.lower() for w in words[half:]]:
        return " ".join(words[:half])
    return ""


def _after_a_false_start(text: str) -> str:
    """'Ok. Now repeat the... Repeat from the beginning.' -> the last part, when the rest is filler or broken off."""
    parts = re.findall(r"[^.!?।]+[.!?।]*", text)
    parts = [p.strip() for p in parts if p.strip(" .!?।")]
    if len(parts) < 2:
        return ""
    if all(_FILLER.fullmatch(p) or re.search(r"\.{2,}$|…$", p) for p in parts[:-1]):
        return parts[-1].strip(" .!?।")
    return ""


def ways(text: str, level: str = "") -> list[str]:
    """Other ways to say it, the closest first."""
    t = " ".join((text or "").split())
    plain = t.strip(" .!?।")
    bare = _FILLER.match(plain)
    bare = plain[bare.end():] if bare and bare.end() < len(plain) else plain
    out = []
    if level and (m := _LEVEL.fullmatch(bare)) and int(m[1]) <= 100:
        out.append(f"{level} to {m[1]}")
    out += [bare, _after_a_false_start(t)]
    for base in [x for x in dict.fromkeys(out) if x]:
        english = _in_english(base)
        for same in (base, english):
            out += [same, _said_twice(same), _WHICH_ONE.sub("", same), _OF_THE_VIDEO.sub(r"\2 \1", same)]
    return [x for x in dict.fromkeys(out) if x and x != t]


def plainly(text: str, knows: Callable[[str], bool], level: str = "") -> str:
    """`text`, or another way of saying it when only that is a command the laptop knows."""
    if not text or len(text.split()) > 16 or knows(text):
        return text
    return next((w for w in ways(text, level) if knows(w)), text)
