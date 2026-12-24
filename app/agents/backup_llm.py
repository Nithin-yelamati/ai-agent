"""Free online models as Jarvis's backup when Gemini can't answer (Jai Surya).

Gemini's free tier allows 500 requests a day per project (18 Dec: used up by 15:49, and everything but the quick
commands stopped). Groq and others have free tiers too, each with its own limits and an OpenAI-style API.

    llm = with_backup(GeminiLLM.from_settings(settings))

Gemini answers as before; only when it can't (today's limit used up, rate limited, Google down) does the same
request go to the providers set in .env, one model after another. A model that fails rests for a minute.
Models on the laptop are used here only when the owner names them (LOCAL_LLM_MODELS): most are too slow and too
small to choose among Jarvis's tools (simple commands have their own brain, app/desktop/offline_brain.py). With
nothing set, Gemini's own error is raised as before.

Settings (.env): GROQ_API_KEY, optional CEREBRAS_API_KEY, MISTRAL_API_KEY, OPENROUTER_API_KEY; XAI_API_KEY (Grok) is
paid, so it also needs BACKUP_PAID=on; <NAME>_MODELS changes a provider's models (comma-separated, tried in order);
LOCAL_LLM_MODELS (and LOCAL_LLM_URL) adds models running on the laptop itself (Ollama), last; BACKUP_LLM=off switches
it all off. A provider is never used without its own setting in .env: that is the owner's choice of who sees a request.
"""

from __future__ import annotations

import asyncio
import json
import logging
import os
import re
import time
import uuid
from dataclasses import dataclass, field
from typing import Any

from app.agents.base import LLMMessage, LLMResponse, ToolCall

log = logging.getLogger(__name__)

# name -> (address, models tried in order). Checked against the provider's own list before the first use, so a
# retired model is dropped instead of failing every time (Dec 2026: Groq retired its llama-3.x models).
PROVIDERS = {
    "groq": ("https://api.groq.com/openai/v1", "openai/gpt-oss-120b,qwen/qwen3.8-27b,openai/gpt-oss-20b"),
    "cerebras": ("https://api.cerebras.ai/v1", "gpt-oss-120b,llama3.1-8b"),
    "mistral": ("https://api.mistral.ai/v1", "mistral-small-latest"),
    "openrouter": ("https://openrouter.ai/api/v1", "meta-llama/llama-3.3-70b-instruct:free"),
    "xai": ("https://api.x.ai/v1", "grok-4-fast-non-reasoning,grok-3-mini"),  # paid: no free tier
}
PAID = frozenset({"xai"})  # used only with BACKUP_PAID=on: a key added for something else never costs money here
# On the laptop itself (Ollama or any OpenAI-style server), only when the owner names the models in LOCAL_LLM_MODELS:
# nothing leaves the laptop, but it is slow on most laptops, so it comes last. LOCAL_LLM_URL if it isn't Ollama's
# usual port. (Not OLLAMA_MODELS: Ollama itself uses that name for the folder its models are kept in.)
LOCAL_URL = "http://localhost:11434/v1"
# Tokens a model takes in a minute on the free tier, question and answer together (None: not known). Corrected from
# what the provider itself says ("Limit 8000, Requested 8312", x-ratelimit-limit-tokens).
LIMITS = {"openai/gpt-oss-120b": 8000, "openai/gpt-oss-20b": 8000, "qwen/qwen3.8-27b": 6000}
ANSWER_TOKENS = 700  # room kept for the answer (and the thinking before it)
REST_FOR = 60.0  # a model that failed rests this long: the free limits are mostly per minute
MODELS_FOR = 6 * 3600.0  # seconds a provider's list of models is trusted
TIMEOUT = 30.0
KEEP_OPEN = 90.0
SILENT_AFTER = 6.0  # seconds without any answer from Gemini (two of its models asked): the backup is asked too


class NoBackup(Exception):
    """No backup provider could answer (or none has a key): the caller keeps Gemini's error."""


