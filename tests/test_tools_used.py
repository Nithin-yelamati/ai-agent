"""The Coordinator sees which tools a specialist really called, not just what it says it did.

From the live log: the laptop agent read the screen, typed a key, and replied "I clicked Enable
Editing". There is no tool that clicks, so the Coordinator must not pass that claim on.
"""

import asyncio
import json

from app.agents.base import Tool, ToolLoopAgent, params
from app.agents.coordinator import COORDINATOR_INSTRUCTIONS, ToolsUsedLLM
from tests.test_coordinator import FakeAgent, ScriptedLLM, brain, call, local, say


def laptop(llm):
    async def read_screen() -> dict:
        return {"text": "PROTECTED VIEW ... Enable Editing"}

    async def type_text(text: str) -> dict:
        return {"typed": text}

    return ToolLoopAgent(
        name="laptop", description="Controls the laptop.", instructions="", llm=llm,
        tools=[Tool("read_screen", "Reads the screen.", params([]), read_screen),
               Tool("type_text", "Types text.", params(["text"], text={"type": "string"}), type_text)])


def tool_result(request, name):
    return json.loads(next(m.content for m in request["messages"] if m.role == "tool" and m.name == name))


async def ask(b, text):
    return "".join([x async for x in b.respond(local(), [], text)])


def test_agent_result_lists_the_tools_it_really_called():
    specialist = ScriptedLLM(call("read_screen"), call("type_text", text="{F6}"),
                             say("I clicked Enable Editing, sir."))
    coordinator = ScriptedLLM(call("ask_laptop_agent", instruction="Click Enable Editing in PowerPoint"),
                              say("I couldn't click it, sir."))
    b = brain(coordinator, agents=[laptop(specialist)])
    b.tool_search = False

    assert asyncio.run(ask(b, "click enable editing")) == "I couldn't click it, sir."
    result = tool_result(coordinator.requests[1], "ask_laptop_agent")
    assert result["summary"] == "I clicked Enable Editing, sir."
    assert result["tools_used"] == ["read_screen", "type_text"]


def test_agent_that_used_no_tool_says_none():
    coordinator = ScriptedLLM(call("ask_laptop_agent", instruction="Click Enable Editing"), say("Sorry, sir."))
    b = brain(coordinator, agents=[laptop(ScriptedLLM(say("Done, sir.")))])
    b.tool_search = False
    asyncio.run(ask(b, "click enable editing"))
    assert tool_result(coordinator.requests[1], "ask_laptop_agent")["tools_used"] == "none"


def test_specialists_without_an_llm_still_work():
    coordinator = ScriptedLLM(call("ask_communication_agent", instruction="Call Amma"), say("Should I call Amma?"))
    b = brain(coordinator, agents=[FakeAgent()])  # no .llm attribute
    assert asyncio.run(ask(b, "call amma")) == "Should I call Amma?"
    assert tool_result(coordinator.requests[1], "ask_communication_agent")["tools_used"] == "none"


def test_specialist_llm_is_wrapped_once_and_answers_unchanged():
    specialist = ScriptedLLM(say("hi"))
    agent = laptop(specialist)
    b = brain(ScriptedLLM(), agents=[agent])
    b._all_agents()
    b._all_agents()
    assert isinstance(agent.llm, ToolsUsedLLM) and agent.llm.inner is specialist
    # outside an ask_..._agent call nothing is recorded, and the answer passes through
    assert asyncio.run(agent.llm.generate(system="", messages=[], tools=[])).text == "hi"


def test_rule_trusts_tools_used_not_the_summary():
    assert "tools_used" in COORDINATOR_INSTRUCTIONS and "Trust that, not its summary" in COORDINATOR_INSTRUCTIONS
