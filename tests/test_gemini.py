"""Gemini adapter tests with a fake client (no API key, no network)."""

import asyncio

import pytest
from google.genai import errors as genai_errors
from google.genai import types

from app.agents.base import LLMMessage, Task, Tool, ToolCall, ToolLoopAgent, params
from app.agents.gemini import GeminiLLM
from app.config import Settings


class FakeModels:
    def __init__(self, *responses: types.GenerateContentResponse) -> None:
        self.responses = list(responses)
        self.requests: list[dict] = []

    async def generate_content(self, *, model, contents, config):
        self.requests.append({"model": model, "contents": contents, "config": config})
        return self.responses.pop(0)


class FakeClient:
    def __init__(self, *responses: types.GenerateContentResponse) -> None:
        self.models = FakeModels(*responses)
        self.aio = self


def reply(*parts: types.Part, prompt=12, out=5, thoughts=None) -> types.GenerateContentResponse:
    return types.GenerateContentResponse(
        candidates=[types.Candidate(content=types.Content(role="model", parts=list(parts)))],
        usage_metadata=types.GenerateContentResponseUsageMetadata(
            prompt_token_count=prompt, candidates_token_count=out, thoughts_token_count=thoughts),
        model_version="gemini-test-001",
    )


def fn_call(name: str, args: dict, id: str | None = "fc1", signature: bytes | None = None) -> types.Part:
    return types.Part(function_call=types.FunctionCall(id=id, name=name, args=args),
                      thought_signature=signature)


def run(coro):
    return asyncio.run(coro)


def generate(llm: GeminiLLM, messages, tools=None, system="sys"):
    return run(llm.generate(system=system, messages=messages, tools=tools or []))


# ---- construction ---------------------------------------------------------------


def test_requires_key_without_client():
    with pytest.raises(ValueError, match="GEMINI_API_KEY"):
        GeminiLLM(model="m")


def test_from_settings_picks_model(monkeypatch):
    built = {}
    monkeypatch.setattr(GeminiLLM, "__init__", lambda self, **kw: built.update(kw))
    s = Settings(gemini_api_key="k", gemini_model="cheap", gemini_coordinator_model="")
    GeminiLLM.from_settings(s, coordinator=True)
    assert built["model"] == "cheap"  # empty coordinator model falls back
    GeminiLLM.from_settings(Settings(gemini_api_key="k", gemini_model="cheap",
                                     gemini_coordinator_model="strong"), coordinator=True)
    assert built["model"] == "strong"
    GeminiLLM.from_settings(Settings(gemini_api_key="k", gemini_model="cheap",
                                     gemini_coordinator_model="strong"))
    assert built["model"] == "cheap"


# ---- Gemini -> framework ---------------------------------------------------------


def test_parses_text_and_usage():
    llm = GeminiLLM(model="m", client=FakeClient(reply(types.Part(text="Hello "), types.Part(text="there."),
                                                         prompt=12, out=5, thoughts=7)))
    r = generate(llm, [LLMMessage(role="user", content="hi")])
    assert r.text == "Hello there."
    assert r.tool_calls == []
    assert r.model == "gemini-test-001"
    assert (r.input_tokens, r.output_tokens) == (12, 12)  # thinking tokens count as output


def test_skips_thought_text():
    llm = GeminiLLM(model="m", client=FakeClient(reply(types.Part(text="secret plan", thought=True),
                                                         types.Part(text="Done."))))
    assert generate(llm, [LLMMessage(role="user", content="x")]).text == "Done."


def test_parses_parallel_tool_calls_and_fills_missing_ids():
    llm = GeminiLLM(model="m", client=FakeClient(reply(fn_call("a", {"x": 1}, id="id1"),
                                                         fn_call("b", {}, id=None))))
    r = generate(llm, [LLMMessage(role="user", content="x")])
    assert [(c.name, c.args) for c in r.tool_calls] == [("a", {"x": 1}), ("b", {})]
    assert r.tool_calls[0].id == "id1"
    assert r.tool_calls[1].id.startswith("call_")


def test_empty_response_is_safe():
    resp = types.GenerateContentResponse(candidates=[], usage_metadata=None)
    r = generate(GeminiLLM(model="m", client=FakeClient(resp)), [LLMMessage(role="user", content="x")])
    assert (r.text, r.tool_calls, r.input_tokens, r.output_tokens) == ("", [], 0, 0)
    assert r.model == "m"


