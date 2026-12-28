"""Jarvis says what it's doing while it works (Jai Surya, 28 Dec).

A request that takes a while used to get one line ("One moment.") and then silence until the end. Now each step
is said as it starts, like a person working out loud:

    "Play lofi music on YouTube and send the link to Nithin"
    -> "Finding lofi music on YouTube."   (the first step, said instead of "One moment.")
    -> "Playing it."
    -> "Sending the message to Nithin."
    -> "Done. Playing lofi music, and I sent the link to Nithin."   (the result, as before)

Only on the laptop, only once a request has gone past the quick answer (quick ones just answer), at most
MAX_LINES lines a request, never the same line twice in a row, and never closer than GAP seconds. Steps that
only look something up for the AI (finding a tool, recalling a memory) are never said.
"""

from __future__ import annotations

import contextvars
import logging
import re
import time
from collections.abc import Callable

log = logging.getLogger(__name__)

GAP = 2.5  # seconds between two spoken steps
MAX_LINES = 4  # steps said per request (after the first)
ARG_CHARS = 40

# What each step sounds like as it starts. {x} is the tool's argument of that name.
LINES = {
    "en-IN": {
        "open_app": "Opening {name}.", "switch_to_app": "Switching to {name}.", "close_app": "Closing {name}.",
        "open_website": "Opening {site}.", "web_search": "Searching for {query}.",
        "play_youtube": "Finding {query} on YouTube.", "play_shown_video": "Playing it.",
        "search_site": "Searching {site} for {query}.", "find_file": "Looking for {query}.",
        "open_file": "Opening the file.", "open_folder": "Opening the folder.", "read_screen": "Reading the screen.",
        "find_on_screen": "Looking at the screen.", "check_laptop": "Checking the laptop.",
        "send_whatsapp_to": "Sending the message to {name}.", "send_whatsapp": "Sending the message.",
        "send_whatsapp_file": "Sending the file.", "read_whatsapp": "Reading the chat with {name}.",
        "open_whatsapp_chat": "Opening the chat with {name}.", "get_weather": "Checking the weather.",
        "get_news": "Getting the news.", "list_emails": "Checking your email.",
        "list_events": "Checking your calendar.",
        "morning_briefing": "Getting your morning briefing.",
        "type_text": "Typing it.",
        "run_workflow": "Running {name}.", "ask_web_agent": "Working on the website.",
        "read_file": "Reading the file.", "summarize_sheet": "Reading the sheet.", "make_report": "Making the report.",
        "send_file_to_my_phone": "Sending it to your phone.", "set_reminder": "Setting the reminder.",
        "create_event": "Adding it to your calendar.", "browser_control": "", "scroll_window": "",
    },
    "te-IN": {
        "open_app": "{name} ఓపెన్ చేస్తున్నాను.", "open_website": "{site} ఓపెన్ చేస్తున్నాను.",
        "play_youtube": "యూట్యూబ్‌లో {query} వెతుకుతున్నాను.", "web_search": "{query} వెతుకుతున్నాను.",
        "find_file": "{query} ఫైల్ వెతుకుతున్నాను.", "send_whatsapp_to": "{name}కి మెసేజ్ పంపుతున్నాను.",
        "read_screen": "స్క్రీన్ చదువుతున్నాను.", "check_laptop": "ల్యాప్‌టాప్ చెక్ చేస్తున్నాను.",
        "get_weather": "వాతావరణం చూస్తున్నాను.",
    },
    "hi-IN": {
        "open_app": "{name} खोल रहा हूँ।", "open_website": "{site} खोल रहा हूँ।",
        "play_youtube": "यूट्यूब पर {query} ढूँढ रहा हूँ।", "web_search": "{query} ढूँढ रहा हूँ।",
        "find_file": "{query} फ़ाइल ढूँढ रहा हूँ।", "send_whatsapp_to": "{name} को मैसेज भेज रहा हूँ।",
        "read_screen": "स्क्रीन पढ़ रहा हूँ।", "check_laptop": "लैपटॉप चेक कर रहा हूँ।",
        "get_weather": "मौसम देख रहा हूँ।",
    },
}

STILL_AFTER = 20.0  # seconds of silence in a background request before "Still working on it." ...
STILL_TIMES = 2  # ... said at most this often a request (after that the screen shows it)
STILL = {"en-IN": "Still working on it.", "te-IN": "ఇంకా చేస్తున్నాను.", "hi-IN": "अभी भी कर रहा हूँ।"}
REPORT = {"en-IN": ("Still on it. {step} {n} seconds so far.", "Still on it. {n} seconds so far."),
          "te-IN": ("ఇంకా చేస్తున్నాను. {step} {n} సెకన్లు అయింది.", "ఇంకా చేస్తున్నాను. {n} సెకన్లు అయింది."),
          "hi-IN": ("अभी कर रहा हूँ। {step} {n} सेकंड हुए।", "अभी कर रहा हूँ। {n} सेकंड हुए।")}

