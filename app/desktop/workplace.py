# ruff: noqa: E501  (tables of phrases)
"""The window Jarvis works in, until the owner changes it (Jai Surya), and what is said about it.

    place = Workplace()
    await place.hold(text)    # before a request: the window is still in front, or is brought back
    await place.settle(text)  # after it

19 Dec: "open WhatsApp", "open Nithin home chat", then "type", "send hello", "remove the message" each went to the AI,
which didn't know where the owner was: it typed words it had made up and said it couldn't delete them.

The window in front when a request ends is the place of work. It changes when the owner says so ("open ...", "switch
to ...", "close") or changes it by hand (mouse or keyboard used since). A window that came up by itself doesn't count:
the place of work is brought back before anything is typed, scrolled, pressed or sent.

parse() understands what is said about the window, in English, Telugu, Hindi and mixed; no AI is asked.
"""

from __future__ import annotations

import asyncio
import logging
import re
from dataclasses import dataclass

log = logging.getLogger(__name__)

ASK_WITHIN = 60.0  # seconds "What should I type?" waits for the words

# ---- what is said ---------------------------------------------------------------------------------------


@dataclass(frozen=True)
class Here:
    kind: str  # type | what_to_type | clear | unsend | send_typed | say | what_to_say
    text: str = ""


_LEAD = re.compile(r"^(?:(?:ok|okay|no|now|so|and|then|please|hey|jarvis|can you|could you|will you|just)\b[,.!? ]*)+", re.I)
_LEAD_LOCAL = re.compile(r"^(?:(?:ఇప్పుడు|ఓకే|సరే|జార్విస్|అప్పుడు|अब|ठीक है|जार्विस|फिर)[,.!? ]+)+")
_TAIL = re.compile(r"[,.!? ]+(?:please|now|jarvis|sir)$", re.I)
_POLITE = re.compile(r"[,.!? ]+(?:please|jarvis)$", re.I)  # "type I'm leaving now": the "now" is theirs
_WA = r"(?:whats\s?app|వాట్సాప్|వాట్సప్|व्हाट्सएप|व्हाट्सऐप|वॉट्सऐप)"
_PLACE = (rf"(?:\s*\b(?:in|on|into)\s+(?:the\s+|this\s+|my\s+)?(?:{_WA}|chat|box|message\s+box|here|it|window)|\s+here|"
          rf"\s*{_WA}\s?(?:లో|में|पर))")
_MSG = r"(?:messages?|texts?|words?|msg|మెసేజ్|మెస్సేజ్|టెక్స్ట్|मैसेज|मेसेज|टेक्स्ट|संदेश)"
_THE = r"(?:(?:a|the|this|that|my|your|our|some|of|type|typed|unsent|whole|entire|ఈ|ఆ|నా|यह|वह|ये|मेरा|इस)\s+)*"
_DO_TE = r"(?:చేయి|చేయండి|చెయ్యి|చెయ్యండి|చేయ్|చెయ్|చేసేయ్|చేసెయ్)"
_DO_HI = r"(?:करो|कर\s+दो|करिए|कीजिए|कर)"
_TYPE_TE, _TYPE_HI = rf"టైప్\s*{_DO_TE}", rf"टाइप\s*{_DO_HI}"
_DEL_TE = rf"(?:(?:డిలీట్|రిమూవ్|క్లియర్|ఇరేస్)\s*{_DO_TE}|తీసేయ్|తీసేయి|తీసెయ్|తీసేయండి|తొలగించు|తొలగించండి|చెరిపేయ్|చెరిపేయి)"
_DEL_HI = rf"(?:(?:डिलीट|रिमूव|क्लियर|साफ)\s*{_DO_HI}|हटाओ|हटा\s+दो|मिटाओ|मिटा\s+दो)"
_SEND_TE = rf"(?:పంపు|పంపండి|పంపించు|పంపించండి|పంపేయ్|సెండ్\s*{_DO_TE})"
_SEND_HI = rf"(?:भेजो|भेज\s+दो|भेजिए|सेंड\s*{_DO_HI})"
_ERASE = r"(?:delete|remove|clear|erase|undo|cancel|take\s+(?:back|out|away)|get\s+rid\s+of|backspace)"
_TYPED_BY = r"(?:\s+(?:that\s+)?(?:you|i|we)(?:'ve|\s+have)?\s+(?:just\s+)?(?:typed|wrote|written|entered))"


