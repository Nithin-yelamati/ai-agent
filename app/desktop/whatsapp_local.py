"""WhatsApp with no online AI (Jai Surya): open a chat or send a message from the words alone.

18 Dec 22:33: with Gemini's free limit used up and Groq refusing the connection, "open daddy chat" got "I couldn't
find an app called 'daddy chat'" and "I cannot access your WhatsApp". Neither needs an AI: the words say it all.

- Opening a chat is done at once, always (no AI call, so it's also faster when the AI is fine).
- A message is handled here when WhatsApp (or "chat") was said, or when no AI can; it is always read back and
  needs a "yes" first.
"""

from __future__ import annotations

import asyncio
import logging
import re
import time
from dataclasses import dataclass, field, replace

log = logging.getLogger(__name__)

ANSWER_WITHIN = 60.0  # seconds a "Send this?" question waits for its yes


@dataclass
class Request:
    kind: str  # "open" | "send" | "file" (text is its path, '' while "Which file?" waits)
    name: str
    text: str = ""
    unnamed: bool = False  # the name wasn't found: the next words are the name again
    then_send: bool = False  # "open Nithin chat and send a message": opened, then "What should I send?"
    shown: str = ""  # how the file is said: "the video from 30 June"
    sure: bool = False  # they said WhatsApp / chat: not an SMS or Telegram message, so no AI is needed


@dataclass
class Waiting:
    request: Request
    asked_at: float = field(default_factory=time.monotonic)
    again: bool = False  # already asked a second time
    meant: bool = False  # "Did you mean Nithin home?": a yes does the request with that name


_LEAD = re.compile(r"^(?:(?:ok|okay|no|now|so|and|please|hey|jarvis|can you|could you)\b[,.!? ]*)+", re.I)
_LEAD_LOCAL = re.compile(r"^(?:(?:ఇప్పుడు|ఓకే|సరే|జార్విస్|अब|ठीक है|जार्विस)[,.!? ]+)+")
_TAIL = re.compile(r"[,.!? ]+(?:please|now|jarvis)$", re.I)
_ON = r"(?:\s+(?:in|on)\s+(?:the\s+|my\s+)?whats\s?app)"
_NAME = r"(?P<name>[^\s,.!?]+(?:\s+[^\s,.!?]+){0,3}?)"
_TE_OPEN = r"(?:ఓపెన్\s+(?:చేయి|చేయండి|చెయ్యి|చెయ్యండి|చేయ్)|తెరువు|తెరవండి)"
_HI_OPEN = r"(?:खोलो|खोल\s+दो|खोलिए|ओपन\s+(?:करो|कर\s+दो|कीजिए))"
_TE_SEND = r"(?:పంపు|పంపండి|పంపించు|పంపించండి|పంపియ్యండి|పెట్టు|పెట్టండి|(?:సెండ్|మెసేజ్)\s+(?:చేయి|చేయండి|చెయ్యి|చెయ్యండి))"  # noqa: E501
_WA = r"(?:వాట్సాప్|వాట్సప్|व्हाट्सएप|व्हाट्सऐप|वॉट्सऐप|whats\s?app)"
_OPEN = [re.compile(rf"^(?:{p})$", re.I) for p in (
    rf"(?:open|show)(?:\s+me)?\s+(?:the\s+|my\s+)?(?:whats\s?app\s+)?chat\s+(?:of\s+|with\s+|for\s+)?{_NAME}{_ON}?",
    rf"(?:open|show|go\s+to|switch\s+to)(?:\s+me)?\s+(?:the\s+|my\s+)?{_NAME}(?:'s)?\s+(?:whats\s?app\s+)?chat{_ON}?",
    rf"(?:{_WA}[\s\u200c]?(?:లో|లొ)\s+)?{_NAME}\s+(?:చాట్|కాంటాక్ట్|chat)(?:\s?(?:ని|ను))?\s+{_TE_OPEN}",
    rf"(?:{_WA}\s+(?:में|पर)\s+)?{_NAME}\s+(?:की\s+|का\s+)?(?:चैट|chat)\s+{_HI_OPEN}",
)]
_SEND = [re.compile(rf"^(?:{p})$", re.I | re.S) for p in (
    rf"send\s+(?:a\s+)?(?:whats\s?app\s+)?message\s+to\s+{_NAME}{_ON}?[,:.]?\s+(?:saying|that|as)\s+(?P<text>.+?){_ON}?",  # noqa: E501
    rf"(?:message|whats\s?app|text)\s+{_NAME}{_ON}?[,:.]?\s+(?:saying|that)\s+(?P<text>.+?){_ON}?",
    rf"send\s+{_NAME}\s+(?:a|the)\s+message{_ON}?[,:.]?\s+(?:(?:saying|that)\s+)?(?P<text>.+)",
    rf"send\s+(?:to\s+)?{_NAME}{_ON}?[.:]\s+(?P<text>.+)",  # "Send Nithin home. I will come at 2PM."
    rf"send\s+(?:the\s+message\s+)?(?P<text>.+?)\s+to\s+{_NAME}{_ON}",
    rf"(?:{_WA}[\s\u200c]?(?:లో|లొ)\s+)?(?P<name>\S+(?:\s+\S+)?)\s?(?:కి|కు)\s+(?:{_WA}[\s\u200c]?(?:లో|లొ)\s+)?(?P<text>.+?)\s+అని\s+(?:{_WA}\s+)?"  # noqa: E501
    rf"(?:(?:మెసేజ్|మెస్సేజ్)\s+)?{_TE_SEND}",
    rf"(?:{_WA}\s+(?:में|पर)\s+)?{_NAME}\s+को\s+(?:{_WA}\s+(?:में|पर)\s+)?(?P<text>.+?)\s+(?:(?:मैसेज|मेसेज)\s+)?(?:भेजो|भेज\s+दो|भेजिए)",  # noqa: E501
)]
# "open Nithin chat and send a message" / "... and say I will come at 2"
_AND_SEND = re.compile(r"^(?P<open>(?:open|show)\b.+?\bchat" + _ON + r"?)[,.]?\s+(?:and|then)[,.]?(?:\s+then)?\s+"
                       r"(?:(?:send|type|write)(?:\s+(?:him|her|them))?(?:\s+(?:a|the|this))?(?:\s+message)?|"
                       r"say|tell\s+(?:him|her|them))(?:\s+(?:saying|that))?(?:[,:.]?\s+(?P<text>.+))?$", re.I | re.S)
