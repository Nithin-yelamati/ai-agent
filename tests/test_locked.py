"""While Windows is locked, a voice at the laptop gets only harmless things."""

import asyncio

from app.agents import locked
from app.agents.base import Tool, ToolCall, ToolLoopAgent, params
from app.contracts import CallContext
from app.tools import _shell
from tests.test_coordinator import ScriptedLLM, brain, call, collect, say


def agent():
    tools = [Tool("read_email", "x", params(), lambda: {"body": "private"}),
             Tool("set_volume", "x", params(), lambda: {"volume": 30})]
    return ToolLoopAgent(name="a", description="d", instructions="i", tools=tools, llm=ScriptedLLM())


def run_tool(a, name):
    return asyncio.run(a._execute(ToolCall(id="1", name=name, args={})))


def test_refusal_only_when_locked():
    a = agent()
    assert run_tool(a, "read_email")["body"] == "private"
    token = locked.LOCKED.set(True)
    try:
        assert run_tool(a, "read_email")["locked"] is True
        assert run_tool(a, "set_volume") == {"volume": 30}
        assert locked.refusal("ask_laptop_agent") is None and locked.refusal("confirm_action") is None
        assert locked.refusal("battery_status") is None  # "how much battery?" works locked too
    finally:
        locked.LOCKED.reset(token)


def ctx(from_number="local"):
    return CallContext(call_id="c", direction="local", language="en-IN", from_number=from_number,
                       to_number="local")


def test_coordinator_blocks_private_tools_only_for_the_locked_laptop(monkeypatch):
    from tests.test_coordinator import FakeAgent

    seen = []

    class Mail(FakeAgent):
        def __init__(self):
            super().__init__()
            self.name = "daily"

            def list_emails():
                seen.append("read")
                return {"emails": ["hi"]}

            self.tools = {"list_emails": Tool("list_emails", "Emails.", params(), list_emails)}

    for is_locked, phone, expect_read in [(True, "local", False), (False, "local", True), (True, "telegram", True)]:
        monkeypatch.setattr(_shell, "session_locked", lambda v=is_locked: v)
        seen.clear()
        llm = ScriptedLLM(call("list_emails"), say("ok"))
        b = brain(llm, [Mail()])
        collect(b.respond(ctx(phone), [], "read my emails"))
        assert (seen == ["read"]) is expect_read, (is_locked, phone)
        assert locked.LOCKED.get() is False  # never leaks into the next request


def test_session_locked_is_false_off_windows(monkeypatch):
    monkeypatch.setattr(_shell, "is_windows", lambda: False)
    assert _shell.session_locked() is False
