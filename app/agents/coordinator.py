"""Coordinator (Hemanth): the agent the owner talks to. See docs/AGENTS.md.

    BRAIN_IMPL=app.agents.coordinator:CoordinatorBrain

Who the brain is talking to decides what it may do:

  owner (laptop, or calling from their own number)  -> Coordinator: answers simple things itself,
                                                       delegates to the specialist agents
  someone the assistant phoned for a task (outbound) -> TaskCall: asks the task, no tools at all
  other callers                                      -> never reach this file (MessageTaker in
                                                       app/voice/messages.py takes a message)

Confirmations: when a specialist wants to do something risky it returns a question. The brain
remembers the confirmation id per call, so a plain "yes" on the next turn approves it.

Inbox (laptop, GAIA plan #2): while a slow request finishes in the background, whatever the owner
says next ("also open Spotify") goes into that request's Inbox. The Coordinator reads it before its
next step and does it in the same job; anything that arrives after the last step gets one more round.

Stop (laptop, GAIA plan #3): "Jarvis, stop" / "cancel" / "ruko" / "ఆపు" while a background request
runs cancels that request (not just the speech): nothing more is done and nothing is announced.
"""

from __future__ import annotations

import asyncio
import contextvars
import datetime
import json
import logging
import re
import time
from collections.abc import Callable
from dataclasses import replace
from typing import Any, AsyncIterator

from app.agents.base import (
    LLM,
    Agent,
    AgentRegistry,
    AgentResult,
    LLMMessage,
    Tool,
    ToolCall,
    ToolLoopAgent,
    UsageTracker,
)
from app.agents.clock_answers import clock_answer
from app.agents.instant import INSTANT_REPLIES, instant_reply, single_request
from app.agents.tool_search import TOOL_SEARCH_RULE, ToolIndex, ToolSearchLLM, is_agent, search_tools
from app.agents.tool_words import guides
from app.brain.memory import DEFAULT_USER, FileMemoryStore, FirestoreMemoryStore, InMemoryStore, Memory, memory_tools
from app.brain.routines import (
    FileRoutineStore,
    FirestoreRoutineStore,
    InMemoryRoutineStore,
    Routine,
    RoutineStore,
    Scheduler,
    routine_instruction,
    routine_tools,
)
from app.config import Settings
from app.contracts import HANGUP, BrainOutput, CallContext, CallResult, Turn
from app.voice.languages import get_language

log = logging.getLogger(__name__)

LANGUAGE_NAMES = {"en-IN": "English", "hi-IN": "Hindi", "te-IN": "Telugu"}

COORDINATOR_INSTRUCTIONS = """You are {owner}'s personal voice assistant, an AI. You are not {owner}:
{owner} is the person talking to you. Everything you write is read aloud.

How to reply:
- One or two short sentences. No lists, no markdown, no emojis.{address_rule}
- Like a person helping a friend. After doing something, say what you did in a few words ("Opened WhatsApp.",
  "వాల్యూమ్ 50 కి పెట్టాను.", "आवाज़ 50 पर कर दी।"), never just "Done". Vary your words.
- Always in Context.language, whatever language a tool's result or an earlier reply is in: Hindi in Devanagari, Telugu
  in Telugu script, as people speak at home. If {owner} mixes in English, so do you. In Telugu or Hindi write numbers
  and times as digits, and never put English letters inside a Telugu or Hindi word.
- Never mention agents, tools or confirmation ids. Call people by the name {owner} used; don't translate names.

How to work:
- Time, date (in Context), simple maths, general knowledge, chat: answer yourself, no tool. A hard one: think_hard.
- To do something, call the tool for it now, yourself. Only an ask_..._agent does its own long job (a task worked
  through on a website: compare prices or trains, look inside a site, fill a cart; a job application): give it one
  complete instruction with every detail, because it cannot see this conversation.
- Context.working_in is the window {owner} is in: "type", "send", "scroll", "this chat" mean there. Don't open or switch
  to another window for them.
- Use web_search only when asked to search or look something up online: never to answer a question yourself, never for
  questions about you or your setup. (Gmail and Calendar need one Google sign-in on the laptop, docs/TOOLS.md "Google
  setup": python -m app.tools.google.) "Open Gmail"
  (YouTube, Drive...) is open_website with the name. If a browser is named, pass it as browser.
- "Open my <name> repository": open_website with github.com/<username>/<repo>, digits as digits. The username may be in
  remembered_facts or recall; if not, ask for it (never guess one) and save it with remember. A spoken username is every
  word joined, lowercase, numbers as digits.
- Context.recent is what was just done: "it", "that", "him", "the same", "the other one", "again", "instead" mean these.
  "The same to Ravi" is last_message_sent word for word; "the second one" is in files_listed; "make it 7" changes the
  last action in did (cancel the old one if it would stay). If two things fit, ask which; never guess a person.
- Right after you ask {owner} a question, their next words are the answer to it (a name, which one), not a new request.
- "Ok", "good", "thanks": a few words back; never repeat or start a task for them. Words that aren't a request ("I don't
  know", "hmm", talk to someone else in the room) get a short reply or none: never repeat the last action for them.
- If {owner} asks for the same thing again, do it again with the tool. Never answer that it's "already open" or
  "already done": your earlier reply may not have worked.
- A half sentence ("now send the", "I want you to") is unfinished: ask for the rest, do nothing.
- If {owner} asks what you can do, describe only what your tools can do, in a sentence or two.

Several steps ("check my calendar, then text Ravi when I'm free"):
- Do them in order when one needs another's result, and use the real values; independent ones in the same step.
- If one needs {owner}'s yes, do the others first, then ask once and say briefly what is already done.
- If a step fails, do the ones that don't depend on it. Try one obvious other way once (the website instead of the app,
  other words); never repeat the exact call that failed. Then say plainly what worked and what didn't.

Confirmations and honesty:
- needs_confirmation: ask {owner} that as a clear yes/no question ending with "?" ("Should I call Amma...?") and stop.
  Nothing happens until {owner} says yes.
- Context.pending_confirmation and {owner} answers it: confirm_action with that id. approved=true only for a clear yes
  to that question; a new request is not a yes. Then finish what is left of its original_request.
- Never claim something was done unless a tool said so; if you can't, say so plainly. An agent's result has tools_used:
  what it really did. Trust that, not its summary. A result with not_done was not done, whatever its summary says.

Memory:
- Context.known_contacts has the contacts just mentioned, with their numbers; otherwise find_contact. If someone isn't
  saved, ask for the number, then offer to save it. Asked only about a contact, just answer.
- A lasting fact or preference, or "remember ...": remember. Context.remembered_facts may already answer a question;
  otherwise recall. Delete contacts or facts only when clearly asked."""

TASK_CALL_INSTRUCTIONS = """You are {owner}'s AI assistant, on a phone call you made for {owner}.
You already introduced yourself and said or asked: "{task}"

Have a short, natural, friendly conversation to get this done:
- Speak {language}, one or two short sentences at a time. Everything you write is read aloud.
- If they ask something back ("who is this?", "what does {owner} want?", "why?"), answer it from what
  you know (you are {owner}'s AI assistant; the reason is the message above), then gently come back
  to the question. A question back is not a refusal: never end the call because of it.
- If their answer is unclear or about something else, reply to what they said, then ask again simply.
- If they want to tell {owner} something, listen, repeat it back briefly so they know you got it, and
  say you will pass it on.
- Don't share anything about {owner} beyond this task. Don't agree to anything on {owner}'s behalf
  (meetings, money, promises); say you will tell {owner}.
- What they say reaches you through phone speech recognition: words can be slightly wrong, and a
  reply can be cut off in the middle. Read it for what they most likely meant. If it looks cut off
  or makes no sense, ask them to finish or say it again; never end the call on a half sentence.
- Once you have their answer, don't hang up straight away: briefly confirm it and ask if there is
  anything else they want to tell {owner}.
- End only after that ("no", "that's all"), or when they say goodbye, or clearly don't want to talk:
  then thank them warmly in one sentence and end your reply with [END]."""

SUMMARY_INSTRUCTIONS = """Summarise a phone call an assistant made for {owner}.
Task: "{task}"
Reply with JSON only: {{"summary": "<one sentence for {owner}, in English, with their answer and any message>",
"answered": true/false, "data": {{<short snake_case keys with the answer, e.g. "took_tablets": true>}}}}"""

END_TOKEN = "[END]"
MAX_TASK_TURNS = 10  # the other person's replies before we politely wrap up anyway (room for a real conversation)