# ---- framework -> Gemini ---------------------------------------------------------


def test_request_config():
    client = FakeClient(reply(types.Part(text="ok")))
    tool = {"name": "open_app", "description": "Open an app.",
            "parameters": {"type": "object", "properties": {"name": {"type": "string"}}, "required": ["name"]}}
    generate(GeminiLLM(model="gemini-x", client=client), [LLMMessage(role="user", content="x")],
             tools=[tool], system="be brief")
    req = client.models.requests[0]
    assert req["model"] == "gemini-x"
    cfg = req["config"]
    assert cfg.system_instruction == "be brief"
    assert cfg.automatic_function_calling.disable is True
    decl = cfg.tools[0].function_declarations[0]
    assert (decl.name, decl.description) == ("open_app", "Open an app.")
    assert decl.parameters_json_schema["required"] == ["name"]


def test_no_tools_and_no_system():
    client = FakeClient(reply(types.Part(text="ok")))
    generate(GeminiLLM(model="m", client=client), [LLMMessage(role="user", content="x")], system="")
    cfg = client.models.requests[0]["config"]
    assert cfg.tools is None and cfg.system_instruction is None


def test_tool_results_grouped_and_signature_sent_back():
    client = FakeClient(reply(fn_call("a", {}, id="c1", signature=b"sig1"), fn_call("b", {}, id="c2")),
                        reply(types.Part(text="ok")))
    llm = GeminiLLM(model="m", client=client)
    first = generate(llm, [LLMMessage(role="user", content="x")])

    messages = [
        LLMMessage(role="user", content="x"),
        LLMMessage(role="assistant", tool_calls=first.tool_calls),
        LLMMessage(role="tool", name="a", tool_call_id="c1", content='{"done": true}'),
        LLMMessage(role="tool", name="b", tool_call_id="c2", content='["not", "a dict"]'),
    ]
    generate(llm, messages)
    contents = client.models.requests[1]["contents"]
    assert [c.role for c in contents] == ["user", "model", "user"]  # both results in one content

    model_parts = contents[1].parts
    assert model_parts[0].thought_signature == b"sig1"
    assert model_parts[1].thought_signature is None

    responses = [p.function_response for p in contents[2].parts]
    assert [(r.id, r.name) for r in responses] == [("c1", "a"), ("c2", "b")]
    assert responses[0].response == {"done": True}
    assert responses[1].response == {"result": ["not", "a dict"]}


def test_non_json_tool_result_is_wrapped():
    client = FakeClient(reply(types.Part(text="ok")))
    generate(GeminiLLM(model="m", client=client), [
        LLMMessage(role="user", content="x"),
        LLMMessage(role="assistant", tool_calls=[ToolCall(id="c1", name="a")]),
        LLMMessage(role="tool", name="a", tool_call_id="c1", content="plain text"),
    ])
    part = client.models.requests[0]["contents"][2].parts[0]
    assert part.function_response.response == {"result": "plain text"}


def test_signature_cache_is_bounded():
    llm = GeminiLLM(model="m", client=FakeClient())
    llm.max_signatures = 2
    for i in range(3):
        llm._remember(f"c{i}", b"s")
    assert list(llm._signatures) == ["c1", "c2"]


# ---- end to end with the real tool loop ------------------------------------------


def test_works_inside_tool_loop():
    client = FakeClient(reply(fn_call("multiply", {"a": 17, "b": 23})),
                        reply(types.Part(text="17 times 23 is 391.")))
    agent = ToolLoopAgent(
        name="demo", description="demo", instructions="be brief", llm=GeminiLLM(model="m", client=client),
        tools=[Tool("multiply", "Multiply.", params(["a", "b"], a={"type": "number"}, b={"type": "number"}),
                    lambda a, b: {"product": a * b})],
    )
    result = run(agent.run(Task("what is 17 * 23?")))
    assert result.ok and result.summary == "17 times 23 is 391."
    assert result.data == {"multiply": {"product": 391}}
    sent = client.models.requests[1]["contents"][2].parts[0].function_response
    assert sent.response == {"product": 391}


# ---- retries ----------------------------------------------------------------------------


