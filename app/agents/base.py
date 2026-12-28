"""Shared building blocks for the three agents. See docs/AGENTS.md.

    Coordinator (Hemanth) ──ask_laptop_agent──────────▶ Laptop agent (Jai Surya)
                          ──ask_communication_agent───▶ Communication agent (Nithin)

Every agent is a ToolLoopAgent: an LLM plus a list of tools. The LLM decides
which tools to call; this module runs them (in parallel when the LLM asks for
several at once), feeds the results back, and stops when the LLM answers.

Nothing here depends on a specific LLM vendor. Gemini (or anything else) is
plugged in through the small `LLM` protocol below.
"""

from __future__ import annotations

import asyncio
import contextvars
import inspect
import json
import logging
import re
import time
import uuid
from collections.abc import Awaitable, Callable
from dataclasses import dataclass, field
from typing import Any, Protocol

log = logging.getLogger(__name__)

# ---- LLM interface (implemented once, e.g. app/agents/gemini.py) -----------


@dataclass
class ToolCall:
    id: str
    name: str
    args: dict[str, Any] = field(default_factory=dict)


@dataclass
class LLMMessage:
    role: str  # "user" | "assistant" | "tool"
    content: str = ""
    tool_calls: list[ToolCall] = field(default_factory=list)  # assistant asking for tools
    tool_call_id: str | None = None  # tool result: which call it answers
    name: str | None = None  # tool result: tool name
    files: list[tuple[str, bytes]] = field(default_factory=list)  # (type, content) shown with it: a photo, a scan


@dataclass
class LLMResponse:
    text: str = ""
    tool_calls: list[ToolCall] = field(default_factory=list)
    model: str = ""
    input_tokens: int = 0
    output_tokens: int = 0


class LLM(Protocol):
    async def generate(
        self, *, system: str, messages: list[LLMMessage], tools: list[dict]
    ) -> LLMResponse:
        """`tools` are JSON-schema function declarations: {"name", "description", "parameters"}."""
        ...


# ---- Tools ------------------------------------------------------------------

ToolHandler = Callable[..., Awaitable[Any] | Any]


@dataclass
class Tool:
    name: str
    description: str  # the LLM reads this to decide when to use the tool: be specific
    parameters: dict  # JSON schema: {"type": "object", "properties": {...}, "required": [...]}
    handler: ToolHandler
    confirm: str | None = None  # if set, ask the user first, e.g. "Call {to} and ask: {task}?"
    timeout: float = 30.0

    def declaration(self) -> dict:
        return {"name": self.name, "description": self.description, "parameters": self.parameters}


def params(required: list[str] | None = None, **properties: dict) -> dict:
    """Shorthand for a JSON-schema object: params(["to"], to={"type": "string", ...})."""
    return {"type": "object", "properties": properties, "required": required or []}


# ---- Agent interface ------------------------------------------------------------


@dataclass
class Task:
    instruction: str  # plain-language job, e.g. "open VS Code"
    context: dict = field(default_factory=dict)  # language, user_id, anything useful
    id: str = field(default_factory=lambda: uuid.uuid4().hex[:12])


@dataclass
class Confirmation:
    id: str
    question: str  # what to ask the user, e.g. "Call +9198... and ask: are you free at 6?"
    agent: str = ""


@dataclass
class AgentResult:
    ok: bool
    summary: str  # one or two short spoken-style sentences for the coordinator
    data: dict = field(default_factory=dict)  # structured results (tool outputs)
    needs_confirmation: Confirmation | None = None
    error: str | None = None

    def for_llm(self) -> dict:
        out: dict[str, Any] = {"ok": self.ok, "summary": self.summary}
        if self.data:
            out["data"] = self.data
        if self.needs_confirmation:
            out["needs_confirmation"] = {
                "confirmation_id": self.needs_confirmation.id,
                "question": self.needs_confirmation.question,
            }
        if self.error:
            out["error"] = self.error
        return out