@dataclass
class Provider:
    name: str
    url: str
    key: str
    models: list[str]
    checked_at: float | None = None
    resting: dict[str, float] = field(default_factory=dict)  # model ("" = the whole provider) -> until
    limits: dict[str, int] = field(default_factory=dict)  # model -> tokens a minute
    used: dict[str, list[tuple[float, int]]] = field(default_factory=dict)  # model -> (when, tokens) of the last minute


def providers_from_env() -> list[Provider]:
    out = []
    paid = os.environ.get("BACKUP_PAID", "").strip().lower() in ("on", "1", "true", "yes")
    for name, (url, models) in PROVIDERS.items():
        key = os.environ.get(f"{name.upper()}_API_KEY", "").strip()
        if key and (name not in PAID or paid):
            chosen = os.environ.get(f"{name.upper()}_MODELS", "").strip() or models
            out.append(Provider(name, url, key, [m.strip() for m in chosen.split(",") if m.strip()]))
    if models := os.environ.get("LOCAL_LLM_MODELS", "").strip():
        url = os.environ.get("LOCAL_LLM_URL", "").strip().rstrip("/") or LOCAL_URL
        out.append(Provider("local", url, "local", [m.strip() for m in models.split(",") if m.strip()]))
    return out


class BackupLLM:
    """The LLM protocol over the providers with a key, in order; each one's models in order."""

    def __init__(self, providers: list[Provider] | None = None, *, client: Any = None, clock=time.monotonic,
                 owner: str = "", address: str = "") -> None:
        self.owner, self.address = owner, address  # for the short prompt
        self.providers = providers_from_env() if providers is None else providers
        self.client = client
        self.clock = clock

    def _http(self):
        if self.client is None:
            import httpx

            # kept open between two things the owner says (httpx's 5 s meant a new one nearly every time: ~60 ms)
            self.client = httpx.AsyncClient(timeout=TIMEOUT, limits=httpx.Limits(keepalive_expiry=KEEP_OPEN))
        return self.client

    async def _drop_retired(self, p: Provider) -> None:
        if p.checked_at is not None and self.clock() - p.checked_at < MODELS_FOR:
            return
        p.checked_at = self.clock()
        try:
            r = await self._http().get(f"{p.url}/models", headers=_headers(p))
            if r.status_code != 200:
                return  # the request itself will say what's wrong
            offered = {str(m.get("id", "")) for m in r.json().get("data", [])}
        except Exception as exc:
            log.debug("backup %s: no model list (%s)", p.name, str(exc)[:120])
            return
        gone = [m for m in p.models if m not in offered]
        if offered and gone:
            log.warning("backup %s no longer offers %s", p.name, ", ".join(gone))
            p.models = [m for m in p.models if m in offered]

    def has_room(self, *, system: str, messages: list[LLMMessage], tools: list[dict]) -> bool:
        """Could the first provider's first model take this request now, within its free minute?"""
        from app.agents.compact import compact, size

        if not self.providers or not self.providers[0].models:
            return False
        p = self.providers[0]
        if self._rests(p, "") or self._rests(p, p.models[0]):
            return False
        left = self._room(p, p.models[0])
        return left is None or size(*compact(system, messages, tools, owner=self.owner, address=self.address)
                                    ) + ANSWER_TOKENS <= left

    async def generate(self, *, system: str, messages: list[LLMMessage], tools: list[dict],
                       only_first: bool = False) -> LLMResponse:
        """only_first: just the first provider's first model (app/agents/fast_first.py: the others aren't quicker)."""
        from app.agents.compact import compact, size

        system, messages, tools = compact(system, messages, tools, owner=self.owner, address=self.address)
        need = size(system, messages, tools) + ANSWER_TOKENS
        body: dict[str, Any] = {"messages": to_openai(system, messages), "max_tokens": ANSWER_TOKENS}
        if tools:
            body["tools"] = [{"type": "function", "function": {
                "name": t["name"], "description": t.get("description", ""),
                "parameters": t.get("parameters") or {"type": "object", "properties": {}}}} for t in tools]
        errors = []
        from app.agents import ai_usage

        for p in self.providers[:1] if only_first else self.providers:
            if self._rests(p, ""):
                continue
            if ai_usage.capped(p.name):  # the owner's own cap for today
                errors.append(f"{p.name}: today's cap reached")
                continue
            await self._drop_retired(p)
            for model in list(p.models)[:1] if only_first else list(p.models):
                if self._rests(p, model):
                    errors.append(f"{p.name}/{model}: resting")
                    continue
                if (left := self._room(p, model)) is not None and need > left:
                    errors.append(f"{p.name}/{model}: needs about {need} tokens, {left} left this minute")
                    log.info("backup %s/%s skipped: needs about %d tokens, %d left", p.name, model, need, left)
                    continue
                refused, rest = False, REST_FOR
                try:
                    r = await self._http().post(f"{p.url}/chat/completions", headers=_headers(p),
                                                json={**body, "model": model, **_extras(model)})
                    self._learn_limit(p, model, r)
                    if r.status_code != 200:
                        refused = r.status_code in (401, 403)  # the key or the network: every model says the same
                        rest = _rest_for(r)
                        raise RuntimeError(_why(r.status_code, r.text))
                    response = from_openai(r.json())
                    spent = response.input_tokens + response.output_tokens
                    p.used.setdefault(model, []).append((self.clock(), spent or need))
                except Exception as exc:
                    why = (str(exc) or type(exc).__name__)[:160]
                    p.resting["" if refused else model] = self.clock() + rest
                    errors.append(f"{p.name}/{model}: {why}")
                    log.warning("backup %s/%s couldn't answer: %s", p.name, model, why)
                    if refused:
                        break
                    continue
                response.model = f"{p.name}/{response.model or model}"
                log.info("answered by %s %s", "the quick AI" if only_first else "the backup", response.model)
                return response
        raise NoBackup("; ".join(errors) or "no backup provider is ready")

    def _rests(self, p: Provider, model: str) -> bool:
        return self.clock() < p.resting.get(model, float("-inf"))

    def _room(self, p: Provider, model: str) -> int | None:
        """Tokens this model still takes in this minute, or None if its limit isn't known."""
        limit = p.limits.get(model, LIMITS.get(model))
        if limit is None:
            return None
        recent = [(at, n) for at, n in p.used.get(model, []) if self.clock() - at < 60]
        p.used[model] = recent
        return limit - sum(n for _, n in recent)

    @staticmethod
    def _learn_limit(p: Provider, model: str, r: Any) -> None:
        said = (getattr(r, "headers", None) or {}).get("x-ratelimit-limit-tokens", "")
        if not str(said).isdigit() and r.status_code in (413, 429):
            m = re.search(r"tokens per minute[^.]*?Limit (\d+)", r.text)
            said = m.group(1) if m else ""
        if str(said).isdigit() and int(said) > 0:
            p.limits[model] = int(said)