def _all(*patterns: str) -> list[re.Pattern]:
    return [re.compile(rf"^(?:{p})$", re.I | re.S) for p in patterns]


_NOTHING_TO_TYPE = _all(
    rf"(?:start\s+)?(?:type|typing|write)(?:\s+(?:it|something|here|out|down))?(?:\s+{_THE}{_MSG})?{_PLACE}?",
    rf"(?:{_WA}\s?లో\s+)?(?:{_THE}{_MSG}\s+)?{_TYPE_TE}",
    rf"(?:{_WA}\s+(?:में|पर)\s+)?(?:{_THE}{_MSG}\s+)?{_TYPE_HI}")
_NOTHING_TO_SAY = _all(
    rf"(?:send|write)\s+(?:a|another|one\s+more|some)\s+(?:new\s+)?{_MSG}{_PLACE}?",
    rf"(?:{_WA}\s?లో\s+)?(?:ఒక|ఇంకో)\s+{_MSG}\s+{_SEND_TE}", rf"(?:एक|और एक)\s+{_MSG}\s+{_SEND_HI}")
_CLEAR = _all(
    rf"{_ERASE}\s+(?:it|that|this|{_THE}{_MSG}|what|everything|all|whatever){_TYPED_BY}?{_PLACE}?"
    r"(?:\s+from\s+(?:the\s+)?(?:box|chat|message\s+box))?",
    r"(?:clear|empty)\s+(?:the\s+)?(?:(?:text|message|chat|input)\s+)?box",
    rf"(?:don'?t|do\s+not)\s+send(?:\s+(?:it|that|this))?[,.]?\s+(?:and\s+|just\s+)?{_ERASE}\s+(?:it|that|{_THE}{_MSG})",
    rf"(?:అది|దాన్ని|ఇది|{_THE}{_MSG}(?:ని|ను)?|(?:నువ్వు\s+)?టైప్\s+(?:చేసింది|చేసినది|చేసినదాన్ని|చేసిన\s+{_MSG}(?:ని|ను)?))\s+{_DEL_TE}",
    rf"(?:वो|वह|इसे|उसे|{_THE}{_MSG}(?:\s+को)?|जो\s+टाइप\s+किया(?:\s+(?:है|वो|वह|उसे))*)\s+{_DEL_HI}")
# "It is still not sender, so you can, remove the message": half heard, but it can only mean this.
_CLEAR_LOOSE = re.compile(rf"\bnot\s+(?:yet\s+)?(?:sen[dt]\w*|gone)\b.*\b{_ERASE}\b"
                          rf"|\b{_ERASE}\b.*\b(?:typed|typing|unsent|not\s+sent)\b", re.I)
# "Delete the message that you sent to daddy": a sent one.
_UNSEND = re.compile(rf"\b(?:{_ERASE}|unsend)\b.*\b(?:sent|send|went)\b|\bsent\b.*\b(?:{_ERASE}|unsend)\b"
                     r"|పంపిన.*(?:డిలీట్|తీసేయ్|తొలగించు)|भेजा हुआ.*(?:डिलीट|हटा)|भेजे हुए.*(?:डिलीट|हटा)", re.I)
_SEND_TYPED = _all(
    rf"send(?:\s+(?:it|this|that|{_THE}{_MSG}))?(?:\s+now)?{_PLACE}?",
    r"send\s+(?:what|whatever)\s+(?:you|i)\s+(?:typed|wrote)",
    rf"(?:(?:అది|దాన్ని|ఇది|{_THE}{_MSG}(?:ని|ను)?)\s+)?{_SEND_TE}", rf"(?:(?:वो|इसे|उसे|{_THE}{_MSG})\s+)?{_SEND_HI}")
_TYPE = _all(
    rf"type(?:\s+(?:out|here|{_THE}{_MSG}(?:\s+(?:saying|that))?))?{_PLACE}?\s*[:,.]?\s+(?P<text>.+?)",
    rf"(?:{_WA}\s?లో\s+)?(?P<text>.+?)\s+(?:అని\s+)?{_TYPE_TE}",
    rf"(?:{_WA}\s+(?:में|पर)\s+)?(?P<text>.+?)\s+{_TYPE_HI}", rf"{_TYPE_HI}\s*[:,]?\s+(?P<text>.+)")