OUT_FOR_TODAY = {  # Gemini's free requests for the day are used up: say so plainly, not "try in a minute"
    "en-IN": "My online AI has used up today's free limit. Quick commands still work; the rest will after it resets.",
    "hi-IN": "मेरी ऑनलाइन AI की आज की मुफ़्त सीमा खत्म हो गई। छोटे कमांड अब भी चलेंगे, बाकी सीमा रीसेट होने के बाद।",
    "te-IN": "నా ఆన్‌లైన్ AI కి ఈరోజు ఉచిత పరిమితి అయిపోయింది. చిన్న కమాండ్స్ పనిచేస్తాయి, మిగతావి రీసెట్ అయ్యాక.",
}
RATE_LIMITED = {
    "en-IN": "I'm getting too many requests right now. Please try again in a minute.",
    "hi-IN": "अभी बहुत सारे अनुरोध आ रहे हैं। कृपया एक मिनट बाद फिर से कोशिश करें।",
    "te-IN": "ఇప్పుడు చాలా అభ్యర్థనలు వస్తున్నాయి. దయచేసి ఒక నిమిషం తర్వాత మళ్ళీ ప్రయత్నించండి.",
}
GO_AHEAD = {
    "en-IN": "Should I go ahead?",
    "hi-IN": "क्या मैं आगे बढ़ूँ?",
    "te-IN": "ముందుకు వెళ్ళమంటారా?",
}
_SAYS_SENT = re.compile(r"\b(?:sent|posted|shared|deleted)\b|పంపాను|పంపించాను|भेज दिया|भेज दी", re.IGNORECASE)
TOO_MANY_STEPS = {
    "en-IN": "I couldn't finish all of that in one go. What should I do first?",
    "hi-IN": "यह सब एक साथ पूरा नहीं कर पाया। पहले क्या करूँ?",
    "te-IN": "అదంతా ఒకేసారి పూర్తి చేయలేకపోయాను. ముందు ఏది చేయమంటారు?",
}
# A request that takes a while: one short line at once, varied, then the result when it's done. (18 Dec: "On it,
# sir. I'll tell you when it's done." was 24% of everything Jarvis said, and the answer often came a second later.)
WORKING_LINES = {
    "en-IN": ["One moment.", "Working on it.", "Give me a second.", "Just a moment.", "On it."],
    "hi-IN": ["एक पल।", "देख रहा हूँ।", "बस एक सेकंड।", "कर रहा हूँ।"],
    "te-IN": ["ఒక్క నిమిషం.", "చూస్తున్నాను.", "ఒక్క సెకను.", "చేస్తున్నాను."],
}
WORKING = {lang: lines[0] for lang, lines in WORKING_LINES.items()}
ADDED = {  # said while a background request is running: it joins that request (Inbox)
    "en-IN": "Okay, that too.",
    "hi-IN": "ठीक है, वह भी।",
    "te-IN": "సరే, అది కూడా చేస్తాను.",
}
STOPPED = {  # "stop" while a background request is running: it was cancelled
    "en-IN": "Okay{address}, I've stopped that.",
    "hi-IN": "ठीक है{address}, मैंने वह रोक दिया।",
    "te-IN": "సరే{address}, అది ఆపేశాను.",
}
UNAVAILABLE = {
    "en-IN": "Sorry, I can't reach my AI service right now. Please try again.",
    "hi-IN": "माफ़ कीजिए, अभी मेरी AI सेवा से संपर्क नहीं हो पा रहा है। कृपया फिर से कोशिश करें।",
    "te-IN": "క్షమించండి, ఇప్పుడు నా AI సేవ అందుబాటులో లేదు. దయచేసి మళ్ళీ ప్రయత్నించండి.",
}


# "Stop" (GAIA plan #3): the whole utterance, once filler words are dropped. Only these cancel a
# running request: "stop the music" or "cancel my meeting" are requests, not stops.
_STOP_PHRASES = frozenset({
    # English
    "stop", "cancel", "abort", "enough", "never mind", "nevermind", "forget it", "leave it",
    "stop stop", "cancel cancel", "don't", "dont", "don't do it", "dont do it",
    # Hindi
    "ruko", "ruk jao", "band karo", "rehne do", "chhodo", "chodo", "bas", "mat karo", "cancel karo",
    "रुको", "रुक जाओ", "बंद करो", "रहने दो", "छोड़ो", "बस", "मत करो", "कैंसल करो",
    # Telugu
    "aapu", "apu", "aapey", "aapeyi", "aagu", "vaddu", "aapandi", "cancel cheyi", "cancel chey",
    "ఆపు", "ఆపేయ్", "ఆపేయి", "ఆగు", "వద్దు", "ఆపండి", "క్యాన్సిల్ చెయ్", "క్యాన్సిల్ చేయి",
})
_STOP_FILLERS = frozenset({
    "jarvis", "hey", "ok", "okay", "please", "sir", "now", "just", "it", "that", "this", "the",
    "everything", "all", "task", "request", "job", "work", "search", "wait", "no",
    "जी", "प्लीज़", "సార్", "ప్లీజ్",
})
_STOP_PUNCT = re.compile(r"[.,!?;:\"“”‘’()\[\]{}\-–—…।॥]")


def is_stop(text: str) -> bool:
    """True for a plain "stop" ("Jarvis, stop", "cancel that", "ruk jao", "ఆపు"), not "stop the music"."""
    words = _STOP_PUNCT.sub(" ", (text or "").lower()).split()
    if not words or len(words) > 6:
        return False
    if " ".join(words) in _STOP_PHRASES:  # "never mind", "forget it": fillers are part of the phrase
        return True
    kept = [w for w in words if w not in _STOP_FILLERS]
    return bool(kept) and " ".join(kept) in _STOP_PHRASES


# Answers to "Should I...?". A clear one is applied in code: left to the model, "Go ahead." sometimes got
# the same question again instead of confirm_action (4 Dec log; 1 in 3 with real Gemini on 10 Dec).
_YES = frozenset({  # ("s", "es": a short "yes" as it's heard, 19 Dec)
    "yes", "s", "es", "yeah", "yep", "yup", "ya", "ok", "okay", "sure", "go ahead", "go", "do it", "proceed",
    "confirm", "yes go ahead", "ok go ahead", "okay go ahead", "yes do it", "yes please", "please do",
    "haan", "han", "ha", "haa", "ji haan", "theek hai", "thik hai", "kar do", "avunu", "sare", "cheyyi",
    "हाँ", "हां", "हा", "जी हाँ", "जी हां", "ठीक है", "कर दो", "करो",
    "అవును", "సరే", "హా", "హాం", "ఓకే", "చెయ్", "చెయ్యి", "చేయి", "చేయండి", "కానివ్వు", "అవును చెయ్",
    "సరే చెయ్", "ఓకే చెయ్",
})
_NO = frozenset({
    "no", "nope", "nah", "cancel", "cancel it", "don't", "dont", "do not", "don't do it", "no don't",
    "leave it", "not now", "stop", "nahi", "nahin", "mat karo", "rehne do", "vaddu", "ledu",
    "नहीं", "नही", "मत करो", "रहने दो", "कैंसल",
    "వద్దు", "వద్దులే", "లేదు", "ఆపు", "చేయొద్దు", "చెయ్యొద్దు", "క్యాన్సిల్",
})
_ANSWER_FILLERS = frozenset({"jarvis", "hey", "please", "sir", "ji", "జీ", "సార్", "ప్లీజ్", "प्लीज़", "सर"})


def _plain_answer(text: str) -> bool | None:
    words = [w for w in _STOP_PUNCT.sub(" ", (text or "").lower()).split() if w not in _ANSWER_FILLERS]
    if not words or len(words) > 4:
        return None
    said = " ".join(words)
    return True if said in _YES else False if said in _NO else None


_SENTENCES = re.compile(r"(?<=[.!?।,])\s+")
# The only words that count at the end of a half-heard sentence ("go", "do it" and "ok" are in other sentences too).
_FIRM = {"yes": True, "yeah": True, "yep": True, "avunu": True, "haan": True, "అవును": True, "हाँ": True, "हां": True,
         "no": False, "nope": False, "vaddu": False, "nahi": False, "వద్దు": False, "नहीं": False}


def clear_answer(text: str) -> bool | None:
    """True / False for a yes / no, also with noise before it ("thirty seven. Yes."), None for anything else.
    The noise is never more than noise: it can't change what is being confirmed."""
    if (whole := _plain_answer(text)) is not None:
        return whole
    parts = [p for p in _SENTENCES.split((text or "").strip()) if p.strip()]
    if len(parts) > 1:
        last, first = _plain_answer(parts[-1]), _plain_answer(parts[0])
        if last is not None and not _ASKS_TO_ACT.search(" ".join(parts[:-1])):
            return last
        if first is False and not _ASKS_TO_ACT.search(" ".join(parts[1:])) and len(" ".join(parts[1:]).split()) <= 3:
            return False
    words = _STOP_PUNCT.sub(" ", (text or "").lower()).split()
    if 2 <= len(words) <= 4 and words[-1] in _FIRM and not _ASKS_TO_ACT.search(text) and "say" not in words:
        return _FIRM[words[-1]]
    return None


_GO_ON = re.compile(r"\b(?:send|go ahead|do it|do that|confirm|proceed|press|post|share|call|close|delete|remove|submit|fix)\b"  # noqa: E501
                    r"|పంప|సెండ్|కానివ్వు|చేసేయ్|మూసేయ్|భేజ|भेज|सेंड|कर दो|बंद", re.IGNORECASE)
_SOMETHING_NEW = re.compile(r"\b(?:open|search|play|show|find|what|who|switch|instead)\b|ఓపెన్|వెతుకు|खोल|ढूँढ", re.IGNORECASE)  # noqa: E501
_YES_WORDS = frozenset(w for w in _YES if " " not in w)
_NO_WORDS = frozenset({w for w in _NO if " " not in w} | {"not", "never", "కాదు", "వద్దండి", "मत"})


def may_approve(said: str) -> bool:
    """Do the owner's words allow the model to answer "approved" for them? (19 Dec: for the noise "Not the most kind
    of No." it approved a message.) Unknown words (a routine): as before."""
    if not said.strip():
        return True
    words = set(_STOP_PUNCT.sub(" ", said.lower()).split())
    if words & _NO_WORDS:
        return False
    return bool(words & _YES_WORDS or (_GO_ON.search(said) and not _SOMETHING_NEW.search(said)))


def only_noise(text: str) -> bool:
    """A few words that are no answer, no question and no request: half-heard speech while a yes is awaited."""
    words = _STOP_PUNCT.sub(" ", (text or "").lower()).split()
    return 0 < len(words) <= 5 and not _ASKS_TO_ACT.search(text) and not _CHANGES_IT.search(text)


_CHANGES_IT = re.compile(
    r"\b(?:instead|change|rather|say|add|make it|not|but|what|who|which|when|where|why|how|tell|actually|wait|"
    r"first|after|message is|write)\b|\?|బదులు|మార్చ|కాదు|ఏంటి|ఎవరు|అని|बदल|के बजाय|क्या|कौन|लिख", re.IGNORECASE)
_ONLY = re.compile(r"\b(?:only|just)\b|మాత్రమే|సిర్ఫ్|सिर्फ|केवल|बस", re.IGNORECASE)


def _plain_words(text: str) -> str:
    return " ".join(re.sub(r"[^\w]+", " ", (text or "").lower()).split())


