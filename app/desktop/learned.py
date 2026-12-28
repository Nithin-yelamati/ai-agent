"""Words Jarvis was taught to hear right (Jai Surya, 28 Dec).

misheard.py knows the slips everybody's voice makes; these are the owner's own. Two ways in:

    "Did you mean: open brave?"  "Yes."            -> next time it's done at once, without the question
    "I said lofi music, not lovely music"          -> "lovely music" is "lofi music" from now on (and it's done again)
    "when you hear lovely music, I mean lofi music"

Commands that are never done on a guess (misheard.ASKED: "close tab", "send it" ...) go on being asked about, and a yes,
a no or a stop can't be taught away. "What words have you learned?" lists them, "forget the word X" and "forget the
words you learned" take them back. Kept on this laptop only (<data dir>/heard_words.json, sealed like the other files).
"""

from __future__ import annotations

import re
from dataclasses import dataclass
from functools import lru_cache

from app.tools._shell import JsonStore

STORE = JsonStore("heard_words.json", {})
MOST = 100  # the oldest goes first
LONGEST = 8  # words

# Never taught as something else, nor what something else is taught as: they answer Jarvis's own questions.
_ANSWERS = frozenset("yes yeah yep ok okay sure no nope not stop cancel wait it that this them all everything jarvis "
                     "send delete confirm హా అవును వద్దు కాదు ఆపు हाँ हां नहीं रुको".split())


# Words the commands are made of, small words and numbers: "I said close, not open" is put right that once by the AI,
# but "open" must never become "close" for good.
_COMMON = frozenset("""
a an the to in on of and or my me i you your is are was for with from up down at by please now then open close
play stop start pause next previous first second third last go back forward show hide search find send type
write read delete remove set make turn call message chat tab window folder file page app profile video song
music screen volume brightness day today tomorrow time hello hi bye goodbye good what who how when where one two
three four five six seven eight nine ten twenty thirty forty fifty sixty seventy eighty ninety hundred""".split())


@dataclass(frozen=True)
class Said:
    kind: str  # teach | correct | list | forget | forget_all
    heard: str = ""
    means: str = ""


def tidy(text: str) -> str:
    return " ".join(re.sub(r"[^\w\s'&+]", " ", (text or "").lower()).split())


_W = r"[\"'“]?(?P<{}>[^\"“”,.]+?)[\"'”]?"
_HEARD, _MEANS = _W.format("heard"), _W.format("means")
_LEAD = r"(?:(?:no|ok|okay|jarvis|hey|please|sorry|actually)\b[,. ]*)*"
_TEACH = [re.compile(rf"^{_LEAD}{p}[.!]*$", re.I) for p in (
    rf"(?:when|if|whenever)\s+you\s+(?:hear|heard)\s+{_HEARD}[,.]?\s+(?:it\s+means|it's|i\s+mean|i\s+meant|i\s+said|i'm\s+saying)\s+{_MEANS}",
)]
_CORRECT = [re.compile(rf"^{_LEAD}{p}[.!]*$", re.I) for p in (
    rf"i\s+(?:said|meant|mean)\s+{_MEANS}[,.]?\s+(?:and\s+)?not\s+{_HEARD}",
    rf"(?:it's|it\s+is|that's)\s+{_MEANS}[,.]\s+not\s+{_HEARD}",
)]
_LIST = re.compile(rf"^{_LEAD}(?:what|which|show(?:\s+me)?|list)\s+(?:the\s+)?words\s+"
                   r"(?:have\s+)?(?:you|you've|you\s+have)?\s*"
                   r"(?:learned|learnt|learn|been\s+taught)(?:\s+from\s+me)?[?.]*$", re.I)
_FORGET_ALL = re.compile(rf"^{_LEAD}forget\s+(?:all\s+)?(?:the\s+)?words\s+(?:that\s+)?"
                         r"(?:you(?:'ve|\s+have)?\s+(?:learned|learnt)|i\s+taught\s+you)[.]*$", re.I)
_FORGET = re.compile(rf"^{_LEAD}forget\s+the\s+word\s+{_HEARD}[.]*$", re.I)


def parse(text: str) -> Said | None:
    """Teaching, listing or forgetting a word; None for anything else."""
    t = " ".join((text or "").replace("’", "'").split())
    if _LIST.match(t):
        return Said("list")
    if _FORGET_ALL.match(t):
        return Said("forget_all")
    if m := _FORGET.match(t):
        return Said("forget", tidy(m["heard"]))
    for kind, patterns in (("teach", _TEACH), ("correct", _CORRECT)):
        for pattern in patterns:
            if (m := pattern.match(t)) and may_learn(m["heard"], m["means"]):
                return Said(kind, tidy(m["heard"]), m["means"].strip())
    return None


def may_learn(heard: str, means: str) -> bool:
    h, m = tidy(heard), tidy(means)
    if not h or not m or h == m or len(h) < 3 or max(len(h.split()), len(m.split())) > LONGEST:
        return False
    if all(w in _ANSWERS or w in _COMMON or w in _command_words() or w.isdigit() for w in h.split()):
        return False
    return not set(m.split()) <= _ANSWERS


@lru_cache(maxsize=1)
def _command_words() -> frozenset[str]:
    from app.desktop import misheard

    return frozenset(re.findall(r"[a-z]+", " ".join((misheard.COMMANDS, misheard.ASKED, *misheard.OPENS)).lower()))


def _load() -> dict:
    kept = STORE.load()
    return kept if isinstance(kept, dict) else {}


def learn(heard: str, means: str, anywhere: bool = True) -> bool:
    """anywhere: also inside a longer sentence (taught); else only as the whole sentence (a yes to "Did you mean?")."""
    if not may_learn(heard, means):
        return False
    words = _load()
    words.pop(tidy(heard), None)
    words[tidy(heard)] = {"means": " ".join(means.split()), "anywhere": anywhere}
    STORE.save(dict(list(words.items())[-MOST:]))
    return True


def forget(heard: str = "") -> int:
    """This word, or with none given all of them. How many were forgotten."""
    words = _load()
    gone = list(words) if not heard else [w for w, v in words.items() if tidy(heard) in (w, tidy(v["means"]))]
    if gone:
        STORE.save({w: v for w, v in words.items() if w not in gone})
    return len(gone)


def known() -> list[tuple[str, str]]:
    return [(w, v["means"]) for w, v in _load().items()]


def fix(text: str) -> str:
    """The sentence as it was meant, with every word that was taught."""
    words = _load()
    if not words:
        return text
    whole = words.get(tidy(text))
    if whole:
        return whole["means"]
    for heard, v in sorted(words.items(), key=lambda w: -len(w[0])):  # the longest first
        if v.get("anywhere"):
            gaps = r"[\s,.-]+".join(re.escape(w) for w in heard.split())
            text = re.sub(rf"(?<!\w){gaps}(?!\w)", lambda _, v=v: v["means"], text, flags=re.I)
    return text