_SAY = _all(
    r"(?:send|reply|say|tell\s+(?:him|her|them))(?:\s+(?:him|her|them|back))?"
    r"(?:\s+(?:(?:a|the|this)\s+)?(?:message|reply)\b)?"
    r"(?:\s+(?:saying|that|with))?\s*[:,.]?\s+(?P<text>.+?)",
    rf"(?P<text>.+?)\s+అని\s+(?:{_MSG}\s+)?{_SEND_TE}", rf"(?P<text>.+?)\s+(?:{_MSG}\s+)?{_SEND_HI}")
_AT_THE_END = re.compile(rf"{_PLACE}$", re.I)
# "టెర్మినల్‌లో జైసూర్య అని టైప్ చేయండి", "नोटपैड में ... टाइप करो": a place is named first (WhatsApp is taken off before).
_PLACE_FIRST = re.compile(r"^\S+(?:\s\S+){0,2}?\s?(?:లో|లొ|లోకి|में|पर)\s", re.I)
# Words to be made up, or another place: the AI's.
_FOR_THE_AI = re.compile(
    r"^(?:an?|the|my|some)\s+(?:\w+\s+){0,3}(?:letter|email|mail|essay|poem|story|code|program|paragraph|article|summary|"
    r"reply|application|list|joke|caption|date|time|address)\b"
    r"|\b(?:in|into|on)\s+(?:the\s+|a\s+)?(?:notepad|word|excel|chrome|brave|edge|google|youtube|search|terminal|"
    r"vs\s?code|telegram|gmail|browser)\b", re.I)
_NOT_A_CHAT_MESSAGE = re.compile(
    r"^(?:it|that|this|again|something|anything|me|to)\b"
    r"|\b(?:e-?mails?|gmail|sms|telegram|photos?|pictures?|images?|videos?|files?|documents?|pdf|screenshots?|links?|"
    r"location|my\s+(?:phone|mobile))\b|\bto\s+\w+(?:\s+\w+){0,2}$|ఫోన్|ఫోటో|ఫైల్|\S(?:కి|కు)\s|मेल|फोटो|फ़ोटो|फाइल|\sको\s", re.I)


def _lead_off(text: str) -> str:
    return _LEAD_LOCAL.sub("", _LEAD.sub("", (text or "").strip().replace("’", "'")).strip())


def tidy(text: str) -> str:
    return _TAIL.sub("", _lead_off(text).rstrip(".!? ।")).strip()


def _matches(patterns: list[re.Pattern], t: str) -> re.Match | None:
    return next((m for p in patterns if (m := p.match(t))), None)


def _words_of(m: re.Match) -> str:
    return _AT_THE_END.sub("", m["text"]).strip(" \"'“”")


def nothing_to_type(said: str) -> bool:
    """'Okay. Type', 'type a message', 'type in WhatsApp': no words to type were said (19 Dec: the AI made some up)."""
    last = re.split(r"(?<=[.!?।])\s+", (said or "").strip())[-1]
    return any(_matches(_NOTHING_TO_TYPE, tidy(t)) for t in (said or "", last))


def parse(text: str, *, chat: str = "", typed: bool = False) -> Here | None:
    """What is asked of the window in front, or None. `chat`: the WhatsApp chat that is open there, if one is.
    `typed`: Jarvis typed something there that wasn't sent."""
    t = tidy(text)
    if not t:
        return None
    if nothing_to_type(text):
        return Here("what_to_type")
    if (typed or chat) and (_matches(_CLEAR, t) or _CLEAR_LOOSE.search(t)):
        return Here("clear")
    if (chat or re.search(_WA, t, re.I)) and _UNSEND.search(t) and not re.search(r"\be-?mail|\bgmail|don'?t", t, re.I):
        return Here("unsend")
    if typed and chat and _matches(_SEND_TYPED, t):
        return Here("send_typed")
    if chat and (_matches(_NOTHING_TO_SAY, t) or (_matches(_SEND_TYPED, t) and t.lower() != "send")):
        return Here("what_to_say")
    whole = _POLITE.sub("", _lead_off(text).rstrip(". ।")).strip()  # their own "?" and "now" stay in the words
    if (m := _matches(_TYPE, whole) or _matches(_TYPE, t)) and not _FOR_THE_AI.search(m["text"]) \
            and not _PLACE_FIRST.match(m["text"]):
        words = _words_of(m)
        return Here("type", words) if words else Here("what_to_type")
    m = (_matches(_SAY, whole) or _matches(_SAY, t)) if chat else None
    if m and not _NOT_A_CHAT_MESSAGE.search(m["text"]) and not _FOR_THE_AI.search(m["text"]) and (words := _words_of(m)):
        return Here("say", words)
    return None