_WHATSAPP_SAID = re.compile(_WA, re.I)
_DROP_IT = re.compile(r"^(?:nothing|never ?mind|forget it|leave it|cancel(?: it)?|no(?:thing)?(?: thanks| thank you)?|"
                      r"ఏమీ లేదు|ఏం వద్దు|कुछ नहीं)[.!]*$", re.I)
_AI_ASKS = re.compile(r'\b(?:should|shall|do you want me to|may) (?:i )?send(?: this| the message)? '
                      r'"(?P<text>[^"]+)" to '
                      r'(?P<name>[^?"]{2,40}?)'
                      r"(?: on whatsapp)?\?", re.I)
_FILE_IS = re.compile(r"^(?:(?:send|it'?s|it is|the file is|the name is|called|named|share)\b\s*)+", re.I)
_SEND_IT = re.compile(rf"^(?:yes[, ]+)?(?:send(?: it| this| the message| this message)?|"
                      rf"{_TE_SEND}|भेजो|भेज दो)[.!]*$", re.I)
# "open new chat", "open ChatGPT chat", "open this chat": not someone's WhatsApp chat.
_NOT_A_NAME = re.compile(r"^(?:(?:message|reply|text|a|the|this|that|it|my|new|last|next|live|old|group|me|him|her|"
                         r"them|gpt|chatgpt|gemini|claude|copilot|jarvis|"
                         r"whats\s?app|ai|window|box|ఈ|ఆ|కొత్త|यह|नई)\b\s*)+$", re.I)

_POINTS = re.compile(r"^(?:(?:the|that|this)\s+)?(?:same|it|that|this|them|one|file|message|(?:(?:youtube|video|song)\s+)?(?:link|url)|same\s+\w+|అదే|అది|ఇదే|దాన్ని|वही|यही|इसे|उसे|"  # noqa: E501
                     r"ये|यह|वो|(?:भी\s+)?(?:वही|यही)|(?:కూడా\s+)?(?:అదే|ఇదే)|కూడా|भी)$", re.I)
