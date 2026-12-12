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


def test_what_did_you_do_today():
    now = datetime.now()
    activity.record("laptop", "open_website", {"site": "YouTube"}, {"opened": "x"})
    activity.record("daily", "read_email", {"id": "1"}, {"body": "hi"})
    activity.record("daily", "send_email", {"to": "ravi@x.com"}, {"error": "no internet"})
    out = asyncio.run(activity.recent_activity(hours=1))
    assert out["total"] == 2 and [i["tool"] for i in out["activity"]] == ["send_email", "open_website"]
    assert out["activity"][0]["worked"] is False and out["activity"][0]["problem"] == "no internet"
    assert out["activity"][1]["details"] == {"site": "YouTube"} and out["activity"][1]["when"].startswith(
        now.strftime("%Y-%m-%d"))
    assert asyncio.run(activity.recent_activity(hours=1, include_reading=True))["total"] == 3


def test_nothing_done_yet():
    assert asyncio.run(activity.recent_activity())["activity"] == []


def test_the_coordinator_and_laptop_agent_can_answer_it():
    import app.agents.coordinator as coord
    from app.agents.laptop import laptop_tools

    assert "recent_activity" in {t.name for t in laptop_tools()} and "recent_activity" in coord.FAST_TOOLS


def test_new_tools_are_reachable_and_explained():
    """Each new tool is either the coordinator's own (fast) or in the Laptop agent, and the rules name it."""
    import app.agents.coordinator as coord
    from app.agents.daily import DailyAgent
    from app.agents.laptop import INSTRUCTIONS, laptop_tools

    laptop = {t.name for t in laptop_tools()}
    for name in ("system_usage", "largest_files", "recycle_bin", "empty_recycle_bin", "undo_file_change"):
        assert name in laptop and name in INSTRUCTIONS, name
    assert "send_file_to_my_phone" in coord.FAST_TOOLS
    assert "send_file_to_my_phone" in DailyAgent(llm=ScriptedLLM()).tools