class Agent(Protocol):
    name: str  # short id: "laptop", "communication"
    description: str  # what it can do; the coordinator reads this to decide where to send work

    async def run(self, task: Task) -> AgentResult: ...
    async def confirm(self, confirmation_id: str, approved: bool) -> AgentResult: ...


# ---- Usage tracking (one API key, so track cost per agent ourselves) -----------


@dataclass
class UsageTracker:
    calls: dict[str, int] = field(default_factory=dict)
    input_tokens: dict[str, int] = field(default_factory=dict)
    output_tokens: dict[str, int] = field(default_factory=dict)

    def record(self, agent: str, response: LLMResponse) -> None:
        self.calls[agent] = self.calls.get(agent, 0) + 1
        self.input_tokens[agent] = self.input_tokens.get(agent, 0) + response.input_tokens
        self.output_tokens[agent] = self.output_tokens.get(agent, 0) + response.output_tokens
        log.info("llm call agent=%s model=%s in=%d out=%d", agent, response.model,
                 response.input_tokens, response.output_tokens)
        from app.agents import ai_usage

        ai_usage.record(response.model, response.input_tokens, response.output_tokens)  # per day, kept in a file

    def summary(self) -> dict[str, dict[str, int]]:
        return {
            a: {"calls": n, "input_tokens": self.input_tokens.get(a, 0),
                "output_tokens": self.output_tokens.get(a, 0)}
            for a, n in self.calls.items()
        }


# ---- The tool loop every agent uses --------------------------------------------


@dataclass
class _Pending:
    messages: list[LLMMessage]
    calls: list[ToolCall]
    steps_left: int
    created: float = field(default_factory=time.monotonic)


