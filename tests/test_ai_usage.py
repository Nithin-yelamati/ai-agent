"""AI use counted per day and model, in a file in the (test) data dir; optional providers only with their settings."""

import asyncio
import json
from datetime import date

import pytest

from app.agents import ai_usage, backup_llm
from app.agents.base import LLMResponse, UsageTracker
from app.tools._shell import data_dir

DAY = date(2026, 12, 24)


def test_provider_names():
    assert ai_usage.provider("gemini-3.5-flash-lite") == "gemini"
    assert ai_usage.provider("groq/openai/gpt-oss-120b") == "groq"
    assert ai_usage.provider("ollama/llama3.2") == "ollama"
    assert ai_usage.provider("") == "unknown"


def test_counts_survive_in_a_file_and_old_days_go():
    ai_usage.record("gemini-3.5-flash-lite", 100, 10, today=date(2026, 11, 1))  # more than 30 days before DAY
    ai_usage.record("gemini-3.5-flash-lite", 100, 10, today=DAY)
    ai_usage.record("gemini-3.1-flash-lite", 50, 5, today=DAY)
    ai_usage.record("groq/openai/gpt-oss-120b", 30, 3, today=DAY)
    data = json.loads((data_dir() / "ai_usage.json").read_text(encoding="utf-8"))
    assert list(data) == ["2026-12-24"]
    day = ai_usage.day_summary(DAY)
    assert day["providers"]["gemini"] == {"calls": 2, "in": 150, "out": 15, "limit": 500, "left": 498}
    assert day["providers"]["groq"] == {"calls": 1, "in": 30, "out": 3}


def test_warns_once_near_the_daily_limit(monkeypatch):
    monkeypatch.setenv("AI_DAILY_LIMITS", "gemini=5, groq=x")
    monkeypatch.setattr(ai_usage, "_warned", set())
    said = [ai_usage.record("gemini-3.5-flash-lite", today=DAY) for _ in range(6)]
    assert said[:3] == [None, None, None]
    assert said[3] == "I've used 4 of about 5 Gemini requests today."
    assert said[4:] == [None, None]  # once a day is enough
    assert ai_usage.limits() == {"gemini": 5}


def test_every_ai_answer_is_counted():
    UsageTracker().record("coordinator", LLMResponse(text="hi", model="gemini-3.5-flash-lite", input_tokens=7,
                                                     output_tokens=2))
    assert ai_usage.day_summary()["providers"]["gemini"]["calls"] == 1


def test_the_tool_says_it_plainly():
    assert asyncio.run(ai_usage.ai_usage_today())["said"] == "No AI was used that day."
    ai_usage.record("gemini-3.5-flash-lite", 10, 1)
    ai_usage.record("groq/openai/gpt-oss-120b", 10, 1)
    out = asyncio.run(ai_usage.ai_usage_today("today"))
    assert out["calls"] == 2 and out["said"] in ("Gemini 1 requests of about 500 (499 left); Groq 1 requests.",
                                                 "Groq 1 requests; Gemini 1 requests of about 500 (499 left).")
    assert "error" in asyncio.run(ai_usage.ai_usage_today("someday"))


def test_a_broken_file_starts_again():
    (data_dir() / "ai_usage.json").write_text("not json", encoding="utf-8")
    ai_usage.record("gemini-3.5-flash-lite", today=DAY)
    assert ai_usage.day_summary(DAY)["providers"]["gemini"]["calls"] == 1


def test_grok_and_local_models_only_with_their_settings(monkeypatch):
    for name in ("GROQ", "CEREBRAS", "MISTRAL", "OPENROUTER", "XAI"):
        monkeypatch.delenv(f"{name}_API_KEY", raising=False)
    monkeypatch.delenv("LOCAL_LLM_MODELS", raising=False)
    monkeypatch.delenv("BACKUP_PAID", raising=False)
    monkeypatch.setenv("OLLAMA_MODELS", r"D:\ollama\models")  # Ollama's own folder setting: not ours
    assert backup_llm.providers_from_env() == []
    monkeypatch.setenv("XAI_API_KEY", "test-key")
    assert backup_llm.providers_from_env() == []  # paid: a key alone isn't enough
    monkeypatch.setenv("BACKUP_PAID", "on")
    monkeypatch.setenv("LOCAL_LLM_MODELS", "llama3.2, qwen3")
    found = {p.name: p for p in backup_llm.providers_from_env()}
    assert found["xai"].url == "https://api.x.ai/v1" and found["xai"].models[0].startswith("grok")
    assert found["local"].url == "http://localhost:11434/v1" and found["local"].models == ["llama3.2", "qwen3"]
    assert list(found) == ["xai", "local"]  # the laptop's own models come last


def test_the_words_point_to_it():
    from app.agents.tool_words import hinted

    for said in ("how much AI did you use today", "how many Gemini requests are left", "what's my AI usage"):
        assert "ai_usage_today" in hinted(said)[:3], said
    assert "ai_usage_today" not in hinted("use the laptop")


def test_the_owners_cap_stops_a_provider_for_the_day(monkeypatch):
    monkeypatch.setenv("AI_DAILY_CAPS", "gemini=3, groq=x")
    assert ai_usage.caps() == {"gemini": 3}
    for _ in range(2):
        ai_usage.record("gemini-3.5-flash-lite", 10, 1)
    assert not ai_usage.capped("gemini")
    ai_usage.record("gemini-3.5-flash-lite", 10, 1)
    assert ai_usage.capped("gemini") and not ai_usage.capped("groq")
    said = asyncio.run(ai_usage.ai_usage_today())["said"]
    assert "stopped at your cap of 3" in said


def test_gemini_isnt_asked_after_the_cap(monkeypatch):
    from app.agents import gemini

    monkeypatch.setenv("AI_DAILY_CAPS", "gemini=1")
    ai_usage.record("gemini-3.5-flash-lite")
    llm = object.__new__(gemini.GeminiLLM)
    llm.temperature, llm.thinking = 0.3, None
    with pytest.raises(gemini.OutForToday):
        asyncio.run(llm.generate(system="", messages=[], tools=[]))


def test_cost_estimate_only_with_prices(monkeypatch):
    ai_usage.record("gemini-3.5-flash-lite", 1_000_000, 100_000)
    assert "cost_usd" not in ai_usage.day_summary()["providers"]["gemini"]  # no price: free
    monkeypatch.setenv("AI_PRICES", "gemini=0.10/0.40")
    p = ai_usage.day_summary()["providers"]["gemini"]
    assert p["cost_usd"] == 0.14 and p["cost_per_request_usd"] == 0.14
    assert "about $0.14" in asyncio.run(ai_usage.ai_usage_today())["said"]