class FlakyModels(FakeModels):
    def __init__(self, errors, *responses):
        super().__init__(*responses)
        self.errors = list(errors)

    async def generate_content(self, *, model, contents, config):
        if self.errors:
            self.requests.append({"model": model})
            raise self.errors.pop(0)
        return await super().generate_content(model=model, contents=contents, config=config)


def flaky(errors, *responses) -> GeminiLLM:
    client = FakeClient()
    client.models = FlakyModels(errors, *responses)
    llm = GeminiLLM(model="m", client=client)
    llm.retry_delay = 0
    return llm


def server_error() -> genai_errors.ServerError:
    return genai_errors.ServerError(503, {"error": {"code": 503, "message": "overloaded", "status": "UNAVAILABLE"}})


def test_retries_once_on_server_error():
    llm = flaky([server_error()], reply(types.Part(text="ok")))
    assert generate(llm, [LLMMessage(role="user", content="x")]).text == "ok"
    assert len(llm.client.models.requests) == 2


def test_retries_twice_then_gives_up():
    llm = flaky([server_error(), server_error()], reply(types.Part(text="ok")))
    assert generate(llm, [LLMMessage(role="user", content="x")]).text == "ok"
    llm = flaky([server_error(), server_error(), server_error()], reply(types.Part(text="never")))
    with pytest.raises(genai_errors.ServerError):
        generate(llm, [LLMMessage(role="user", content="x")])
    assert len(llm.client.models.requests) == 3


def test_never_retries_rate_limits():
    err = genai_errors.ClientError(429, {"error": {"code": 429, "message": "quota", "status": "RESOURCE_EXHAUSTED"}})
    llm = flaky([err], reply(types.Part(text="never")))
    with pytest.raises(genai_errors.ClientError):
        generate(llm, [LLMMessage(role="user", content="x")])
    assert len(llm.client.models.requests) == 1


class SlowFirstModels(FakeModels):
    """The first request hangs (or fails after a while); later ones answer at once."""

    def __init__(self, *responses, first_error=None, all_fail=False):
        super().__init__(*responses)
        self.first_error, self.all_fail = first_error, all_fail
        self.cancelled = 0

    async def generate_content(self, *, model, contents, config):
        self.requests.append({"model": model})
        if len(self.requests) == 1 or self.all_fail:
            try:
                await asyncio.sleep(0.2 if (self.first_error or self.all_fail) else 30)
            except asyncio.CancelledError:
                self.cancelled += 1
                raise
            raise self.first_error or genai_errors.ServerError(
                503, {"error": {"code": 503, "message": "x", "status": "UNAVAILABLE"}})
        return self.responses.pop(0)


def hedged(models) -> GeminiLLM:
    client = FakeClient()
    client.models = models
    llm = GeminiLLM(model="m", client=client)
    llm.hedge_after, llm.retry_delay = 0.05, 0
    return llm


def test_a_hanging_call_is_asked_again_and_the_quick_answer_wins():
    llm = hedged(SlowFirstModels(reply(types.Part(text="fast"))))
    assert generate(llm, [LLMMessage(role="user", content="go back")]).text == "fast"
    assert len(llm.client.models.requests) == 2 and llm.client.models.cancelled == 1  # the slow one is dropped


def test_hedged_call_waits_for_the_other_when_one_fails():
    err = genai_errors.ServerError(503, {"error": {"code": 503, "message": "x", "status": "UNAVAILABLE"}})
    llm = hedged(SlowFirstModels(reply(types.Part(text="second")), first_error=err))
    assert generate(llm, [LLMMessage(role="user", content="x")]).text == "second"


def test_hedged_call_fails_only_when_every_try_fails():
    llm = hedged(SlowFirstModels(all_fail=True))
    with pytest.raises(genai_errors.ServerError):
        generate(llm, [LLMMessage(role="user", content="x")])
    assert len(llm.client.models.requests) == 6  # 3 tries, each with a second request alongside


def test_a_quick_call_is_sent_once():
    llm = hedged(SlowFirstModels())
    llm.client.models.requests.append({"model": "already"})  # not the first: answers at once
    llm.client.models.responses.append(reply(types.Part(text="ok")))
    assert generate(llm, [LLMMessage(role="user", content="x")]).text == "ok"
    assert len(llm.client.models.requests) == 2