class ToolLoopAgent:
    """LLM + tools. Subclass it, or construct it with a list of tools."""

    max_steps = 6  # LLM round-trips per task; stops runaway loops
    confirm_ttl = 300.0  # seconds a pending confirmation stays valid

    def __init__(
        self,
        *,
        name: str,
        description: str,
        instructions: str,
        tools: list[Tool],
        llm: LLM,
        usage: UsageTracker | None = None,
    ) -> None:
        self.name = name
        self.description = description
        self.instructions = instructions
        self.llm = llm
        self.usage = usage or UsageTracker()
        self.tools = {t.name: t for t in tools}
        self._pending: dict[str, _Pending] = {}
        from app.agents.outside_text import OUTSIDE_TEXT_RULE, wants_rule

        if wants_rule(self.tools):  # it reads pages / emails / the screen: that text is never an order
            self.instructions = self.instructions.rstrip() + "\n" + OUTSIDE_TEXT_RULE

    # public -----------------------------------------------------------------

    async def run(self, task: Task) -> AgentResult:
        prompt = task.instruction
        if task.context:
            prompt += "\n\nContext: " + json.dumps(task.context, ensure_ascii=False, default=str)
        return await self._loop([LLMMessage(role="user", content=prompt)], self.max_steps)

    async def confirm(self, confirmation_id: str, approved: bool) -> AgentResult:
        self._purge()
        pending = self._pending.pop(confirmation_id, None)
        if pending is None:
            return AgentResult(ok=False, summary="That request expired. Please ask again.",
                               error="unknown_or_expired_confirmation")
        if not approved:
            return AgentResult(ok=True, summary="Okay, I won't do that.", data={"cancelled": True})
        messages = pending.messages
        done = await self._run_tools(pending.calls, messages)
        return await self._loop(messages, pending.steps_left, {c.name: r for c, r in done}, ran=done)

    # loop -------------------------------------------------------------------

    def instant_reply(self, done: list[tuple[ToolCall, Any]]) -> str | None:
        """A finished reply for these tool results without another LLM call, or None (the default)."""
        return None

    def _what_was_done(self, ran: list[tuple[ToolCall, Any]]) -> str | None:
        """A reply from the tools' own results: the fixed one for them, else the last specialist's answer."""
        try:
            if said := self.instant_reply(ran):
                return said
        except Exception:
            log.debug("instant reply failed", exc_info=True)
        for _, result in reversed(ran):
            if isinstance(result, dict) and result.get("ok") and isinstance(result.get("summary"), str) \
                    and result["summary"].strip() and not result.get("needs_confirmation"):
                return result["summary"].strip()
        return None

    async def _loop(
        self, messages: list[LLMMessage], steps_left: int, data: dict[str, Any] | None = None,
        *, instant: bool = False, ran: list[tuple[ToolCall, Any]] | None = None,
    ) -> AgentResult:
        declarations = [t.declaration() for t in self.tools.values()]
        data = dict(data or {})
        first = True
        ran = list(ran or [])  # this turn's tools, for a reply if the AI fails after them
        while steps_left > 0:
            steps_left -= 1
            try:
                response = await self.llm.generate(system=self.instructions, messages=messages,
                                                   tools=declarations)
            except Exception as exc:
                if "429" in str(exc) or "RESOURCE_EXHAUSTED" in str(exc):  # a limit, not a bug: no traceback
                    log.warning("%s: LLM call refused: %s", self.name, str(exc).splitlines()[0][:160])
                else:
                    log.exception("%s: LLM call failed", self.name)
                if ran and (said := self._what_was_done(ran)):
                    # 18 Dec: the chat was opened, then the AI hit its limit before saying so, and the owner
                    # heard "used up today's free limit" for something that worked
                    log.info("%s: the AI couldn't word the reply; saying what was done", self.name)
                    return AgentResult(ok=True, summary=said, data=data)
                return AgentResult(ok=False, summary="Sorry, I couldn't reach the AI service.",
                                   error=f"llm_error: {exc}")
            self.usage.record(self.name, response)
            if not response.tool_calls:
                return AgentResult(ok=True, summary=response.text.strip(), data=data)

            messages.append(LLMMessage(role="assistant", content=response.text,
                                       tool_calls=response.tool_calls))
            risky = [c for c in response.tool_calls if c.name in self.tools and self.tools[c.name].confirm]
            if risky:
                return self._ask_first(messages, response.tool_calls, risky, steps_left)
            done = await self._run_tools(response.tool_calls, messages)
            ran.extend(done)
            for call, result in done:
                data[call.name] = result
            if instant and first and (reply := self.instant_reply(done)):
                return AgentResult(ok=True, summary=reply, data=data)
            first = False
        return AgentResult(ok=False, summary="Sorry, that took too many steps. Try asking more simply.",
                           data=data, error="max_steps")

    def _ask_first(self, messages, calls, risky, steps_left) -> AgentResult:
        from app.tools import share

        self._purge()
        for n, call in enumerate(calls):  # a file's path as a message becomes the file; a made-up browser is dropped
            if any(call is r for r in risky):
                ready = share.prepare(call, self.tools)
                if isinstance(ready, str):  # "I couldn't find that video. Which file should I send?"
                    return AgentResult(ok=True, summary=ready)
                calls[n] = ready
        risky = [c for c in calls if c.name in self.tools and self.tools[c.name].confirm]
        from app.agents import recent

        done = [c for c in risky if c.name in ALREADY_DONE and recent.just_did(c.name, c.args or {})]
        said = ""
        if done:  # "Close Spotify?" right after Spotify was closed: say so, never ask again (26 Dec)
            calls = [c for c in calls if not any(c is d for d in done)]
            risky = [c for c in risky if not any(c is d for d in done)]
            said = " ".join(ALREADY_DONE[c.name].format(**{"name": "it", **(c.args or {})}) for c in done)
            if not risky:
                return AgentResult(ok=True, summary=said, data={"already_done": [c.name for c in done]})
        cid = uuid.uuid4().hex[:10]
        self._pending[cid] = _Pending(messages=messages, calls=calls, steps_left=steps_left)
        questions = [share.question(c, _format(self.tools[c.name].confirm, c.args)) for c in risky]
        question = " ".join(filter(None, [said, " Also, ".join(questions)]))
        return AgentResult(ok=True, summary=question,
                           needs_confirmation=Confirmation(id=cid, question=question, agent=self.name))

    async def _run_tools(self, calls: list[ToolCall], messages: list[LLMMessage]):
        failed = _failed_calls(messages)

        async def run(call: ToolCall) -> dict:
            repeat = failed.get(_call_key(call))
            if repeat and (repeat["times"] >= 2 or "timed out" not in repeat["error"]):
                log.info("%s: not repeating %s, it already failed the same way", self.name, call.name)
                return {"error": f"This exact {call.name} call already failed ({repeat['error'][:200]}). Don't "
                                 "repeat it: try a different way if there is one (another tool, other words, another "
                                 "site or app), or tell the owner plainly what didn't work and what is left."}
            return await self._execute(call)

        results = await asyncio.gather(*(run(c) for c in calls))  # in parallel
        for call, result in zip(calls, results, strict=True):
            messages.append(LLMMessage(role="tool", name=call.name, tool_call_id=call.id,
                                       content=json.dumps(result, ensure_ascii=False, default=str)))
        return list(zip(calls, results, strict=True))

    async def _execute(self, call: ToolCall) -> dict:
        from app.agents.narrate import STEP_SAY

        if (say := STEP_SAY.get()) is not None and call.name in self.tools:  # "Opening Chrome." as it starts
            say(call.name, call.args or {})
        result = await self._execute_one(call)
        if call.name in self.tools:  # what the assistant did, for "what did you do today?" (local file)
            from app.agents import activity

            activity.record(self.name, call.name, call.args or {}, result)
            from app.agents import recent

            recent.note(call.name, call.args or {}, result)  # so "the same to Daddy" means something
            if (steps := STEPS.get()) is not None:  # a routine keeps what it has done (routines.py checkpoints)
                steps.append((call.name, dict(call.args or {}), result))
        return result

    async def _execute_one(self, call: ToolCall) -> dict:
        tool = self.tools.get(call.name)
        if tool is None:
            return {"error": f"unknown tool {call.name!r}; available: {sorted(self.tools)}"}
        from app.agents.locked import refusal

        if (refused := refusal(call.name)) is not None:  # a voice at the locked laptop: harmless tools only
            return refused
        args, problem = _check_args(tool, call.args or {})
        if problem:
            return {"error": problem}
        if (unasked := said_for(call.name)) is not None:
            return {"error": unasked}
        from app.agents import limits

        if (twice := limits.duplicate(call.name, args)) is not None:  # exactly this was just sent
            log.warning("%s: %s refused, the same message was just sent", self.name, call.name)
            return twice
        if (capped := limits.check(call.name)) is not None:  # too many sends this hour: stop a runaway
            limits.forget_last(call.name)
            log.warning("%s: %s refused, hourly send limit reached", self.name, call.name)
            return capped
        started = time.monotonic()
        outcome = {"tool": call.name, "error": "it was interrupted"}
        if call.name in limits.KINDS and (sends := SENDS.get()) is not None:
            sends.append(outcome)  # so "Sent it" is never said for a message that didn't go
        try:
            out = tool.handler(**args)
            if inspect.isawaitable(out):
                out = await asyncio.wait_for(out, timeout=tool.timeout)
        except asyncio.CancelledError:  # interrupted: the question still stands, so its "yes" may send it after all
            limits.forget_last(call.name)
            raise
        except TimeoutError:
            outcome["error"] = f"{call.name} timed out"
            limits.refund(call.name)
            return {"error": f"{call.name} timed out after {tool.timeout:.0f}s"}
        except Exception as exc:
            outcome["error"] = str(exc)
            limits.refund(call.name)
            log.exception("%s: tool %s failed", self.name, call.name)
            return {"error": f"{call.name} failed: {exc}"}
        finally:
            log.info("tool agent=%s tool=%s took=%.2fs", self.name, call.name, time.monotonic() - started)
        outcome["error"] = str(out["error"]) if isinstance(out, dict) and out.get("error") else ""
        if outcome["error"]:
            limits.refund(call.name)  # not sent: doesn't count
            log.info("tool %s didn't work: %s", call.name, str(out["error"])[:160])
        from app.agents.outside_text import label

        return label(call.name, out if isinstance(out, dict) else {"result": out})  # where outside text came from

    def _purge(self) -> None:
        now = time.monotonic()
        for cid in [k for k, p in self._pending.items() if now - p.created > self.confirm_ttl]:
            del self._pending[cid]


