"""Learns about the owner by itself (GAIA plan item 5, Nithin).

When a conversation on the laptop ends, one LLM call reads what the owner said and pulls out lasting
facts about them: preferences ("likes his tea without sugar"), habits ("goes to the gym at 6 am"),
people ("Ravi is his college friend"), plans that stay true for a while. They're saved to the same
memory as "remember that ..." (Firestore when USE_FIRESTORE=true), so the Coordinator gets them in its
context next time. A fact the owner corrects replaces the old one.

Never stored: passwords, PINs, OTPs, card / bank / ID numbers, health or money details, one-off
commands ("open YouTube"), or anything the assistant said rather than the owner.
Off with LEARN_FROM_CONVERSATIONS=false.
"""

from __future__ import annotations

import json
import logging
import re

from app.agents.base import LLM, LLMMessage
from app.brain.memory import DEFAULT_USER, Memory, _words
from app.contracts import Turn

log = logging.getLogger(__name__)

MAX_NEW = 3  # facts per conversation
MIN_OWNER_WORDS = 6  # "open YouTube. bye" has nothing to learn
MAX_TRANSCRIPT = 6000  # characters sent to the LLM
DUPLICATE = 0.8  # this share of a new fact's words already in a saved fact = the same fact

# Belt and braces: even if the LLM suggests it, these never reach memory.
NEVER_STORE = re.compile(
    r"\b(password|passcode|pin|otp|cvv|card number|credit card|debit card|bank account|account number|ifsc|"
    r"aadhaa?r|pan card|passport number|ssn|salary|loan|debt|diagnos\w*|disease|medicine|medication|"
    r"tablet|pregnan\w*|therapy|depress\w*)\b|\d{6,}", re.I)

INSTRUCTIONS = """You keep the long-term memory of {owner}'s personal voice assistant.
Read the conversation and list lasting facts about {owner} that {owner} said themselves: what they
like or dislike, habits and routines, people in their life and who they are, their work or studies,
plans that will stay true for weeks. Write each as one short sentence about {owner}, e.g.
"{owner} likes his tea without sugar." or "Ravi is {owner}'s college friend."

Do NOT include: one-off requests or commands ("open YouTube", "remind me at 5"), anything only the
assistant said, guesses, things already in "Already remembered", passwords, PINs, OTPs, card, bank or
ID numbers, health or money details. If {owner} corrected something that is already remembered,
put the old fact's id in "replaces".

Answer with JSON only:
{{"new_facts": ["..."], "replaces": ["id"]}}
Most conversations have nothing to remember: then {{"new_facts": [], "replaces": []}}."""


def transcript(turns: list[Turn], owner: str) -> str:
    lines = [f"{owner if t.role == 'user' else 'Assistant'}: {t.text.strip()}" for t in turns if t.text.strip()]
    text = "\n".join(lines)
    return text[-MAX_TRANSCRIPT:]


def parse(reply: str) -> tuple[list[str], list[str]]:
    """The LLM's JSON, also when it's wrapped in ``` fences or has text around it."""
    match = re.search(r"\{.*\}", reply or "", re.S)
    if not match:
        return [], []
    try:
        data = json.loads(match.group(0))
    except json.JSONDecodeError:
        return [], []
    facts = [str(f).strip() for f in data.get("new_facts") or [] if str(f).strip()]
    replaces = [str(i).strip() for i in data.get("replaces") or [] if str(i).strip()]
    return facts, replaces


