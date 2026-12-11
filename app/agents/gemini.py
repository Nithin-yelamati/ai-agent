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
import json
import logging
import uuid
from collections import OrderedDict
from typing import Any

from google import genai
from google.genai import errors as genai_errors
from google.genai import types

from app.agents.base import LLMMessage, LLMResponse, ToolCall
from app.config import Settings

log = logging.getLogger(__name__)


class GeminiLLM:
    """One instance can be shared by all agents (it holds no per-conversation state
    except a small cache of thought signatures, keyed by tool-call id)."""

    max_signatures = 1024
    server_error_retries = 2  # "high demand" 503s usually pass within a few seconds
    retry_delay = 1.0  # then 2s: waits grow, so a short spike doesn't fail the request

    def __init__(
        self,
        *,
        model: str,
        api_key: str = "",
        client: Any = None,
        temperature: float | None = None,
        timeout: float = 30.0,
    ) -> None:
        if client is None:
            if not api_key:
                raise ValueError("GEMINI_API_KEY is not set (get a free key at aistudio.google.com)")
            client = genai.Client(api_key=api_key,
                                  http_options=types.HttpOptions(timeout=int(timeout * 1000)))
        self.client = client
        self.model = model
        self.temperature = temperature
        # Newer Gemini models sign each function call; the signature must be sent back
        # with that call on the next turn. ToolCall has no field for it, so keep it here.
        self._signatures: OrderedDict[str, bytes] = OrderedDict()

    @classmethod
    def from_settings(cls, settings: Settings, *, coordinator: bool = False) -> GeminiLLM:
        model = (settings.gemini_coordinator_model if coordinator else "") or settings.gemini_model
        return cls(model=model, api_key=settings.gemini_api_key)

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
        )
        contents = self._contents(messages)
        for attempt in range(self.server_error_retries + 1):
            try:
                response = await self.client.aio.models.generate_content(
                    model=self.model, contents=contents, config=config
                )
                break
            except genai_errors.ServerError:  # 5xx: Google had a hiccup. Not 429: retrying burns quota.
                if attempt == self.server_error_retries:
                    raise
                log.warning("Gemini server error, retry %d of %d", attempt + 1, self.server_error_retries)
                await asyncio.sleep(self.retry_delay * (attempt + 1))
        return self._parse(response)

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
                for c in m.tool_calls:
                    parts.append(types.Part(
                        function_call=types.FunctionCall(id=c.id, name=c.name, args=c.args),
                        thought_signature=self._signatures.get(c.id),
                    ))
                contents.append(types.Content(role="model", parts=parts or [types.Part(text="")]))
            else:
                contents.append(types.Content(role="user", parts=[types.Part(text=m.content)]))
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