# The tools a routine ran, in order, with their results: what is done if it has to be tried again (run_routine).
STEPS: contextvars.ContextVar[list | None] = contextvars.ContextVar("routine_steps", default=None)

# Done a moment ago: asking again is a slip, so it is said instead (recent.just_did).
ALREADY_DONE = {"close_app": "{name} is already closed.", "close_tab": "That tab is already closed."}

# What the owner said for the request being handled (the coordinator sets it). Some tools only make sense when
# the words ask for them: a mis-heard "Hajar20." was once saved with remember (18 Dec log).
SAID: contextvars.ContextVar[str] = contextvars.ContextVar("owner_said", default="")
SENDS: contextvars.ContextVar[list | None] = contextvars.ContextVar("sends", default=None)  # of this request: {"tool", "error"}  # noqa: E501
ANSWERING: contextvars.ContextVar[bool] = contextvars.ContextVar("owner_answering", default=False)  # to our question
MUST_SAY = {
    "play_youtube": r"play|song|music|video|youtube|watch|listen|put on|movie|trailer|sing|bhajan|ప్లే|పాట|వీడియో|యూట్యూబ్|పెట్టు|పెట్టండి|వినిపించ|చూడ|"  # noqa: E501
                    r"चला|गाना|गाने|गीत|वीडियो|यूट्यूब|बजा|लगा|सुना|paata|pata|gaana|gana|baja|chala|laga|pettu",
    "remember": r"remember|save|note|keep in mind|don'?t forget|గుర్తు|సేవ్|నోట్|याद|सेव|नोट|yaad|gurthu",
    "delete_whatsapp_message": r"delete|remove|unsend|erase|take (?:it )?back|డిలీట్|తీసేయ్|తీసెయ్|తొలగించ|हटा|डिलीट|मिटा",
}


