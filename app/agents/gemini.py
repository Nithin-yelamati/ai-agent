"""Gemini adapter (Hemanth): implements the `LLM` protocol from app/agents/base.py.

    llm = GeminiLLM.from_settings(get_settings())                 # specialists (cheap model)
    llm = GeminiLLM.from_settings(get_settings(), coordinator=True)  # coordinator model

It only translates: framework messages/tools -> Gemini contents/function declarations,
and the Gemini reply -> LLMResponse. The tool loop itself lives in ToolLoopAgent.

Try it with your own key (GEMINI_API_KEY in .env):

    python -m app.agents.gemini "what time is it, and what is 17 * 23?"
"""

from __future__ import annotations

import asyncio
import functools
import json
import logging
import time
import uuid
from collections import OrderedDict
from typing import Any

from google import genai
from google.genai import errors as genai_errors
from google.genai import types

from app.agents.base import LLMMessage, LLMResponse, ToolCall
from app.config import Settings

log = logging.getLogger(__name__)


def _short(exc: Exception) -> str:
    """'429 RESOURCE_EXHAUSTED' rather than Google's whole JSON error (a screenful per line in the log)."""
    code, status = getattr(exc, "code", None), getattr(exc, "status", None)
    return f"{code} {status}" if code and status else (str(exc).splitlines() or [type(exc).__name__])[0][:160]


def _retry_after(exc: Exception, default: float = 60.0) -> float:
    """Seconds Google asks to wait after a 429 ("Please retry in 37.39s"), else a minute. A per-minute limit is
    rested at most 5 minutes; today's limit until Google says it resets (up to two days)."""
    import re

    text = str(exc)
    m = re.search(r"'retryDelay': '(\d+)s'", text) or re.search(r"retry in (\d+(?:\.\d+)?)s", text)
    cap = 2 * 86400.0 if per_day(exc) else 300.0
    return min(max(float(m.group(1)), 1.0), cap) if m else default


def per_day(exc: Exception) -> bool:
    """A 429 for the free tier's requests per DAY (18 Dec: 500 a day, used up; it resets in ~22 h)."""
    text = str(exc)
    return "PerDay" in text or "per day" in text.lower()


class OutForToday(Exception):
    """Every Gemini model has used today's free requests: nothing is sent until one may answer again."""

    def __str__(self) -> str:
        return "429 RESOURCE_EXHAUSTED: today's free requests per day are used up"


_OUT = {"until": 0.0}  # every key out (shared by all GeminiLLM instances)
RECHECK_SECONDS = 600.0  # then ask once more: a fallback model's own limit may have reset
_KEY_OUT: dict[int, float] = {}  # key number -> when it may answer again (it used today's free requests)


def out_for_now() -> float:
    """Seconds until Gemini is asked again (0: ask it)."""
    return max(0.0, _OUT["until"] - time.monotonic())


def _key_free(number: int) -> bool:
    return time.monotonic() >= _KEY_OUT.get(number, 0.0)


# "Every model is out for today" survives a restart (18 Dec: after one, the first request asked all five models
# again, 11 s of 429s, before the backup answered). Kept per key: a new key in .env isn't blocked by the old one's day.
def _out_file():
    from app.tools._shell import data_dir

    return data_dir() / "gemini_out.json"


def _fingerprint(key: str) -> str:
    import hashlib

    return hashlib.sha256(key.encode()).hexdigest()[:12] if key else ""


def _save_out(fingerprint: str, seconds: float) -> None:
    if not fingerprint:
        return
    try:
        _out_file().write_text(json.dumps({"key": fingerprint, "until": time.time() + seconds}), encoding="utf-8")
    except OSError:
        pass


def _load_out(fingerprint: str) -> None:
    """At start: still out for today with this key? Then don't ask Gemini until it resets."""
    if not fingerprint:
        return
    try:
        saved = json.loads(_out_file().read_text(encoding="utf-8"))
    except (OSError, ValueError):
        return
    left = float(saved.get("until", 0)) - time.time() if saved.get("key") == fingerprint else 0
    if left > 0:
        _OUT["until"] = max(_OUT["until"], time.monotonic() + left)
        log.warning("Gemini: today's free requests were used up before the restart; not asking for %.0f min",
                    left / 60)


