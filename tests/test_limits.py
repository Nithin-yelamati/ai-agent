"""At most LIMITS sends an hour, whatever the AI or a "yes" says; failed sends don't count."""

import asyncio
import time

from app.agents import limits
from app.agents.base import Tool, ToolCall, ToolLoopAgent, params
from tests.test_coordinator import ScriptedLLM


def agent(handler):
    tools = [Tool("send_whatsapp_to", "x", params(text={"type": "string"}), handler),
             Tool("set_volume", "x", params(), lambda: {"ok": 1})]
    return ToolLoopAgent(name="a", description="d", instructions="i", tools=tools, llm=ScriptedLLM())


def run_tool(a, name, **args):
    return asyncio.run(a._execute(ToolCall(id="1", name=name, args=args)))


def test_sends_stop_at_the_hourly_limit(monkeypatch):
    monkeypatch.setitem(limits.LIMITS, "messages", 3)
    sent = []
    a = agent(lambda **_: sent.append(1) or {"sent": True})
    for i in range(3):  # three different messages (the same one twice is held back: test_no_double_send.py)
        assert run_tool(a, "send_whatsapp_to", text=f"message {i}")["sent"] is True
    refused = run_tool(a, "send_whatsapp_to", text="message 4")
    assert refused["limit_reached"] == "messages" and "limit" in refused["error"]
    assert len(sent) == 3  # the 4th never ran
    assert run_tool(a, "set_volume")["ok"] == 1  # other tools aren't capped


def test_failed_sends_dont_count(monkeypatch):
    monkeypatch.setitem(limits.LIMITS, "messages", 2)
    a = agent(lambda: {"error": "WhatsApp isn't open"})
    for _ in range(5):
        assert run_tool(a, "send_whatsapp_to")["error"] == "WhatsApp isn't open"

    def boom():
        raise RuntimeError("no network")

    b = agent(boom)
    for _ in range(3):
        assert "no network" in run_tool(b, "send_whatsapp_to")["error"]
    assert limits.check("send_whatsapp_to") is None  # still room: nothing was really sent


def test_the_hour_slides(monkeypatch):
    clock = [1000.0]
    monkeypatch.setattr(time, "monotonic", lambda: clock[0])
    monkeypatch.setitem(limits.LIMITS, "calls", 2)
    assert limits.check("place_call") is None
    clock[0] += 1800
    assert limits.check("place_call") is None
    refused = limits.check("place_call")
    assert refused and "30 minutes" in refused["error"]
    clock[0] += 1801  # the first call is now over an hour old
    assert limits.check("place_call") is None
    assert limits.check("send_to_my_phone") is None  # the owner's own phone: never capped


def test_every_capped_name_is_a_real_tool():
    from app.agents.laptop import laptop_tools
    from app.tools import google, screen, whatsapp

    names = {t.name for t in laptop_tools()} | {t.name for t in whatsapp.get_tools()}
    from app.tools import share

    names |= {t.name for t in share.get_tools()}
    names |= {t.name for t in google.get_tools()} | {t.name for t in screen.get_tools()}
    names |= {"send_sms", "place_call"}  # the Communication agent's own tools
    assert set(limits.KINDS) <= names, set(limits.KINDS) - names