def _extras(model: str) -> dict:
    return {"reasoning_effort": "low"} if "gpt-oss" in model else {}  # it thinks in tokens too: short answers need few


def _rest_for(r: Any) -> float:
    """How long the model asked to be left alone; a request it couldn't read (400) isn't its limit."""
    if r.status_code == 400:
        return 0.0
    after = str((getattr(r, "headers", None) or {}).get("retry-after", ""))
    return min(max(float(after), 1.0), 600.0) if re.fullmatch(r"\d+(\.\d+)?", after) else REST_FOR


def _headers(p: Provider) -> dict:
    return {"Authorization": f"Bearer {p.key}"}


def _why(status: int, text: str) -> str:
    if status == 403 and "network" in text.lower():  # 18 Dec: Groq on a VPN; the key was fine
        return "403 refused this network (is a VPN on?)"
    names = {401: "the key isn't accepted", 403: "not allowed", 413: "the request is too long for this model",
             429: "at its limit"}
    return f"{status} {names.get(status, text[:120])}"


def to_openai(system: str, messages: list[LLMMessage]) -> list[dict]:
    out: list[dict] = [{"role": "system", "content": system}] if system else []
    for m in messages:
        if m.role == "tool":
            out.append({"role": "tool", "tool_call_id": m.tool_call_id or "call", "content": m.content or ""})
        elif m.role == "assistant" and m.tool_calls:
            out.append({"role": "assistant", "content": m.content or None, "tool_calls": [
                {"id": c.id or "call", "type": "function",
                 "function": {"name": c.name, "arguments": json.dumps(c.args or {}, ensure_ascii=False)}}
                for c in m.tool_calls]})
        else:
            out.append({"role": "assistant" if m.role == "assistant" else "user", "content": m.content or ""})
    return out


