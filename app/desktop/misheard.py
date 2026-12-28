# ruff: noqa: E501  (tables of phrases)
"""A short command that was heard wrong, taken for what it sounds like (Jai Surya).

The speech-to-text hears long sentences well (92% right with noise, measured 19 Dec with Indian voices) but short commands
badly (64%): "switch tab" comes back as "Switch that.", "open Brave" as "Open brake.", "Nithin home chat" as "meeting home
chat". An AI can't repair that: it doesn't know what was said. But there are only so many commands, so a short sentence that
means nothing to Jarvis is compared, by sound, with the commands there are:

    meant("switch that")     -> Guess("switch tab", sure=True)          done as if it was said
    meant("same dick")       -> Guess("send it", sure=False)            asked: "Did you mean: send it?"
    meant("what a nice day") -> None

Also hint_words(): the phrases the speech-to-text is told to listen for (64% -> 72% by itself).
"""

from __future__ import annotations

import re
from dataclasses import dataclass
from functools import lru_cache


@dataclass(frozen=True)
class Guess:
    phrase: str
    sure: bool


# Heard wrong like this again and again (19 Dec: ~60 commands, 5 Indian voices, two levels of noise): taken at their word.
_HEARD = {
    "switch tab": "switch that|switch down|switch them|switch cap|switch tap|switch tape|switch top|switch dab|switch stab|which tab|switched up|richdown",
    "close tab": "close them|close down|close the tap|close tap|close cap|closed up|low tab|low stab|low scap|low scan|clothes tab",
    "next tab": "next step|next time|next up|next stab|next top|next tap", "previous tab": "previous step|previous time|previous stop|previous gap|previous death|previous stab|previous tap|preview stop",
    "new tab": "new town|newtown|new them|new tap|new dab|new time",
    "scroll up": "scrona|skrona|sprona|sprunda|stronka|scronka|rhonda|ronda|roller|scroll app|scroll of|scroller|stroll up|scroll her|screw up", "scroll down": "stroll down|scroll town|squall down",
    "open vs code": "open versus code|open versus quote|open buses code|open this code|open vsc|open b s code|open we has code|open vs quote",
    "open youtube": "open uq|open you too|open utube", "open chrome": "open room|open crome|open groom|open rome",
    "open brave": "open brake|open break|open bridge|open grate|open great|open gate|open drape|open green|open grave|open brain|open breath|open rave",
    "close brave": "close brain|close break|close brake|close breath|close grip|close plate|close gate|close grave|close bridge|closely",
    "close chrome": "close room|close throat|close groove|close block|close group|close book|close chroma|close rome|low screw|two stroke|close from|clothes grow",
    "paste it": "baste it|basic|basting|basket|beast it|based it|face it|pasted", "send it": "same it|same dick|syndic|sand it|sendit|cent it", "save it": "david|steven|say vit|safe it",
    "lock the laptop": "not the laptop|look the laptop|log the laptop|luck the laptop|lock the lap top", "copy that": "popida|copy bat|coffee that", "go back": "rule back|go bag|buba|go bad|goback",
    "undo that": "underbound|under that|and do that", "take a screenshot": "data screenshot|take the screen shot|tech a screenshot", "show desktop": "through desktop|two disco|two discs|so desktop",
    "brightness up": "rightness up|blankness|brightness app", "unmute the video": "and mute the video|a mute the video|on mute the video", "pause the video": "paws the video|boss the video|cause the video|was the video"}
HEARD = {h: meant for meant, all_heard in _HEARD.items() for h in all_heard.split("|")}

# The commands a short sentence is compared with. Those in ASKED are never done on a guess, only asked about.
COMMANDS = """switch tab|next tab|previous tab|new tab|scroll up|scroll down|stop scrolling|volume up|volume down|unmute the video|mute the video|pause the video|play the video|next video|brightness up|brightness down
take a screenshot|go back|go forward|refresh the page|copy that|undo that|minimise the window|maximise the window|switch window|type hello|send hello"""
ASKED = """close tab|close chrome|close brave|close whatsapp|close spotify|paste it|save it|send it|send this screenshot|send the last video|lock the laptop|mute the laptop|show desktop|remove the message|read the messages"""
_PHRASES = [(p, True) for p in re.split(r"[|\n]", COMMANDS)] + [(p, False) for p in re.split(r"[|\n]", ASKED)]
OPENS = ("whatsapp", "vs code", "chrome", "brave", "youtube", "spotify", "notepad", "settings", "downloads", "documents", "pictures", "camera roll", "file explorer", "gmail", "edge", "telegram",
         "calculator", "the screenshot", "the screenshot folder", "bluetooth settings", "sound settings", "instagram", "my resume")