# Only clear statements about the owner are worth an LLM call, let alone remembering (19 Dec: "Okay. I'm an explorer.",
# a half-heard "open File Explorer", was saved as "considers themselves an explorer").
_ABOUT_ME = re.compile(
    r"\bi(?:'m| am)? (?:really |usually |always |never |also |do not |don't |no longer )*(?:like|love|hate|prefer|enjoy|live|work|study|"  # noqa: E501
    r"go to|play|drink|eat|wake up|have (?:a|an|two|three|one)|was born|am from|from|speak|support|drive|use|own|take|am allergic|"  # noqa: E501
    r"am (?:a|an) [\w ]+ (?:at|in|for|from|by|of))\b|\bi'm (?:from|a|an) [\w ]+ (?:at|in|for|from|by|of)\b|\bi'm (?:from|allergic)\b"  # noqa: E501
    r"|\bmy (?:[\w']+ ){1,5}(?:is|are|was|lives|works|studies|likes)\b|\bi (?:wake|sleep|get) up\b|\bis my [\w ]+"
    r"|నాకు .*(?:ఇష్టం|నచ్చ|అలవాటు|ఉంది|ఉన్నారు)|నా .*(?:పేరు|పుట్టినరోజు|ఊరు|పని)|నేను .*(?:ఉంటాను|చదువు|పని చేస్తా|తాగ|తిన)"  # noqa: E501
    r"|मुझे .*(?:पसंद|अच्छा लगता)|मेर[ाीे] .*(?:है|हैं)|मैं .*(?:रहता|रहती|काम करता|काम करती|पढ़ता|पढ़ती)", re.IGNORECASE)  # noqa: E501
MIN_STATEMENT_WORDS = 4


def statements(turns: list[Turn]) -> list[str]:
    """The owner's sentences that clearly say something about themselves or their people."""
    out = []
    for turn in turns:
        if turn.role != "user":
            continue
        for sentence in re.split(r"(?<=[.!?।])\s+", turn.text.replace("’", "'")):
            words = [w for w in re.findall(r"[\w'\u0900-\u097F\u0C00-\u0C7F]+", sentence)
                     if w.lower() not in {"ok", "okay", "jarvis", "hey", "so", "well", "and"}]
            if len(words) >= MIN_STATEMENT_WORDS and not sentence.rstrip().endswith("?") and _ABOUT_ME.search(sentence):
                out.append(sentence.strip())
    return out


def is_duplicate(fact: str, known: list[str]) -> bool:
    words = _words(fact)
    if not words:
        return True
    return any(len(words & _words(k)) / len(words) >= DUPLICATE for k in known)


async def learn_from_conversation(turns: list[Turn], memory: Memory, llm: LLM, *, owner: str,
                                  user_id: str = DEFAULT_USER) -> list[str]:
    """Save what's worth remembering from one finished conversation; returns the new facts."""
    from app.brain import memory_settings

    said = " ".join(t.text for t in turns if t.role == "user")
    if not memory_settings.is_on() or len(said.split()) < MIN_OWNER_WORDS or not (clear := statements(turns)):
        return []  # memory switched off by the owner: nothing is learned either
    existing = await memory.store.list_facts(user_id)
    known = "\n".join(f"- [{f.id}] {f.text}" for f in existing[-60:]) or "(nothing yet)"
    response = await llm.generate(
        system=INSTRUCTIONS.format(owner=owner),
        messages=[LLMMessage(role="user", content=f"Already remembered:\n{known}\n\nConversation:\n"
                                                  f"{transcript(turns, owner)}\n\nOnly these sentences may "
                                                  f"become facts:\n" + "\n".join(f"- {c}" for c in clear))],
        tools=[],
    )
    facts, replaces = parse(response.text)
    by_id = {f.id: f for f in existing}
    replaced = [by_id[i] for i in replaces if i in by_id]
    for old in replaced:
        await memory.store.delete_fact(user_id, old.id)
    remaining = [f.text for f in existing if f not in replaced]
    learned: list[str] = []
    for fact in facts:
        if len(learned) >= MAX_NEW:
            break
        if NEVER_STORE.search(fact) or is_duplicate(fact, remaining + learned):
            continue
        await memory.remember(user_id, fact)
        learned.append(fact)
    if learned or replaced:
        log.info("learned %s; replaced %s", learned, [f.text for f in replaced])
    return learned


async def learn_safely(turns: list[Turn], brain, owner: str) -> list[str]:
    """For the desktop app: never let learning break anything."""
    try:
        return await learn_from_conversation(list(turns), brain.memory, brain.llm, owner=owner,
                                             user_id=getattr(brain, "user_id", DEFAULT_USER))
    except Exception as exc:
        if "429" in str(exc) or "RESOURCE_EXHAUSTED" in str(exc):  # the AI is at its limit: not a bug
            log.warning("learning skipped: %s", str(exc).splitlines()[0][:120])
        else:
            log.exception("learning from the conversation failed")
        return []