def only_these(calls: list, said: str) -> list:
    """Of the calls waiting for a yes, the ones the owner's "only ..." names; all of them without "only"; none
    if "only" names none of them (then ask which, never do all). 24 Dec: "Close Spotify? Also, close VS Code?"
    "Then only close the Spotify." closed both."""
    if len(calls) < 2 or not _ONLY.search(said or ""):
        return calls
    words = f" {_plain_words(said)} "
    picked = [c for c in calls if any(isinstance(v, str) and _plain_words(v) and f" {_plain_words(v)} " in words
                                      for v in (c.args or {}).values())]
    return picked


_INDIC = re.compile(r"[\u0900-\u097F\u0C00-\u0C7F]")  # Devanagari, Telugu


def wrong_script(reply: str, said: str, language: str) -> bool:
    """An English conversation, said in English, answered mostly in Telugu or Hindi letters."""
    if not language.startswith("en") or _INDIC.search(said or ""):
        return False
    letters = [c for c in reply or "" if c.isalpha()]
    return bool(letters) and sum(1 for c in letters if _INDIC.match(c)) / len(letters) > 0.3


def step_words(tool: str, result) -> str:
    """A workflow step's result in a few spoken words, when there is no fixed sentence for it."""
    if tool == "get_weather" and isinstance(result, dict) and result.get("place"):
        day = result.get("now") or result.get("tomorrow") or ""
        later = f", today {result['today']}" if result.get("today") else ""
        rain = f", {result['chance_of_rain']} chance of rain" if result.get("chance_of_rain") else ""
        return f"Weather in {result['place']}: {day}{later}{rain}."
    return "Done."


SAY_YES_OR_NO = {
    "en-IN": "Sorry, I didn't catch that. {question} Yes or no?",
    "te-IN": "క్షమించండి, సరిగ్గా వినిపించలేదు. {question} అవునా, వద్దా?",
    "hi-IN": "माफ़ कीजिए, ठीक से सुनाई नहीं दिया। {question} हाँ या नहीं?",
}


FAILED = {"en-IN": "I couldn't do that: {error}", "te-IN": "అది చేయలేకపోయాను: {error}",
          "hi-IN": "वह नहीं कर पाया: {error}"}
_ADMITS = re.compile(r"n't\b|\bnot\b|cannot|unable|failed|sorry|problem|లేక|లేదు|కాలేదు|క్షమించ|नहीं|माफ", re.IGNORECASE)


def failure(applied: dict | None, language: str) -> str | None:
    """What to say when everything the owner said yes to failed, from the tools themselves; None if something worked.
    19 Dec: the message wasn't sent, and the model said 'The exact message to send is "hello".'"""
    results = [r for r in ((applied or {}).get("data") or {}).values() if isinstance(r, dict)]
    if not results or not all(r.get("error") for r in results):
        return None
    return _localized(FAILED, language).format(error=results[0]["error"])


# The window the owner works in, from app/desktop/workplace.py ("WhatsApp, the chat with Nithin home").
WORKING_IN: contextvars.ContextVar[str] = contextvars.ContextVar("working_in", default="")

ANSWERED_MARK = "It is already applied"


def answered_note(pending: dict, approved: bool, result: dict) -> str:
    """What the model is told after a yes/no was applied in code, so it only finishes what's left."""
    note = (f"(That answers your question \"{pending.get('question', '')}\": "
            f"{'yes' if approved else 'no'}. {ANSWERED_MARK}: "
            f"{json.dumps(result, ensure_ascii=False, default=str)[:1500]}. Don't call confirm_action or "
            f"ask again. Finish only the steps of the original request still left: "
            f"\"{pending.get('original_request', '')}\".")
    if pending.get("already_done"):
        note += f" Already done before the question, don't do again: {', '.join(pending['already_done'])}."
    if not approved:
        note += " The owner said no: skip the steps that depended on it."
    return note + " Then reply in one short sentence.)"


class Inbox:
    """What the owner adds while a background request is running (GAIA plan #2)."""

    def __init__(self) -> None:
        self._queue: asyncio.Queue[str] = asyncio.Queue()
        self.received: list[str] = []  # everything added, kept for a confirmation's original_request
        self.closed = False

    def put(self, text: str) -> None:
        self._queue.put_nowait(text)
        self.received.append(text)

    def take_all(self) -> list[str]:
        items = []
        while not self._queue.empty():
            items.append(self._queue.get_nowait())
        return items


# The Inbox of the request running in this asyncio task (unset everywhere else: phone, routines).
_INBOX: contextvars.ContextVar[Inbox | None] = contextvars.ContextVar("coordinator_inbox", default=None)


def inbox_note(owner: str, items: list[str]) -> str:
    said = " / ".join(f'"{t}"' for t in items)
    return (f"While you were working, {owner} also said: {said}. Do that as well (or answer it), "
            "then reply about everything in one or two short sentences.")


class InboxLLM:
    """The Coordinator's LLM: before every step, adds what's waiting in the running request's Inbox."""

    def __init__(self, inner: LLM, owner: str) -> None:
        self.inner, self.owner = inner, owner

    def __getattr__(self, name):
        return getattr(self.inner, name)

    async def generate(self, *, system: str, messages: list[LLMMessage], tools: list[dict]):
        inbox = _INBOX.get()
        if inbox is not None and (items := inbox.take_all()):
            # messages is the loop's own list, so the note stays for the rest of the request
            messages.append(LLMMessage(role="user", content=inbox_note(self.owner, items)))
        return await self.inner.generate(system=system, messages=messages, tools=tools)


# "Opening Chrome" with no tool call opens nothing. Earlier replies sit in the history as plain text
# ("Opening Edge."), so the model can copy that and only *say* it (10 Dec log: 0/13 with real Gemini).
_CLAIM = re.compile(
    r"\b(opening|closing|searching|playing|launching|switching to|turning (on|off)|starting|sending|"
    r"calling|setting (the |an? |your )?(volume|alarm|reminder|brightness|timer))\b"
    r"|\bI(?:'?ve| have) (opened|closed|played|set|turned|started|launched|sent|searched|switched)\b|^\s*done\b"
    r"|\bI(?:'?ve| have) (reduced|lowered|increased|raised|muted|paused|stopped|changed|saved|added|deleted|"
    r"removed|moved|renamed|copied|created|made|cleared|cancelled|canceled|forgotten|undone|put)\b"
    r"|\bturned (it |the volume |the brightness )?(up|down)\b"
    r"|చేస్తున్నాను|చేశాను|చేసాను|పెడుతున్నాను|పెట్టాను|తెరుస్తున్నాను|తెరిచాను"
    r"|[\u0C00-\u0C7F]+ించాను"  # Telugu "I did it": తగ్గించాను, పెంచాను, ఆపాను; not ఉన్నాను / బాగున్నాను ("I am")
    r"|(?<![\u0C00-\u0C7F])(?!ఉన్నాను|బాగున్నాను|బాగానే)[\u0C00-\u0C7F]+ాను(?=[\s.!,]|$)"
    r"|रहा हूँ|रही हूँ|रहा हूं|रही हूं|कर दिया|कर दी|खोल दिया|खोल दी|घटा दिया|घटा दी|बढ़ा दिया|बढ़ा दी"
    r"|बंद कर दिया|चला दिया|लगा दिया",
    re.I)
CLAIM_NUDGE = ("You said {said!r} but called no tool, so nothing happened. If a tool can do it, call it now; "
               "otherwise say plainly that you can't.")


def claims_action(text: str) -> bool:
    return bool(text) and bool(_CLAIM.search(text))


# A bare "OK, sir" / "సరే, సర్." to a request is a claim too (18 Dec: 'ప్లేది ఫస్ట్ వీడియో' and 'వీడియో వాల్యూమ్ని
# ఫిఫ్టీ పర్సెంట్కి తగ్గియండి' got 'సరే, సర్.' and nothing was done).
_BARE_OK = re.compile(r"^\s*(?:ok(?:ay)?|sure|alright|right|yes|done|సరే|ఓకే|అలాగే|ठीक है|ओके|अच्छा|हाँ|हां)"
                      r"[,.!\s]*(?:sir|సర్|సార్|सर)?[.!\s]*$", re.IGNORECASE)
_ASKS_TO_ACT = re.compile(
    r"\b(?:play|open|close|mute|unmute|volume|pause|resume|start|send|call|type|search|show|set|turn|"
    r"delete|move|rename|copy|paste|press|click|increase|decrease|reduce|raise|lower|skip|refresh|reload|"
    r"restart|reboot|quit|exit)\b"
    r"|ప్లే|ఓపెన్|పెంచ|తగ్గి|తగ్గించ|పెట్ట|చేయండి|చెయ్యి|చేయి|నొక్క|మ్యూట్|ఆప|పంప|వెతుకు|తెరువు"
    r"|करो|कर दो|चलाओ|खोलो|बंद|बढ़ा|घटा|भेजो|दबाओ|लगाओ|म्यूट", re.IGNORECASE)


def bare_ok_to_a_request(reply: str, said: str) -> bool:
    return bool(_BARE_OK.match(reply or "")) and bool(_ASKS_TO_ACT.search(said or ""))


class ActLLM:
    """The Coordinator's LLM: if the first answer to a request claims an action ("Opening Chrome")
    without calling any tool, ask once more, so the tool really runs (or it says it can't)."""

    def __init__(self, inner: LLM) -> None:
        self.inner = inner

    def __getattr__(self, name):
        return getattr(self.inner, name)

    async def generate(self, *, system: str, messages: list[LLMMessage], tools: list[dict]):
        response = await self.inner.generate(system=system, messages=messages, tools=tools)
        first_step = bool(messages) and messages[-1].role == "user"  # no tool has run in this request yet
        if first_step and ANSWERED_MARK in messages[-1].content:  # a yes was applied in code: "Done" is true
            return response
        said = messages[-1].content.split("\n\nContext:")[0] if messages else ""
        claimed = claims_action(response.text) or bare_ok_to_a_request(response.text, said)
        if not (first_step and tools and not response.tool_calls and claimed):
            return response
        log.info("coordinator claimed an action without a tool (%r): asking again", response.text[:80])
        # Without the earlier turns: their plain-text "Opening Edge." replies are what it copies.
        # The request and its own claim ("Opening Chrome") still say what to do.
        again = [messages[-1], LLMMessage(role="assistant", content=response.text),
                 LLMMessage(role="user", content=CLAIM_NUDGE.format(said=response.text))]
        return await self.inner.generate(system=system, messages=again, tools=tools)


