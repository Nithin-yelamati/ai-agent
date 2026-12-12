"""The activity log: what the assistant did, on this laptop, with secrets hidden."""

import asyncio
from datetime import datetime

from app.agents import activity
from app.agents.base import Tool, ToolCall, ToolLoopAgent, params
from tests.test_coordinator import ScriptedLLM


def agent():
    tools = [Tool("send_whatsapp_to", "x", params(), lambda **kw: {"sent": True}),
             Tool("open_app", "x", params(), lambda **kw: {"error": "no app called zzz"})]
    for t in tools:
        t.parameters["properties"] = {"name": {"type": "string"}, "text": {"type": "string"}}
    return ToolLoopAgent(name="laptop", description="d", instructions="i", tools=tools, llm=ScriptedLLM())


def test_every_tool_call_is_logged_with_secrets_hidden():
    a = agent()
    text = "card 4242 4242 4242 4242, password: hunter2 " + "x" * 80
    asyncio.run(a._execute(ToolCall(id="1", name="send_whatsapp_to", args={"name": "Ravi", "text": text})))
    asyncio.run(a._execute(ToolCall(id="2", name="open_app", args={"name": "zzz"})))
    asyncio.run(a._execute(ToolCall(id="3", name="not_a_tool", args={})))  # unknown: not logged
    items = activity.entries(datetime(2000, 1, 1))
    assert [i["tool"] for i in items] == ["send_whatsapp_to", "open_app"]
    sent = items[0]
    assert sent["agent"] == "laptop" and sent["ok"] is True and sent["args"]["name"] == "Ravi"
    assert "4242 4242" not in sent["args"]["text"] and "hunter2" not in sent["args"]["text"]
    assert len(sent["args"]["text"]) <= activity.ARG_CHARS
    assert items[1]["ok"] is False and items[1]["error"] == "no app called zzz"


def test_old_lines_are_dropped(monkeypatch):
    monkeypatch.setattr(activity, "MAX_LINES", 5)
    for i in range(12):
        activity.record("laptop", "set_volume", {"level": i}, {"volume": i})
    items = activity.entries(datetime(2000, 1, 1))
    assert len(items) == 5 and [i["args"]["level"] for i in items] == ["7", "8", "9", "10", "11"]


def test_a_broken_log_never_breaks_a_tool(monkeypatch):
    def no_disk():
        raise OSError("disk gone")

    monkeypatch.setattr(activity, "_path", no_disk)
    activity.record("laptop", "set_volume", {}, {"volume": 1})  # logged nowhere, and no exception


def test_actions_and_reads():
    assert activity.is_action("send_email") and activity.is_action("delete_file")
    assert not activity.is_action("read_email") and not activity.is_action("list_folder")