# ---- fallback models ------------------------------------------------------------------------


def with_fallbacks(errors, *responses, fallbacks=("fb1", "fb2")) -> GeminiLLM:
    llm = flaky(errors, *responses)
    llm.fallback_models = list(fallbacks)
    return llm


def test_an_overloaded_model_hands_over_to_the_fallback(monkeypatch):
    import time as clock

    now = [100.0]
    monkeypatch.setattr(clock, "monotonic", lambda: now[0])
    llm = with_fallbacks([server_error(), server_error()], reply(types.Part(text="from fb1")),
                         reply(types.Part(text="next")), reply(types.Part(text="later")))
    assert generate(llm, [LLMMessage(role="user", content="x")]).text == "from fb1"
    assert [r["model"] for r in llm.client.models.requests] == ["m", "m", "fb1"]

    # while the main model is overloaded, the fallback goes first: no more waiting through retries
    assert generate(llm, [LLMMessage(role="user", content="y")]).text == "next"
    assert llm.client.models.requests[-1]["model"] == "fb1"

    now[0] += llm.fallback_for + 1  # two minutes later the main model is tried first again
    assert generate(llm, [LLMMessage(role="user", content="z")]).text == "later"
    assert llm.client.models.requests[-1]["model"] == "m"


def test_each_fallback_is_tried_in_order_then_the_error_is_raised():
    llm = with_fallbacks([server_error()] * 4, reply(types.Part(text="never")))
    with pytest.raises(genai_errors.ServerError):
        generate(llm, [LLMMessage(role="user", content="x")])
    assert [r["model"] for r in llm.client.models.requests] == ["m", "m", "fb1", "fb2"]


def test_a_fallback_that_refuses_the_request_doesnt_hide_the_real_error():
    bad = genai_errors.ClientError(400, {"error": {"code": 400, "message": "bad signature", "status": "INVALID"}})
    llm = with_fallbacks([server_error(), server_error(), bad], reply(types.Part(text="from fb2")))
    assert generate(llm, [LLMMessage(role="user", content="x")]).text == "from fb2"
    llm = with_fallbacks([server_error(), server_error(), bad], fallbacks=("fb1",))
    with pytest.raises(genai_errors.ServerError):  # the main model's 503, not the fallback's 400
        generate(llm, [LLMMessage(role="user", content="x")])


def rate_limited(retry="37.39") -> genai_errors.ClientError:
    return genai_errors.ClientError(429, {"error": {
        "code": 429, "status": "RESOURCE_EXHAUSTED",
        "message": f"Quota exceeded for metric: generate_content_free_tier_requests, limit: 15. Please retry in "
                   f"{retry}s.",
        "details": [{"@type": "type.googleapis.com/google.rpc.QuotaFailure", "violations": [
            {"quotaId": "GenerateRequestsPerMinutePerProjectPerModel-FreeTier"}]}]}})


def test_a_model_at_its_per_minute_limit_hands_over_to_the_fallback_and_rests(monkeypatch):
    """The free tier's limit is per model, so a fallback still has its own; the main model is never asked again
    at once (that burns quota) and rests for as long as Google asked."""
    now = [1000.0]
    monkeypatch.setattr("app.agents.gemini.time.monotonic", lambda: now[0])
    llm = with_fallbacks([rate_limited()], reply(types.Part(text="from fb1")), reply(types.Part(text="again fb1")),
                         reply(types.Part(text="main again")))
    assert generate(llm, [LLMMessage(role="user", content="x")]).text == "from fb1"
    assert [r["model"] for r in llm.client.models.requests] == ["m", "fb1"]
    assert generate(llm, [LLMMessage(role="user", content="y")]).text == "again fb1"  # resting: fallback first
    assert [r["model"] for r in llm.client.models.requests][-1] == "fb1"
    now[0] += 38  # Google said 37.39 s
    assert generate(llm, [LLMMessage(role="user", content="z")]).text == "main again"
    assert [r["model"] for r in llm.client.models.requests][-1] == "m"


def test_when_every_model_is_at_its_limit_the_rate_limit_is_raised():
    llm = with_fallbacks([rate_limited(), rate_limited(), rate_limited()], reply(types.Part(text="never")))
    with pytest.raises(genai_errors.ClientError) as err:
        generate(llm, [LLMMessage(role="user", content="x")])
    assert err.value.code == 429
    assert [r["model"] for r in llm.client.models.requests] == ["m", "fb1", "fb2"]  # each once, never twice


