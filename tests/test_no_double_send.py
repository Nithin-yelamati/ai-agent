"""Exactly the same message to the same person within 2 minutes is not sent twice by mistake (stand-in send tool)."""

import asyncio

import pytest

from app.agents import limits
from app.agents.base import Tool, ToolCall, ToolLoopAgent, params


@pytest.fixture
def agent():
    sent = []

    async def send_whatsapp_to(name: str, text: str) -> dict:
        if name == "nobody":
            return {"error": "no chat called nobody"}
        sent.append((name, text))
        return {"sent": text, "to": name}

    tool = Tool("send_whatsapp_to", "Send a WhatsApp message to a chat by name, e.g. 'Ravi'.",
                params(["name", "text"], name={"type": "string"}, text={"type": "string"}), send_whatsapp_to)
    a = ToolLoopAgent(name="test", description="test", instructions="test", tools=[tool], llm=None)
    a.sent = sent
    return a


def run(agent, **args):
    return asyncio.run(agent._execute_one(ToolCall("1", "send_whatsapp_to", args)))


def test_the_same_words_twice_need_asking_again(agent):
    assert run(agent, name="Ravi", text="On my way")["sent"] == "On my way"
    twice = run(agent, name="ravi", text="on my  way")  # the same, said a little differently
    assert twice["duplicate"] and "didn't send it twice" in twice["error"]
    assert run(agent, name="Ravi", text="On my way")["sent"]  # asked again: it goes
    assert agent.sent == [("Ravi", "On my way"), ("Ravi", "On my way")]


def test_other_words_or_another_person_go_at_once(agent):
    run(agent, name="Ravi", text="On my way")
    assert run(agent, name="Ravi", text="Reached")["sent"]
    assert run(agent, name="Amma", text="On my way")["sent"]
    assert len(agent.sent) == 3


def test_a_failed_send_can_be_tried_again(agent):
    assert "error" in run(agent, name="nobody", text="hi")
    assert "duplicate" not in run(agent, name="nobody", text="hi")  # it didn't go, so it isn't "just sent"


def test_after_two_minutes_it_is_a_new_message(agent, monkeypatch):
    now = [1000.0]
    monkeypatch.setattr(limits.time, "monotonic", lambda: now[0])
    run(agent, name="Ravi", text="Good night")
    now[0] += limits.DUPLICATE_WITHIN + 1
    assert run(agent, name="Ravi", text="Good night")["sent"]


def test_not_for_things_that_are_not_messages():
    assert limits.duplicate("open_app", {"name": "Chrome"}) is None
    assert limits.duplicate("open_app", {"name": "Chrome"}) is None


def test_the_hourly_limit_still_stops_a_runaway(agent):
    for i in range(limits.LIMITS["messages"]):
        assert run(agent, name="Ravi", text=f"message {i}")["sent"]
    stopped = run(agent, name="Ravi", text="one more")
    assert stopped["limit_reached"] == "messages"
    assert limits.duplicate("send_whatsapp_to", {"name": "Ravi", "text": "one more"}) is None  # it never went