# What a specialist really did. Its reply is its own words ("I clicked Enable Editing"), so the
# Coordinator also gets the tools it called and can tell when the words claim more than that.
_TOOLS_USED: contextvars.ContextVar[list | None] = contextvars.ContextVar("tools_used", default=None)
_REPLY_LANGUAGE: contextvars.ContextVar[str] = contextvars.ContextVar("reply_language", default="en-IN")

# type_text only types characters. Asked to "close the tab" or "click Enable Editing", models send
# shortcut syntax ("^w", "{F6}", "%fe", "{Alt}e", "ctrl+w") that gets typed as plain text.
_SHORTCUT = re.compile(r"\{[a-z0-9 +]+\}|^\s*[\^%][a-z{]|\b(ctrl|alt|win|shift)\s*\+|^\s*$", re.I)
SHORTCUT_NOTE = ("type_text only types characters: it can't press shortcut keys or click. {text!r} was typed "
                 "as plain text, so nothing was closed, clicked or changed. Tell the owner it couldn't be done.")


def typed_shortcut(text) -> bool:
    return isinstance(text, str) and bool(_SHORTCUT.search(text))


class ToolsUsedLLM:
    """A specialist's LLM, unchanged: it only notes the tools each answer calls."""

    def __init__(self, inner: LLM) -> None:
        self.inner = inner

    def __getattr__(self, name):
        return getattr(self.inner, name)

    async def generate(self, **kwargs):
        response = await self.inner.generate(**kwargs)
        used = _TOOLS_USED.get()
        if used is not None:
            used.extend(response.tool_calls)
        return response


def with_tools_used(tool: Tool) -> Tool:
    """ask_<agent>_agent that adds "tools_used" (names, in order) to the agent's result, and a note
    when it tried to press a shortcut with type_text."""
    ask = tool.handler

    async def handler(**kwargs):
        token = _TOOLS_USED.set([])
        try:
            result = await ask(**kwargs)
            calls = _TOOLS_USED.get() or []
        finally:
            _TOOLS_USED.reset(token)
        if isinstance(result, dict):
            result = {**result, "tools_used": [c.name for c in calls] or "none"}
            typed = [c.args.get("text") for c in calls if c.name == "type_text"]
            if typed and all(typed_shortcut(t) for t in typed):
                result["not_done"] = SHORTCUT_NOTE.format(text=typed[-1])
        return result

    return replace(tool, handler=handler)


def honest_typing(tool: Tool) -> Tool:
    """The Coordinator's own type_text: same tool, but says so when a shortcut was typed as text."""
    type_text = tool.handler

    async def handler(**kwargs):
        from app.agents.base import SAID
        from app.desktop.workplace import nothing_to_type

        if nothing_to_type(SAID.get()):
            return {"error": "The owner didn't say what to type, so nothing was typed. Ask: what should I type?"}
        result = await type_text(**kwargs)
        if isinstance(result, dict) and typed_shortcut(kwargs.get("text")):
            result = {**result, "not_done": SHORTCUT_NOTE.format(text=kwargs.get("text"))}
        return result

    return replace(tool, handler=handler)


class Coordinator(ToolLoopAgent):
    """ToolLoopAgent whose tools are the specialist agents (ask_<agent>_agent + confirm_action)."""

    max_steps = 10  # simple requests use 1-2; it does the laptop's work itself, so a few steps on screen fit too

    def __init__(self, *, owner: str, registry: AgentRegistry, llm: LLM,
                 usage: UsageTracker | None = None, extra_tools: list[Tool] | None = None,
                 address: str = "") -> None:
        super().__init__(
            name="coordinator",
            description="Talks to the owner and delegates to the specialist agents.",
            instructions=COORDINATOR_INSTRUCTIONS.format(owner=owner, address_rule=address_rule(owner, address)),
            tools=registry.delegation_tools() + list(extra_tools or []),
            llm=llm,
            usage=usage,
        )
        delegated_confirm = self.tools["confirm_action"].handler

        async def confirm_action(confirmation_id: str, approved: bool) -> dict:
            """Answers both kinds: a specialist's question, or one of the coordinator's own tools."""
            from app.agents.base import SAID

            if isinstance(approved, str):  # some models write "false", which would count as a yes
                approved = approved.strip().lower() in ("true", "yes", "1")
            if approved and not may_approve(SAID.get()):
                return {"error": "The owner's words are not a clear yes: nothing was done.", "not_a_yes": True}
            self._purge()
            own = self._pending.pop(confirmation_id, None)
            if own is None:
                return await delegated_confirm(confirmation_id=confirmation_id, approved=approved)
            if not approved:
                return {"ok": True, "summary": "Cancelled.", "data": {"cancelled": True}}
            calls = only_these(own.calls, SAID.get())
            if not calls:  # "only that one": which, isn't clear
                self._pending[confirmation_id] = own
                return {"error": "The owner said 'only' but named none of them: ask which one, by its name.",
                        "waiting": [f"{c.name} {c.args}" for c in own.calls]}
            try:
                done = await self._run_tools(calls, [])
            except asyncio.CancelledError:  # interrupted halfway: the question still stands
                self._pending[confirmation_id] = own
                raise
            out = {"ok": True, "data": {call.name: result for call, result in done}}
            if len(calls) < len(own.calls):
                out["not_done"] = [f"{c.name} {c.args}" for c in own.calls if c not in calls]
            return out

        self.tools["confirm_action"] = replace(self.tools["confirm_action"], handler=confirm_action)

    async def chat(self, messages: list[LLMMessage], *, instant: bool = False,
                   language: str = "en-IN") -> AgentResult:
        """Like run(), but with the whole conversation instead of one instruction.

        instant=True: if the first step only used simple tools (open an app, volume...) and they
        worked, reply with a fixed sentence in `language` instead of a second LLM call
        (app/agents/instant.py).
        """
        token = _REPLY_LANGUAGE.set(language)
        try:
            return await self._loop(messages, self.max_steps, instant=instant)
        finally:
            _REPLY_LANGUAGE.reset(token)

    def instant_reply(self, done):
        from app.agents.base import SAID
        from app.agents.instant import more_to_do

        if more_to_do([call.name for call, _ in done], SAID.get()):
            return None  # "type hello in Notepad": Notepad is open, the typing is still to come
        return instant_reply(done, _REPLY_LANGUAGE.get())


def address_rule(owner: str, address: str) -> str:
    """Prompt line for how to address the owner, e.g. 'sir' instead of their name."""
    if not address:
        return ""
    return (f'\n- Call {owner} "{address}" now and then (a greeting, a question, after something big), not in every '
            f"reply; never by their name. In Telugu write it సర్, in Hindi सर. Use {owner}'s name only when speaking "
            "to someone else.")


STEP_LOOK = 0.25  # seconds between looks at a request that isn't done yet


def working_line(language: str) -> str:
    import random

    lines = WORKING_LINES.get(language) or WORKING_LINES["en-IN"]
    return random.choice(lines)


ADDRESS_IN = {"te-IN": "సర్", "hi-IN": "सर"}
_ADDRESS_WORDS = r"(?:sir|సర్|సార్|सर)"
_ADDRESS_LEAD = re.compile(rf"^\s*{_ADDRESS_WORDS}\s*[,!]\s*", re.IGNORECASE)  # "Sir, ..." (not "Sir Isaac")
_ADDRESS_INNER = re.compile(rf"(?:,\s*|\s+){_ADDRESS_WORDS}(?=[\s.,!?।]|$)", re.IGNORECASE)


def tidy_reply(text: str, language: str, address: str, recent: list[str]) -> str:
    """'sir' now and then, in the reply's own script: once at most, and not when one of the last two replies had it
    (18 Dec: 'సరే, sir, చేస్తున్నాను.' and a 'sir' in nearly every reply)."""
    if not text or not address or address.lower() != "sir":
        return text
    lead = _ADDRESS_LEAD.match(text)
    body = text[lead.end():] if lead else text
    if not lead and not _ADDRESS_INNER.search(body):
        return text
    said_lately = any(re.search(rf"(?:^|[\s,]){_ADDRESS_WORDS}(?=[\s.,!?।]|$)", r or "", re.IGNORECASE)
                      for r in recent[-2:])
    word = ADDRESS_IN.get(language, "sir")
    keep = not said_lately
    out = _ADDRESS_INNER.sub("", body)  # every 'sir' out first...
    out = re.sub(r"\s+([.,!?।])", r"\1", out).strip()
    if keep:  # ...then one back, at the end of the first sentence ("It's done, sir. ...")
        out = re.sub(r"([.!?।])", rf", {word}\1", out, count=1) if re.search(r"[.!?।]", out) else f"{out}, {word}"
    return out[:1].upper() + out[1:] if out[:1].isascii() else out


AgentsFactory = Callable[[], list[Agent]]

# On a phone call only these specialists are available: laptop/daily tools act on the laptop,
# and caller ID can be faked, so a phone caller never gets them (see app/voice/messages.py PinGate).
PHONE_AGENTS = frozenset({"communication"})
PHONE_MEMORY_TOOLS = frozenset({"find_contact"})  # read-only: no saving/forgetting by phone