def from_openai(data: dict) -> LLMResponse:
    message = (data.get("choices") or [{}])[0].get("message") or {}
    calls = []
    for c in message.get("tool_calls") or []:
        fn = c.get("function") or {}
        try:
            args = json.loads(fn.get("arguments") or "{}")
        except json.JSONDecodeError:
            args = {}
        calls.append(ToolCall(id=c.get("id") or f"call_{uuid.uuid4().hex[:8]}", name=fn.get("name", ""),
                              args=args if isinstance(args, dict) else {}))
    usage = data.get("usage") or {}
    return LLMResponse(text=message.get("content") or "", tool_calls=calls, model=data.get("model", ""),
                       input_tokens=usage.get("prompt_tokens", 0), output_tokens=usage.get("completion_tokens", 0))


def gemini_cant_answer(exc: Exception) -> bool:
    """Today's limit, a rate limit, Google down or not answering: worth asking the backup. Not a bad request."""
    from google.genai import errors as genai_errors

    from app.agents.gemini import OutForToday

    if isinstance(exc, OutForToday | genai_errors.ServerError | TimeoutError):
        return True
    if isinstance(exc, genai_errors.ClientError):
        return getattr(exc, "code", None) == 429
    return type(exc).__name__ in {"ConnectError", "ReadTimeout", "ConnectTimeout"}


class WithBackup:
    """Gemini first; the backup providers when Gemini can't answer, or says nothing. Anything else is Gemini's."""

    def __init__(self, primary, backup: BackupLLM, silent_after: float = SILENT_AFTER) -> None:
        self.primary = primary
        self.backup = backup
        self.silent_after = silent_after

    def __getattr__(self, name: str):  # model, fallback_models, ... stay Gemini's
        return getattr(self.primary, name)

    async def generate(self, *, system: str, messages: list[LLMMessage], tools: list[dict]) -> LLMResponse:
        request = {"system": system, "messages": messages, "tools": tools}
        gemini = asyncio.ensure_future(self.primary.generate(**request))
        backup: asyncio.Future | None = None
        try:
            await asyncio.wait({gemini}, timeout=self.silent_after)
            if not gemini.done():
                log.warning("no answer from Gemini in %.0fs; asking the backup alongside", self.silent_after)
                backup = asyncio.ensure_future(self.backup.generate(**request))
                await asyncio.wait({gemini, backup}, return_when=asyncio.FIRST_COMPLETED)
                if not gemini.done() and backup.exception() is None:
                    return backup.result()
            try:
                return await gemini
            except Exception as exc:
                if not gemini_cant_answer(exc):
                    raise
                try:
                    return await (backup or self.backup.generate(**request))
                except NoBackup:
                    raise exc from None
        finally:
            for task in (gemini, backup):
                if task is not None and not task.done():
                    task.cancel()
                elif task is not None and not task.cancelled():
                    task.exception()  # looked at, so asyncio doesn't complain about the one not needed


def with_backup(llm, backup: BackupLLM | None = None):
    """llm with the free providers behind it, if any has a key and BACKUP_LLM isn't off."""
    if os.environ.get("BACKUP_LLM", "on").strip().lower() in ("off", "0", "false", "no"):
        return llm
    backup = backup or BackupLLM()
    return WithBackup(llm, backup) if backup.providers else llm