def test_retry_after_reads_googles_wait():
    from app.agents.gemini import _retry_after

    assert _retry_after(rate_limited("37.39")) == pytest.approx(37.39)
    assert _retry_after(RuntimeError("429 no hint")) == 60.0
    assert _retry_after(rate_limited("9000")) == 300.0  # capped


def test_fallback_models_come_from_settings(monkeypatch):
    built = {}
    monkeypatch.setattr(GeminiLLM, "__init__", lambda self, **kw: built.update(kw))
    GeminiLLM.from_settings(Settings(gemini_api_key="k", gemini_model="main",
                                     gemini_fallback_models="a, b,main"))
    assert built["fallback_models"] == ["a", "b", "main"]


def test_fallbacks_never_repeat_or_include_the_main_model():
    llm = GeminiLLM(model="main", client=FakeClient(), fallback_models=["a", "b", "main", "a", ""])
    assert llm.fallback_models == ["a", "b"]  # never itself, no repeats
    assert GeminiLLM(model="m", client=FakeClient()).fallback_models == []


def test_log_lines_are_short():
    from app.agents.gemini import _short

    assert _short(rate_limited()) == "429 RESOURCE_EXHAUSTED"
    assert _short(RuntimeError("line one\nline two")) == "line one"


# ---- 19 Dec: a stuck model, and models at their limit --------------------------------------------------------


def test_a_stuck_model_is_helped_by_another_one():
    llm = hedged(SlowFirstModels(reply(types.Part(text="fast"))))
    llm.fallback_models = ["other"]
    assert generate(llm, [LLMMessage(role="user", content="hi")]).text == "fast"
    assert [r["model"] for r in llm.client.aio.models.requests] == [llm.model, "other"]


def test_a_model_at_its_limit_isnt_asked_again_until_it_rests(monkeypatch):
    now = [1000.0]
    monkeypatch.setattr("app.agents.gemini.time.monotonic", lambda: now[0])
    llm = with_fallbacks([rate_limited()] * 3, reply(types.Part(text="back")))
    with pytest.raises(genai_errors.ClientError):
        generate(llm, [LLMMessage(role="user", content="hi")])
    asked = len(llm.client.aio.models.requests)
    assert asked == 3
    with pytest.raises(genai_errors.ClientError):  # at once, so the backup can answer
        generate(llm, [LLMMessage(role="user", content="hi")])
    assert len(llm.client.aio.models.requests) == asked
    now[0] += 301
    assert generate(llm, [LLMMessage(role="user", content="hi")]).text == "back"


def test_the_brain_falls_back_to_the_specialists_model_first():
    from app.config import Settings

    settings = Settings(gemini_api_key="k", gemini_model="small", gemini_coordinator_model="main",
                        gemini_fallback_models="big")
    assert GeminiLLM.from_settings(settings, coordinator=True).fallback_models == ["small", "big"]
    assert GeminiLLM.from_settings(settings).fallback_models == ["big"]


def test_one_google_client_for_each_key(monkeypatch):
    made = []
    monkeypatch.setattr("app.agents.gemini.genai.Client", lambda **kw: made.append(kw["api_key"]) or FakeClient())
    a, b = GeminiLLM(model="x", api_key="k1"), GeminiLLM(model="y", api_key="k1")
    other = GeminiLLM(model="x", api_key="k2")
    assert a.client is b.client and a.client is not other.client and made == ["k1", "k2"]


def test_the_helpers_refusal_is_not_the_main_models(monkeypatch):
    """The main model had a hiccup (503) while its helper was at today's limit: only the helper rests."""

    class Models(FakeModels):
        async def generate_content(self, *, model, contents, config):
            self.requests.append({"model": model})
            if model == "other":
                await asyncio.sleep(0.1)
                raise rate_limited()
            await asyncio.sleep(0.08)
            raise server_error()

    llm = hedged(Models())
    llm.fallback_models = ["other"]
    with pytest.raises(genai_errors.APIError):
        generate(llm, [LLMMessage(role="user", content="hi")])
    assert llm._ready(llm.model) and not llm._main_out_for_day and not llm._ready("other")