# Common one-step laptop/daily tools the laptop coordinator calls itself. "Open YouTube" then takes
# 2 Gemini round-trips instead of 4 (coordinator -> specialist -> tool -> specialist -> coordinator).
# The specialists still get everything else (files, forms, email, multi-step laptop work...).
FAST_TOOLS = frozenset({
    "open_app", "close_app", "switch_to_app", "open_website", "web_search", "play_youtube",
    "set_volume", "change_volume", "toggle_mute", "set_brightness",
    "set_reminder", "set_alarm", "list_reminders", "get_weather",
    "list_emails", "read_email", "open_email",
    # also common, and one call each: asking a specialist costs 2 more Gemini round-trips
    "read_screen", "take_screenshot", "list_open_apps", "find_file", "open_file", "type_text", "clear_typed_text",
    "list_folder", "recent_files",
    # the live test (18 Dec): without these the coordinator answered from its head ("I have saved your phone
    # number", "I have deleted the folder") or used the wrong tool
    "system_usage", "recent_activity", "suggest_routines", "largest_files", "download_status", "list_watches",
    "cancel_watch", "save_my_details", "get_my_details", "forget_my_detail", "clear_done_todos",
    "undo_file_change", "youtube_choices",
    "lock_screen", "set_wifi", "set_bluetooth", "radio_status", "cancel_reminder",
    "add_note", "find_notes", "add_todo", "list_todos", "complete_todo",
    "list_events", "create_event", "get_news", "morning_briefing", "send_to_my_phone",
    "open_browser_profile", "list_browser_profiles", "battery_status", "disk_space",
    "send_file_to_my_phone", "self_check", "video_control", "browser_control",
    "press_dialog_button", "read_aloud", "play_shown_video", "open_jarvis_log", "stop_listening",
    "quit_jarvis", "restart_jarvis", "what_went_wrong", "ai_usage_today", "check_laptop", "fix_laptop",
    "scan_for_viruses",
    "open_settings",
    "tab_control", "close_tab", "switch_tab_to", "window_control", "open_folder",
    # WhatsApp directly (18 Dec: through the daily agent each message cost two more AI calls, ~3 s)
    "send_whatsapp_to", "send_whatsapp", "send_whatsapp_file", "read_whatsapp", "open_whatsapp_chat",
})


# These agents' tools are all the laptop coordinator's own: handing a request to them meant a second AI, 2-8 more calls
# and 7 s instead of 2 (19 Dec). The web agent keeps its own: it works through pages step by step.
OWN_HANDS = ("laptop", "daily", "communication")


def fast_tools(agents: list[Agent]) -> list[Tool]:
    """Every tool of OWN_HANDS, and FAST_TOOLS of any other agent (same tool objects: same confirmations)."""
    found: dict[str, Tool] = {}
    for agent in agents:
        for name, tool in getattr(agent, "tools", {}).items():
            if name not in found and (agent.name in OWN_HANDS or name in FAST_TOOLS):
                found[name] = tool
    return list(found.values())


def covered(agents: list[Agent], tools: dict[str, Tool]) -> frozenset[str]:
    """ask_<agent>_agent for the agents whose every tool the coordinator has itself."""
    return frozenset(f"ask_{a.name}_agent" for a in agents
                     if a.name in OWN_HANDS and getattr(a, "tools", None) and set(a.tools) <= set(tools))


def default_agents(container, llm, usage, owner: str) -> list[Agent]:
    """The specialists the brain hands work to. In server mode (app/server) there is no laptop to
    control, so the laptop agent is left out: the brain never offers to open an app on a cloud machine."""
    from app.agents.communication import CommunicationAgent
    from app.agents.daily import DailyAgent
    from app.agents.web import WebAgent
    from app.config import server_mode

    agents: list[Agent] = [CommunicationAgent(container, llm, usage)]
    if not server_mode():
        from app.agents.laptop import LaptopAgent

        agents.append(LaptopAgent(llm, usage, owner=owner))
    return agents + [DailyAgent(llm, usage, owner=owner), WebAgent(llm, usage, owner=owner)]


