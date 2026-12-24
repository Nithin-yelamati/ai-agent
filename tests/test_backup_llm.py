"""The free online providers behind Gemini (app/agents/backup_llm.py). A fake server: never a real provider."""

from __future__ import annotations

import asyncio
import json

import pytest
from google.genai import errors as genai_errors

from app.agents.backup_llm import (
    BackupLLM,
    NoBackup,
    Provider,
    WithBackup,
    from_openai,
    providers_from_env,
    to_openai,
    with_backup,
)
from app.agents.base import LLMMessage, LLMResponse, ToolCall


class Reply:
    def __init__(self, status: int, data: dict) -> None:
        self.status_code, self._data, self.text = status, data, json.dumps(data)

    def json(self) -> dict:
        return self._data


class Server:
    """Every provider at once: /models per address, /chat/completions answers per model (a dict, or a status)."""

    def __init__(self, answers, models=None, refusal="limit") -> None:
        self.answers, self.models, self.refusal, self.posts, self.gets = answers, models or {}, refusal, [], []

    async def get(self, url, headers):
        self.gets.append(url)
        offered = self.models.get(url.removesuffix("/models"))
        return Reply(404, {}) if offered is None else Reply(200, {"data": [{"id": m} for m in offered]})

    async def post(self, url, headers, json):
        assert url.endswith("/chat/completions") and headers["Authorization"].startswith("Bearer k")
        self.posts.append(json)
        answer = self.answers[json["model"]]
        return Reply(answer, {"error": self.refusal}) if isinstance(answer, int) else Reply(200, answer)


def two():
    return [Provider("groq", "https://g", "k1", ["big", "small"]), Provider("cerebras", "https://c", "k2", ["other"])]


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


def ask(llm, tools=()):
    return run(llm.generate(system="s", messages=[LLMMessage(role="user", content="hi")], tools=list(tools)))


def test_models_in_order_a_failed_one_rests_a_minute():
    now = [0.0]
    server = Server({"big": 429, "small": completion("from small", model="small"), "other": 500})
    llm = BackupLLM(two(), client=server, clock=lambda: now[0])
    out = ask(llm, TOOLS)
    assert out.text == "from small" and out.model == "groq/small"
    assert [p["model"] for p in server.posts] == ["big", "small"]
    assert server.posts[0]["tools"][0] == {"type": "function", "function": TOOLS[0]}
    ask(llm)  # big rests
    assert [p["model"] for p in server.posts][2:] == ["small"] and "tools" not in server.posts[2]
    now[0] += 61
    server.answers["big"] = completion("big is back")
    assert ask(llm).text == "big is back"
    server.answers = {"big": 413, "small": 429, "other": 503}
    with pytest.raises(NoBackup, match="too long.*limit.*503"):
        ask(llm)


def test_a_refused_key_or_network_skips_the_whole_provider():
    server = Server({"big": 403, "other": completion("from Cerebras", model="other")},
                    refusal="Access denied. Please check your network settings.")
    llm = BackupLLM(two(), client=server)
    assert ask(llm).text == "from Cerebras" and [p["model"] for p in server.posts] == ["big", "other"]
    server.answers["other"] = 401
    with pytest.raises(NoBackup):
        ask(llm)
    only = BackupLLM(two()[:1], client=Server({"big": 403}, refusal="check your network settings"))
    with pytest.raises(NoBackup, match="VPN"):
        ask(only)


def test_retired_models_are_dropped_once_before_the_first_use():
    server = Server({"small": completion("hi", model="small")}, models={"https://g": ["small", "new"]})
    llm = BackupLLM(two()[:1], client=server)
    ask(llm), ask(llm)
    assert [p["model"] for p in server.posts] == ["small", "small"] and server.gets == ["https://g/models"]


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
def test_the_backup_answers_only_when_gemini_cant(error):
    from app.agents.gemini import OutForToday

    error = OutForToday() if error == "out_for_today" else error
    llm = WithBackup(Gemini(error), BackupLLM(two(), client=Server({"big": completion("from the backup")})))
    assert ask(llm).text == "from the backup"
    assert llm.model == "gemini-3.5-flash-lite"  # the rest is still Gemini's


def test_gemini_first_a_bad_request_isnt_sent_on_and_with_no_backup_geminis_error_stays():
    from app.agents.gemini import OutForToday

    server = Server({"big": completion("from the backup"), "small": 500, "other": 500})
    assert ask(WithBackup(Gemini(), BackupLLM(two(), client=server))).text == "from Gemini" and not server.posts
    with pytest.raises(genai_errors.ClientError):
        ask(WithBackup(Gemini(limited(400)), BackupLLM(two(), client=server)))
    assert not server.posts
    server.answers["big"] = 500
    with pytest.raises(OutForToday):  # so Jarvis still says "today's free limit"
        ask(WithBackup(Gemini(OutForToday()), BackupLLM(two(), client=server)))


def test_keys_in_env_switch_it_on_in_order(monkeypatch):
    for name in ("GROQ", "CEREBRAS", "MISTRAL", "OPENROUTER"):
        monkeypatch.delenv(f"{name}_API_KEY", raising=False)
        monkeypatch.delenv(f"{name}_MODELS", raising=False)
    monkeypatch.delenv("BACKUP_LLM", raising=False)
    monkeypatch.delenv("LOCAL_LLM_MODELS", raising=False)
    gemini = Gemini()
    assert with_backup(gemini) is gemini  # no key: exactly as before
    monkeypatch.setenv("MISTRAL_API_KEY", "m")
    monkeypatch.setenv("GROQ_API_KEY", "g")
    monkeypatch.setenv("GROQ_MODELS", "a, b")
    assert [(p.name, p.key) for p in providers_from_env()] == [("groq", "g"), ("mistral", "m")]
    assert providers_from_env()[0].models == ["a", "b"]
    assert isinstance(with_backup(gemini), WithBackup)
    monkeypatch.setenv("BACKUP_LLM", "off")
    assert with_backup(gemini) is gemini
