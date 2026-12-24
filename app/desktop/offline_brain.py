"""Simple commands without Gemini: the plainest ones always, the rest offline or while Gemini struggles (Jai Surya).

    brain = LocalFirst(brain)

A simple command is understood on the laptop by rules (app/desktop/offline_commands.py: no model, about 1 ms) and run
with Jarvis's own tools: the same argument checks, send limits and activity log as always. INSTANT ones never wait for
the AI (0.4 s instead of ~4 s, measured in Jarvis's log); the others are done here when Gemini can't answer (no
internet, today's limit used up, too slow lately). Anything that isn't a command then gets a short answer from the
laptop's own chat model (app/desktop/offline_chat.py).

Never from here: anything that asks first (Tool.confirm), anything in NEVER, several steps at once, anything while
Windows is locked, and anything not said at the laptop. Those wait for Gemini. OFFLINE_BRAIN=off switches it off.
"""

from __future__ import annotations

import asyncio
import json
import logging
import os
import re
import time

from app.desktop import offline_chat
from app.desktop.offline_commands import understand

log = logging.getLogger(__name__)

# After Gemini failed or was this slow, simple commands are done here first for STRUGGLE_FOR seconds.
SLOW_TURN = 8.0
STRUGGLE_FOR = 120.0
# Sending, closing, switching off: never without the AI that asks first (most of these have Tool.confirm too).
NEVER = frozenset({"send_to_my_phone", "shutdown_computer", "restart_computer", "sleep_computer", "close_app",
                   "set_wifi"})

# Done at once, also when Gemini is fine: one clear meaning, a fixed reply, and easy to take back.
INSTANT = frozenset({
    "open_app", "open_website", "switch_to_app", "set_volume", "change_volume", "toggle_mute", "set_brightness",
    "change_brightness", "set_bluetooth", "take_screenshot", "lock_screen", "set_alarm", "set_reminder", "add_todo",
    "add_note", "web_search", "search_site", "play_youtube"})


# These ask first, always, and one sentence can only mean them: the question needs no AI, and neither does the yes
# (CoordinatorBrain._told_at_once). Online only: with no internet nothing is closed or switched off.
ASKED_HERE = {  # en, te, hi; English is the tool's own question
    "close_app": ("", "{name} మూసేయమంటారా? సేవ్ చేయనివి పోవచ్చు.", "{name} बंद कर दूँ? जो सेव नहीं है वह जा सकता है।"),
    "shutdown_computer": ("", "ల్యాప్‌టాప్ షట్ డౌన్ చేయమంటారా? సేవ్ చేయనివి పోతాయి.", "लैपटॉप बंद कर दूँ? जो सेव नहीं है वह चला जाएगा।"),
    "restart_computer": ("", "ల్యాప్‌టాప్ రీస్టార్ట్ చేయమంటారా? సేవ్ చేయనివి పోతాయి.", "लैपटॉप रीस्टार्ट कर दूँ? जो सेव नहीं है वह चला जाएगा।"),
    "sleep_computer": ("", "ల్యాప్‌టాప్‌ని స్లీప్‌లో పెట్టమంటారా?", "लैपटॉप को स्लीप में डाल दूँ?"),
    "quit_jarvis": ("", "జార్విస్‌ని ఆపేయమంటారా? మళ్ళీ స్టార్ట్ మెనూ నుంచి తెరవాలి.", "जार्विस बंद कर दूँ? फिर स्टार्ट मेन्यू से खोलना होगा।"),
}
_QUIT = re.compile(r"(?:(?:ok|okay|now|please|can you|hey)[,.! ]+)*"
                   r"(?:quit|exit|close|shut ?down) (?:yourself|jarvis)(?: please| now)?[.!? ]*", re.I)
# "Restart Jarvis": Jarvis itself, never the laptop, and never an answer to a question that is waiting (24 Dec).
_RESTART_ME = re.compile(r"(?:(?:ok|okay|now|please|can you|could you|hey|so|jarvis)[,.! ]+)*"
                         r"(?:restart|reload|reboot|refresh) (?:yourself|jarvis|the assistant)(?: please| now)?[.!? ]*",
                         re.I)
