"""The quicker AI chooses the tool; Gemini does the talking (Jai Surya).

Measured 19 Dec, the same commands: Groq's gpt-oss-120b picks a tool in 0.62 s (median), Gemini in 1.16 s, and it picked
right 12 times in 13. Its words are another matter: for a result without numbers it said "57 items, about 1.2 GB", and
once just "Social_action.". So it is asked first only for the first step of a short request in English that names
something to do, and only its tool call is used. Telugu, Hindi, long requests, small talk, answers to a question, and
every sentence made from a result are Gemini's. If Groq hasn't answered after WAIT seconds, Gemini is asked alongside.

Groq's free tier takes 8,000 tokens a minute, about 7 requests: without room there, Gemini is asked as before.

    llm = fast_first(with_backup(gemini, backup), backup)        # FAST_LLM=off in .env switches it off
"""

from __future__ import annotations

import asyncio
import logging
import os
import re
from typing import Any

from app.agents.base import LLMMessage, LLMResponse

log = logging.getLogger(__name__)

WAIT = 1.6  # seconds for the quick one alone
LONGEST = 30  # words: more than this is a request with several parts, or dictation
_OTHER_SCRIPT = re.compile(r"[^\x00-\x7f‘’“”–—…•₹°]")
_DOES = re.compile(r"\b(?:open|close|switch|search|find|play|launch|start)\b", re.I)  # tools that are always shown
# Telugu or Hindi written in English letters: Gemini's.
_ROMAN = re.compile(r"\b(?:cheyyi|cheyi|chey|cheyandi|pettu|pampu|teruvu|karo|kardo|kar do|bhejo|kholo|chalao|"
                    r"band karo|mujhe|naaku|enti|ela|kya|hai|nahi|ledu|undi|unda|ante|aur|mera|meri)\b", re.I)


def _said(messages: list[LLMMessage]) -> str:
    last = next((m.content for m in reversed(messages) if m.role == "user"), "") or ""
    return last.split("\n\nContext:", 1)[0]


def suits(messages: list[LLMMessage], tools: list[dict]) -> bool:
    """The first step of a short request in English that names something to do."""
    from app.agents.tool_words import hinted

    if not tools or not messages or messages[-1].role != "user":
        return False  # wording a result: Gemini's
    content, said = messages[-1].content or "", _said(messages)
    if not said.strip() or len(said.split()) > LONGEST or '"language": "English"' not in content:
        return False
    if "pending_confirmation" in content or "It is already applied" in content:
        return False  # a yes or no, and what follows it: never guessed quickly
    return not _OTHER_SCRIPT.search(said) and not _ROMAN.search(said) and bool(_DOES.search(said) or hinted(said))


class FastFirst:
    """The LLM protocol over a quick one and the main one."""

    def __init__(self, main: Any, quick: Any, wait: float = WAIT) -> None:
        self.main, self.quick, self.wait = main, quick, wait

    def __getattr__(self, name: str):  # model, fallback_models... stay the main one's
        return getattr(self.main, name)

    async def generate(self, *, system: str, messages: list[LLMMessage], tools: list[dict]) -> LLMResponse:
        request = {"system": system, "messages": messages, "tools": tools}
        if not suits(messages, tools) or not self.quick.has_room(**request):
            return await self.main.generate(**request)
        quick = asyncio.ensure_future(self.quick.generate(**request, only_first=True))
        main: asyncio.Future | None = None
        try:
            await asyncio.wait({quick}, timeout=self.wait)
            if quick.done() and (answer := _good(quick, tools)) is not None:
                return answer
            main = asyncio.ensure_future(self.main.generate(**request))
            waiting = {main} if quick.done() else {quick, main}
            while waiting:
                done, waiting = await asyncio.wait(waiting, return_when=asyncio.FIRST_COMPLETED)
                if quick in done and (answer := _good(quick, tools)) is not None:
                    return answer
                if main in done:
                    if main.exception() is None or not waiting:
                        return main.result()
            return main.result()
        finally:
            for task in (quick, main):
                if task is not None and not task.done():
                    task.cancel()


def _good(task: asyncio.Future, tools: list[dict]) -> LLMResponse | None:
    """The quick answer if it can be used: it calls tools that exist. Its words are never used."""
    if task.cancelled() or task.exception() is not None:
        return None
    answer: LLMResponse = task.result()
    known = {t["name"] for t in tools} - {"find_tool", "run_tool"}  # looking further is another step: no gain
    if not answer.tool_calls or any(c.name not in known for c in answer.tool_calls):
        log.info("the quick AI chose no tool; asking the main one")
        return None
    answer.text = ""
    return answer


def fast_first(main: Any, backup: Any) -> Any:
    """`main` with the backup's first provider asked first, if there is one and FAST_LLM isn't off."""
    if os.environ.get("FAST_LLM", "on").strip().lower() in ("off", "0", "false", "no"):
        return main
    if os.environ.get("BACKUP_LLM", "on").strip().lower() in ("off", "0", "false", "no"):
        return main
    if not any(p.name == "groq" for p in getattr(backup, "providers", [])):
        return main  # the other providers haven't been measured
    return FastFirst(main, backup)