_NOT_ONE_CHAT = re.compile(r"\b(?:and|then|chrome|brave|edge|browser|telegram|instagram|teams)\b", re.I)
# The same person in any language: "డాడీ" and "पापा" find the contact saved as Daddy (or with relation father).
_FAMILY = [frozenset(g.split()) for g in (
    "father dad daddy papa nanna naanna డాడీ డాడి డ్యాడీ నాన్న పాపా पापा डैडी पिताजी",
    "mother mom mum mummy amma maa మమ్మీ అమ్మ मम्मी माँ मां अम्मा",
)]


def _same_person(said: str, names: list[str]) -> bool:
    said, known = said.strip().lower(), {n.strip().lower() for n in names if n}
    return said in known or any(said in group and known & group for group in _FAMILY)


def parse(text: str) -> Request | None:
    """What the words ask of WhatsApp, or None."""
    t = _LEAD_LOCAL.sub("", _LEAD.sub("", (text or "").strip().rstrip(".!? ।")).strip())
    t = re.sub(r"^(open|show),\s*", r"\1 ", _TAIL.sub("", t).strip(), flags=re.I)  # "open, Nithin Home chat"
    if m := _AND_SEND.match(t):
        chat = parse(m["open"])
        if chat is None or chat.kind != "open":
            return None
        words = (m["text"] or "").strip(" \"'")
        return Request("send", chat.name, words, sure=True) if words else Request("open", chat.name, then_send=True)
    for kind, patterns in (("open", _OPEN), ("send", _SEND)):
        for pattern in patterns:
            if not (m := pattern.match(t)):
                continue
            name = re.sub(r"^(?:my|the)\s+|(?:'s|’s)$", "", m["name"].strip(), flags=re.I).strip()
            if not name or _NOT_A_NAME.match(name) or re.match(r"(?:link|url)\b", name, re.I):
                return None  # "send the link to Nithin. It has ...": "link to Nithin" is nobody (28 Dec)
            if kind == "open" and _NOT_ONE_CHAT.search(t):
                return None  # more than one step, or another app: the AI's
            if kind == "open":
                return Request("open", name)
            if _POINTS.match(m["text"].strip(" \"'.")):
                return None  # "send it to Ravi": what was just sent or opened (follow_up.py), never the word "it"
            return Request("send", name, m["text"].strip(" \"'"), sure=bool(_WHATSAPP_SAID.search(t)))
    return None


SAY = {  # en, te, hi
    "which": ("Which file should I send to {name}? Say its name, or the last photo, video or screenshot.",
              "{name}కి ఏ ఫైల్ పంపాలి? పేరు చెప్పండి, లేదా చివరి ఫోటో, వీడియో, స్క్రీన్‌షాట్ అనండి.",
              "{name} को कौन सी फाइल भेजूँ? नाम बोलिए, या आखिरी फोटो, वीडियो, स्क्रीनशॉट।"),
    "which_of": ("Which file should I send to {name}: {text}?", "{name}కి ఏ ఫైల్ పంపాలి: {text}?", "{name} को कौन सी फाइल भेजूँ: {text}?"),  # noqa: E501
    "ask_file": ("Should I send {text} to {name} on WhatsApp?", "{name}కి వాట్సాప్‌లో {text} పంపమంటారా?",
                 "{name} को व्हाट्सएप पर {text} भेज दूँ?"),
    "again_file": ("Sorry, I didn't catch that. Should I send {text} to {name}? Yes or no?",
                   "క్షమించండి, సరిగ్గా వినిపించలేదు. {name}కి {text} పంపమంటారా? అవునా, వద్దా?",
                   "माफ़ कीजिए, ठीक से नहीं सुना। {name} को {text} भेजूँ? हाँ या नहीं?"),
    "sent_file": ("Sent {text} to {name}.", "{name}కి {text} పంపాను.", "{name} को {text} भेज दिया।"),
    "mean": ("There's no chat called {text}. Did you mean {name}?", "{text} అనే చాట్ లేదు. {name} అనా?",
             "{text} नाम की चैट नहीं है। क्या {name}?"),
    "to_whom": ("Okay. Who should I send it to?", "సరే. ఎవరికి పంపాలి?", "ठीक है। किसको भेजूँ?"),
    "who": ("Okay. Say the name again.", "సరే. పేరు మళ్ళీ చెప్పండి.", "ठीक है। नाम फिर से बोलिए।"),
    "opened": ("Opened the chat with {name}.", "{name} చాట్ ఓపెన్ చేశాను.", "{name} की चैट खोल दी।"),
    "what": ("Opened the chat with {name}. What should I send?", "{name} చాట్ ఓపెన్ చేశాను. ఏం పంపమంటారు?",
             "{name} की चैट खोल दी। क्या भेजूँ?"),
    "ask": ('Should I send "{text}" to {name} on WhatsApp?', '{name}కి వాట్సాప్‌లో "{text}" అని పంపమంటారా?',
            '{name} को व्हाट्सएप पर "{text}" भेज दूँ?'),
    "unsure": ('I may have misheard. I heard "{text}". Should I send exactly that to {name}?',
               'సరిగ్గా వినిపించి ఉండకపోవచ్చు. "{text}" అని విన్నాను. {name}కి ఇదే పంపమంటారా?',
               'शायद ठीक से नहीं सुना। मैंने सुना "{text}"। क्या {name} को यही भेजूँ?'),
    "again": ('Sorry, I didn\'t catch that. Should I send "{text}" to {name}? Yes or no?',
              'క్షమించండి, సరిగ్గా వినిపించలేదు. {name}కి "{text}" అని పంపమంటారా? అవునా, వద్దా?',
              'माफ़ कीजिए, ठीक से नहीं सुना। {name} को "{text}" भेजूँ? हाँ या नहीं?'),
    "sent": ("Sent it to {name}.", "{name}కి పంపాను.", "{name} को भेज दिया।"),
    "no": ("Okay, I didn't send it.", "సరే, పంపలేదు.", "ठीक है, नहीं भेजा।"),
}