# Not now, not only this, or not at all: the AI's.
_NOT_PLAIN = re.compile(
    r"\b(?:don'?t|do not|never|not|mat|vaddu|all|every\w*|except|and|then|after|before|when|if|in \d+|at \d+|"
    r"minutes?|hours?|later|tonight|tomorrow|who|why|how|is|was|did|i|he|she|they|the (?:door|window|deal|book))\b"
    r"|వద్దు|(?:య|యొ)కు\b|చెయ్యకు|చేయకు|మూసేయకు|అన్ని|తర్వాత|मत\b|नहीं|सब\b|सारे|बाद", re.I)


# Switching the laptop off: every word must be about that ("restart the discussion" and "it went to sleep" aren't).
_POWER_WORDS = frozenset(
    "shut down shutdown turn off power switch restart reboot sleep hibernate put to the my this laptop computer pc "
    "system please now go mode in into jarvis ok okay can you could will just karo kar do kardo de band chey cheyyi "
    "cheyi cheyandi cheyyandi mein me lo loki pettu pettandi ko ni ki daalo dalo daal "
    "షట్ డౌన్ షట్డౌన్ రీస్టార్ట్ రీబూట్ స్లీప్ ఆఫ్ ల్యాప్టాప్ లాప్టాప్ కంప్యూటర్ సిస్టమ్ సిస్టం మోడ్ లో చేయి చేయండి చెయ్యి చెయ్యండి చెయ్ చేయ్ "
    "పెట్టు పెట్టండి జార్విస్ शट डाउन शटडाउन रीस्टार्ट रीबूट स्लीप ऑफ बंद लैपटॉप कंप्यूटर कम्प्यूटर सिस्टम मोड में को कर करो दो कीजिए "
    "डालो जार्विस".split())
_THE_LAPTOP = re.compile(r"laptop|computer|\bpc\b|system|ల్యాప్టాప్|లాప్టాప్|కంప్యూటర్|సిస్ట|लैपटॉप|कंप्यूटर|कम्प्यूटर|सिस्टम", re.I)


def _only_power(text: str) -> bool:
    plain = re.sub(r"[\u200c\u200d]", "", text.lower())
    words = [re.sub("(?:ని|ను)$", "", w) for w in re.sub(r"[,.!?।]+", " ", plain).split()]
    return all(w in _POWER_WORDS for w in words) and bool(
        _THE_LAPTOP.search(plain) or " ".join(words) in ("shut down", "shutdown", "reboot"))


def asks_here(call: dict, text: str) -> bool:
    if call["tool"] not in ASKED_HERE or len(text.split()) > 8 or _NOT_PLAIN.search(text.replace("’", "'")):
        return False
    return call["tool"] == "close_app" or _only_power(text)


def enabled() -> bool:
    return os.environ.get("OFFLINE_BRAIN", "on").strip().lower() not in ("off", "0", "false", "no")


def find_tool(brain, name: str):
    """(agent, tool) for a tool of the brain's coordinator or specialists, or (None, None)."""
    coordinator = getattr(brain, "coordinator", None)
    if coordinator is not None and name in getattr(coordinator, "tools", {}) and not name.startswith("ask_"):
        return coordinator, coordinator.tools[name]
    all_agents = getattr(brain, "_all_agents", None)
    for agent in (all_agents() if callable(all_agents) else []):
        tools = getattr(agent, "tools", {})
        if name in tools and callable(getattr(agent, "_execute", None)):
            return agent, tools[name]
    return None, None


