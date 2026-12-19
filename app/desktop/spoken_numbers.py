"""Numbers as they are said: digits and words in English, Telugu, Hindi and both written in English letters."""

from __future__ import annotations

import re

_EN = ("zero one two three four five six seven eight nine ten eleven twelve thirteen fourteen fifteen sixteen "
       "seventeen eighteen nineteen").split()
WORDS: dict[str, int] = {w: i for i, w in enumerate(_EN)}
WORDS |= {"twenty": 20, "thirty": 30, "forty": 40, "fourty": 40, "fifty": 50, "sixty": 60, "seventy": 70,
          "eighty": 80, "ninety": 90, "hundred": 100}
WORDS |= {  # Telugu
    "సున్నా": 0, "ఒకటి": 1, "ఒక": 1, "ఒంటి": 1, "రెండు": 2, "మూడు": 3, "నాలుగు": 4, "ఐదు": 5, "అయిదు": 5, "ఆరు": 6,
    "ఏడు": 7, "ఎనిమిది": 8, "తొమ్మిది": 9, "పది": 10, "పదకొండు": 11, "పన్నెండు": 12, "పదిహేను": 15, "ఇరవై": 20,
    "ముప్పై": 30, "ముప్ఫై": 30, "నలభై": 40, "నలభయ్": 40, "యాభై": 50, "అరవై": 60, "డెబ్బై": 70, "ఎనభై": 80,
    "తొంభై": 90, "వంద": 100, "నూరు": 100,
}
WORDS |= {  # English numbers as Telugu speech-to-text writes them ("ఫిఫ్టీ పర్సెంట్", 18 Dec log)
    "వన్": 1, "టూ": 2, "త్రీ": 3, "ఫోర్": 4, "ఫైవ్": 5, "సిక్స్": 6, "సెవెన్": 7, "ఎయిట్": 8, "నైన్": 9, "టెన్": 10,
    "ట్వెంటీ": 20, "ట్వంటీ": 20, "థర్టీ": 30, "ఫార్టీ": 40, "ఫిఫ్టీ": 50, "సిక్స్టీ": 60, "సెవెంటీ": 70, "ఎయిటీ": 80,
    "నైంటీ": 90, "హండ్రెడ్": 100,
}
WORDS |= {  # Hindi
    "शून्य": 0, "एक": 1, "दो": 2, "तीन": 3, "चार": 4, "पांच": 5, "पाँच": 5, "छह": 6, "छः": 6, "छे": 6, "सात": 7,
    "आठ": 8, "नौ": 9, "दस": 10, "ग्यारह": 11, "बारह": 12, "पंद्रह": 15, "पन्द्रह": 15, "बीस": 20, "तीस": 30,
    "चालीस": 40, "पैंतालीस": 45, "पचास": 50, "साठ": 60, "सत्तर": 70, "अस्सी": 80, "नब्बे": 90, "सौ": 100,
}
# Written in English letters. Left out on purpose because they are other words too: "do" (2, but also "do"),
# "ek"/"oka" (1: "a"), "sat" (Saturday), "che" / "aru" (parts of verbs), "nau", "no".
WORDS |= {
    "rendu": 2, "moodu": 3, "mudu": 3, "naalugu": 4, "nalugu": 4, "aidu": 5, "ayidu": 5, "aaru": 6, "edu": 7,
    "yedu": 7, "enimidi": 8, "thommidi": 9, "tommidi": 9, "padi": 10, "padakondu": 11, "pannendu": 12,
    "padihenu": 15, "iravai": 20, "iravay": 20, "muppai": 30, "muppay": 30, "nalabhai": 40, "nalabai": 40,
    "yabhai": 50, "yabai": 50, "aravai": 60, "debbai": 70, "enabhai": 80, "thombhai": 90, "vanda": 100,
    "teen": 3, "chaar": 4, "char": 4, "paanch": 5, "panch": 5, "chhah": 6, "chhe": 6, "chah": 6, "saat": 7,
    "aath": 8, "aat": 8, "das": 10, "dus": 10, "gyarah": 11, "barah": 12, "baarah": 12, "pandrah": 15, "bees": 20,
    "bis": 20, "tees": 30, "tis": 30, "chalis": 40, "chaalis": 40, "pachas": 50, "pachaas": 50, "saath": 60,
    "sattar": 70, "assi": 80, "nabbe": 90, "sau": 100,
}
_TWO = re.compile(r"\s*(?:बजे|मिनट|मिनिट|घंट|घण्ट|प्रतिशत|पर|दिन|सौ)")
_TENS = {20, 30, 40, 50, 60, 70, 80, 90}
_WORD = re.compile(r"\d+(?::\d{2})?|[A-Za-z]+|[\u0C00-\u0C7F\u200c]+|[\u0900-\u097F]+")
# Case endings written onto the number: "నలభైకి" (to 40), "ఆరింటికి" (at 6), "ఏడుకి", "పదిన్నర" is handled elsewhere.
_OBLIQUE = {"ఆరింటి": 6, "ఏడింటి": 7, "రెండింటి": 2, "మూడింటి": 3, "నాలుగింటి": 4, "ఐదింటి": 5, "అయిదింటి": 5,
            "ఎనిమిదింటి": 8, "తొమ్మిదింటి": 9, "పదింటి": 10, "ఒంటిగంట": 1, "పదకొండింటి": 11, "పన్నెండింటి": 12}
_ENDINGS = ("కి", "కు", "కే", "లో", "న", "వరకు", "శాతం", "శాతానికి")


def word_value(word: str) -> int | None:
    w = word.lower().replace("\u200c", "")
    if w in WORDS:
        return WORDS[w]
    for stem, value in _OBLIQUE.items():
        if w.startswith(stem):
            return value
    for end in _ENDINGS:
        if w.endswith(end) and (w[: -len(end)] in WORDS):
            return WORDS[w[: -len(end)]]
    return None


def numbers(text: str) -> list[tuple[int, int, int]]:
    """Every number said, in order: (value, start, end). "forty five" is one 45; "6:30" gives 6 and 30."""
    out: list[tuple[int, int, int]] = []
    for m in _WORD.finditer(text):
        word = m.group(0)
        if word[0].isdigit():
            at = m.start()
            for part in word.split(":"):
                out.append((int(part), at, at + len(part)))
                at += len(part) + 1
            continue
        value = word_value(word)
        if value is None or (word == "दो" and not _TWO.match(text, m.end())):  # "कर दो" is "do it", not 2
            continue
        if out and 1 <= value <= 9 and out[-1][0] in _TENS and not text[out[-1][1]].isdigit() \
                and text[out[-1][2]:m.start()].strip(" -") == "":
            out[-1] = (out[-1][0] + value, out[-1][1], m.end())
        else:
            out.append((value, m.start(), m.end()))
    return out


def values(text: str) -> set[int]:
    return {v for v, _, _ in numbers(text)}
