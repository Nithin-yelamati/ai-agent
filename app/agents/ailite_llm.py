"""AI Lite's online models as Jarvis's backup brain (Jai Surya).

Gemini's free tier allows 500 requests a day per project (18 Dec: used up by 15:49, and everything but the quick
commands stopped). AI Lite's gateway (/v1/chat/completions, OpenAI-style, tools included) reaches the free online
providers whose keys are saved in AI Lite (Groq, Cerebras, Mistral, OpenRouter, ...), each with its own limit.

    llm = with_ailite_backup(GeminiLLM.from_settings(settings))

Gemini answers as before; only when it can't (today's limit used up, rate limited, Google down) does the same
request go to AI Lite, one online provider after another. AI Lite's local model (Ollama) is never used here: it is
too slow and too small to choose among Jarvis's tools (it already handles the simple commands, app/desktop/ailite.py).
With no online provider set up in AI Lite, nothing changes: Gemini's own error is raised as before.

Settings (Jarvis's .env): AILITE_URL, AILITE_KEY (already there for the brain); AILITE_BACKUP=off switches it off.
"""

from __future__ import annotations

import json
import logging
import os
import time
import uuid
from typing import Any

from app.agents.base import LLMMessage, LLMResponse, ToolCall

log = logging.getLogger(__name__)

LOCAL_PROVIDERS = {"ollama", "lmstudio", "llamacpp", "local"}  # on this laptop: not a backup for the tool loop
PROVIDERS_FOR = 300.0  # seconds the list of AI Lite's providers is kept before asking again
REST_FOR = 60.0  # a provider that failed rests this long: Groq's limits are per minute (18 Dec: 5 min was too long)
TIMEOUT = 30.0


class NoBackup(Exception):
    """AI Lite has no online provider to answer (or isn't running): the caller keeps Gemini's error."""


class AILiteLLM:
    """The LLM protocol over AI Lite's gateway, online providers only, tried in AI Lite's order."""

    def __init__(self, url: str = "", key: str = "", *, client: Any = None, clock=time.monotonic) -> None:
        self.url = (url or os.environ.get("AILITE_URL", "") or "http://127.0.0.1:8000").rstrip("/")
        self.key = key or os.environ.get("AILITE_KEY", "")
        self.client = client
        self.clock = clock
        self._providers: list[str] = []
        self._providers_at = -PROVIDERS_FOR
        self._resting: dict[str, float] = {}

    def _http(self):
        if self.client is None:
            import httpx

            self.client = httpx.AsyncClient(timeout=TIMEOUT)
        return self.client

    async def providers(self) -> list[str]:
        """AI Lite's online providers that have a key, in AI Lite's order (asked at most every 5 minutes)."""
        if self.clock() - self._providers_at < PROVIDERS_FOR:
            return self._providers
        self._providers_at = self.clock()
        try:
            r = await self._http().get(f"{self.url}/v1/models", headers=self._headers())
            r.raise_for_status()
            names = [m["id"] for m in r.json().get("data", []) if m.get("owned_by") == m.get("id")]
        except Exception as exc:  # not running, old version, bad key: no backup for now
            log.info("AI Lite backup unavailable: %s", str(exc)[:120])
            names = []
        self._providers = [n for n in names if n not in LOCAL_PROVIDERS and n != "ailite-auto"]
        return self._providers

    def _headers(self) -> dict:
        return {"Authorization": f"Bearer {self.key}"}

    async def generate(self, *, system: str, messages: list[LLMMessage], tools: list[dict]) -> LLMResponse:
        if not self.key:
            raise NoBackup("AILITE_KEY is not set")
        ready = [p for p in await self.providers() if self.clock() >= self._resting.get(p, 0.0)]
        if not ready:
            raise NoBackup("no online provider in AI Lite")
        body: dict[str, Any] = {"messages": to_openai(system, messages)}
        if tools:
            body["tools"] = [{"type": "function", "function": {
                "name": t["name"], "description": t.get("description", ""),
                "parameters": t.get("parameters") or {"type": "object", "properties": {}}}} for t in tools]
        errors = []
        for provider in ready:
            try:
                r = await self._http().post(f"{self.url}/v1/chat/completions", headers=self._headers(),
                                            json={**body, "model": provider})
                if r.status_code != 200:
                    raise RuntimeError(f"{r.status_code} {r.text[:160]}")
                response = from_openai(r.json())
            except Exception as exc:
                self._resting[provider] = self.clock() + REST_FOR
                errors.append(f"{provider}: {str(exc)[:120]}")
                log.warning("AI Lite %s couldn't answer: %s", provider, str(exc)[:160])
                continue
            log.info("answered by AI Lite %s", response.model or provider)
            return response
        raise NoBackup("; ".join(errors))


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
    return LLMResponse(text=message.get("content") or "", tool_calls=calls, model=data.get("model", "ailite"),
                       input_tokens=usage.get("prompt_tokens", 0), output_tokens=usage.get("completion_tokens", 0))


def gemini_cant_answer(exc: Exception) -> bool:
    """Today's limit, a rate limit, Google down or not answering: worth asking AI Lite. Not a bad request."""
    from google.genai import errors as genai_errors

    from app.agents.gemini import OutForToday

    if isinstance(exc, OutForToday | genai_errors.ServerError | TimeoutError):
        return True
    if isinstance(exc, genai_errors.ClientError):
        return getattr(exc, "code", None) == 429
    return type(exc).__name__ in {"ConnectError", "ReadTimeout", "ConnectTimeout"}


class WithBackup:
    """Gemini first; AI Lite's online providers when Gemini can't answer. Anything else is Gemini's."""

    def __init__(self, primary, backup: AILiteLLM) -> None:
        self.primary = primary
        self.backup = backup

    def __getattr__(self, name: str):  # model, fallback_models, ... stay Gemini's
        return getattr(self.primary, name)

    async def generate(self, *, system: str, messages: list[LLMMessage], tools: list[dict]) -> LLMResponse:
        try:
            return await self.primary.generate(system=system, messages=messages, tools=tools)
        except Exception as exc:
            if not gemini_cant_answer(exc):
                raise
            try:
                return await self.backup.generate(system=system, messages=messages, tools=tools)
            except NoBackup:
                raise exc from None


def with_ailite_backup(llm, backup: AILiteLLM | None = None):
    """llm with AI Lite as its backup, if Jarvis has an AI Lite key and AILITE_BACKUP isn't off."""
    if not os.environ.get("AILITE_KEY") or os.environ.get("AILITE_BACKUP", "on").strip().lower() in (
            "off", "0", "false", "no"):
        return llm
    return WithBackup(llm, backup or AILiteLLM())