class LocalFirst:
    """Brain wrapper: the real brain, with simple commands done here when it can't or is struggling."""

    def __init__(self, primary, understand=understand, clock=time.monotonic, chat=offline_chat.reply) -> None:
        self.primary, self.understand, self.clock, self.chat = primary, understand, clock, chat
        self._struggling_until = 0.0

    def __getattr__(self, name: str):  # memory, llm, announce, stop_background, ... stay the real brain's
        return getattr(self.primary, name)

    def opening(self, ctx):
        return self.primary.opening(ctx)

    async def summarize(self, ctx, history):
        return await self.primary.summarize(ctx, history)

    def gemini_struggling(self) -> bool:
        from app.agents.gemini import out_for_now

        return bool(out_for_now()) or self.clock() < self._struggling_until

    async def respond(self, ctx, history, user_text: str):
        only = None if self.gemini_struggling() else INSTANT
        if reply := await self._command(ctx, user_text, online=True, only=only):
            yield reply
            return
        started, first = self.clock(), True
        async for out in self.primary.respond(ctx, history, user_text):
            if first and isinstance(out, str):
                first = False
                # "too many requests" for THIS command too: it may still be one we can do
                down = self._note(out, self.clock() - started)
                if down and (rescued := await self.offline_reply(ctx, user_text)):
                    yield rescued
                    return
            yield out

    def _note(self, first_reply: str, seconds: float) -> bool:
        """Remember a struggling Gemini; True when this reply only says the AI can't be reached."""
        from app.desktop.offline import _ai_down_messages

        down = first_reply.strip() in _ai_down_messages()
        if down or seconds > SLOW_TURN:
            if not self.gemini_struggling():
                log.info("Gemini %s: simple commands are done on the laptop for %.0f s",
                         "is down / at its limit" if down else f"took {seconds:.0f} s", STRUGGLE_FOR)
            self._struggling_until = self.clock() + STRUGGLE_FOR
        return down

    async def now(self, ctx, user_text: str) -> str | None:
        """One of the INSTANT commands, done at once; None if it isn't one."""
        return await self._command(ctx, user_text, online=True, only=INSTANT)

    def knows(self, user_text: str) -> bool:
        return enabled() and self.understand(user_text)["tool"] in INSTANT

    async def offline_reply(self, ctx, user_text: str) -> str | None:
        """No AI to ask: the command done here, or a few words back if it wasn't one; None if neither."""
        if done := await self._command(ctx, user_text, online=False):
            offline_chat.warm()  # so "thanks, how are you" after it doesn't wait for the model to load
            return done
        if ctx.direction != "local" or getattr(ctx, "task", None):
            return None
        return await self.chat(user_text, ctx.language or "en-IN", getattr(self.primary, "owner", "") or "")

    def _may_answer(self, ctx, user_text: str, new: bool = False) -> bool:
        """new: the words are a whole new command, so a question still waiting doesn't matter."""
        if not enabled() or ctx.direction != "local" or getattr(ctx, "task", None):
            return False
        p = self.primary
        get_pending = getattr(p, "_get_pending", None)
        if not new and callable(get_pending) and get_pending(ctx.call_id):  # "yes" to a question Gemini asked
            return False
        inbox = getattr(p, "_inboxes", {}).get(ctx.call_id)
        if inbox is not None and not inbox.closed:  # a request is still running: it joins that one
            return False
        from app.agents.clock_answers import clock_answer

        clock = p.clock() if callable(getattr(p, "clock", None)) else None
        if clock and clock_answer(user_text, ctx.language, clock, getattr(p, "owner_address", None)):
            return False  # "what's the time": Jarvis answers that itself
        return True

    async def _command(self, ctx, user_text: str, *, online: bool, only: frozenset | None = None) -> str | None:
        """Do the command if it's a simple one (and one of `only`), and say so; None: someone else's to answer."""
        try:
            if enabled() and _RESTART_ME.fullmatch(user_text.strip()):
                return await self._restart_me(ctx, user_text)
            if online and (asked := self.asks(user_text)):
                return await self._ask(ctx, user_text, asked)
            call = self.understand(user_text)
            if call["tool"] == "none" or call["tool"] in NEVER or (only is not None and call["tool"] not in only):
                return None
            if not self._may_answer(ctx, user_text) or await _locked(ctx):
                return None
            runner, tool = find_tool(self.primary, call["tool"])
            if tool is None or getattr(tool, "confirm", None):  # unknown here, or needs a yes: Gemini asks
                return None
            from app.agents.base import ToolCall

            tool_call = ToolCall(id="offline-brain", name=call["tool"], args=dict(call["args"]))
            log.info("on the laptop, no AI: %s -> %s %s", user_text, tool_call.name, tool_call.args)
            result = await runner._execute(tool_call)
            if isinstance(result, dict) and result.get("ask_owner"):  # "Which Edge profile should I open ...?"
                return str(result["ask_owner"])
            if online and isinstance(result, dict) and result.get("error"):
                log.info("%s failed (%s); the main AI tries", tool_call.name, str(result["error"])[:80])
                return None
            return await self._say(ctx, user_text, tool_call, result, online=online)
        except Exception:
            log.exception("the offline command step failed")
            return None

    async def _restart_me(self, ctx, user_text: str) -> str | None:
        """Jarvis restarts itself. A question still waiting is dropped first, so no later "yes" answers it."""
        if ctx.direction != "local" or getattr(ctx, "task", None):
            return None
        drop = getattr(self.primary, "drop_pending", None)
        if callable(drop):
            drop(ctx.call_id)
        runner, tool = find_tool(self.primary, "restart_jarvis")
        if tool is None:
            return None
        from app.agents.base import ToolCall

        call = ToolCall(id="offline-brain", name="restart_jarvis", args={})
        log.info("on the laptop, no AI: %s -> restart_jarvis", user_text)
        return await self._say(ctx, user_text, call, await runner._execute(call), online=False)

    def asks(self, user_text: str) -> dict | None:
        """The command, if it is one of ASKED_HERE said plainly."""
        if not enabled():
            return None
        if _QUIT.fullmatch(user_text.strip()):
            return {"tool": "quit_jarvis", "args": {}}
        call = self.understand(user_text)
        return call if asks_here(call, user_text) else None

    async def _ask(self, ctx, user_text: str, call: dict) -> str | None:
        """The tool's own "Close Chrome?", waiting for its yes exactly as if the AI had asked it."""
        ask = getattr(self.primary, "ask_owner", None)
        if not callable(ask) or not self._may_answer(ctx, user_text, new=True) or await _locked(ctx):
            return None
        question = ask(ctx.call_id, call["tool"], dict(call["args"]), user_text)
        if question:
            log.info("asked on the laptop, no AI: %s -> %s %s", user_text, call["tool"], call["args"])
            here = ASKED_HERE[call["tool"]][{"te": 1, "hi": 2}.get((ctx.language or "en")[:2], 0)]
            return here.format(**call["args"]) or question
        return None

    async def _say(self, ctx, user_text: str, call, result, *, online: bool) -> str:
        from app.agents.instant import DONE, instant_reply

        language = ctx.language or "en-IN"
        if fixed := instant_reply([(call, result)], language):
            return fixed
        if isinstance(result, dict) and result.get("error"):
            return f"Sorry, that didn't work: {result['error']}"
        llm = (getattr(self.primary, "call_llm", None) or getattr(self.primary, "llm", None)) if online else None
        if llm is not None:
            from app.agents.base import LLMMessage
            from app.agents.coordinator import LANGUAGE_NAMES

            prompt = (f"You are Jarvis, a voice assistant. The user said: {user_text!r}. The {call.name} tool was run "
                      f"and returned:\n{json.dumps(result, ensure_ascii=False, default=str)[:4000]}\n\nTell the user "
                      f"the outcome in one or two short spoken sentences in {LANGUAGE_NAMES.get(language, 'English')}. "
                      "No markdown. Don't mention tools.")
            try:
                reply = await llm.generate(system="Reply as Jarvis.", tools=[],
                                           messages=[LLMMessage(role="user", content=prompt)])
                if reply.text.strip():
                    return reply.text.strip()
            except Exception:
                log.debug("wording the result failed", exc_info=True)
        return DONE.get(language, "Done.")


async def _locked(ctx) -> bool:
    if getattr(ctx, "from_number", None) != "local":
        return False
    from app.tools._shell import session_locked

    try:
        return bool(await asyncio.to_thread(session_locked))
    except Exception:
        return True
