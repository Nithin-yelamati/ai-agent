"""Time and date answered at once, without Gemini.

"What's the time?" / "Time ఎంత?" / "कितने बजे हैं?" took a full Gemini call (6-13 s on the free
tier), long enough to trigger "On it, sir. I'll tell you when it's done." for a one-line answer.
Here it is answered from the laptop's clock in well under a millisecond, always the same way and
in the language it was asked in.

Only a plain time or date question is answered here ("what time is my meeting?", "remind me at
what time..." still go to the Coordinator).
"""

from __future__ import annotations

import datetime
import re

_PUNCT = re.compile(r"[.,!?;:\"“”‘’()\[\]{}\-–—…।॥]")
_FILLER = {"hey", "jarvis", "ok", "okay", "please", "sir", "now", "right", "current", "the", "tell", "me",
           "can", "you", "could", "ippudu", "ఇప్పుడు", "జార్విస్", "చెప్పు", "చెప్పండి", "అబ్బా", "అసలు",
           "abhi", "अभी", "ज़रा", "जरा", "बताओ", "बताइए", "बता", "जार्विस"}

TIME_QUESTIONS = {
    # English
    "what time is it", "what's the time", "whats the time", "what is the time", "time", "the time",
    "what time", "time please", "what's the time now", "what time is it now",
    # Telugu (script and romanised, as Deepgram writes it)
    "time ఎంత", "టైం ఎంత", "టైమ్ ఎంత", "సమయం ఎంత", "time ఎంతైంది", "టైం ఎంతైంది", "టైమ్ ఎంతైంది",
    "సమయం ఎంతైంది", "ఎన్ని గంటలు", "ఎన్ని గంటలైంది", "ఎన్ని గంటలు అయింది", "time entha", "time enta",
    "time enthaindi", "enni gantalu", "time ఎంత అయింది", "టైం ఎంత అయింది", "సమయం ఎంత అయింది",
    # Hindi
    "कितने बजे हैं", "कितने बजे", "टाइम क्या है", "time क्या है", "समय क्या है", "क्या टाइम है",
    "क्या समय है", "kitne baje hain", "kitne baje", "time kya hai", "kya time hai",
}
DATE_QUESTIONS = {
    "what's the date", "whats the date", "what is the date", "what's today's date", "what is today's date",
    "today's date", "what day is it", "what day is it today", "what is today", "what's today", "date",
    "ఈరోజు తేదీ ఎంత", "తేదీ ఎంత", "ఈ రోజు తేదీ ఎంత", "ఈరోజు ఏ రోజు", "ఈ రోజు ఏ రోజు", "ఈరోజు ఏం వారం",
    "today date ఎంత", "date ఎంత", "ఈరోజు date ఎంత",
    "आज की तारीख क्या है", "आज क्या तारीख है", "तारीख क्या है", "आज कौन सा दिन है", "आज क्या दिन है",
    "aaj ki date kya hai", "aaj kya date hai", "date kya hai",
}

DAYS = {
    "te-IN": ["సోమవారం", "మంగళవారం", "బుధవారం", "గురువారం", "శుక్రవారం", "శనివారం", "ఆదివారం"],
    "hi-IN": ["सोमवार", "मंगलवार", "बुधवार", "गुरुवार", "शुक्रवार", "शनिवार", "रविवार"],
}
TIME_REPLY = {
    "en-IN": "It's {time}{address}.",
    "te-IN": "ఇప్పుడు సమయం {time}{address}.",
    "hi-IN": "अभी {time} बजे हैं{address}।",
}
DATE_REPLY = {
    "en-IN": "Today is {day}, {date}{address}.",
    "te-IN": "ఈరోజు {day}, {date}{address}.",
    "hi-IN": "आज {day} है, {date}{address}।",
}


def _key(text: str) -> str:
    words = [w for w in _PUNCT.sub(" ", (text or "").lower()).split() if w not in _FILLER]
    return " ".join(words)


_TIME_KEYS = {_key(q) for q in TIME_QUESTIONS}
_DATE_KEYS = {_key(q) for q in DATE_QUESTIONS}


def kind(text: str) -> str | None:
    """'time', 'date' or None (not a plain time/date question)."""
    key = _key(text)
    if not key or len(key.split()) > 6:
        return None
    if key in _TIME_KEYS:
        return "time"
    if key in _DATE_KEYS:
        return "date"
    return None


def clock_answer(text: str, language: str, now: datetime.datetime, address: str = "") -> str | None:
    """The spoken answer to a plain time/date question, or None to let the Coordinator handle it."""
    what = kind(text)
    if what is None:
        return None
    lang = language if language in TIME_REPLY else "en-IN"
    addr = f", {address}" if address else ""
    if what == "time":
        clock = now.strftime("%I:%M %p").lstrip("0")  # 4:47 PM
        return TIME_REPLY[lang].format(time=clock, address=addr)
    day = DAYS[lang][now.weekday()] if lang in DAYS else now.strftime("%A")
    date = f"{now.day} {now.strftime('%B %Y')}"  # 5 December 2026
    return DATE_REPLY[lang].format(day=day, date=date, address=addr)