def said_for(tool: str) -> str | None:
    """None if the owner's words fit `tool` (or aren't known); else why it shouldn't run."""
    need, said = MUST_SAY.get(tool), SAID.get()
    # A "yes" to our own question: the words were checked when it was asked (24 Dec: "Delete your WhatsApp message
    # in the chat with <contact>?" "Yes." was refused, because "Yes." has no "delete" in it).
    if need and said and not ANSWERING.get() and not re.search(need, said, re.IGNORECASE):
        return f"The owner didn't ask for {tool} (they said {said[:80]!r}): don't do it; answer what they said."
    return None


# Search text in a script the owner doesn't use is a model slip, not a request: asked in Telugu for
# "బుట్ట బొమ్మ", Gemini once searched YouTube for "Бутта Бомма" (Cyrillic). The owner speaks English,
# Telugu and Hindi; a search in another script finds the wrong thing.
SEARCH_ARGS = ("query", "topic")
OWNER_SCRIPTS = ("LATIN", "TELUGU", "DEVANAGARI")


def foreign_script(text: str) -> str | None:
    """The first script in `text` that isn't one of OWNER_SCRIPTS (e.g. "CYRILLIC"), else None."""
    import unicodedata

    for ch in text:
        if ch.isalpha():
            script = unicodedata.name(ch, "").split(" ")[0]
            if script and script not in OWNER_SCRIPTS:
                return script
    return None