def say(what: str, language: str, request: Request) -> str:
    i = {"te": 1, "hi": 2}.get((language or "en")[:2], 0)
    return SAY[what][i].format(name=request.name, text=request.shown or request.text)


class LocalWhatsApp:
    """Runs the requests with Jarvis's own WhatsApp tools: same send limits, locked-laptop rule and activity log.
    `find_tool(name)` -> (agent, tool); `memory` is where the contacts are."""

    def __init__(self, find_tool, memory=None, user_id: str = "", clock=time.monotonic) -> None:
        self.find_tool, self.memory, self.user_id, self.clock = find_tool, memory, user_id, clock
        self._waiting: dict[str, Waiting] = {}

    async def _number(self, name: str) -> str | None:
        """The saved number, only for exactly one contact who is this person (never a near match: a message to the
        wrong one can't be taken back)."""
        contacts = getattr(getattr(self.memory, "store", None), "list_contacts", None)
        if not callable(contacts):
            return None
        try:
            found = [c for c in await contacts(self.user_id)
                     if c.phone and _same_person(name, [*c.names(), c.relation])]
        except Exception:
            log.debug("contact lookup failed", exc_info=True)
            return None
        if len(found) != 1:
            return None
        from app.tools.whatsapp import remember_names

        remember_names(found)
        return found[0].phone

    async def _run(self, tool: str, **args) -> dict | None:
        from app.agents.base import ToolCall

        runner, found = self.find_tool(tool)
        if found is None:
            return None
        return await runner._execute(ToolCall(id="whatsapp-local", name=tool, args=args))

    async def open(self, call_id: str, request: Request, language: str) -> str | None:
        number = await self._number(request.name)
        out = (await self._run("open_whatsapp_chat", phone=number) if number
               else await self._run("read_whatsapp", name=request.name))
        if out is None:
            return None
        log.info("WhatsApp chat without AI: %s", request.name)
        if near := out.get("did_you_mean"):
            return self._ask_name(call_id, request, near[0], language)
        if problem := _problem(out):
            return self._name_again(call_id, request, problem)
        from app.tools import whatsapp

        whatsapp._chat_opened(request.name)  # also when it was opened by number: "send hello" is for this chat
        if request.then_send:
            self._waiting[call_id] = Waiting(request, self.clock())
            return say("what", language, request)
        return say("opened", language, request)

    async def ask_file(self, call_id: str, said: str, name: str, language: str) -> str:
        """"Send this screenshot to daddy": the file is found first, then asked about by what it is."""
        from app.tools import share

        path = await asyncio.to_thread(share.pick, said) if said else None
        if path is None:
            self._waiting[call_id] = Waiting(Request("file", name), self.clock())
            return say("which", language, Request("file", name))
        if why := share.why_not(path):
            return why
        request = Request("file", name, str(path), shown=share.describe(path, language), sure=True)
        self._waiting[call_id] = Waiting(request, self.clock())
        return say("ask_file", language, request)

    def ask_which(self, call_id: str, found: list, name: str, language: str) -> str:
        """"Send it to Ravi" after a list of files: which of them?"""
        from pathlib import Path

        self._waiting[call_id] = Waiting(Request("file", name), self.clock())
        names = [Path(f).stem for f in found[:3]]
        i = {"te": 1, "hi": 2}.get((language or "en")[:2], 0)
        either = (", ".join(names[:-1]), (" or ", " లేదా ", " या ")[i], names[-1])
        return SAY["which_of"][i].format(name=name, text="".join(either))

    def _name_again(self, call_id: str, request: Request, problem: str) -> str:
        """"There's no chat called mommy. Say the name as it is saved": the next words are that name."""
        if "no WhatsApp chat called" in problem:
            self._waiting[call_id] = Waiting(replace(request, unnamed=True), self.clock())
        return problem

    def _ask_name(self, call_id: str, request: Request, name: str, language: str) -> str:
        """"meeting home" for "Nithin home" (19 Dec): asked, never guessed."""
        self._waiting[call_id] = Waiting(replace(request, name=name), self.clock(), meant=True)
        return say("mean", language, Request(request.kind, name, request.name))

    def ask_what(self, call_id: str, request: Request, language: str) -> str:
        """"Send a message", with a chat open: what should it say?"""
        from app.desktop import workplace

        self._waiting[call_id] = Waiting(replace(request, then_send=True), self.clock())
        return workplace.say("what_to_say", language, name=request.name)

    def ask(self, call_id: str, request: Request, language: str) -> str:
        from app.voice.stt import unsure

        self._waiting[call_id] = Waiting(request, self.clock())
        if request.shown:  # "the YouTube link for lofi music": what it is, not words to read out
            return say("ask_file", language, request)
        return say("unsure" if unsure() else "ask", language, request)

    def asked_by_the_ai(self, call_id: str, reply: str) -> bool:
        """The AI asked 'Should I send "hi" to Nithin?' in its own words, with nothing waiting for the yes (19 Dec:
        the next words, "thirty seven. Yes.", became the message). Now that question waits here."""
        m = _AI_ASKS.search(reply.replace("“", '"').replace("”", '"'))
        if not m:
            return False
        self._waiting[call_id] = Waiting(Request("send", m["name"].strip(), m["text"].strip(), sure=True), self.clock())
        return True

    def waits(self, call_id: str) -> bool:
        waiting = self._waiting.get(call_id)
        return waiting is not None and self.clock() - waiting.asked_at <= ANSWER_WITHIN

    def drop(self, call_id: str) -> bool:
        """"Cancel everything": nothing waits for a yes any more."""
        return self._waiting.pop(call_id, None) is not None

    async def _corrected(self, call_id: str, request: Request, text: str, language: str) -> str | None:
        """"No, send it to Mummy", "change it to I will come at 8", "not that person": the same question, put right, and
        asked again. Nothing is sent without a yes to the new one."""
        from app.desktop import follow_up

        if (found := follow_up.correction(text)) is None:
            return None
        what, words = found
        if what == "who":
            self._waiting[call_id] = Waiting(replace(request, unnamed=True), self.clock())
            return SAY["to_whom"][{"te": 1, "hi": 2}.get((language or "en")[:2], 0)]
        if what == "text" and request.kind == "file":
            return None  # another file: the AI knows what was listed
        request = replace(request, **{what: words})
        self._waiting[call_id] = Waiting(request, self.clock())
        return say("ask_file" if request.kind == "file" else "ask", language, request)

    async def answer(self, call_id: str, text: str, language: str) -> str | None:
        """The owner's yes or no to ask(); None when nothing waits or it's neither (the question is dropped)."""
        waiting = self._waiting.pop(call_id, None)
        if waiting is None or self.clock() - waiting.asked_at > ANSWER_WITHIN:
            return None
        from app.agents.coordinator import clear_answer

        if waiting.request.unnamed:
            from app.desktop.offline import spoken_fast, understands

            request, t = replace(waiting.request, unnamed=False), _LEAD.sub("", text.strip()).strip(" .!?,")
            if _DROP_IT.match(text.strip()) or (len(text.split()) <= 2 and clear_answer(text) is not None):
                return say("no", language, request) if request.kind != "open" else None
            name = re.sub(r"^(?:it'?s|the name is|name is|saved as|i said)\s+|\s+chat$", "", t.split(",")[0], flags=re.I).strip()  # noqa: E501
            if parse(text) or understands(t) or spoken_fast(text) or not 0 < len(name.split()) <= 4:
                return None
            request = replace(request, name=name)
            if request.kind == "open":
                return await self.open(call_id, request, language)
            self._waiting[call_id] = Waiting(request, self.clock())
            return say("ask_file" if request.kind == "file" else "ask", language, request)
        if waiting.meant:
            said = clear_answer(text)
            if said is None:
                return None
            if not said:
                return say("who", language, waiting.request)
            if waiting.request.kind == "open":
                return await self.open(call_id, waiting.request, language)
            if waiting.request.kind == "file":
                return await self.ask_file(call_id, waiting.request.text, waiting.request.name, language)
            return self.ask(call_id, waiting.request, language)
        if waiting.request.kind == "file" and not waiting.request.text:  # "Which file?"
            from app.desktop import follow_up
            from app.desktop.offline import spoken_fast, understands
            from app.tools import share

            if (changed := follow_up.correction(text)) is not None and changed[0] == "name":  # "not Rahul, Ravi"
                request = replace(waiting.request, name=changed[1])
                self._waiting[call_id] = Waiting(request, self.clock())
                return say("which", language, request)
            if _DROP_IT.match(text.strip()) or clear_answer(text) is False:
                return say("no", language, waiting.request)
            words = _FILE_IS.sub("", _LEAD.sub("", text.strip().rstrip(".!?। ")))
            from app.agents import recent

            listed, nth = recent.last("found") or [], follow_up.parse(text)
            if nth is not None and nth.kind == "nth" and nth.number <= len(listed):
                return await self.ask_file(call_id, str(listed[nth.number - 1]), waiting.request.name, language)
            found = share.parse(text)
            pointed = share._ONLY_POINTS.match(words)  # "the last video"
            if found is None and not pointed and (parse(text) or understands(text) or spoken_fast(text)
                                                  or len(words.split()) > 8):
                return None
            return await self.ask_file(call_id, found[0] if found else words, waiting.request.name, language)
        if waiting.request.then_send:  # "What should I send?": these are the words, unless it's something else
            from app.desktop.offline import spoken_fast, understands

            if _DROP_IT.match(text.strip()) or clear_answer(text) is False:
                return say("no", language, waiting.request)
            if parse(text) or understands(text) or spoken_fast(text) or clear_answer(text):
                return None
            return self.ask(call_id, Request("send", waiting.request.name, text.strip(), sure=True), language)
        said, request = clear_answer(text), waiting.request
        if said is not True and (changed := await self._corrected(call_id, request, text, language)) is not None:
            return changed
        if said is None and _SEND_IT.match(text.strip()):
            said = True
        if said is None:
            from app.agents.coordinator import only_noise

            if parse(text) is None and only_noise(text) and not waiting.again:
                self._waiting[call_id] = Waiting(request, self.clock(), again=True)  # asked once more, words unchanged
                return say("again_file" if request.kind == "file" or request.shown else "again", language, request)
            return None
        if not said:
            return say("no", language, request)
        number = await self._number(request.name)
        try:
            if request.kind == "file":
                out = await self._run("send_whatsapp_file", file=request.text,
                                      **({"phone": number} if number else {"name": request.name}))
            else:
                out = (await self._run("send_whatsapp", phone=number, text=request.text) if number
                       else await self._run("send_whatsapp_to", name=request.name, text=request.text))
        except asyncio.CancelledError:  # interrupted halfway: the question still stands
            self._waiting[call_id] = Waiting(request, self.clock())
            raise
        if out is None:
            return None
        if near := out.get("did_you_mean"):
            return self._ask_name(call_id, request, near[0], language)
        if "no WhatsApp chat called" in str(out.get("error", "")):
            return self._name_again(call_id, request, str(out["error"]))
        if out.get("not_seen"):
            from app.tools.whatsapp import NOT_SEEN

            return NOT_SEEN.get(language, NOT_SEEN["en-IN"])
        return _problem(out) or say("sent_file" if request.kind == "file" else "sent", language, request)


def _problem(out: dict) -> str | None:
    return str(out["error"]) if out.get("error") else None
