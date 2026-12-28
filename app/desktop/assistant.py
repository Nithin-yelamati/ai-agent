"""The laptop assistant's brain-stem: decides when to listen, think and speak.

    IDLE ──wake word──▶ LISTENING ──you stop talking──▶ RESPONDING ──reply done──▶ LISTENING (follow-up)
      ▲                    │ silence                        │ wake word / talk over it           │ silence
      └────────────────────┴────────────────────────────────┴────────────────────────────────────┘

This class has no audio-hardware code, so it is fully unit-tested with fakes.
Real mic/speaker/wake-word live in app/desktop/audio.py and wakeword.py.

Design choices for reliability and cost:
- Speech-to-text is only connected while listening (you pay per streamed second).
  Audio captured while the connection opens is buffered, so no words are lost.
- Replies stream sentence by sentence: the first sentence plays while the rest
  is still being generated / synthesised.
- Barge-in (LOCAL_BARGE_IN, on by default): talk over the reply to interrupt it;
  it stops, listens to the whole new request, then answers that. The mic also
  hears our own voice from the laptop speakers, so words that match what we are
  saying right now are treated as echo and ignored (is_echo). Set
  LOCAL_BARGE_IN=false for half-duplex: the mic is ignored while speaking, and
  only the wake word interrupts.
- Only the last N turns are sent to the brain, to keep LLM cost flat.
"""

from __future__ import annotations

import asyncio
import enum
import logging
import math
import re
import struct
import time
import uuid
from collections import deque
from collections.abc import AsyncIterator, Awaitable, Callable
from dataclasses import dataclass, field
from typing import Protocol

from app.contracts import HANGUP, Brain, BrainOutput, CallContext, Turn
from app.voice.languages import SWITCHED, Language, detect_language, get_language, language_switch
from app.voice.stt import HEARD, STTEvent, STTProvider, STTSession, Transcript, UtteranceEnd
from app.voice.text import SentenceChunker
from app.voice.tts import TTSProvider

log = logging.getLogger(__name__)

MIC_SAMPLE_RATE = 16000  # 16 kHz, 16-bit mono PCM
MAX_BUFFERED_FRAMES = 75  # ~6 s of 80 ms frames kept while STT connects


class State(enum.StrEnum):
    IDLE = "idle"
    LISTENING = "listening"
    RESPONDING = "responding"


class AudioOutput(Protocol):
    sample_rate: int
    tail_seconds: float  # how long audio keeps coming out after drain() returns

    def play(self, pcm: bytes) -> None: ...
    async def drain(self) -> None: ...
    def stop(self) -> None: ...


class TurnStore(Protocol):
    async def add_turn(self, call_id: str, turn: Turn) -> None: ...


StatusCallback = Callable[[str, str], None]  # (kind, text): state | user | assistant | info | error


@dataclass
class AssistantOptions:
    stt_language: str
    stt_model: str
    # Auto language: STT runs in Deepgram "multi" mode and each request is answered in the language
    # it was spoken in (one of these). Empty = always self.lang.
    auto_languages: list[str] = field(default_factory=list)
    # With auto_languages: keep one language until the owner says "switch to Telugu" (True), or follow the script
    # of each sentence (False). In English the speech-to-text then listens for English only.
    switch_by_word: bool = False
    on_language_chosen: Callable[[str], None] | None = None  # remembers the choice for the next start
    no_speech_seconds: float = 7.0  # after the wake word, give up if nothing is said
    followup_seconds: float = 8.0  # after a reply, listen this long without a wake word (0 = off)
    max_turn_seconds: float = 30.0  # safety cap on one spoken request
    barge_in: bool = False  # interrupt by talking (needs headphones)
    continuous: bool = False  # never go idle; no wake word needed
    history_turns: int = 20  # turns sent to the brain
    beeps: bool = True
    keyterms: list[str] = field(default_factory=list)  # rare words to recognise: names, apps
    wake_phrases: list[str] = field(default_factory=list)  # stripped if heard again, e.g. "hey jarvis"


KeytermSource = Callable[[], Awaitable[list[str]]]
KEYTERM_REFRESH_SECONDS = 120.0

_GOODBYES = (
    "bye", "bye bye", "goodbye", "good bye", "that's all", "thats all", "that is all", "nothing else",
    "stop listening", "go to sleep", "see you", "see you later", "thank you bye", "thanks bye",
    "alvida", "अलविदा", "बाय", "बस इतना ही", "ఉంటాను", "బై", "సరే ఉంటాను",
)


# Whole-utterance sign-offs speech-to-text often makes of a short "bye"/"goodbye" (only when that's
# all that was said: "good morning" or "buy milk" are not goodbyes).
_EXACT_GOODBYES = {"good", "by", "buy", "by by", "bye jarvis", "goodbye jarvis"}

_PUNCT = re.compile(r"[.,!?;:\"“”‘’()\[\]{}\-–—…।॥]")


def _words(text: str) -> list[str]:
    # split on punctuation/space only: \w would break Telugu/Hindi vowel signs apart
    return _PUNCT.sub(" ", text.lower()).split()


_ONES = "zero one two three four five six seven eight nine ten eleven twelve thirteen fourteen fifteen " \
        "sixteen seventeen eighteen nineteen".split()
_TENS = "_ _ twenty thirty forty fifty sixty seventy eighty ninety".split()
_DIGITS_OR_LETTERS = re.compile(r"\d+|[^\d]+")


