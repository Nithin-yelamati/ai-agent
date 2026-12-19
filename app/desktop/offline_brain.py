"""Simple commands without Gemini: offline, and while Gemini struggles (Jai Surya).

    brain = LocalFirst(brain)

Gemini stays first. When it can't answer (no internet, today's limit used up, too slow lately), a simple command is
understood on the laptop by rules (app/desktop/offline_commands.py: no model, about 1 ms, nothing to download) and run
with Jarvis's own tools: the same argument checks, send limits and activity log as always.

Never from here: anything that asks first (Tool.confirm), anything in NEVER, several steps at once, anything while
Windows is locked, and anything not said at the laptop. Those wait for Gemini. OFFLINE_BRAIN=off switches it off.
"""

from __future__ import annotations

import asyncio
import json
import logging
import os
import time

from app.desktop.offline_commands import understand

log = logging.getLogger(__name__)

# After Gemini failed or was this slow, simple commands are done here first for STRUGGLE_FOR seconds.
SLOW_TURN = 8.0
STRUGGLE_FOR = 120.0
# Sending, closing, switching off: never without the AI that asks first (most of these have Tool.confirm too).
NEVER = frozenset({"send_to_my_phone", "shutdown_computer", "restart_computer", "sleep_computer", "close_app",
                   "set_wifi"})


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

    def __init__(self, primary, understand=understand, clock=time.monotonic) -> None:
        self.primary, self.understand, self.clock = primary, understand, clock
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
        if self.gemini_struggling() and (reply := await self._command(ctx, user_text, online=True)):
            yield reply
            return
        started, first = self.clock(), True
        async for out in self.primary.respond(ctx, history, user_text):
            if first and isinstance(out, str):
                first = False
                # "too many requests" for THIS command too: it may still be one we can do
                down = self._note(out, self.clock() - started)
                if down and (rescued := await self._command(ctx, user_text, online=False)):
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

    async def offline_reply(self, ctx, user_text: str) -> str | None:
        """No internet: the command done here and said with a fixed sentence, or None."""
        return await self._command(ctx, user_text, online=False)

    def _may_answer(self, ctx, user_text: str) -> bool:
        if not enabled() or ctx.direction != "local" or getattr(ctx, "task", None):
            return False
        from app.agents.instant import single_request

        if not single_request(user_text):
            return False
        p = self.primary
        get_pending = getattr(p, "_get_pending", None)
        if callable(get_pending) and get_pending(ctx.call_id):  # "yes" to a question Gemini asked
            return False
        inbox = getattr(p, "_inboxes", {}).get(ctx.call_id)
        if inbox is not None and not inbox.closed:  # a request is still running: it joins that one
            return False
        from app.agents.clock_answers import clock_answer

        clock = p.clock() if callable(getattr(p, "clock", None)) else None
        if clock and clock_answer(user_text, ctx.language, clock, getattr(p, "owner_address", None)):
            return False  # "what's the time": Jarvis answers that itself
        return True

    async def _command(self, ctx, user_text: str, *, online: bool) -> str | None:
        try:
            if not self._may_answer(ctx, user_text) or await _locked(ctx):
                return None
            call = self.understand(user_text)
            if call["tool"] == "none" or call["tool"] in NEVER:
                return None
            runner, tool = find_tool(self.primary, call["tool"])
            if tool is None or getattr(tool, "confirm", None):  # unknown here, or needs a yes: Gemini asks
                return None
            from app.agents.base import ToolCall

            tool_call = ToolCall(id="offline-brain", name=call["tool"], args=dict(call["args"]))
            log.info("on the laptop, no AI: %s -> %s %s", user_text, tool_call.name, tool_call.args)
            result = await runner._execute(tool_call)
            if online and isinstance(result, dict) and result.get("error"):
                log.info("%s failed (%s); the main AI tries", tool_call.name, str(result["error"])[:80])
                return None
            return await self._say(ctx, user_text, tool_call, result, online=online)
        except Exception:
            log.exception("the offline command step failed")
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