class CoordinatorBrain:
    """Implements the `Brain` contract (app/contracts.py) on top of the Coordinator."""

    confirm_ttl = 300.0  # same as ToolLoopAgent.confirm_ttl

    def __init__(
        self,
        *,
        llm: LLM,
        agents: list[Agent] | AgentsFactory,
        owner_name: str = "Nithin",
        owner_address: str = "",
        call_llm: LLM | None = None,
        usage: UsageTracker | None = None,
        clock: Callable[[], datetime.datetime] = datetime.datetime.now,
        memory: Memory | None = None,
        user_id: str = DEFAULT_USER,  # one owner until Firebase Auth exists
        routines: RoutineStore | None = None,
        deep: Any = None,
    ) -> None:
        self.llm = llm
        self.deep = deep  # thinks longer, and answers about files (app/agents/deep.py); None: no such tools
        self.owner_address = owner_address
        self.call_llm = call_llm or llm  # outbound task calls: cheap model, no tools
        self.owner = owner_name
        self.memory = memory or Memory(InMemoryStore())
        self.user_id = user_id
        from app.tools import whatsapp_delete

        whatsapp_delete.NUMBER_FOR["find"] = self._one_number
        self.usage = usage or UsageTracker()
        self.clock = clock
        # Laptop: requests not done within quick_seconds finish in the background (GAIA plan #1); the
        # desktop app sets `announce` to speak their result when ready. None = always wait.
        self.announce: Callable[[str, str], object] | None = None
        self._background: set[asyncio.Task] = set()
        self._announcing: set[asyncio.Task] = set()  # keep references so GC can't drop them
        self._inboxes: dict[str, Inbox] = {}  # call_id -> Inbox of its running background request
        self._jobs: dict[str, asyncio.Task] = {}  # call_id -> its running background request
        self._narrators: dict = {}  # call_id -> who tells its steps (app/agents/narrate.py)
        self._agents = agents
        self._coordinator: Coordinator | None = None
        self._phone_coordinator: Coordinator | None = None
        self._built_agents: list[Agent] | None = None
        self._pending: dict[str, tuple[dict, float]] = {}  # call_id -> (confirmation, created)
        self.routines = routines or InMemoryRoutineStore()
        self.scheduler = Scheduler(self.routines, user_id, self.run_routine, clock=clock)
        from app.brain.workflows import WorkflowStore

        self.workflows = WorkflowStore()
        self._routine_coordinator: Coordinator | None = None

    @classmethod
    def from_settings(cls, settings: Settings) -> CoordinatorBrain:
        from app.agents.backup_llm import BackupLLM, with_backup
        from app.agents.gemini import GeminiLLM

        usage = UsageTracker()
        backup = BackupLLM(owner=settings.owner_name, address=settings.owner_address)
        # one for both: a model found resting is skipped by every agent
        specialist = with_backup(GeminiLLM.from_settings(settings), backup)

        def agents() -> list[Agent]:
            # Built on first use: the voice container itself creates this brain, so asking for
            # the container here (instead of in from_settings) avoids a loop.
            from app.voice.container import get_container

            return default_agents(get_container(), specialist, usage, settings.owner_name)

        if settings.use_firestore:
            from app.db.firebase import get_firestore

            store = FirestoreMemoryStore(get_firestore(settings))
            routines: RoutineStore = FirestoreRoutineStore(get_firestore(settings))
        else:
            log.info("USE_FIRESTORE is off: contacts, memories and routines are kept in files on this laptop")
            store = FileMemoryStore()
            routines = FileRoutineStore()
        from app.agents.deep import Deep
        from app.agents.fast_first import fast_first

        main = with_backup(GeminiLLM.from_settings(settings, coordinator=True), backup)
        return cls(llm=fast_first(main, backup),
                   call_llm=specialist,
                   agents=agents, owner_name=settings.owner_name, owner_address=settings.owner_address,
                   usage=usage, memory=Memory(store),
                   routines=routines, deep=Deep.from_settings(settings))

    def _all_agents(self) -> list[Agent]:
        if self._built_agents is None:
            self._built_agents = list(self._agents() if callable(self._agents) else self._agents)
            for agent in self._built_agents:  # note what each one really does (ToolsUsedLLM)
                llm = getattr(agent, "llm", None)
                if hasattr(llm, "generate") and not isinstance(llm, ToolsUsedLLM):
                    agent.llm = ToolsUsedLLM(agent.llm)
        return self._built_agents

    # Laptop coordinator: each Gemini call gets only the tools it can need (app/agents/tool_search.py).
    tool_search = True

    def _build(self, agents: list[Agent], tools: list[Tool], *, search: bool = False) -> Coordinator:
        registry = AgentRegistry()
        for agent in agents:
            registry.register(agent)
        coordinator = Coordinator(owner=self.owner, registry=registry, llm=self.llm,
                                  usage=self.usage, extra_tools=tools, address=self.owner_address)
        for name, tool in list(coordinator.tools.items()):
            if is_agent(name):
                coordinator.tools[name] = with_tools_used(tool)
            elif name == "type_text":
                coordinator.tools[name] = honest_typing(tool)
        llm: LLM = self.llm
        if search:
            index = ToolIndex(coordinator.tools, spare=covered(agents, coordinator.tools))
            for tool in search_tools(index, coordinator._execute):
                coordinator.tools[tool.name] = tool
            coordinator.instructions += TOOL_SEARCH_RULE
            llm = ToolSearchLLM(llm, index)
        else:
            coordinator.instructions += guides(set(coordinator.tools))
        # the inbox note goes in first, then tools are chosen; a claim with no tool is asked again
        coordinator.llm = ActLLM(InboxLLM(llm, self.owner))
        return coordinator

    @property
    def coordinator(self) -> Coordinator:
        """Full coordinator, for the laptop only."""
        if self._coordinator is None:
            from app.brain.workflows import workflow_tools

            tools = memory_tools(self.memory, self.user_id) + routine_tools(
                self.routines, self.user_id, run_now=self.scheduler.run_one, clock=self.clock)
            tools += workflow_tools(self.workflows, self.workflow_step, self.step_needs_yes)
            if self.deep is not None:
                tools += self.deep.tools()
            tools += fast_tools(self._all_agents())  # laptop only: the phone coordinator never gets these
            self._coordinator = self._build(self._all_agents(), tools, search=self.tool_search)
        return self._coordinator

    @property
    def routine_coordinator(self) -> Coordinator:
        """Runs routines: every agent, but no routine tools (a routine can't make or delete routines)."""
        if self._routine_coordinator is None:
            self._routine_coordinator = self._build(self._all_agents(), memory_tools(self.memory, self.user_id))
        return self._routine_coordinator

    # ---- workflows (app/brain/workflows.py) ---------------------------------------

    def step_needs_yes(self, step: str) -> str | None:
        """The tool this step would be, if it asks first (then it can't be in a workflow)."""
        from app.desktop.offline_brain import find_tool
        from app.desktop.offline_commands import understand

        name = understand(step)["tool"]
        _, tool = find_tool(self, name) if name != "none" else (None, None)
        if tool is not None and tool.confirm:
            return name
        if re.search(r"\b(?:send|delete|remove|close|shut ?down|restart|reboot|sleep|submit|pay|buy|order|"
                     r"empty the recycle bin|forget)\b", step, re.I):
            return "a step that asks first"
        return None

    async def workflow_step(self, step: str) -> tuple[bool, str]:
        """One step, the fastest way that works: the laptop's rules, else its tool directly, else the AI."""
        from app.agents.base import SAID, ToolCall
        from app.agents.instant import instant_reply
        from app.desktop.offline import handle
        from app.desktop.offline_brain import find_tool
        from app.desktop.offline_commands import understand
        from app.tools.browser import NO_QUESTIONS

        token, quiet = SAID.set(step), NO_QUESTIONS.set(True)
        try:
            fast = await handle(step, fast_only=True)
            if fast is not None:
                failed = re.match(r"(?:that didn'?t work|sorry|i can'?t|i couldn'?t|there'?s no)", fast, re.I)
                return not failed, fast
            call = understand(step)
            runner, tool = find_tool(self, call["tool"]) if call["tool"] != "none" else (None, None)
            if tool is not None and not tool.confirm:
                tc = ToolCall(id="workflow", name=call["tool"], args=dict(call["args"]))
                result = await runner._execute(tc)
                if isinstance(result, dict) and result.get("error"):
                    return False, str(result.get("ask_owner") or result["error"])
                return True, instant_reply([(tc, result)], "en-IN") or step_words(tc.name, result)
            result = await self.routine_coordinator.chat([LLMMessage(
                role="user", content=f"Do this one step of {self.owner}'s workflow now, and nothing else: {step}")])
            if _confirmations(result):
                return False, "that step needs your yes, so do it yourself and then say continue"
            if failure(result.for_llm(), "en-IN") or not result.ok:
                return False, result.error or result.summary or "it didn't work"
            return True, result.summary or "Done."
        finally:
            SAID.reset(token)
            NO_QUESTIONS.reset(quiet)

    async def workflow_named(self, text: str) -> str | None:
        """'start my development environment' -> run it, if there is a workflow by that name; else None."""
        from app.brain.workflows import run, said_to_run

        said = said_to_run(text)
        if said is None:
            return None
        name, resume = said
        if resume:
            stopped = [f for f in await self.workflows.list() if f.done]
            flow = (await self.workflows.find(name)) if name else (max(stopped, key=lambda f: f.last_run)
                                                                    if stopped else None)
            if flow is None:
                return "No workflow is waiting to be continued."
        else:
            flow = await self.workflows.find(name)
            if flow is None:
                return None  # "open my downloads": not a workflow, so the usual way
        log.info("workflow %r%s", flow.name, " (continued)" if resume else "")
        out = await run(self.workflows, flow, self.workflow_step, resume=resume and bool(flow.done))
        return out["say"]

    # ---- routines ---------------------------------------------------------------

    def start_routines(self) -> None:
        """Start the background check (needs a running event loop; safe to call more than once)."""
        try:
            self.scheduler.start()
        except RuntimeError:  # no running loop yet
            pass

    async def run_routine(self, routine: Routine) -> str:
        """Do a routine's steps. They were approved when the routine was saved, so confirmations
        that come up while running are answered yes automatically."""
        from app.agents.base import SAID, STEPS
        from app.brain.routines import step_text

        SAID.set("")  # nobody is speaking now: its steps were agreed to when it was made
        steps: list = []
        token = STEPS.set(steps)
        try:
            return await self._run_routine(routine)
        finally:
            STEPS.reset(token)
            worked = [step_text(n, a) for n, a, r in steps if not (isinstance(r, dict) and r.get("error"))
                      and n not in ("confirm_action", "find_tool")]
            routine.done_steps = [*dict.fromkeys([*routine.done_steps, *worked])]
            routine.failed_steps = [f"{step_text(n, a)}: {str(r['error'])[:80]}" for n, a, r in steps
                                    if isinstance(r, dict) and r.get("error")]

    async def _run_routine(self, routine: Routine) -> str:
        coordinator = self.routine_coordinator
        context = {"now": self.clock().strftime("%A %d %B %Y, %I:%M %p"), "channel": "scheduled routine"}
        messages = [LLMMessage(role="user", content=routine_instruction(routine, self.owner)
                               + "\n\nContext: " + json.dumps(context, ensure_ascii=False))]
        result = await coordinator.chat(messages)
        for _ in range(3):
            asked = _confirmations(result)
            if not asked:
                break
            approve = coordinator.tools["confirm_action"].handler
            done = [await approve(confirmation_id=c["confirmation_id"], approved=True) for c in asked]
            messages.append(LLMMessage(role="assistant", content=result.summary))
            messages.append(LLMMessage(role="user", content="Approved in advance, results: "
                                       + json.dumps(done, ensure_ascii=False, default=str)
                                       + "\nFinish any steps left, then reply with one short sentence."))
            result = await coordinator.chat(messages)
        return result.summary or result.error or "Done."

    @property
    def phone_coordinator(self) -> Coordinator:
        """Coordinator for phone calls: Communication agent + contact lookup only."""
        if self._phone_coordinator is None:
            agents = [a for a in self._all_agents() if a.name in PHONE_AGENTS]
            tools = [t for t in memory_tools(self.memory, self.user_id) if t.name in PHONE_MEMORY_TOOLS]
            self._phone_coordinator = self._build(agents, tools)
        return self._phone_coordinator

    # ---- Brain contract ------------------------------------------------------

    async def opening(self, ctx: CallContext) -> AsyncIterator[BrainOutput]:
        lang = get_language(ctx.language)
        if _is_task_call(ctx):
            yield lang.outbound_intro.format(owner=self.owner) + " "
            yield ctx.task or ""
        else:
            yield lang.greeting

    async def respond(
        self, ctx: CallContext, history: list[Turn], user_text: str
    ) -> AsyncIterator[BrainOutput]:
        self.start_routines()
        if _is_task_call(ctx):
            async for out in self._task_reply(ctx, history, user_text):
                yield out
            return
        if ctx.direction == "outbound":  # outbound with nothing to ask: never expose the tools
            yield get_language(ctx.language).thanks_bye.format(owner=self.owner)
            yield HANGUP
            return
        quick = clock_answer(user_text, ctx.language, self.clock(), self.owner_address)
        if quick:  # "what's the time?": from the clock, no Gemini call
            yield quick
            return
        if ctx.direction != "local" or self.announce is None:
            yield await self._owner_reply(ctx, history, user_text)
            return
        if is_stop(user_text) and self.stop_background(ctx.call_id):
            yield _localized(STOPPED, ctx.language).format(address=self._address())
            return
        inbox = self._inboxes.get(ctx.call_id)
        if inbox is not None and not inbox.closed:
            from app.agents.narrate import asks_how_it_goes

            narrator = self._narrators.get(ctx.call_id)
            if narrator is not None and asks_how_it_goes(user_text):  # it got "Okay, that too." (28 Dec)
                yield narrator.report()
                return
            inbox.put(user_text)  # joins the request already running (GAIA plan #2)
            yield _localized(ADDED, ctx.language).format(address=self._address())
            return
        async for out in self._reply_or_background(ctx, history, user_text):
            yield out

    # A reply is waited for (no "On it, sir") unless it takes longer than this: then "On it" is said and the
    # job finishes in the background. Normal answers take 1-6 s; 20 s of silence felt broken (Jai Surya),
    # so after 8 s the owner hears "On it" and the result is announced when it's done.
    quick_seconds = 8.0
    early_step_seconds = 1.5  # a step said this soon once it's under way ("Finding lofi music on YouTube.")

    def _address(self) -> str:
        return f", {self.owner_address}" if self.owner_address else ""

    async def _reply_or_background(self, ctx: CallContext, history: list[Turn], user_text: str):
        """Talker / doer: a quick answer is spoken as usual; a slow one gets "On it, sir" at once
        while the work goes on, and its result is announced when it's done. While it runs, what
        the owner says next goes into its Inbox."""
        from app.agents.narrate import STEP_SAY, Narrator

        inbox = Inbox()
        narrator = Narrator(ctx.language or "en-IN", self._say_step)
        token = STEP_SAY.set(narrator)  # the task copies this: its steps are said (app/agents/narrate.py)
        try:
            task = asyncio.create_task(self._owner_reply(ctx, history, user_text, inbox))
        finally:
            STEP_SAY.reset(token)
        handed_off = False
        try:
            started = time.monotonic()
            while True:  # done, or 8 s gone, or a step under way for a while: then it's said (28 Dec: 8 s silences)
                elapsed = time.monotonic() - started
                done, _ = await asyncio.wait({task}, timeout=max(0.0, min(STEP_LOOK, self.quick_seconds - elapsed)))
                if task in done:
                    yield task.result()
                    return
                elapsed = time.monotonic() - started
                if elapsed >= self.quick_seconds or (narrator.latest and elapsed >= self.early_step_seconds):
                    break
            self._background.add(task)
            self._inboxes[ctx.call_id] = inbox
            self._jobs[ctx.call_id] = task
            self._narrators[ctx.call_id] = narrator
            task.add_done_callback(lambda t: self._background_done(t, ctx.language, ctx.call_id, inbox))
            handed_off = True
            self._busy_changed()  # the widget stays up while it works ("Still working in the background · 12 s")
            watching = asyncio.create_task(self._keep_company(task, narrator))
            self._announcing.add(watching)
            watching.add_done_callback(self._announcing.discard)
            yield narrator.go_live(working_line(ctx.language))  # "Finding lofi on YouTube." rather than "One moment."
        finally:
            if not handed_off and not task.done():
                task.cancel()  # interrupted before we said "on it": drop it, like before

    @staticmethod
    async def _keep_company(task: asyncio.Task, narrator) -> None:
        """A long step with nothing to say (a big search, a slow page) isn't silence: "Still working on it." """
        from app.agents import narrate

        said = 0
        while said < narrate.STILL_TIMES:
            left = narrate.STILL_AFTER - narrator.quiet_for()
            done, _ = await asyncio.wait({task}, timeout=max(0.05, left))
            if done:
                return
            if narrator.quiet_for() >= narrate.STILL_AFTER:
                narrator.still()
                said += 1

    def _say_step(self, text: str, language: str) -> None:
        """A step of a background request, said as it starts ("Sending the message to Nithin.")."""
        out = self.announce(text, language) if self.announce else None
        if asyncio.iscoroutine(out):
            saying = asyncio.ensure_future(out)
            self._announcing.add(saying)
            saying.add_done_callback(self._announcing.discard)

    def _close_inbox(self, call_id: str, inbox: Inbox) -> None:
        inbox.closed = True
        if self._inboxes.get(call_id) is inbox:
            del self._inboxes[call_id]

    def _background_done(self, task: asyncio.Task, language: str, call_id: str = "",
                         inbox: Inbox | None = None) -> None:
        if inbox is not None:
            self._close_inbox(call_id, inbox)  # normally already closed by _owner_reply
        if self._jobs.get(call_id) is task:
            del self._jobs[call_id]
            self._narrators.pop(call_id, None)
        self._background.discard(task)
        self._busy_changed()
        if task.cancelled():
            return
        exc = task.exception()
        if exc is not None:
            log.error("background request failed", exc_info=exc)
            text = _localized(UNAVAILABLE, language)
        else:
            text = task.result()
        try:
            out = self.announce(text, language) if self.announce else None
            if asyncio.iscoroutine(out):
                announcing = asyncio.ensure_future(out)
                self._announcing.add(announcing)
                announcing.add_done_callback(self._announcing.discard)
        except Exception:
            log.exception("couldn't announce a background result")

    def background_tasks(self) -> int:
        return len(self._background)

    def _busy_changed(self) -> None:
        from app.agents import progress

        progress.emit("busy", str(len(self._background)))

    def stop_background(self, call_id: str) -> bool:
        """Cancel this conversation's running background request (GAIA plan #3). True if one was
        running. Steps already done stay done; nothing more runs and nothing is announced."""
        task = self._jobs.pop(call_id, None)
        inbox = self._inboxes.get(call_id)
        if inbox is not None:
            self._close_inbox(call_id, inbox)  # anything said from now on is a new request
        if task is None or task.done():
            return False
        task.cancel()
        self._pending.pop(call_id, None)  # "stop": a later "yes" doesn't start it again
        log.info("stopped the background request for %s", call_id)
        return True

    async def summarize(self, ctx: CallContext, history: list[Turn]) -> CallResult:
        self._pending.pop(ctx.call_id, None)
        said = " ".join(t.text for t in history if t.role == "user").strip()
        if not said:
            who = ctx.to_number if ctx.direction == "outbound" else ctx.from_number
            return CallResult(summary=f"No answer from {who}.", outcome="no_answer")
        if not _is_task_call(ctx):
            return CallResult(summary=f"{self.owner} talked to the assistant: {said[:300]}")
        return await self._task_summary(ctx, history, said)

    # ---- owner: the Coordinator ---------------------------------------------------

    async def _owner_reply(self, ctx: CallContext, history: list[Turn], user_text: str,
                           inbox: Inbox | None = None) -> str:
        """_reply, with LOCKED set for this request when it was heard by the locked laptop's own mic."""
        from app.agents.locked import LOCKED

        locked = False
        if ctx.direction == "local" and ctx.from_number == "local":  # not Telegram, not a phone call
            from app.tools._shell import session_locked

            try:
                locked = await asyncio.to_thread(session_locked)
            except Exception:  # can't tell: behave as before
                log.debug("couldn't check the lock screen", exc_info=True)
        token = LOCKED.set(locked)
        try:
            reply = await self._reply(ctx, history, user_text, inbox)
        finally:
            LOCKED.reset(token)
        recent = [t.text for t in history if t.role == "assistant"]
        return tidy_reply(reply, ctx.language or "en-IN", self.owner_address, recent)

    async def _reply(self, ctx: CallContext, history: list[Turn], user_text: str,
                     inbox: Inbox | None = None) -> str:
        if inbox is not None:
            _INBOX.set(inbox)  # this task's own context: InboxLLM reads it before every step
        from app.agents.base import ANSWERING, SAID, SENDS

        sends: list[dict] = []
        SENDS.set(sends)
        last = next((t.text for t in reversed(history) if t.role == "assistant"), "")
        ANSWERING.set(last.rstrip().endswith(("?", "？")))
        SAID.set(user_text)  # tools that need certain words ("remember") check them (base.said_for)
        context: dict = {
            "language": LANGUAGE_NAMES.get(ctx.language, ctx.language),
            "now": self.clock().strftime("%A %d %B %Y, %I:%M %p"),
            "channel": "laptop" if ctx.direction == "local" else "phone call",
        }
        on_laptop = ctx.direction == "local"
        if on_laptop and (where := WORKING_IN.get()):
            context["working_in"] = where  # "send hello", "type ...": there, unless the owner names another place
        if on_laptop:
            from app.agents import recent

            if back := recent.context(user_text):
                context["recent"] = back  # what "it", "the same" and "the other one" are
        started = time.monotonic()
        try:
            context.update(await self.memory.context_for(self.user_id, user_text))
            if not on_laptop:  # personal notes stay off the phone line
                context.pop("remembered_facts", None)
        except Exception:  # memory is a bonus: never fail the reply because of it
            log.exception("memory lookup failed")
        log.info("timing memory_lookup=%.2fs", time.monotonic() - started)
        coordinator = self.coordinator if on_laptop else self.phone_coordinator
        pending = self._get_pending(ctx.call_id)
        answer = clear_answer(user_text) if pending else None
        applied: dict | None = None
        said = user_text
        if answer is not None:  # a plain yes/no to "Should I...?": apply it here, not via the model
            try:
                applied = await coordinator.tools["confirm_action"].handler(
                    confirmation_id=pending["confirmation_id"], approved=answer)
            except asyncio.CancelledError:
                if pending["confirmation_id"] not in coordinator._pending:
                    self._pending.pop(ctx.call_id, None)  # a specialist's: it can't be answered again
                raise
            log.info("confirmation %s answered %s in code", pending["confirmation_id"], answer)
            if answer and (told := self._told_at_once(ctx, pending, applied, inbox)):
                return told
            said = f"{user_text}\n\n{answered_note(pending, answer, applied)}"
        elif pending and only_noise(user_text) and pending.get("question"):
            # "Fitness wants that." while "Send this?" waits: asked again, and never taken as the message's words
            return _localized(SAY_YES_OR_NO, ctx.language).format(question=pending["question"])
        elif pending:
            context["pending_confirmation"] = pending
        messages = _messages(history)
        messages.append(LLMMessage(role="user", content=f"{said}\n\nContext: "
                                   + json.dumps(context, ensure_ascii=False)))
        asked_at = len(messages)  # the loop appends this request's steps to `messages`

        # Fixed sentences (English, Telugu, Hindi): only for a one-thing request on the laptop.
        instant = on_laptop and single_request(user_text)
        result = await coordinator.chat(messages, instant=instant, language=ctx.language or "en-IN")
        if inbox is not None:
            result = await self._finish_inbox(ctx.call_id, coordinator, messages, result, inbox)
        log.info("timing turn=%.2fs", time.monotonic() - started)
        if applied is not None:
            result.data.setdefault("confirm_action", applied)
        # a turn that answered a confirmation is still part of the earlier request
        continuing = pending is not None and "confirm_action" in result.data
        not_a_yes = (result.data.get("confirm_action") or {}).get("not_a_yes") if continuing else None
        if not_a_yes and pending.get("question"):  # the model took noise for a yes: the question stands
            if inbox is not None:
                self._close_inbox(ctx.call_id, inbox)
            return _localized(SAY_YES_OR_NO, ctx.language).format(question=pending["question"])
        request = pending["original_request"] if continuing else user_text
        if inbox is not None and inbox.received:
            request += " Also: " + "; ".join(inbox.received)  # so a "yes" later finishes these too
        ran = [m.name for m in messages[asked_at:] if m.role == "tool" and m.name != "confirm_action"
               and "needs_confirmation" not in m.content]  # a question asked is not a step done
        self._update_pending(ctx.call_id, result, request, ran)
        if result.error == "max_steps":
            return _localized(TOO_MANY_STEPS, ctx.language)
        if result.error and result.error.startswith("llm_error") and applied is not None:
            # the yes / no was carried out already; only the wording failed ("sent" must not become "I couldn't")
            done = str(applied.get("summary") or "").strip()
            if done and applied.get("ok", True):
                return done
        if result.error and result.error.startswith("llm_error"):
            if _is_daily_limit(result.error):
                return _localized(OUT_FOR_TODAY, ctx.language)
            return _localized(RATE_LIMITED if _is_rate_limit(result.error) else UNAVAILABLE, ctx.language)
        reply = result.summary or _localized(UNAVAILABLE, ctx.language)
        if (failed := failure(applied, ctx.language)) and not _ADMITS.search(reply.replace("’", "'")):
            reply = f"{failed} {reply}"
        if sends and all(x["error"] for x in sends) and _SAYS_SENT.search(reply) and not _ADMITS.search(reply.replace("’", "'")):  # noqa: E501
            # 19 Dec: "Sent that message to Mommy." - the send had failed
            reply = _localized(FAILED, ctx.language).format(error=sends[-1]["error"])
        if not _asked_now(result):
            from app.agents.honesty import honest

            ran = {**result.data, "the answer": applied} if applied is not None else result.data
            checked = honest(reply, user_text, ran, ctx.language or "en-IN")
            if checked != reply:
                log.warning("not said, nothing had run: %r", reply[:100])
                return checked
        if _asked_now(result) and not re.search(r"[?？]", reply):  # "Close Spotify? Unsaved work may be lost." asks
            # waiting for a yes, but the reply sounds like it's already happening: make it a question
            if _SAYS_SENT.search(reply):
                reply = _confirmations(result)[-1]["question"]
            else:
                reply = f"{reply.rstrip()} {_localized(GO_AHEAD, ctx.language)}"
        if wrong_script(reply, user_text, ctx.language or "en-IN"):
            reply = await self._in_english(coordinator, reply)
        return reply

    async def _in_english(self, coordinator, reply: str) -> str:
        """26 Dec: asked in English, the reply came in Telugu ("మీరు ఏ ప్రొఫైల్ కావాలో చెప్పండి")."""
        log.warning("reply in the wrong language, said again in English: %r", reply[:80])
        try:
            out = await coordinator.llm.generate(
                system="Translate the assistant's reply into plain spoken English. Keep names and numbers. "
                       "Reply with the translation only.", tools=[],
                messages=[LLMMessage(role="user", content=reply)])
            text = (out.text or "").strip()
            return text if text and not wrong_script(text, "", "en-IN") else reply
        except Exception:
            log.debug("couldn't put the reply into English", exc_info=True)
            return reply

    def _told_at_once(self, ctx: CallContext, pending: dict, applied: dict, inbox: Inbox | None) -> str | None:
        """The outcome of a yes in the tool's own words, no model in between; None if there's more to do or explain."""
        if not single_request(pending.get("original_request") or "") or (inbox is not None and inbox.received):
            return None
        results = applied.get("data") if isinstance(applied, dict) else None
        if not isinstance(results, dict) or not results:
            return None
        told = failure(applied, ctx.language)
        if told is None and set(results) <= set(INSTANT_REPLIES):
            calls = [(ToolCall(id="done", name=name, args={}), r) for name, r in results.items()]
            told = instant_reply(calls, ctx.language or "en-IN")
        if told:
            self._pending.pop(ctx.call_id, None)
            if inbox is not None:
                self._close_inbox(ctx.call_id, inbox)
        return told

    def ask_owner(self, call_id: str, tool: str, args: dict, request: str) -> str | None:
        """Ask a tool's own question without the AI choosing it (app/desktop/offline_brain.py); it waits for its yes
        like any other. None if there's no such tool, or it doesn't ask."""
        coordinator = self.coordinator
        if tool not in coordinator.tools or not coordinator.tools[tool].confirm:
            return None
        if old := self._pending.pop(call_id, None):  # a new command: the next "yes" is for this one, never the old one
            coordinator._pending.pop(old[0].get("confirmation_id"), None)
        call = ToolCall(id=f"asked_{tool}", name=tool, args=args)
        result = coordinator._ask_first([LLMMessage(role="user", content=request)], [call], [call], 1)
        self._update_pending(call_id, result, request)
        return result.summary if result.needs_confirmation else None

    async def _one_number(self, name: str) -> str | None:
        """The number of the one contact called exactly `name` (or with it as an alias); None otherwise."""
        try:
            found = await self.memory.find_contacts(self.user_id, name)
        except Exception:
            return None
        exact = [c for c in found if any(n.strip().lower() == name.strip().lower() for n in c.names())]
        return exact[0].phone if len(exact) == 1 and exact[0].phone else None

    def drop_pending(self, call_id: str) -> None:
        """Forget the question waiting for a yes: a new command came instead (24 Dec: "Restart Jarvis")."""
        if old := self._pending.pop(call_id, None):
            self.coordinator._pending.pop(old[0].get("confirmation_id"), None)

    def _get_pending(self, call_id: str) -> dict | None:
        entry = self._pending.get(call_id)
        if entry and time.monotonic() - entry[1] < self.confirm_ttl:
            return entry[0]
        self._pending.pop(call_id, None)
        return None

    def _update_pending(self, call_id: str, result: AgentResult, request: str,
                        ran: list[str] | None = None) -> None:
        asked = _confirmations(result)
        if asked:
            # keep the whole request, so after "yes" the coordinator can finish the steps left
            # (and what was already done, so a "yes" doesn't do those twice)
            done = list(dict.fromkeys([*(ran or []), *(
                name for name, value in result.data.items() if name != "confirm_action"
                and not (isinstance(value, dict) and value.get("needs_confirmation")))]))
            self._pending[call_id] = ({**asked[-1], "original_request": request, "already_done": done},
                                      time.monotonic())
        elif "confirm_action" in result.data:
            self._pending.pop(call_id, None)

    max_inbox_rounds = 3  # extra rounds for things added after the request's last step

    async def _finish_inbox(self, call_id: str, coordinator: Coordinator, messages: list[LLMMessage],
                            result: AgentResult, inbox: Inbox) -> AgentResult:
        """Do what reached the Inbox after the last step (one more round, same conversation), then
        close it. There's no await between the last check and closing, so nothing slips through:
        anything said later starts a new request."""
        data = dict(result.data)
        for _ in range(self.max_inbox_rounds):
            if result.error or _confirmations(result):
                break  # a question for the owner comes first; the added items wait in original_request
            items = inbox.take_all()
            if not items:
                break
            messages.append(LLMMessage(role="assistant", content=result.summary))
            messages.append(LLMMessage(role="user", content=inbox_note(self.owner, items)))
            more = await coordinator.chat(messages)
            data.update(more.data)
            if more.error:
                log.warning("inbox round failed: %s", more.error)
                break  # keep the reply we already have
            result = more  # it covers everything (inbox_note asks for that)
        self._close_inbox(call_id, inbox)
        return replace(result, data=data)

    # ---- someone else: outbound task call (no tools) ---------------------------------

    async def _task_reply(
        self, ctx: CallContext, history: list[Turn], user_text: str
    ) -> AsyncIterator[BrainOutput]:
        lang = get_language(ctx.language)
        system = TASK_CALL_INSTRUCTIONS.format(owner=self.owner, task=ctx.task,
                                               language=LANGUAGE_NAMES.get(lang.code, lang.code))
        messages = _messages(history)
        messages.append(LLMMessage(role="user", content=user_text))
        try:
            response = await self.call_llm.generate(system=system, messages=messages, tools=[])
            self.usage.record("task_call", response)
            text = response.text.strip()
        except Exception:
            log.exception("task call reply failed for %s", ctx.call_id)
            text = ""
        replies = sum(1 for t in history if t.role == "user") + 1
        if not text and replies < MAX_TASK_TURNS:
            # Gemini failed or said nothing: don't hang up on them mid-conversation, ask again.
            yield lang.no_input
            return
        done = not text or END_TOKEN in text or replies >= MAX_TASK_TURNS
        text = text.replace(END_TOKEN, "").strip()
        if done and not text:
            text = lang.thanks_bye.format(owner=self.owner)
        yield text
        if done:
            yield HANGUP

    async def _task_summary(self, ctx: CallContext, history: list[Turn], said: str) -> CallResult:
        fallback = CallResult(summary=f"Asked {ctx.to_number}: {ctx.task} Reply: {said}",
                              data={"reply": said})
        transcript = "\n".join(f"{'Assistant' if t.role == 'assistant' else 'Them'}: {t.text}" for t in history)
        try:
            response = await self.call_llm.generate(
                system=SUMMARY_INSTRUCTIONS.format(owner=self.owner, task=ctx.task),
                messages=[LLMMessage(role="user", content=transcript)], tools=[])
            self.usage.record("task_call", response)
            parsed = _json_object(response.text)
        except Exception:
            log.exception("task call summary failed for %s", ctx.call_id)
            return fallback
        if not parsed or not parsed.get("summary"):
            return fallback
        data = parsed.get("data") if isinstance(parsed.get("data"), dict) else {}
        return CallResult(summary=str(parsed["summary"]),
                          outcome="completed" if parsed.get("answered", True) else "unanswered",
                          data={**data, "reply": said})