def _call_key(call: ToolCall) -> str:
    return call.name + json.dumps(call.args or {}, sort_keys=True, ensure_ascii=False, default=str)


def _failed_calls(messages: list[LLMMessage]) -> dict[str, dict]:
    """Calls in this conversation whose result was an error: key -> {"times": n, "error": first error}.
    Read from the messages themselves, so it holds across a confirmation too."""
    calls: dict[str, ToolCall] = {}  # the latest assistant turn's calls: ids may repeat across turns
    failed: dict[str, dict] = {}
    for m in messages:
        if m.role == "assistant":
            calls = {c.id: c for c in (m.tool_calls or [])}
            continue
        if m.role != "tool" or m.tool_call_id not in calls:
            continue
        try:
            result = json.loads(m.content or "{}")
        except ValueError:
            continue
        if isinstance(result, dict) and result.get("error"):
            entry = failed.setdefault(_call_key(calls[m.tool_call_id]), {"times": 0, "error": str(result["error"])})
            entry["times"] += 1
    return failed


def _check_args(tool: Tool, args: dict) -> tuple[dict, str | None]:
    props = tool.parameters.get("properties", {})
    missing = [r for r in tool.parameters.get("required", []) if r not in args]
    if missing:
        return {}, f"missing required argument(s) for {tool.name}: {missing}"
    for key in SEARCH_ARGS:
        value = args.get(key)
        script = foreign_script(value) if isinstance(value, str) else None
        if script:
            return {}, (f"the {key} {value!r} is in {script.title()} letters, which the owner doesn't use. Write it "
                        f"in English letters (as it's known, e.g. the song's usual name) or in the owner's own "
                        f"script, and call {tool.name} again.")
    return {k: v for k, v in args.items() if k in props}, None  # drop invented arguments


def _format(template: str, args: dict) -> str:
    class Safe(dict):
        def __missing__(self, key: str) -> str:
            return "?"

    return template.format_map(Safe(args))


# ---- Delegation: the coordinator calls other agents as tools ---------------------


class AgentRegistry:
    def __init__(self) -> None:
        self.agents: dict[str, Agent] = {}
        self._confirm_owner: dict[str, str] = {}  # confirmation id -> agent name

    def register(self, agent: Agent) -> None:
        self.agents[agent.name] = agent

    def delegation_tools(self) -> list[Tool]:
        """Tools for the coordinator: ask_<agent>_agent for each agent, plus confirm_action."""
        tools = [self._ask_tool(agent) for agent in self.agents.values()]
        tools.append(Tool(
            name="confirm_action",
            description="After the user answers a confirmation question from another agent, "
                        "pass their answer here. approved=true only if the user clearly said yes.",
            parameters=params(["confirmation_id", "approved"],
                              confirmation_id={"type": "string"}, approved={"type": "boolean"}),
            handler=self._confirm,
            timeout=120.0,  # after a yes, the agent carries on (a web task can take a while)
        ))
        return tools

    def _ask_tool(self, agent: Agent) -> Tool:
        async def handler(instruction: str) -> dict:
            result = await agent.run(Task(instruction=instruction))
            if result.needs_confirmation:
                self._confirm_owner[result.needs_confirmation.id] = agent.name
            return result.for_llm()

        return Tool(
            name=f"ask_{agent.name}_agent",
            description=f"{agent.description} Give a complete, self-contained instruction.",
            parameters=params(["instruction"], instruction={"type": "string"}),
            handler=handler,
            timeout=getattr(agent, "ask_timeout", 90.0),
        )

    async def _confirm(self, confirmation_id: str, approved: bool) -> dict:
        owner = self._confirm_owner.pop(confirmation_id, None)
        if owner is None:
            return {"ok": False, "error": "unknown confirmation_id"}
        result = await self.agents[owner].confirm(confirmation_id, approved)
        if result.needs_confirmation:
            self._confirm_owner[result.needs_confirmation.id] = owner
        return result.for_llm()