def _number_words(n: int) -> list[str]:
    """How a number may be spoken: 47 -> forty seven, 2026 -> two thousand twenty six / twenty twenty six."""
    def below_100(k: int) -> list[str]:
        if k < 20:
            return [_ONES[k]]
        return [_TENS[k // 10]] + ([_ONES[k % 10]] if k % 10 else [])

    def below_1000(k: int) -> list[str]:
        if k < 100:
            return below_100(k)
        return [_ONES[k // 100], "hundred"] + (below_100(k % 100) if k % 100 else [])

    if n < 1000:
        return below_1000(n)
    if n < 10000:
        words = [_ONES[n // 1000] if n // 1000 < 20 else str(n // 1000), "thousand"]
        words += below_1000(n % 1000) if n % 1000 else []
        if n % 100 and 1000 < n < 10000:  # 2026 -> twenty twenty six, 1995 -> nineteen ninety five
            words += below_100(n // 100) + below_100(n % 100)
        return words
    return [str(n)]


def _spoken_words(text: str) -> set[str]:
    """Our sentence the way speech-to-text may write it back: numbers as words, "pm" as "p" "m"..."""
    out: set[str] = set()
    for word in _words(text):
        out.add(word)
        for part in _DIGITS_OR_LETTERS.findall(word):  # "4" "47", or "04:47pm" -> "04" "47" "pm"
            out.add(part)
            if part.isdigit():
                out.update(_number_words(int(part)))
            elif part in {"am", "pm", "a.m", "p.m"}:
                out.update({part[0], "m"})
    return out


ECHO_TAIL_SECONDS = 2.0  # after a reply, ignore echoes of it for this long
ECHO_SHARE = 0.6  # this share of heard words also in what we just said -> it's our own voice
ADDRESS_WORDS = {"sir", "sar", "saar", "సార్", "सर", "ma'am", "maam", "madam", "mam"}  # how we address the owner
SHORT_FRAGMENT = 2  # this few words, sharing one with what we just said -> our own voice
ECHO_MEMORY_SECONDS = 10.0  # what we said this recently can still come back (queued audio, last reply)
# One of these interrupts even alone; anything else needs a few words, so a stray echo like "Babu."
# (our Telugu voice heard back as other words) doesn't cut the reply off.
STOP_WORDS = {"stop", "wait", "jarvis", "no", "cancel", "enough", "ఆగు", "ఆపు", "ఆపండి", "ఆగండి", "వద్దు",
              "रुको", "बस", "रुकिए", "జార్విస్", "जार्विस"}
NOT_FOR_ME = 'I heard "{text}". If that was for me, say "hey Jarvis" first.'
SAYS_NO = {"no", "వద్దు"}
# Without the wake word (talking over a reply, or the follow-up window after one), people talking nearby used to
# be taken as commands: a Telugu chat about a "PR" muted the laptop. Then only these count: a stop word, the
# name, an offline command, or (follow-up only) a short reply.
FOLLOWUP_MAX_WORDS = 8


def _said_as_number(word: str, speaking: set[str]) -> bool:
    """ "04:47pm" heard while we said "four forty seven p m" (or the other way round)."""
    if not any(c.isdigit() for c in word):
        return False
    parts = {p for p in _spoken_words(word) if p != word and not any(c.isdigit() for c in p)}
    return bool(parts) and parts <= speaking


def is_echo(heard: str, speaking: set[str]) -> bool:
    """True if `heard` is (mostly) the assistant's own reply coming back through the mic."""
    words = _words(heard)
    if not words:
        return True
    if not speaking:
        return False
    same = sum(1 for w in words if w in speaking or _said_as_number(w, speaking))
    if speaking & ADDRESS_WORDS and any(w in ADDRESS_WORDS for w in words):
        # "Sorry, sir" / "Ma'am, we have": our Telugu "సరే, sir" heard as English; the owner never says "sir"
        return True
    if len(words) <= SHORT_FRAGMENT and same:
        return True  # "On a" while we said "On it, sir": a scrap of our own voice
    return same / len(words) >= ECHO_SHARE


_SHORT_FORMS = (("'d", " would"), ("'ve", " have"), ("'re", " are"), ("'ll", " will"), ("'m", " am"))
_PIECES = re.compile(r"(?<=[.!?।])\s+")


def _in_order(text: str) -> list[str]:
    """The words of `text` in order, "you'd" as "you would", without punctuation."""
    text = text.lower().replace("’", "'")
    for short, long in _SHORT_FORMS:
        text = re.sub(rf"{short}\b", long, text)
    return re.sub(r"[^\w\s'\u0900-\u097F\u0C00-\u0C7F]", " ", text).split()


# "I want the video." isn't "I've copied the video file ..." heard back (19 Dec)
OWNERS_START = {"i", "you", "we", "it", "no", "yes", "but", "now"}


# The owner's own request starts like this; our sentences don't ("Opening ...", "Closed ...", "Sorry, ...")
_ASKS = {"open", "close", "play", "send", "delete", "search", "go", "switch", "show", "call", "type", "restart", "set",
         "turn", "increase", "decrease", "find", "start", "stop", "pause", "check", "read", "tell", "what", "where",
         "how", "why", "can", "could", "please", "yes", "no", "ok", "okay"}
_ANSWERS = {"yes", "no", "ok", "okay", "yeah", "nope", "cancel", "అవును", "వద్దు", "హా", "हाँ", "हां", "नहीं"}


def _sounds_like(h: list[str], s: list[str]) -> bool:
    """Most of its letters, in order, are in our sentence: ours coming back misheard. 26 Dec: "Opening Chrome in the
    survey file" for "Opening Chrome in the Surya profile", "Unsafe work may be lost", "I didn't catch that"."""
    from difflib import SequenceMatcher

    if any(any(c.isdigit() for c in w) and w not in s for w in h):
        return False  # "volume set to 60" after our "Volume set to 40": another number is the owner's
    if len(h) < 3 or h[0] in _ASKS or set(h) & _ANSWERS or {"or", "లేదా", "या"} & set(s):
        return False  # "open chrome in the surya profile" again, an answer, or a choice ("Nithin home"): the owner's
    heard, ours = "".join(h), "".join(s)
    if len(heard) < 9:
        return False
    blocks = SequenceMatcher(None, heard, ours, autojunk=False).get_matching_blocks()
    return sum(b.size for b in blocks if b.size >= 3) / len(heard) >= 0.75


def repeats(heard: str, sentence: str) -> bool:
    """Is `heard` this sentence of ours coming back, whole, half or a little misheard? Its order and its start decide,
    so an answer made of the question's words ("Nithin home") is never taken for it."""
    from difflib import SequenceMatcher

    h, s = _in_order(heard), _in_order(sentence)
    if len(h) < 2 or not s:
        return False
    if h == s:
        return True
    if _sounds_like(h, s) and not is_command(heard):
        return True
    if h[-1] not in s or any(any(c.isdigit() for c in w) and w not in s for w in h) or is_command(heard):
        return False  # new words at the end, another number, or a command: the owner's
    blocks = SequenceMatcher(None, h, s, autojunk=False).get_matching_blocks()
    same = sum(b.size for b in blocks) / len(h)
    choice = {"or", "లేదా", "या"} & set(s)  # "Nithin home or Nithin office chat?": a short part of it is the answer
    if h[0] == s[0] and len(h) >= 3 and not choice and h[0] not in OWNERS_START:
        return same >= 0.65  # "Send us WhatsApp" for 'Send this WhatsApp to Nithin home'
    return len(h) >= 5 and max(b.size for b in blocks) / len(h) >= 0.85  # the end of it: "you would like to send"


def without_own_voice(heard: str, said: list[str]) -> str:
    """What the owner said, without the sentences we just said ourselves (19 Dec: "Opening WhatsApp." and "Could you
    please repeat the exact message you want to send?" were heard back seconds later and answered as requests)."""
    if any(repeats(heard, s) for s in said):
        return ""
    return " ".join(p for p in _PIECES.split(heard.strip()) if not any(repeats(p, s) for s in said))


def interrupts_silent_work(heard: str, is_final: bool) -> bool:
    """While we work and say nothing there's nothing to talk over, so a "no" in a longer sentence isn't for us
    (19 Dec: "Not the most kind of No." cut a message off that the owner had just said yes to)."""
    from app.agents.coordinator import clear_answer

    if set(_words(heard)) & (STOP_WORDS - SAYS_NO) or mentions_jarvis(heard):
        return True
    return is_final and (is_command(heard) or clear_answer(heard) is False)  # the rest: once it's all said


def _foreign(text: str) -> bool:
    """Mostly letters of a script the owner doesn't speak (not Latin, Telugu or Devanagari)."""
    import unicodedata

    from app.agents.base import OWNER_SCRIPTS

    letters = [c for c in text if c.isalpha()]
    if not letters:
        return False
    other = sum(1 for c in letters if unicodedata.name(c, "").split(" ")[0] not in OWNER_SCRIPTS)
    return other / len(letters) > 0.5


def mentions_jarvis(text: str) -> bool:
    return any(w.startswith(("jarvi", "జార్వి", "जार्वि")) for w in _words(text))


async def _just(text: str):
    yield text


def is_command(text: str) -> bool:
    """One of the offline commands ("pause the video", "వాల్యూమ్ పెంచు"): clearly meant for Jarvis."""
    try:
        from app.desktop.offline import clean, spoken_fast, understands
    except Exception:
        return False
    return bool(text.strip()) and (understands(clean(text)) or spoken_fast(text) is not None)


def is_barge_in(heard: str, recent: set[str], speaking_language: str = "en-IN") -> bool:
    """The owner talking over us: a stop word or "Jarvis", or a command, never just talk in the room (and never
    our own voice)."""
    if is_echo(heard, recent):
        return False
    words = _words(heard)
    if any(w in STOP_WORDS for w in words) or mentions_jarvis(heard):
        return True
    return is_command(heard)  # (our own voice is already ruled out above)


# Words that only make sense said to Jarvis: with one of them, a long follow-up is still meant for it
# ("ఇప్పుడు వాల్యూమ్ set టు ... 50%" was dropped as room talk, 18 Dec log).
ACTION_WORDS = re.compile(
    r"\b(?:volume|brightness|mute|unmute|youtube|alarm|remind|reminder|screenshot|bluetooth|wifi|wi-fi|pause|"
    r"rewind|skip|next song|play|open|close|search|google|call|whatsapp|message|email|jarvis|"
    # files and the window in front (18 Dec: 'How many files are there in the screen folder?' was dropped)
    r"scroll|chat|chart|tabs?|windows?|switch|minimi[sz]e|maximi[sz]e|laptop|check|scan|settings?|"
    r"files?|folders?|documents?|downloads?|delete|rename|move|copy|paste|enter|post|comment|send|type)\b"
    r"|వాల్యూమ్|సౌండ్|బ్రైట్|యూట్యూబ్|అలార్మ్|అలారం|గుర్తు|స్క్రీన్‌?షాట్|ఓపెన్|ప్లే|వెతుకు|కాల్|మెసేజ్"
    r"|ఫైల్|ఫోల్డర్|డిలీట్|రీనేమ్|ఎంటర్|పోస్ట్|కామెంట్|సెండ్|టైప్"
    r"|वॉल्यूम|आवाज|ब्राइटनेस|यूट्यूब|अलार्म|याद|स्क्रीनशॉट|खोल|चला|सर्च|कॉल|मैसेज"
    r"|फ़ाइल|फाइल|फ़ोल्डर|फोल्डर|डिलीट|एंटर|पोस्ट|कमेंट|भेज|टाइप", re.IGNORECASE)


STRAY_WORDS = 2
_SHORT_TALK = re.compile(
    r"\b(?:what|who|when|where|why|how|which|okay|ok|thanks|thank|hello|hi|hey|repeat|again|continue|more|read|tell|fix)\b|\?"
    r"|ఏంటి|ఏమిటి|ఎవరు|ఎక్కడ|ఎప్పుడు|ఎందుకు|ఎలా|థాంక్స్|మళ్ళీ|ఇంకా|చెప్పు|क्या|कौन|कहाँ|कब|क्यों|कैसे|शुक्रिया|फिर|और|बताओ", re.I)


def addressed_to_jarvis(text: str) -> bool:
    """Heard without the wake word: for Jarvis (a short reply, "Jarvis ...", a command), or people talking?"""
    if mentions_jarvis(text) or is_command(text) or ACTION_WORDS.search(text):
        return True
    words = _words(text)
    if len(words) <= STRAY_WORDS:  # "Love", "Don't" (19 Dec: the AI played a love song)
        from app.agents.coordinator import _ASKS_TO_ACT, clear_answer

        return bool(clear_answer(text) is not None or _ASKS_TO_ACT.search(text) or _SHORT_TALK.search(text)
                    or is_goodbye(text))
    return len(words) <= FOLLOWUP_MAX_WORDS


def is_goodbye(text: str) -> bool:
    """A short sign-off like "okay bye" / "that's all, thanks" (not "call Ravi and say bye")."""
    words = _words(text)
    if not words or len(words) > 6:
        return False
    if " ".join(words) in _EXACT_GOODBYES:
        return True
    joined = " " + " ".join(words) + " "
    return any(f" {g} " in joined for g in _GOODBYES)


# A pause after one of these words usually isn't the end ("open VS Code and...", "VS Code ఓపెన్ చేసి..."): the
# turn waits a little longer for the rest instead of answering half a sentence.
CONTINUES = {
    "and", "then", "to", "the", "a", "an", "of", "for", "with", "in", "on", "at", "my", "also", "or", "but",
    "so", "because", "after", "before", "into", "from",
    "చేసి", "చేశాక", "తర్వాత", "తరువాత", "మరియు", "అండ్", "ఇంకా", "కానీ", "వెళ్ళి", "వెళ్లి", "తీసి", "పెట్టి",
    "और", "फिर", "के", "की", "का", "को", "से", "में", "तो", "लेकिन", "करके", "बाद",
}
MORE_WORDS_SECONDS = 2.5  # how long to wait for the rest after such a word


MAYBE_MORE_SECONDS = 0.8  # for a sentence without its full stop: "I want you to copy the s" was cut there (19 Dec)
ANSWER_SECONDS = 0.5  # after a yes or no to a question: no need to wait for the line to go quiet
SAME_WORDS_SECONDS = 3.0  # the same words arriving again this soon after a quick answer are that answer


def short_answer(text: str) -> bool:
    """A yes or no and nothing more: "No. You have" goes on."""
    from app.agents.coordinator import clear_answer

    return len(text.split()) <= 2 and clear_answer(text) is not None


def finished(text: str) -> bool:
    """Is this surely all of it? Deepgram writes the full stop itself; commands and answers need none."""
    from app.desktop.whatsapp_local import parse
    from app.desktop.window_words import window_command

    text = text.strip()
    return (text.endswith((".", "?", "!", "।")) or not text.isascii() or short_answer(text)
            or is_command(text) or window_command(text) is not None or (parse(text) or None) is not None)


def sounds_unfinished(text: str) -> bool:
    """True when what was said so far ends with a word that needs more after it."""
    words = re.sub(r"[.,!?।;:]+", " ", text.lower()).split()
    return bool(words) and words[-1] in CONTINUES


def strip_wake_phrase(text: str, phrases: list[str]) -> str:
    """Remove a wake phrase said again at the start: "Hey, Jarvis. What's the time?" -> "What's the time?"."""
    for phrase in phrases:
        words = _words(phrase)
        if not words:
            continue
        pattern = r"^\W*" + r"\W+".join(re.escape(w) for w in words) + r"\b\W*"
        new = re.sub(pattern, "", text, count=1, flags=re.IGNORECASE)
        if new != text:
            return new.strip()
    return text.strip()


def tone(freq: float, ms: int, sample_rate: int, volume: float = 0.2) -> bytes:
    """A short sine beep as 16-bit PCM, with 5 ms fades to avoid clicks."""
    n = int(sample_rate * ms / 1000)
    fade = max(1, int(sample_rate * 0.005))
    out = bytearray()
    for i in range(n):
        env = min(1.0, i / fade, (n - 1 - i) / fade)
        out += struct.pack("<h", int(32767 * volume * env * math.sin(2 * math.pi * freq * i / sample_rate)))
    return bytes(out)


class LocalAssistant:
    def __init__(
        self,
        *,
        brain: Brain,
        stt: STTProvider | None,
        tts: TTSProvider,
        output: AudioOutput,
        language: Language,
        options: AssistantOptions,
        store: TurnStore | None = None,
        on_status: StatusCallback | None = None,
        session_id: str | None = None,
        keyterm_source: KeytermSource | None = None,
    ) -> None:
        self.brain, self.stt, self.tts, self.output = brain, stt, tts, output
        self._keyterm_source = keyterm_source
        self._dynamic_terms: list[str] = []
        self._own_terms: list[str] = []
        self._terms_fetched = 0.0
        self._ending = False  # the user said goodbye: go idle after this reply
        self.lang = language
        self.opts = options
        self.store = store
        self._on_status = on_status or (lambda kind, text: None)
        self.ctx = CallContext(
            call_id=session_id or f"local_{uuid.uuid4().hex[:12]}",
            direction="local",
            language=language.code,
            from_number="local",
            to_number="local",
        )
        self.state = State.IDLE
        self.history: list[Turn] = []
        # Called with a finished conversation's turns when it goes idle (learning, GAIA #5). None = off.
        self.on_conversation_end: Callable[[list[Turn]], object] | None = None
        self._conversation_from = 0  # where in history the current conversation started

        self._stt: STTSession | None = None
        self._stt_gen = 0  # bumps on every open/close; stale STT events are ignored
        self._stt_opening = False
        self._pending_audio: deque[bytes] = deque(maxlen=MAX_BUFFERED_FRAMES)
        self._accept_audio_at = 0.0  # loop time; mic audio before this is dropped (beep / echo tail)
        self._words: list[str] = []
        self._sure: float | None = None  # how sure the speech-to-text was of them
        self._said: deque[tuple[float, list[str]]] = deque()  # (when, words) of recent sentences: echo check
        self._said_now: list[str] = []  # the sentences of the reply being said, then of the last one
        self._early: list[bytes] = []  # said right after "hey Jarvis", before we were listening
        self._quick: asyncio.Task | None = None  # a yes or no about to end the turn
        self._quick_words = ""
        self._answered: tuple[list[str], float] | None = None  # the quick answer given last, and when
        self._last_heard, self._last_word_at = "", 0.0  # when the last new word came, for the log
        self._echo_until = 0.0  # after a reply, its tail may still come back through the mic
        self._timer: asyncio.Task | None = None
        self._hold: asyncio.Task | None = None  # waiting for the rest of a sentence (sounds_unfinished)
        self._woken = True  # False in the follow-up window / after a barge-in: no wake word this turn
        self._asked = False  # Jarvis's last reply was a question: the next words are its answer, not room talk
        self._responding: asyncio.Task | None = None
        self._background: set[asyncio.Task] = set()
        self._closed = False
        self._announcements: deque[tuple[str, str | None]] = deque()  # results of background work
        self.live = None  # Gemini Live for natural conversation (app/desktop/live_laptop.py), when VOICE_ENGINE=live

        rate = output.sample_rate
        self._beep_on = tone(880, 110, rate)
        self._beep_off = tone(520, 110, rate)
        self._beep_seconds = 0.11

    # ---- public API --------------------------------------------------------

    async def start(self) -> None:
        await self._refresh_keyterms()
        self._status("state", self.state.value)

    def keyterms(self) -> list[str]:
        from app.desktop.misheard import hint_words
        from app.tools.whatsapp import known_chats

        try:
            chats = known_chats()
        except Exception:
            chats = []
        return hint_words(self._dynamic_terms, self.opts.keyterms, chats, self._own_terms)

    def _find_own_terms(self) -> list[str]:
        """The words they taught ("lofi music") and their browser profiles ("Surya profile"). In a thread."""
        from app.desktop import learned
        from app.tools import profiles

        taught = [means for _, means in learned.known() if len(means.split()) <= 4]
        return [*taught[-5:], *profiles.spoken_names()]

    async def _refresh_keyterms(self) -> None:
        """Names from the brain's contacts etc. Never blocks a reply for long, never fails it."""
        if self._keyterm_source is None:
            return
        self._terms_fetched = time.monotonic()
        try:
            self._own_terms = await asyncio.wait_for(asyncio.to_thread(self._find_own_terms), timeout=3)
        except Exception:
            log.debug("couldn't load the taught words and profiles", exc_info=True)
        try:
            self._dynamic_terms = list(await asyncio.wait_for(self._keyterm_source(), timeout=3))
        except Exception:
            log.warning("could not load key terms (contacts)", exc_info=True)

    async def on_wake(self, said_after: list[bytes] | None = None) -> None:
        """Wake word heard (or push-to-talk pressed). said_after: sound since then ("hey Jarvis, open WhatsApp")."""
        if self._closed or self.state is State.LISTENING:
            return
        if self.state is State.RESPONDING:
            await self._interrupt()
        if self.live is not None and await self._start_live(said_after):
            return
        self._early = list(said_after or [])
        self._warm_voice()
        self._woken = True  # this turn began with the wake word (or the talk key): whatever is said counts
        await self._start_listening(self.opts.no_speech_seconds, beep=True)

    async def on_audio(self, frame: bytes) -> None:
        """One mic frame (16 kHz, 16-bit mono PCM)."""
        if self.live is not None and self.live.active:  # a Gemini Live conversation hears it all
            await self.live.feed(frame)
            return
        listening = self.state is State.LISTENING
        barging = self.state is State.RESPONDING and self.opts.barge_in
        if not (listening or barging):
            return
        if asyncio.get_running_loop().time() < self._accept_audio_at:
            return
        if self._stt is not None:
            await self._stt.send(frame)
        elif self._stt_opening:
            self._pending_audio.append(frame)

    async def handle_text(self, text: str) -> None:
        """Typed request (text mode). Returns after the reply has been spoken."""
        text = text.strip()
        if not text or self._closed:
            return
        if self.state is State.RESPONDING:
            await self._interrupt()
        self._cancel_timer()
        self._close_stt()
        await self._begin_reply(text)
        await self.wait_idle()

    async def wait_idle(self) -> None:
        """Wait until the current reply (if any) has finished."""
        task = self._responding
        if task is not None:
            await asyncio.gather(task, return_exceptions=True)

    async def close(self) -> None:
        if self._closed:
            return
        if self.live is not None and self.live.active:
            await self.live.stop("closing")
        self._closed = True
        if self.state is State.RESPONDING:
            await self._interrupt()
        self._cancel_hold()
        self._cancel_quick()
        self._cancel_timer()
        self._close_stt()
        if self._background:
            await asyncio.wait(self._background, timeout=3)

    # ---- listening ---------------------------------------------------------

    async def _start_listening(self, timeout: float, *, beep: bool) -> None:
        loop = asyncio.get_running_loop()
        self._words.clear()
        self._set_state(State.LISTENING)
        delay = getattr(self.output, "tail_seconds", 0.0)
        if beep and self.opts.beeps:
            self.output.play(self._beep_on)
            delay += self._beep_seconds
        # ignore the mic until our own beep / last words have left the speakers
        self._accept_audio_at = loop.time() + delay
        self._restart_timer(timeout + delay)
        if self._stt is None and not self._stt_opening:
            await self._open_stt()
        elif self._stt is not None:
            for frame in self._early:
                await self._stt.send(frame)
        self._early = []

    async def _open_stt(self) -> None:
        if self.stt is None:
            self._status("error", "speech-to-text is not configured")
            await self._go_idle()
            return
        self._stt_gen += 1
        gen = self._stt_gen
        self._stt_opening = True
        self._pending_audio.clear()
        self._pending_audio.extend(self._early)

        async def on_event(event: STTEvent) -> None:
            await self._on_stt(gen, event)

        if self._keyterm_source and time.monotonic() - self._terms_fetched > KEYTERM_REFRESH_SECONDS:
            self._spawn(self._refresh_keyterms())  # picks up new contacts for next time
        try:
            session = await self.stt.open(
                self.opts.stt_language, self.opts.stt_model, on_event,
                encoding="linear16", sample_rate=MIC_SAMPLE_RATE, keyterms=self.keyterms(),
            )
        except Exception as exc:
            log.exception("could not connect speech-to-text")
            if gen == self._stt_gen:
                self._stt_opening = False
                self._status("error", f"speech-to-text connection failed: {exc}")
                await self._go_idle()
            return
        if gen != self._stt_gen:  # closed while we were connecting
            self._spawn(_safe_close(session))
            return
        self._stt_opening = False
        self._stt = session
        while self._pending_audio:
            await session.send(self._pending_audio.popleft())

    def _close_stt(self) -> None:
        self._stt_gen += 1
        self._stt_opening = False
        self._pending_audio.clear()
        session, self._stt = self._stt, None
        if session is not None:
            self._spawn(_safe_close(session))  # don't make the user wait for the socket to close

    async def _on_stt(self, gen: int, event: STTEvent) -> None:
        if gen != self._stt_gen or self._closed:
            return
        if isinstance(event, Transcript):
            text = event.text.strip()
            if text and _foreign(text):
                # Deepgram's auto-language sometimes writes room noise in a script the owner doesn't speak
                # ("ಹ್ಮ್ ಕೈಂದ್ರು ..." in Kannada): that's noise, not a command or an interruption
                log.info("ignored (not English, Telugu or Hindi): %s", text)
                return
            if text and self._answered and time.monotonic() - self._answered[1] < SAME_WORDS_SECONDS \
                    and _in_order(text) == self._answered[0]:
                if event.is_final:
                    self._answered = None
                return  # the quick answer again, now final: already being done
            if text and self.state is State.RESPONDING and self.opts.barge_in:
                if not is_barge_in(text, self._recent_words(), self.lang.code):
                    return  # our own voice through the speakers (or a stray word), not the owner
                if not self._said_now and not interrupts_silent_work(text, event.is_final):
                    return
                log.info("barge-in: %r", text)
                await self._interrupt()
                self._woken = False
                self._words.clear()
                self._set_state(State.LISTENING)
            if self.state is not State.LISTENING:
                return
            if text and self.opts.barge_in and time.monotonic() < self._echo_until \
                    and not self._words and is_echo(text, self._recent_words()):
                return  # the end of our own reply, heard late
            if text:
                if text != self._last_heard:
                    self._last_heard, self._last_word_at = text, time.monotonic()
                self._restart_timer(self.opts.max_turn_seconds)  # they're talking: stop the no-speech timer
            if event.is_final and text:
                self._cancel_hold()  # more words came: the sentence goes on
                self._words.append(text)
                if event.confidence is not None:
                    self._sure = min(self._sure, event.confidence) if self._sure is not None else event.confidence
                self._status("hearing", " ".join(self._words))
            if text:
                self._answer_soon(" ".join([*self._words, *([] if event.is_final else [text])]))
            if event.speech_final:
                await self._maybe_end_user_turn()
        elif isinstance(event, UtteranceEnd) and self.state is State.LISTENING:
            await self._maybe_end_user_turn()

    async def _maybe_end_user_turn(self) -> None:
        """End the turn, unless it stopped on "and" / "చేసి" / "फिर": then give the rest a moment first."""
        if self._hold is not None:
            return  # already waiting
        if self._words and sounds_unfinished(" ".join(self._words)):
            self._hold = asyncio.create_task(self._end_after_pause())
            return
        if self._words and self._sure is not None and not finished(" ".join(self._words)):
            self._hold = asyncio.create_task(self._end_after_pause(MAYBE_MORE_SECONDS))
            return
        await self._end_user_turn()

    def _answer_soon(self, words: str) -> None:
        """A yes or no to what was just asked ends the turn in half a second (19 Dec: "S" took 1-2.6 s)."""
        if words == self._quick_words:
            return
        self._cancel_quick()
        if self._asked and not self._woken and short_answer(words):
            self._quick_words = words
            self._quick = asyncio.create_task(self._end_with(words))

    def _cancel_quick(self) -> None:
        quick, self._quick, self._quick_words = self._quick, None, ""
        if quick is not None and quick is not asyncio.current_task():
            quick.cancel()

    async def _end_with(self, words: str) -> None:
        await asyncio.sleep(ANSWER_SECONDS)
        self._quick, self._quick_words = None, ""
        if self.state is State.LISTENING:
            self._words[:] = [words]
            self._answered = (_in_order(words), time.monotonic())
            await self._end_user_turn()

    async def _end_after_pause(self, seconds: float | None = None) -> None:
        try:
            await asyncio.sleep(MORE_WORDS_SECONDS if seconds is None else seconds)
        except asyncio.CancelledError:
            return
        self._hold = None
        if self.state is State.LISTENING:
            await self._end_user_turn()

    def _cancel_hold(self) -> None:
        hold, self._hold = self._hold, None
        if hold is not None and hold is not asyncio.current_task():
            hold.cancel()

    async def _end_user_turn(self) -> None:
        self._cancel_hold()
        self._cancel_quick()
        if not self._words:
            return
        text = strip_wake_phrase(" ".join(self._words), self.opts.wake_phrases)
        self._words.clear()
        HEARD["confidence"], self._sure = self._sure, None
        if text and not self._woken:  # no wake word: it may be our own voice from the speakers
            owner = without_own_voice(text, self._said_now)
            if owner != text:
                log.info("ignored (my own voice): %r%s", text, f", kept {owner!r}" if owner else "")
                if not owner:
                    self._restart_timer(self.opts.followup_seconds or self.opts.no_speech_seconds)
                    return
                text = owner
        if not text:  # they only said the wake word again: keep listening
            self._woken = True
            self._restart_timer(self.opts.no_speech_seconds)
            return
        if not self._woken and not self._asked and not addressed_to_jarvis(text):
            log.info("ignored (people talking nearby?): %s", text)
            self._status("info", NOT_FOR_ME.format(text=text[:60]))  # on the screen: heard, and why nothing happened
            await self._go_idle(beep=False)
            return
        self._cancel_timer()
        if self._last_word_at:
            log.info("timing heard=%.2fs after the last new word", time.monotonic() - self._last_word_at)
            self._last_heard, self._last_word_at = "", 0.0
        if not self.opts.barge_in:
            self._close_stt()  # half-duplex: stop streaming (and paying) while we answer
        elif self._stt is not None and getattr(self.stt, "should_reopen", lambda session: False)(self._stt):
            self._close_stt()  # heard offline so far: back to Deepgram while we answer, if it can be reached
            self._spawn(self._open_stt())
        if self.opts.auto_languages:
            chosen = language_switch(text) if self.opts.switch_by_word else None
            if chosen in self.opts.auto_languages:  # "switch to Telugu": answered here, no AI call
                self.choose_language(chosen)
                await self._begin_reply(text, fixed=SWITCHED[chosen])
                return
            if not self.opts.switch_by_word:
                self._use_language(detect_language(text, self.opts.auto_languages))
        await self._begin_reply(text)

    def choose_language(self, code: str) -> None:
        """The owner's language from now on (and the next start): replies in it, and in English the speech-to-text
        listens for English only (multi-language mode wrote English in Telugu letters). Telugu and Hindi keep the
        mixed mode: the owner mixes English words into them."""
        self._use_language(code)
        if self.opts.stt_language in ("multi", "en-IN", "en"):
            stt = "en-IN" if code == "en-IN" else "multi"
            if stt != self.opts.stt_language:
                self.opts.stt_language = stt
                self._close_stt()  # opened again in the new language when it next listens
        if self.opts.on_language_chosen is not None:
            try:
                self.opts.on_language_chosen(code)
            except Exception:
                log.exception("couldn't remember the language")

    def _use_language(self, code: str) -> None:
        """Answer (and speak) in `code` from now on: the brain reads ctx.language, TTS lang.code."""
        if code != self.lang.code:
            log.info("language: %s -> %s", self.lang.code, code)
            self.lang = get_language(code)
            self.ctx.language = code

    # ---- responding --------------------------------------------------------

    def _warm_voice(self) -> None:
        """The voice connects while the owner talks and the AI thinks, not after (0.5-0.9 s of every reply)."""
        ready = getattr(type(self.tts), "warm", None)
        if ready is not None:
            try:
                ready(self.tts)
            except Exception:
                log.debug("warming the voice failed", exc_info=True)

    async def _begin_reply(self, text: str, fixed: str | None = None) -> None:
        self._warm_voice()
        earlier = self.history[-self.opts.history_turns :] if self.opts.history_turns else []
        self._status("user", text)
        self._record(Turn(role="user", text=text))
        self._ending = not self.opts.continuous and is_goodbye(text)
        self._set_state(State.RESPONDING)
        chunks = _just(fixed) if fixed is not None else self.brain.respond(self.ctx, earlier, text)
        self._responding = asyncio.create_task(self._reply(chunks))

    async def _reply(self, chunks: AsyncIterator[BrainOutput]) -> None:
        chunker = SentenceChunker()
        spoken: list[str] = []
        hangup = False
        self._said_now = []
        try:
            try:
                async for chunk in chunks:
                    if chunk is HANGUP:
                        hangup = True
                        continue
                    for sentence in chunker.feed(str(chunk)):
                        await self._say(sentence)
                        spoken.append(sentence)
                rest = chunker.flush()
                if rest:
                    await self._say(rest)
                    spoken.append(rest)
                await self._say_announcements(spoken)  # background work finished while we were busy
            except asyncio.CancelledError:
                raise
            except Exception:
                log.exception("reply failed")
                self._status("error", "the reply failed (see log)")
                try:
                    rest = chunker.flush()  # say what the brain already produced, then apologise
                    for text in ([rest] if rest else []) + [self.lang.error]:
                        await self._say(text)
                        spoken.append(text)
                except Exception:
                    log.exception("could not speak the error message")
            await self.output.drain()
            while self._announcements:  # one arrived while the last sentence was playing
                await self._say_announcements(spoken)
                await self.output.drain()
        except asyncio.CancelledError:
            if spoken:
                self._record(Turn(role="assistant", text=" ".join(spoken), interrupted=True))
            raise
        finally:
            await _aclose(chunks)

        if spoken:
            self._record(Turn(role="assistant", text=" ".join(spoken)))
        self._echo_until = time.monotonic() + ECHO_TAIL_SECONDS
        self._responding = None
        if self._closed:
            return
        ending, self._ending = self._ending, False
        if hangup or ending:
            await self._go_idle()
        elif self.opts.continuous:
            await self._start_listening(self.opts.max_turn_seconds, beep=False)
        elif self.opts.followup_seconds > 0:
            self._woken = False  # the follow-up window: no wake word was said
            await self._start_listening(self.opts.followup_seconds, beep=False)
        else:
            await self._go_idle(beep=False)

    async def _say(self, sentence: str) -> None:
        self._asked = sentence.rstrip().endswith(("?", "？"))  # the last sentence said decides
        self._status("assistant", sentence)
        self._said_now.append(sentence)
        asked_at, first = time.monotonic(), True
        self._said.append((time.monotonic(), sorted(_spoken_words(sentence))))
        async for pcm in self.tts.stream(sentence, self.lang.code):
            if first:
                first = False
                log.info("timing voice=%.2fs", time.monotonic() - asked_at)
            self.output.play(pcm)  # queued; we fetch the next sentence while this one plays

    async def emergency_stop(self) -> None:
        """The tray's "Stop everything now": silent at once, nothing of ours keeps running or waits for a yes."""
        log.warning("emergency stop from the tray")
        if self.live is not None and self.live.active:
            await self.live.stop("emergency stop")
        await self._interrupt()
        stop = getattr(self.brain, "stop_everything", None)
        if callable(stop):
            try:
                stop(self.ctx.call_id)
            except Exception:
                log.exception("stopping the brain's work failed")
        self._status("info", "Stopped everything.")
        await self._go_idle(beep=False)

    async def _interrupt(self) -> None:
        task, self._responding = self._responding, None
        self.output.stop()
        if task is not None and not task.done():
            task.cancel()
            await asyncio.gather(task, return_exceptions=True)
        self.output.stop()  # anything queued while cancelling
        self._status("info", "interrupted")

    # ---- Gemini Live ------------------------------------------------------------------------------

    async def _start_live(self, said_after: list[bytes] | None) -> bool:
        """'Hey Jarvis' with VOICE_ENGINE=live: a Live conversation instead of the usual turn. False: the usual."""
        if not await self.live.start(said_after):
            return False  # the usual turn beeps and listens
        if self.opts.beeps:
            self.output.play(self._beep_on)
        self._set_state(State.LISTENING)  # not idle: the wake word isn't listened for during the conversation
        self._status("info", "Live conversation")
        return True

    async def _live_ended(self) -> None:
        """The Live conversation is over: back to waiting for 'hey Jarvis'."""
        if self._closed:
            return
        if self.opts.beeps:
            self.output.play(self._beep_off)
        self._set_state(State.IDLE)
        self._conversation_ended()

    # ---- idle / timers -----------------------------------------------------

    async def _go_idle(self, *, beep: bool = True) -> None:
        self._cancel_timer()
        self._close_stt()
        self._words.clear()
        if self.state is not State.IDLE and beep and self.opts.beeps and not self._closed:
            self.output.play(self._beep_off)
        self._set_state(State.IDLE)
        self._conversation_ended()
        if self._announcements and not self._closed:
            self._spawn(self._speak_announcements())

    def _conversation_ended(self) -> None:
        turns, self._conversation_from = self.history[self._conversation_from:], len(self.history)
        if self.on_conversation_end is None or not any(t.role == "user" for t in turns):
            return
        try:
            out = self.on_conversation_end(turns)
            if asyncio.iscoroutine(out):
                self._spawn(out)
        except Exception:
            log.exception("on_conversation_end failed")

    # ---- announcements: results of work finished in the background ------------------------------

    def announce(self, text: str, language: str | None = None) -> None:
        """Say something the owner didn't just ask for: a background request finished (GAIA #1).

        Spoken now if idle; otherwise right after the current reply. Then it listens for a
        follow-up, so "yes" works if the result was a question."""
        if not text.strip() or self._closed:
            return
        if self.live is not None and self.live.active and self.live.say(text):
            return  # said in the Live conversation, in its voice
        self._announcements.append((text.strip(), language))
        if self.state is State.IDLE or (self.state is State.LISTENING and not self._words):
            self._spawn(self._speak_announcements())

    def _recent_words(self) -> set[str]:
        """Words we said in the last ECHO_MEMORY_SECONDS: they may still come back through the mic."""
        cutoff = time.monotonic() - ECHO_MEMORY_SECONDS
        while self._said and self._said[0][0] < cutoff:
            self._said.popleft()
        return {w for _, words in self._said for w in words}

    async def _say_announcements(self, spoken: list[str]) -> None:
        while self._announcements:
            text, language = self._announcements.popleft()
            self._announce_language(language)
            chunker = SentenceChunker()
            for sentence in [*chunker.feed(text + " "), chunker.flush()]:
                if sentence:
                    await self._say(sentence)
                    spoken.append(sentence)

    def _announce_language(self, language: str | None) -> None:
        if language and language in self.opts.auto_languages and not self.opts.switch_by_word:
            self._use_language(language)

    async def _speak_announcements(self) -> None:
        """Speak queued results now: when idle, or while waiting for a follow-up nobody has started."""
        if not self._announcements or self._closed:
            return
        if self.state is State.LISTENING and not self._words:
            self._cancel_timer()
            if not self.opts.barge_in:
                self._close_stt()
        elif self.state is not State.IDLE:
            return  # busy: _reply speaks them when it finishes

        async def nothing_more():
            return
            yield  # an empty reply: _reply speaks the queued announcements after it

        self._set_state(State.RESPONDING)
        self._responding = asyncio.create_task(self._reply(nothing_more()))

    def _restart_timer(self, seconds: float) -> None:
        self._cancel_timer()
        self._timer = asyncio.create_task(self._timeout(seconds))

    def _cancel_timer(self) -> None:
        timer, self._timer = self._timer, None
        if timer is not None and timer is not asyncio.current_task():
            timer.cancel()

    async def _timeout(self, seconds: float) -> None:
        await asyncio.sleep(seconds)
        self._timer = None
        if self.state is not State.LISTENING:
            return
        if self._words:  # heard something final but never got an end-of-speech signal
            await self._end_user_turn()
        elif self.opts.continuous:
            self._restart_timer(self.opts.max_turn_seconds)
        else:
            await self._go_idle()

    # ---- helpers -----------------------------------------------------------

    def _set_state(self, state: State) -> None:
        if state is not self.state:
            self.state = state
            self._status("state", state.value)

    def _status(self, kind: str, text: str) -> None:
        try:
            self._on_status(kind, text)
        except Exception:
            log.exception("status callback failed")

    def _record(self, turn: Turn) -> None:
        self.history.append(turn)
        if self.store is not None:
            self._spawn(self._store_turn(turn))  # don't delay the reply on a database write

    async def _store_turn(self, turn: Turn) -> None:
        try:
            await self.store.add_turn(self.ctx.call_id, turn)
        except Exception:
            log.exception("saving turn failed")

    def _spawn(self, coro) -> None:
        task = asyncio.create_task(coro)
        self._background.add(task)
        task.add_done_callback(self._background.discard)


async def _safe_close(session: STTSession) -> None:
    try:
        await session.close()
    except Exception:
        log.debug("closing STT session failed", exc_info=True)


async def _aclose(gen: object) -> None:
    aclose = getattr(gen, "aclose", None)
    if aclose is not None:
        try:
            await aclose()
        except Exception:
            pass
