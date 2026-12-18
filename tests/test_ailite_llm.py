"""AI Lite's online providers as the backup when Gemini can't answer (app/agents/ailite_llm.py). A fake gateway:
never the real AI Lite server or any provider."""

from __future__ import annotations

import asyncio
import json

import pytest
from google.genai import errors as genai_errors

from app.agents import ailite_llm
from app.agents.ailite_llm import AILiteLLM, NoBackup, WithBackup, from_openai, to_openai, with_ailite_backup
from app.agents.base import LLMMessage, LLMResponse, ToolCall


class Reply:
    def __init__(self, status: int, data: dict) -> None:
        self.status_code, self._data, self.text = status, data, json.dumps(data)

    def json(self) -> dict:
        return self._data

    def raise_for_status(self) -> None:
        if self.status_code >= 400:
            raise RuntimeError(self.status_code)


class Gateway:
    """/v1/models lists `models`; /v1/chat/completions answers per provider from `answers` (a dict or a status)."""

    def __init__(self, models, answers) -> None:
        self.models, self.answers, self.posts, self.gets = models, answers, [], 0

    async def get(self, url, headers):
        self.gets += 1
        assert url.endswith("/v1/models") and headers["Authorization"] == "Bearer k"
        return Reply(200, {"data": [{"id": "ailite-auto", "owned_by": "ailite"}] + [
            {"id": m, "owned_by": m.split("/")[0]} for m in self.models]})

    async def post(self, url, headers, json):
        assert url.endswith("/v1/chat/completions")
        self.posts.append(json)
        answer = self.answers[json["model"]]
        return Reply(answer, {"error": "limit"}) if isinstance(answer, int) else Reply(200, answer)


def completion(text="", calls=(), model="groq/llama-3.3-70b"):
    message = {"role": "assistant", "content": text or None}
    if calls:
        message["tool_calls"] = [{"id": f"c{i}", "type": "function",
                                  "function": {"name": n, "arguments": json.dumps(a)}}
                                 for i, (n, a) in enumerate(calls)]
    return {"model": model, "choices": [{"message": message}], "usage": {"prompt_tokens": 9, "completion_tokens": 3}}


def run(coro):
    return asyncio.run(coro)


TOOLS = [{"name": "set_volume", "description": "Set the volume", "parameters": {
    "type": "object", "properties": {"level": {"type": "integer"}}}}]


def test_messages_and_tools_go_over_as_openai_and_tool_calls_come_back():
    said = to_openai("sys", [
        LLMMessage(role="user", content="volume 30"),
        LLMMessage(role="assistant", tool_calls=[ToolCall(id="g1", name="set_volume", args={"level": 30})]),
        LLMMessage(role="tool", content='{"volume": 30}', tool_call_id="g1", name="set_volume"),
        LLMMessage(role="assistant", content="Set to 30."),
    ])
    assert said == [
        {"role": "system", "content": "sys"},
        {"role": "user", "content": "volume 30"},
        {"role": "assistant", "content": None, "tool_calls": [
            {"id": "g1", "type": "function", "function": {"name": "set_volume", "arguments": '{"level": 30}'}}]},
        {"role": "tool", "tool_call_id": "g1", "content": '{"volume": 30}'},
        {"role": "assistant", "content": "Set to 30."},
    ]
    r = from_openai(completion(calls=[("set_volume", {"level": 30})]))
    assert r.tool_calls == [ToolCall(id="c0", name="set_volume", args={"level": 30})] and r.text == ""
    assert (r.model, r.input_tokens, r.output_tokens) == ("groq/llama-3.3-70b", 9, 3)
    bad = completion(calls=[("set_volume", {})])
    bad["choices"][0]["message"]["tool_calls"][0]["function"]["arguments"] = "{not json"
    assert from_openai(bad).tool_calls[0].args == {}