# Google's own marker for a function call that another model made (Groq first, then Gemini words the result).
NOT_OURS = b"skip_thought_signature_validator"


@functools.lru_cache(maxsize=8)
def _client(make: Any, key: str, timeout: float) -> Any:
    """One Google client for each key, shared by every GeminiLLM. Making one reads all the security certificates twice,
    1.2 s (19 Dec), and Jarvis made four: two while starting, two more while the first command waited."""
    return make(api_key=key, http_options=types.HttpOptions(timeout=int(timeout * 1000)))


class GeminiLLM:
    """One instance can be shared by all agents (it holds no per-conversation state
    except a small cache of thought signatures, keyed by tool-call id)."""

    max_signatures = 1024
    server_error_retries = 2  # "high demand" 503s usually pass within a few seconds
    retry_delay = 1.0  # then 2s: waits grow, so a short spike doesn't fail the request
    # Most calls answer in 1-3 s, but now and then one hangs for 20 s. If it hasn't answered by then, the same
    # request goes to the next model alongside it (a model that is stuck is stuck for the second request too, and the
    # other one has its own free requests), and whichever answers first is used. 18-19 Dec: 266 calls, 37 over 2.5 s.
    hedge_after = 2.5
    # Free tier, per model: the flash-lite models allow 15 requests a minute, the flash ones 5 (Google's 429s
    # say so). A 429 on the main model goes to the fallbacks, so together they allow about 35 a minute.
    # After the main model keeps answering 503 "high demand", use the fallback models first for this long
    # (other models have their own capacity), instead of waiting through retries on every request.
    fallback_for = 120.0
    thinking = ""  # "high": think longer before answering (app/agents/deep.py); "": the model's own choice

    def __init__(
        self,
        *,
        model: str,
        api_key: str = "",
        client: Any = None,
        temperature: float | None = None,
        timeout: float = 30.0,
        fallback_models: list[str] | tuple[str, ...] = (),
        backup_keys: list[str] | tuple[str, ...] = (),
        backup_clients: list[Any] | tuple[Any, ...] = (),
    ) -> None:
        def make(key: str) -> Any:
            return _client(genai.Client, key, timeout)

        if client is None:
            if not api_key:
                raise ValueError("GEMINI_API_KEY is not set (get a free key at aistudio.google.com)")
            client = make(api_key)
        backups = [*backup_clients, *(make(k) for k in dict.fromkeys(backup_keys) if k and k != api_key)]
        self.clients = [client, *backups]  # key 1, then the backup keys in order
        self.client = client
        self._key = 0
        # every key's fingerprint: "out for today" is remembered across restarts only for this same set of keys
        self._fingerprint = _fingerprint(",".join([api_key, *backup_keys])) if api_key else ""
        _load_out(self._fingerprint)
        self.model = model
        self.fallback_models = [m for m in dict.fromkeys(fallback_models) if m and m != model]
        self._main_down_until = 0.0
        self._main_out_for_day = False
        self._refused: dict[str, tuple[float, Exception]] = {}  # model at its limit -> until when, what Google said
        self.temperature = temperature
        # Newer Gemini models sign each function call; the signature must be sent back
        # with that call on the next turn. ToolCall has no field for it, so keep it here.
        self._signatures: OrderedDict[str, bytes] = OrderedDict()

    @classmethod
    def from_settings(cls, settings: Settings, *, coordinator: bool = False) -> GeminiLLM:
        model = (settings.gemini_coordinator_model if coordinator else "") or settings.gemini_model
        fallbacks = [m.strip() for m in settings.gemini_fallback_models.split(",")]
        if coordinator:  # the specialists' model has its own 500 free requests a day, the bigger ones only a few
            fallbacks.insert(0, settings.gemini_model)
        backups = [k.strip() for k in settings.gemini_backup_keys.split(",") if k.strip()]
        return cls(model=model, api_key=settings.gemini_api_key, fallback_models=fallbacks, backup_keys=backups)

    def _use_key(self) -> None:
        """The first key that hasn't used today's free requests. A newly chosen key starts with a clean slate:
        its models' limits are its own."""
        number = next((n for n in range(len(self.clients)) if _key_free(n)), self._key)
        if number != self._key:
            log.warning("Gemini: using key %d of %d", number + 1, len(self.clients))
            self._key, self.client = number, self.clients[number]
            self._main_down_until, self._main_out_for_day = 0.0, False
            self._refused.clear()

    # ---- LLM protocol --------------------------------------------------------

    async def generate(
        self, *, system: str, messages: list[LLMMessage], tools: list[dict]
    ) -> LLMResponse:
        config = types.GenerateContentConfig(
            system_instruction=system or None,
            tools=[types.Tool(function_declarations=[_declaration(t) for t in tools])] if tools else None,
            # We run tools ourselves in ToolLoopAgent; never let the SDK do it.
            automatic_function_calling=types.AutomaticFunctionCallingConfig(disable=True),
            temperature=self.temperature,
            thinking_config=types.ThinkingConfig(thinking_level=self.thinking) if self.thinking else None,
        )
        from app.agents import ai_usage

        if out_for_now() or ai_usage.capped("gemini"):
            raise OutForToday()  # nothing to gain from asking: every model said no for today (or the owner's cap)
        self._use_key()
        contents = self._contents(messages)
        plan = self._plan()
        error: Exception | None = None
        if not plan:  # every model is resting after a 429: asking again only costs time
            raise min(self._refused.values(), key=lambda r: r[0])[1]
        attempt = -1
        while attempt + 1 < len(plan):
            attempt += 1
            model = plan[attempt]
            try:
                response = await self._hedged(contents, config, model)
            except genai_errors.ServerError as exc:  # 5xx: Google had a hiccup. Not 429: retrying burns quota.
                error = exc
                if model == self.model and self.fallback_models and model not in plan[attempt + 1:]:
                    self._main_down_until = time.monotonic() + self.fallback_for
                if attempt + 1 < len(plan):
                    log.warning("Gemini server error on %s, retry %d of %d with %s", model, attempt + 1,
                                len(plan) - 1, plan[attempt + 1])
                    if plan[attempt + 1] == model:  # the same model: give the spike a moment
                        await asyncio.sleep(self.retry_delay * (attempt + 1))
                continue
            except genai_errors.ClientError as exc:
                limited = getattr(exc, "code", None) == 429
                if limited:
                    self._refused[model] = (time.monotonic() + _retry_after(exc), exc)
                if model == self.model:
                    if not (limited and self.fallback_models):
                        raise  # a bad request, or nowhere else to go: retrying won't help
                    # The free tier's limit is per model ("...PerProjectPerModel"): each fallback has its own.
                    # Rest the main model for as long as Google asks, and use the others meanwhile. Never the
                    # same model again now: that only burns quota.
                    self._main_down_until = time.monotonic() + _retry_after(exc)
                    self._main_out_for_day = per_day(exc)
                    log.warning("Gemini %s is at its %s limit; using %s for %.0f s", model,
                                "daily" if self._main_out_for_day else "per-minute",
                                ", ".join(self.fallback_models), _retry_after(exc))
                    plan = [m for m in plan[:attempt + 1] if m] + [m for m in self.fallback_models
                                                                   if m not in plan[:attempt + 1] and self._ready(m)]
                    error = exc
                    continue
                log.warning("Gemini fallback %s refused the request: %s", model, _short(exc))
                error = error or exc
                continue
            if model != self.model:
                log.info("answered by the fallback model %s", model)
            return self._parse(response)
        if self._main_out_for_day and time.monotonic() < self._main_down_until and getattr(error, "code", None) == 429:
            if len(self.clients) > 1:
                # This key is out for today: rest it until Google says it resets, then try the next key.
                _KEY_OUT[self._key] = time.monotonic() + min(_retry_after(error), 2 * 86400.0)
                if any(_key_free(n) for n in range(len(self.clients))):
                    log.warning("Gemini key %d has used today's free requests; trying the next key", self._key + 1)
                    return await self.generate(system=system, messages=messages, tools=tools)
                rest = max(RECHECK_SECONDS, _retry_after(error))  # daily limits all reset together
                _OUT["until"] = time.monotonic() + rest
                _save_out(self._fingerprint, rest)
                log.warning("Gemini: every key has used today's free requests")
                raise OutForToday() from error
            # Every model said "per day": the free daily limits all reset at the same time (midnight Pacific),
            # so wait for that (Google's retryDelay), not just 10 minutes; remembered across a restart.
            rest = max(RECHECK_SECONDS, _retry_after(error)) if per_day(error) else RECHECK_SECONDS
            _OUT["until"] = time.monotonic() + rest
            _save_out(self._fingerprint, rest)
            log.warning("Gemini: today's free requests are used up on every model; not asking again for %.0f min",
                        rest / 60)
            raise OutForToday() from error
        raise error

    def _ready(self, model: str) -> bool:
        """Not resting after a 429 (18 Dec: four models at their daily limit were each asked again, every time)."""
        return time.monotonic() >= self._refused.get(model, (0.0, None))[0]

    def _plan(self) -> list[str]:
        """_order without the models at their limit."""
        return [m for m in self._order() if self._ready(m)]

    def _order(self) -> list[str]:
        """Which model to try, in order. Normally the main model, retried; with fallback models its last
        try goes to each of them in turn; while the main one is overloaded, the fallbacks go first."""
        tries = self.server_error_retries + 1
        if not self.fallback_models:
            return [self.model] * tries
        if time.monotonic() < self._main_down_until:
            if self._main_out_for_day:  # out until tomorrow: asking it again only gets another 429
                return list(self.fallback_models)
            return [*self.fallback_models, self.model]
        return [self.model] * (tries - 1) + self.fallback_models

    async def _hedged(self, contents: list[types.Content], config: types.GenerateContentConfig, model: str = ""):
        """One request; if it is still waiting after hedge_after seconds, the same request to the next model
        races it. The first good answer wins; an error is raised only when both fail."""
        model = model or self.model

        def send(to: str = model) -> asyncio.Task:
            return asyncio.ensure_future(self.client.aio.models.generate_content(
                model=to, contents=contents, config=config))

        tasks = [send()]
        try:
            done, _ = await asyncio.wait(tasks, timeout=self.hedge_after)
            if done:
                return tasks[0].result()
            other = next((m for m in self.fallback_models if m != model and self._ready(m)), model)
            log.warning("%s hasn't answered in %.1fs; asking %s alongside", model, self.hedge_after, other)
            tasks.append(send(other))
            pending = set(tasks)
            while pending:
                done, pending = await asyncio.wait(pending, return_when=asyncio.FIRST_COMPLETED)
                for task in done:
                    if (error := task.exception()) is None:
                        return task.result()
                    if task is tasks[1] and other != model and getattr(error, "code", None) == 429:
                        self._refused[other] = (time.monotonic() + _retry_after(error), error)
            raise tasks[0].exception()  # this model's own problem: the helper's limit isn't this one's
        finally:
            for task in tasks:
                if not task.done():
                    task.cancel()

    # ---- framework -> Gemini -------------------------------------------------

    def _contents(self, messages: list[LLMMessage]) -> list[types.Content]:
        contents: list[types.Content] = []
        for m in messages:
            if m.role == "tool":
                part = types.Part(function_response=types.FunctionResponse(
                    id=m.tool_call_id, name=m.name or "", response=_as_dict(m.content)))
                # All results for one model turn go back together in a single content.
                if contents and contents[-1].role == "user" and _all_function_responses(contents[-1]):
                    contents[-1].parts.append(part)
                else:
                    contents.append(types.Content(role="user", parts=[part]))
            elif m.role == "assistant":
                parts: list[types.Part] = []
                if m.content:
                    parts.append(types.Part(text=m.content))
                # Gemini signs the first call of a step; a step with no signature at all was another model's
                ours = any(c.id in self._signatures for c in m.tool_calls)
                for c in m.tool_calls:
                    parts.append(types.Part(
                        function_call=types.FunctionCall(id=c.id, name=c.name, args=c.args),
                        thought_signature=self._signatures.get(c.id) if ours else NOT_OURS,
                    ))
                contents.append(types.Content(role="model", parts=parts or [types.Part(text="")]))
            else:
                shown = [types.Part.from_bytes(data=data, mime_type=kind) for kind, data in m.files]
                contents.append(types.Content(role="user", parts=[*shown, types.Part(text=m.content)]))
        return contents

    # ---- Gemini -> framework -------------------------------------------------

    def _parse(self, response: types.GenerateContentResponse) -> LLMResponse:
        text: list[str] = []
        calls: list[ToolCall] = []
        candidate = response.candidates[0] if response.candidates else None
        parts = (candidate.content.parts if candidate and candidate.content else None) or []
        for part in parts:
            if part.function_call is not None:
                fc = part.function_call
                call = ToolCall(id=fc.id or f"call_{uuid.uuid4().hex[:10]}", name=fc.name or "",
                                args=dict(fc.args or {}))
                if part.thought_signature:
                    self._remember(call.id, part.thought_signature)
                calls.append(call)
            elif part.text and not part.thought:
                text.append(part.text)

        usage = response.usage_metadata
        return LLMResponse(
            text="".join(text),
            tool_calls=calls,
            model=response.model_version or self.model,
            input_tokens=(usage.prompt_token_count or 0) if usage else 0,
            # thinking tokens are billed as output
            output_tokens=((usage.candidates_token_count or 0) + (usage.thoughts_token_count or 0))
            if usage else 0,
        )

    def _remember(self, call_id: str, signature: bytes) -> None:
        self._signatures[call_id] = signature
        while len(self._signatures) > self.max_signatures:
            self._signatures.popitem(last=False)