LONGEST = 4  # words; longer sentences are heard well ("open ... chat" may have more)
SURE, MAYBE = 0.86, 0.74  # how alike it must sound to be taken as said / to be asked about
AHEAD = 0.05  # and how much more than any other command

# ---- how a word sounds, roughly --------------------------------------------------------------------------------------

_SPELLED = [(r"[^a-z ]", ""), (r"\bwhats app\b", "whatsapp"), (r"ough\b", "o"), (r"tion", "shan"), (r"ph", "f"), (r"ght", "t"), (r"gh", "g"), (r"^kn|(?<= )kn", "n"),
            (r"ck", "k"), (r"tch", "C"), (r"ch", "C"), (r"sh", "S"), (r"th", "d"), (r"qu", "kw"), (r"c(?=[eiy])", "s"), (r"c", "k"), (r"q", "k"), (r"x", "ks"),
            (r"z", "s"), (r"w", "v"), (r"g(?=[ei])", "j"), (r"(?<=[aeiou])y\b", ""), (r"(?<=[aeiou])r(?=[^aeiou]|\b)", "r"), (r"e\b", ""), (r"(.)\1+", r"\1")]
_VOWEL = {"a": "a", "e": "e", "i": "e", "y": "e", "o": "o", "u": "o"}
_CLOSE = {  # sounds that are easily taken for each other, and how far apart they are (0 the same, 1 nothing alike)
    "pb": .25, "td": .25, "kg": .3, "mn": .3, "sS": .4, "SC": .35, "Cj": .35, "Sj": .5, "fv": .4, "bv": .4, "pf": .5, "rl": .4, "pt": .55, "pk": .55, "tk": .5, "bd": .55, "bg": .6, "dg": .55,
    "bm": .55, "dn": .5, "tC": .45, "dj": .45, "sC": .5, "kC": .6, "pm": .6, "dm": .6, "tm": .65, "bn": .65, "tn": .6, "sk": .8, "ts": .65, "ds": .6, "ae": .2, "ao": .2, "eo": .3}
_COST = {(a, b): c for pair, c in _CLOSE.items() for a, b in (tuple(pair), tuple(reversed(pair)))}


@lru_cache(maxsize=4096)
def sound(text: str) -> str:
    t = text.lower()
    for pattern, to in _SPELLED:
        t = re.sub(pattern, to, t)
    return re.sub(r"([aeo])\1+", r"\1", "".join(_VOWEL.get(c, c) for c in t)).strip()


def _cost(a: str, b: str) -> float:
    if a == b:
        return 0.0
    if " " in (a, b):
        return 0.35
    if (a in "aeo") != (b in "aeo"):
        return 1.0
    return _COST.get((a, b), 1.0)


@lru_cache(maxsize=20000)
def alike(a: str, b: str) -> float:
    """0..1: how much two texts sound alike."""
    x, y = sound(a), sound(b)
    if not x or not y:
        return 0.0

    def gap(c: str) -> float:
        return 0.2 if c == " " else 0.45 if c in "aeo" else 0.75
    row = [0.0]
    for c in y:
        row.append(row[-1] + gap(c))
    for c in x:
        new = [row[0] + gap(c)]
        for n, d in enumerate(y, 1):
            new.append(min(row[n] + gap(c), new[n - 1] + gap(d), row[n - 1] + _cost(c, d)))
        row = new
    return max(0.0, 1 - row[-1] / max(len(x), len(y)))


def _best(heard: str, options: list[tuple[str, bool]], sure: float, maybe: float) -> tuple[str, bool] | None:
    """The option that sounds most like it: (it, may it be done at once?), or None if none does or two do."""
    scored = sorted(((alike(heard, o), o, may) for o, may in options), reverse=True)
    if not scored or scored[0][0] < maybe or abs(len(sound(heard)) - len(sound(scored[0][1]))) > 3:
        return None
    best, option, may = scored[0]
    ahead = best - (scored[1][0] if len(scored) > 1 else 0.0) >= AHEAD
    return option, may and best >= sure and ahead