_CHANGES = re.compile(
    r"\b(?:open|opens|launch|start|switch|go\s+to|close|quit|exit|minimi[sz]e|maximi[sz]e|show|play|desktop|window|"
    r"bring|move\s+to|search)\b"
    r"|ఓపెన్|తెరువు|తెరవండి|మూసేయ్|మూసెయ్|క్లోజ్|మార్చు|స్విచ్|ప్లే|విండో|खोल|बंद|ओपन|क्लोज|स्विच|बदल|चला|विंडो", re.I)
_ACTS_HERE = re.compile(
    r"\b(?:type|write|send|delete|remove|clear|erase|scroll|press|click|select|copy|cut|paste|undo|redo|save|enter|tab|"
    r"back|forward|refresh|reload|next|previous|zoom|reply|post|comment|like|read|here|this)\b"
    r"|టైప్|పంపు|పంపండి|సెండ్|డిలీట్|తీసేయ్|స్క్రోల్|నొక్కు|క్లిక్|కాపీ|పేస్ట్|టాబ్|ట్యాబ్|ఇక్కడ|చదువు"
    r"|टाइप|भेज|डिलीट|हटा|मिटा|स्क्रॉल|दबा|क्लिक|कॉपी|पेस्ट|टैब|यहाँ|यहां|पढ़", re.I)


def changes_place(text: str) -> bool:
    return bool(_CHANGES.search(text or ""))


def acts_here(text: str) -> bool:
    return bool(_ACTS_HERE.search(text or "")) and not changes_place(text)


# ---- the window -----------------------------------------------------------------------------------------


@dataclass(frozen=True)
class Window:
    hwnd: int
    title: str
    program: str  # "whatsapp.root.exe"


def _front() -> Window | None:
    from app.tools import _shell, windows

    front = windows._front()
    return Window(front.hwnd, front.title, _shell._window_exe(front.hwnd).lower()) if front else None


def _exists(hwnd: int) -> bool:
    import ctypes

    return bool(ctypes.windll.user32.IsWindow(hwnd))


def _bring_back(window: Window) -> bool:
    from app.tools import _shell

    return bool(_shell._bring_up(window.hwnd, window.title or "window"))


def _last_input() -> int:
    """When the mouse or keyboard was last used (Windows' own clock, ms)."""
    import ctypes

    class LastInput(ctypes.Structure):
        _fields_ = [("cbSize", ctypes.c_uint), ("dwTime", ctypes.c_uint)]

    info = LastInput(ctypes.sizeof(LastInput), 0)
    ctypes.windll.user32.GetLastInputInfo(ctypes.byref(info))
    return info.dwTime


SETTLE = 0.3


class Workplace:
    """One per laptop."""

    def __init__(self) -> None:
        self.window: Window | None = None
        self._at_start: Window | None = None
        self._input_at = 0
        self._may_change = True  # the last request opened or switched something: its window can come up late

    def _look(self) -> Window | None:
        from app.tools._shell import is_windows

        if not is_windows():
            return None
        try:
            front = _front()
        except Exception:
            log.debug("couldn't see the window in front", exc_info=True)
            return None
        if front is None or (front.program == "explorer.exe" and front.title in ("", "Program Manager")):
            return None  # the empty desktop or the taskbar: no place of work
        return front

    async def hold(self, text: str) -> None:
        """Before a request: know where the owner is, and be there if the request acts on the window."""
        front = self._at_start = await asyncio.to_thread(self._look)
        kept = self.window
        if kept is None or (front is not None and front.hwnd == kept.hwnd):
            self.window = front
            return
        if front is not None and (self._may_change or await asyncio.to_thread(_last_input) != self._input_at
                                  or not await asyncio.to_thread(_exists, kept.hwnd)):
            log.info("working in %s now", front.program)
            self.window = front
            return
        if acts_here(text):
            back = await asyncio.to_thread(_bring_back, kept)
            log.info("another window came up by itself; %s %s", kept.program,
                     "is in front again" if back else "didn't come back")
            await asyncio.sleep(SETTLE)
            self._at_start = kept if back else front

    async def settle(self, text: str) -> None:
        """After a request: where it ended is where the owner works now, if it changed the window."""
        self._may_change = changes_place(text)
        front = await asyncio.to_thread(self._look)
        if front is None:
            return
        moved = self._at_start is None or front.hwnd != self._at_start.hwnd
        if self._may_change or self.window is None or moved:
            self.window = front
        self._input_at = await asyncio.to_thread(_last_input)

    @property
    def in_whatsapp(self) -> bool:
        return bool(self.window and "whatsapp" in self.window.program)

    @property
    def chat(self) -> str:
        """The WhatsApp chat Jarvis opened last, while WhatsApp is the place of work ('' elsewhere)."""
        from app.tools import whatsapp

        return whatsapp.opened["chat"] if self.in_whatsapp else ""

    @property
    def typed(self) -> bool:
        from app.tools import keyboard

        return bool(self.window and keyboard.unsent(self.window.hwnd))

    def describe(self) -> str:
        """For the AI: "WhatsApp, the chat with Nithin home"."""
        if not self.window:
            return ""
        if self.in_whatsapp:
            return "WhatsApp" + (f", the chat with {self.chat}" if self.chat else "")
        return self.window.program.split(".")[0]