_ASKS_HOW = re.compile(
    r"^(?:(?:hey|ok|okay|jarvis|so|and|hello|sir)\b[,. ]*)*(?:"
    r"what(?:'s| is| are|'re)? (?:you |it )?(?:doing|happening|going on|the status)|"
    r"what are you (?:doing|working on)|status|"
    r"are you (?:still )?(?:there|working|working on it|doing it|doing that|done|finished|stuck)|"
    r"is (?:it|that) (?:done|working|finished|ready|over)|did you (?:do|finish) (?:it|that)|did it work|still working|"
    r"how (?:long|much longer|much time)(?: (?:will it take|more|left|is left))?|"
    r"(?:ఇంకా )?ఏం చేస్తున్నా(?:వ్|వు|రు)|అయి(?:ందా|పోయిందా)|అయ్యిందా|ఎంత సేపు|ఇంకా ఎంత సేపు|"
    r"(?:अभी )?क्या कर रहे हो|हो गया(?: क्या)?|कितना (?:समय|टाइम)(?: लगेगा)?"
    r")(?:[, ]+(?:now|yet|jarvis|sir|right now))*$", re.I)


def asks_how_it_goes(text: str) -> bool:
    """"What are you doing?", "is it done?": about the work under way, never one more thing to do."""
    return bool(_ASKS_HOW.match(" ".join((text or "").replace("’", "'").split()).strip(" .!?।,")))


# The narrator of the request being worked on (set by the coordinator; None: nothing is said)
STEP_SAY: contextvars.ContextVar[Callable[[str, dict], None] | None] = contextvars.ContextVar("step_say",
                                                                                            default=None)


def _short(value) -> str:
    text = " ".join(str(value).split())
    return text if len(text) <= ARG_CHARS else text[:ARG_CHARS].rsplit(" ", 1)[0] + "…"


def step_line(tool: str, args: dict, language: str) -> str:
    """How the start of this step is said; '' when it isn't said (an unknown tool, a missing detail)."""
    template = LINES.get(language, {}).get(tool) or (LINES["en-IN"].get(tool) if language == "en-IN" else "")
    if not template:
        return ""
    values = {k: _short(v) for k, v in (args or {}).items() if isinstance(v, (str, int, float)) and str(v).strip()}
    try:
        return template.format(**values)
    except (KeyError, IndexError):
        return ""  # "Opening {name}." with no name: better unsaid than "Opening ."


def shown_line(tool: str, args: dict) -> str:
    """How a step shows on the screen: always something, in English ("Opening Chrome.", "Browser control…")."""
    return step_line(tool, args, "en-IN") or f"{tool.replace('_', ' ').capitalize()}…"


class Narrator:
    """Collects the steps of one request: before the request goes to the background it keeps the latest (said
    instead of "One moment."), after that it says them as they start. Every step also shows on the screen."""

    def __init__(self, language: str, speak: Callable[[str, str], None], clock=time.monotonic) -> None:
        self.language, self.speak, self.clock = language or "en-IN", speak, clock
        self.latest = ""  # the newest step, until the request is handed to the background
        self.live = False
        self.said: list[str] = []
        self.doing = ""  # the step under way, said or not: for "what are you doing?"
        self.began = clock()
        self._last_at = float("-inf")

    def __call__(self, tool: str, args: dict) -> None:
        from app.agents import progress

        progress.emit("step", shown_line(tool, args))  # the widget shows every step, said or not
        line = step_line(tool, args, self.language)
        if not line:
            return
        self.doing = line
        if not self.live:
            self.latest = line
            return
        if (self.said and self.said[-1] == line) or len(self.said) > MAX_LINES:
            return
        now = self.clock()
        if now - self._last_at < GAP:
            return
        self._last_at = now
        self.said.append(line)
        try:
            self.speak(line, self.language)
        except Exception:
            log.debug("couldn't say a step", exc_info=True)

    def quiet_for(self) -> float:
        """Seconds since something was last said."""
        return self.clock() - max(self._last_at, self.began)

    def still(self) -> None:
        """Nothing was said for a long time: say that the work goes on."""
        self._last_at = self.clock()
        try:
            self.speak(STILL.get(self.language, STILL["en-IN"]), self.language)
        except Exception:
            log.debug("couldn't say it's still working", exc_info=True)

    def report(self) -> str:
        """The answer to "what are you doing?" while a request runs: the step under way and for how long."""
        seconds = int(self.clock() - self.began)
        words = REPORT.get(self.language, REPORT["en-IN"])
        return (words[0].format(step=self.doing, n=seconds) if self.doing else words[1].format(n=seconds))

    def go_live(self, fallback: str) -> str:
        """The request goes to the background now: what to say at once (its latest step, else `fallback`)."""
        self.live = True
        first = self.latest or fallback
        self.said.append(first)
        self._last_at = self.clock()
        return first
