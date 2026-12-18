"""WhatsApp with no online AI (Jai Surya): open a chat or send a message from the words alone.

18 Dec 22:33: with Gemini's free limit used up and Groq refusing the connection, "open daddy chat" got "I couldn't
find an app called 'daddy chat'" and "I cannot access your WhatsApp". Neither needs an AI: the words say it all.

- Opening a chat is done at once, always (no AI call, so it's also faster when the AI is fine).
- A message is only handled here when no AI can, and it is always read back and needs a "yes" first.
"""

from __future__ import annotations

import logging
import re
import time
from dataclasses import dataclass, field

log = logging.getLogger(__name__)

ANSWER_WITHIN = 60.0  # seconds a "Send this?" question waits for its yes


@dataclass
class Request:
    kind: str  # "open" | "send"
    name: str
    text: str = ""


@dataclass
class Waiting:
    request: Request
    asked_at: float = field(default_factory=time.monotonic)


_LEAD = re.compile(r"^(?:(?:ok|okay|now|so|and|please|hey|jarvis|can you|could you)\b[,.!? ]*)+", re.I)
_LEAD_LOCAL = re.compile(r"^(?:(?:ఇప్పుడు|ఓకే|సరే|జార్విస్|अब|ठीक है|जार्विस)[,.!? ]+)+")
_TAIL = re.compile(r"[,.!? ]+(?:please|now|jarvis)$", re.I)
_ON = r"(?:\s+(?:in|on)\s+(?:the\s+|my\s+)?whats\s?app)"
_NAME = r"(?P<name>[^\s,.!?]+(?:\s+[^\s,.!?]+){0,3}?)"
_TE_OPEN = r"(?:ఓపెన్\s+(?:చేయి|చేయండి|చెయ్యి|చెయ్యండి|చేయ్)|తెరువు|తెరవండి)"
_HI_OPEN = r"(?:खोलो|खोल\s+दो|खोलिए|ओपन\s+(?:करो|कर\s+दो|कीजिए))"
_TE_SEND = r"(?:పంపు|పంపండి|పంపించు|పంపించండి|పంపియ్యండి|పెట్టు|పెట్టండి|(?:సెండ్|మెసేజ్)\s+(?:చేయి|చేయండి|చెయ్యి|చెయ్యండి))"
_WA = r"(?:వాట్సాప్|వాట్సప్|व्हाट्सएप|व्हाट्सऐप|वॉट्सऐप|whats\s?app)"
_OPEN = [re.compile(rf"^(?:{p})$", re.I) for p in (
    rf"(?:open|show)(?:\s+me)?\s+(?:the\s+|my\s+)?(?:whats\s?app\s+)?chat\s+(?:of\s+|with\s+|for\s+)?{_NAME}{_ON}?",
    rf"(?:open|show)(?:\s+me)?\s+(?:the\s+|my\s+)?{_NAME}(?:'s)?\s+(?:whats\s?app\s+)?chat{_ON}?",
    rf"(?:{_WA}\s?(?:లో|లొ)\s+)?{_NAME}\s+(?:చాట్|కాంటాక్ట్|chat)(?:\s?(?:ని|ను))?\s+{_TE_OPEN}",
    rf"(?:{_WA}\s+(?:में|पर)\s+)?{_NAME}\s+(?:की\s+|का\s+)?(?:चैट|chat)\s+{_HI_OPEN}",
)]
_SEND = [re.compile(rf"^(?:{p})$", re.I | re.S) for p in (
    rf"send\s+(?:a\s+)?(?:whats\s?app\s+)?message\s+to\s+{_NAME}{_ON}?[,:]?\s+(?:saying|that|as)\s+(?P<text>.+?){_ON}?",
    rf"(?:message|whats\s?app|text)\s+{_NAME}{_ON}?[,:]?\s+(?:saying|that)\s+(?P<text>.+?){_ON}?",
    rf"send\s+(?:the\s+message\s+)?(?P<text>.+?)\s+to\s+{_NAME}{_ON}",
    rf"(?:{_WA}\s?(?:లో|లొ)\s+)?(?P<name>\S+(?:\s+\S+)?)\s?(?:కి|కు)\s+(?P<text>.+?)\s+అని\s+(?:{_WA}\s+)?"
    rf"(?:(?:మెసేజ్|మెస్సేజ్)\s+)?{_TE_SEND}",
    rf"(?:{_WA}\s+(?:में|पर)\s+)?{_NAME}\s+को\s+(?P<text>.+?)\s+(?:(?:मैसेज|मेसेज)\s+)?(?:भेजो|भेज\s+दो|भेजिए)",
)]
# "open new chat", "open ChatGPT chat", "open this chat": not someone's WhatsApp chat.
_NOT_A_NAME = re.compile(r"^(?:(?:a|the|this|that|it|my|new|last|next|live|old|group|me|him|her|them|gpt|chatgpt|"
                         r"gemini|claude|copilot|jarvis|whats\s?app|ai|window|box|ఈ|ఆ|కొత్త|यह|नई)\b\s*)+$", re.I)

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
    for kind, patterns in (("open", _OPEN), ("send", _SEND)):
        for pattern in patterns:
            if not (m := pattern.match(t)):
                continue
            name = re.sub(r"^(?:my|the)\s+|(?:'s|’s)$", "", m["name"].strip(), flags=re.I).strip()
            if not name or _NOT_A_NAME.match(name):
                return None
            if kind == "open" and _NOT_ONE_CHAT.search(t):
                return None  # more than one step, or another app: the AI's
            return Request(kind, name, m["text"].strip(" \"'") if kind == "send" else "")
    return None