_OPEN = re.compile(r"^(?:open|hope in|often|open up)\s+(?:the\s+|my\s+)?(?P<what>.+)$")
_SURE_NAMES = frozenset("dad daddy papa nanna father mom mum mummy mommy amma mother brother sister anna akka".split())
_CHAT = re.compile(r"\s+(?:chat|chats|check|chart|jack|chad|charge|shirt|cherry|church)$|\s?(?:we|me)chat$|cha$")


def meant(text: str, chats: list[str] | tuple[str, ...] = (), exists=lambda name: False) -> Guess | None:
    """The command this sounds like, or None. `exists(name)`: is there really an app, site or folder called that?
    Ask only for a sentence that means nothing as it is."""
    heard = " ".join(re.sub(r"[^\w\s']", " ", text.lower()).split())
    heard = re.sub(r"^(?:(?:ok|okay|now|please|hey|jarvis|and|so|then|no) )+|(?: (?:please|now|jarvis|sir))+$", "", heard)
    words = heard.split()
    if not words or not heard.isascii() or len(heard) < 4:
        return None
    if heard in HEARD:
        phrase = HEARD[heard]
        return Guess(phrase, phrase not in ASKED)
    if m := _OPEN.match(heard):
        what = m["what"]
        if what in {c.lower() for c in chats}:
            return Guess(f"open {what} chat", True)  # "Open Nithin home."
        if exists(what) or len(words) > 7:
            return None
        if _CHAT.search(" " + what):  # someone's chat, whoever it is: never an app
            name = _CHAT.sub("", " " + what).strip()
            if name.lower() in {c.lower() for c in chats}:
                return Guess(f"open {name} chat", True) if not heard.endswith(" chat") else None
            if name in _SURE_NAMES:  # "open daddy chat", with only Mummy's known: asked "open mummy chat?" (19 Dec)
                return None
            found = _best(name, [(c.lower(), True) for c in chats], 0.80, 0.50) if name else None
            return Guess(f"open {found[0]} chat", False) if found else None  # a person: always asked
        found = _best(what, [(o, True) for o in OPENS], 0.78, 0.62)
        return Guess(f"open {found[0]}", found[1]) if found else None
    if not 2 <= len(words) <= LONGEST:
        return None  # one word is too little to go by, unless it's in HEARD
    found = _best(heard, _PHRASES, SURE, MAYBE)
    if not found or found[0] == heard or alike(words[0], found[0].split()[0]) < 0.6:
        return None
    return Guess(*found)


def known_slip(text: str) -> bool:
    """One of the words it has been heard as before: never what was said, even if it means something."""
    return " ".join(re.sub(r"[^\w\s']", " ", text.lower()).split()) in HEARD


_SAY = {"ask": ("Did you mean: {phrase}?", "{phrase} అన్నారా?", "क्या आपने कहा: {phrase}?"),
        "again": ("Okay. Please say it again.", "సరే. మళ్ళీ చెప్పండి.", "ठीक है। फिर से बोलिए।")}


def say(what: str, language: str, **words) -> str:
    return _SAY[what][{"te": 1, "hi": 2}.get((language or "en")[:2], 0)].format(**words)


# ---- what the speech-to-text listens for --------------------------------------------------------------------------------

_HINTS = """switch tab|close tab|next tab|previous tab|new tab|scroll up|scroll down|open WhatsApp|open VS Code|open Chrome|close Chrome|open Brave|close Brave|volume up|volume down|set the volume|set brightness|take a screenshot|screenshot folder|go back
paste it|copy that|send it|save it|send hello|type hello|undo that|lock the laptop|minimise the window|switch window|pause the video|unmute the video|refresh the page|remove the message|read the messages|camera roll|downloads folder|check my laptop"""
_FIRST_HINTS = ["lofi music"]  # 28 Dec: heard as "offline music" and "lovely music"
MOST_HINTS = 50  # what Deepgram takes


def hint_words(names: list[str], owner_words: list[str], chats: list[str], own: list[str] | tuple[str, ...] = ()) -> list[str]:
    """Names first (nobody can guess them), then `own` (their browser profiles and the words they taught), then the commands
    as whole phrases, then single words while there's room."""
    out = [f"{c} chat" for c in chats[-6:]] + names[:12] + list(own)[:10] + _FIRST_HINTS
    for word in [*re.split(r"[|\n]", _HINTS), *owner_words, *names[12:]]:
        out.append(word)
    return list({w.lower(): w for w in reversed(out) if w.strip()}.values())[::-1][:MOST_HINTS]