# ---- doing it -------------------------------------------------------------------------------------------

SAY = {  # en, te, hi
    "what_to_type": ("What should I type?", "ఏం టైప్ చేయమంటారు?", "क्या टाइप करूँ?"),
    "what_to_say": ("What should I send to {name}?", "{name}కి ఏం పంపమంటారు?", "{name} को क्या भेजूँ?"),
    "typed": ('Typed "{text}".', '"{text}" టైప్ చేశాను.', '"{text}" टाइप कर दिया।'),
    "typed_long": ("Typed it.", "టైప్ చేశాను.", "टाइप कर दिया।"),
    "clear": ("Removed what was typed.", "టైప్ చేసింది తీసేశాను.", "जो टाइप किया था, हटा दिया।"),
    "emptied": ("I emptied the message box. A message that was already sent, I can't delete.",
                "మెసేజ్ బాక్స్ ఖాళీ చేశాను. ఇప్పటికే పంపిన మెసేజ్‌ని నేను డిలీట్ చేయలేను.",
                "मैसेज बॉक्स खाली कर दिया। जो मैसेज जा चुका है, उसे मैं डिलीट नहीं कर सकता।"),
    "unsend": ("I can't delete a message that was already sent. In WhatsApp, right-click it and choose Delete.",
               "ఇప్పటికే పంపిన మెసేజ్‌ని నేను డిలీట్ చేయలేను. వాట్సాప్‌లో దానిపై రైట్ క్లిక్ చేసి Delete ఎంచుకోండి.",
               "जो मैसेज जा चुका है, उसे मैं डिलीट नहीं कर सकता। व्हाट्सएप में उस पर राइट क्लिक करके Delete चुनिए।"),
    "instead": ("Okay. What should I do instead?", "సరే. బదులుగా ఏం చేయమంటారు?", "ठीक है। फिर क्या करूँ?"),
    "send_typed": ("Sent it.", "పంపాను.", "भेज दिया।"),
    "left": ("Okay, I typed nothing.", "సరే, ఏమీ టైప్ చేయలేదు.", "ठीक है, कुछ टाइप नहीं किया।"),
}


def say(what: str, language: str, **words) -> str:
    return SAY[what][{"te": 1, "hi": 2}.get((language or "en")[:2], 0)].format(**words)


async def do(here: Here, place: Workplace, language: str) -> str:
    """type, clear or send_typed, and what happened. ("say" is asked first: whatsapp_local.)"""
    from app.agents import limits
    from app.tools import keyboard, screen, whatsapp

    if here.kind == "unsend":
        return say("unsend", language)
    if here.kind == "type":
        out = await keyboard.type_text(here.text)
        return out.get("error") or say("typed" if len(here.text) <= 60 else "typed_long", language, text=here.text)
    if place.in_whatsapp and not await whatsapp._in_front():
        return whatsapp.AWAY
    if here.kind == "clear":
        mine = place.typed
        out = await keyboard.clear_typed_text()
        return out.get("error") or say("clear" if mine else "emptied", language)
    if (capped := limits.check("send_whatsapp")) is not None:
        return capped.get("error", "")
    text = keyboard.unsent(place.window.hwnd) if place.window else ""
    out = await screen.send_now("Enter")
    if out.get("error"):
        return out["error"]
    if not await whatsapp._seen_in_chat(text):
        return whatsapp.NOT_SEEN.get(language, whatsapp.NOT_SEEN["en-IN"])
    return say("send_typed", language)