# ---- helpers --------------------------------------------------------------------------


def _confirmations(result: AgentResult) -> list[dict]:
    """Confirmation questions waiting for a yes: from specialists, or from the coordinator's own tools."""
    asked = [v["needs_confirmation"] for v in result.data.values()
             if isinstance(v, dict) and v.get("needs_confirmation")]
    if result.needs_confirmation:
        asked.append({"confirmation_id": result.needs_confirmation.id,
                      "question": result.needs_confirmation.question})
    return asked


def _asked_now(result: AgentResult) -> bool:
    return bool(_confirmations(result))


def _is_task_call(ctx: CallContext) -> bool:
    return ctx.direction == "outbound" and bool(ctx.task)


def _messages(history: list[Turn]) -> list[LLMMessage]:
    """Turns -> LLM messages: starts with the user, consecutive same-role turns merged."""
    messages: list[LLMMessage] = []
    for turn in history:
        if not turn.text.strip() or (not messages and turn.role != "user"):
            continue
        if messages and messages[-1].role == turn.role:
            messages[-1].content += " " + turn.text
        else:
            messages.append(LLMMessage(role=turn.role, content=turn.text))
    return messages


def _is_rate_limit(error: str) -> bool:
    return "429" in error or "RESOURCE_EXHAUSTED" in error


def _is_daily_limit(error: str) -> bool:
    return "per day" in error.lower() or "PerDay" in error


def _localized(texts: dict[str, str], language: str) -> str:
    return texts.get(language, texts["en-IN"])


def _json_object(text: str) -> dict | None:
    match = re.search(r"\{.*\}", text or "", re.DOTALL)
    if not match:
        return None
    try:
        value = json.loads(match.group(0))
    except json.JSONDecodeError:
        return None
    return value if isinstance(value, dict) else None