def test_online_providers_only_in_ailites_order_and_a_failing_one_rests():
    now = [0.0]
    gw = Gateway(["ollama", "ollama/qwen3.5:4b", "groq", "groq/llama", "cerebras", "cerebras/llama"],
                 {"groq": 429, "cerebras": completion("Hello from Cerebras.", model="cerebras/llama")})
    llm = AILiteLLM("http://x", "k", client=gw, clock=lambda: now[0])
    out = run(llm.generate(system="s", messages=[LLMMessage(role="user", content="hi")], tools=TOOLS))
    assert out.text == "Hello from Cerebras." and [p["model"] for p in gw.posts] == ["groq", "cerebras"]
    assert gw.posts[0]["tools"][0] == {"type": "function", "function": TOOLS[0]}
    # groq rests for 5 minutes: not asked again meanwhile; the provider list isn't fetched every time
    run(llm.generate(system="s", messages=[LLMMessage(role="user", content="hi")], tools=[]))
    assert [p["model"] for p in gw.posts][2:] == ["cerebras"] and "tools" not in gw.posts[2] and gw.gets == 1
    now[0] += 301
    gw.answers["groq"] = completion("Groq is back.")
    assert run(llm.generate(system="s", messages=[LLMMessage(role="user", content="hi")], tools=[])).text == \
        "Groq is back."
    # everything failing, only the local model, or no key: NoBackup (the caller keeps Gemini's error)
    gw.answers = {"groq": 500, "cerebras": 503}
    with pytest.raises(NoBackup):
        run(llm.generate(system="s", messages=[LLMMessage(role="user", content="hi")], tools=[]))
    with pytest.raises(NoBackup):
        run(AILiteLLM("http://x", "k", client=Gateway(["ollama", "ollama/qwen"], {})).generate(
            system="s", messages=[], tools=[]))
    with pytest.raises(NoBackup):
        run(AILiteLLM("http://x", "", client=gw).generate(system="s", messages=[], tools=[]))


class Gemini:
    model = "gemini-3.5-flash-lite"

    def __init__(self, error=None) -> None:
        self.error, self.calls = error, 0

    async def generate(self, *, system, messages, tools):
        self.calls += 1
        if self.error:
            raise self.error
        return LLMResponse(text="from Gemini")


def limited(code=429):
    cls = genai_errors.ClientError if code < 500 else genai_errors.ServerError
    return cls(code, {"error": {"code": code, "message": "x", "status": "RESOURCE_EXHAUSTED"}})


@pytest.mark.parametrize("error", [limited(429), limited(503), "out_for_today", TimeoutError()])
def test_ailite_answers_only_when_gemini_cant(error):
    from app.agents.gemini import OutForToday

    error = OutForToday() if error == "out_for_today" else error
    gw = Gateway(["groq"], {"groq": completion("from AI Lite")})
    llm = WithBackup(Gemini(error), AILiteLLM("http://x", "k", client=gw))
    assert run(llm.generate(system="s", messages=[LLMMessage(role="user", content="hi")], tools=[])).text == \
        "from AI Lite"
    assert llm.model == "gemini-3.5-flash-lite"  # the rest is still Gemini's


def test_gemini_first_a_bad_request_isnt_sent_on_and_without_a_backup_gemini_s_error_stays():
    from app.agents.gemini import OutForToday

    gw = Gateway(["groq"], {"groq": completion("from AI Lite")})
    llm = WithBackup(Gemini(), AILiteLLM("http://x", "k", client=gw))
    assert run(llm.generate(system="s", messages=[], tools=[])).text == "from Gemini" and not gw.posts
    llm = WithBackup(Gemini(limited(400)), AILiteLLM("http://x", "k", client=gw))
    with pytest.raises(genai_errors.ClientError):
        run(llm.generate(system="s", messages=[], tools=[]))
    assert not gw.posts
    # no online provider: the same OutForToday as before, so Jarvis still says "today's free limit"
    llm = WithBackup(Gemini(OutForToday()), AILiteLLM("http://x", "k", client=Gateway(["ollama"], {})))
    with pytest.raises(OutForToday):
        run(llm.generate(system="s", messages=[], tools=[]))


def test_switched_on_by_the_ailite_key_and_off_by_setting(monkeypatch):
    gemini = Gemini()
    monkeypatch.delenv("AILITE_BACKUP", raising=False)
    monkeypatch.delenv("AILITE_KEY", raising=False)
    assert with_ailite_backup(gemini) is gemini
    monkeypatch.setenv("AILITE_KEY", "k")
    assert isinstance(with_ailite_backup(gemini), WithBackup)
    monkeypatch.setenv("AILITE_BACKUP", "off")
    assert with_ailite_backup(gemini) is gemini
    assert ailite_llm.LOCAL_PROVIDERS >= {"ollama"}