def _declaration(tool: dict) -> types.FunctionDeclaration:
    return types.FunctionDeclaration(
        name=tool["name"],
        description=tool.get("description", ""),
        parameters_json_schema=tool.get("parameters") or {"type": "object", "properties": {}},
    )


def _as_dict(content: str) -> dict:
    try:
        value = json.loads(content) if content else {}
    except json.JSONDecodeError:
        return {"result": content}
    return value if isinstance(value, dict) else {"result": value}


def _all_function_responses(content: types.Content) -> bool:
    return bool(content.parts) and all(p.function_response is not None for p in content.parts)


# ---- manual smoke test with a real key ----------------------------------------

async def _demo(question: str) -> None:  # pragma: no cover
    import datetime

    from app.agents.base import Task, Tool, ToolLoopAgent, UsageTracker, params
    from app.config import get_settings

    def now() -> dict:
        return {"now": datetime.datetime.now().strftime("%A %d %B %Y, %H:%M")}

    def multiply(a: float, b: float) -> dict:
        return {"product": a * b}

    usage = UsageTracker()
    agent = ToolLoopAgent(
        name="demo", description="demo", usage=usage,
        instructions="You are a voice assistant. Use tools when helpful. Reply in one short sentence.",
        tools=[
            Tool("get_time", "Current local date and time.", params(), now),
            Tool("multiply", "Multiply two numbers.",
                 params(["a", "b"], a={"type": "number"}, b={"type": "number"}), multiply),
        ],
        llm=GeminiLLM.from_settings(get_settings()),
    )
    result = await agent.run(Task(question))
    print(result.summary)
    print("tools:", result.data)
    print("usage:", usage.summary())


if __name__ == "__main__":  # pragma: no cover
    import asyncio
    import sys

    asyncio.run(_demo(" ".join(sys.argv[1:]) or "What time is it, and what is 17 times 23?"))