SAY = {  # en, te, hi
    "opened": ("Opened the chat with {name}.", "{name} చాట్ ఓపెన్ చేశాను.", "{name} की चैट खोल दी।"),
    "ask": ('Should I send "{text}" to {name} on WhatsApp?', '{name}కి వాట్సాప్‌లో "{text}" అని పంపమంటారా?',
            '{name} को व्हाट्सएप पर "{text}" भेज दूँ?'),
    "sent": ("Sent it to {name}.", "{name}కి పంపాను.", "{name} को भेज दिया।"),
    "no": ("Okay, I didn't send it.", "సరే, పంపలేదు.", "ठीक है, नहीं भेजा।"),
}


def say(what: str, language: str, request: Request) -> str:
    i = {"te": 1, "hi": 2}.get((language or "en")[:2], 0)
    return SAY[what][i].format(name=request.name, text=request.text)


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
        return found[0].phone if len(found) == 1 else None

    async def _run(self, tool: str, **args) -> dict | None:
        from app.agents.base import ToolCall

        runner, found = self.find_tool(tool)
        if found is None:
            return None
        return await runner._execute(ToolCall(id="whatsapp-local", name=tool, args=args))

    async def open(self, request: Request, language: str) -> str | None:
        number = await self._number(request.name)
        out = (await self._run("open_whatsapp_chat", phone=number) if number
               else await self._run("read_whatsapp", name=request.name))
        if out is None:
            return None
        log.info("WhatsApp chat without AI: %s", request.name)
        return _problem(out) or say("opened", language, request)

    def ask(self, call_id: str, request: Request, language: str) -> str:
        self._waiting[call_id] = Waiting(request, self.clock())
        return say("ask", language, request)

    async def answer(self, call_id: str, text: str, language: str) -> str | None:
        """The owner's yes or no to ask(); None when nothing waits or it's neither (the question is dropped)."""
        waiting = self._waiting.pop(call_id, None)
        if waiting is None or self.clock() - waiting.asked_at > ANSWER_WITHIN:
            return None
        from app.agents.coordinator import clear_answer

        said, request = clear_answer(text), waiting.request
        if said is None and re.match(rf"^(?:yes[, ]+)?(?:send(?: it)?|{_TE_SEND}|भेजो|भेज दो)[.!]*$", text.strip(), re.I):
            said = True
        if said is None:
            return None
        if not said:
            return say("no", language, request)
        number = await self._number(request.name)
        out = (await self._run("send_whatsapp", phone=number, text=request.text) if number
               else await self._run("send_whatsapp_to", name=request.name, text=request.text))
        if out is None:
            return None
        return _problem(out) or say("sent", language, request)


def _problem(out: dict) -> str | None:
    if not out.get("error"):
        return None
    chats = [str(c) for c in out.get("chats") or []][:4]
    return f"{out['error']}" + (f" {', '.join(chats)}." if chats else "")
