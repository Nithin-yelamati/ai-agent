"""The ten groups of tools (app/agents/groups.py): every tool in exactly one, and the risk each one can reach."""

import importlib
import pkgutil

import app.tools
from app.agents import activity, groups, risk
from app.brain.memory import InMemoryStore, Memory, memory_tools
from app.brain.routines import InMemoryRoutineStore, routine_tools

PHONE = {"place_call", "send_sms", "set_busy", "get_busy_status", "list_messages", "get_call_result"}


def every_tool() -> set[str]:
    names = set(PHONE)
    for m in pkgutil.iter_modules(app.tools.__path__, "app.tools."):
        module = importlib.import_module(m.name)
        if hasattr(module, "get_tools"):
            names |= {t.name for t in module.get_tools()}

    async def run_now(r):
        return ""

    names |= {t.name for t in memory_tools(Memory(InMemoryStore()))}
    names |= {t.name for t in routine_tools(InMemoryRoutineStore(), "owner", run_now)}
    names |= {t.name for t in activity.get_tools()}
    from app.brain.workflows import WorkflowStore, workflow_tools

    async def step(s):
        return True, ""

    names |= {t.name for t in workflow_tools(WorkflowStore(), step, lambda s: None)}
    from app.desktop import updates

    names |= {t.name for t in updates.get_tools()}
    return names


def test_every_tool_is_in_exactly_one_group():
    tools = every_tool()
    grouped = [t for g in groups.GROUPS for t in g.tools]
    assert sorted(t for t in tools if groups.group_of(t) is None) == []
    assert len(grouped) == len(set(grouped))  # none in two groups
    assert sorted(set(grouped) - tools) == []  # no name that isn't a real tool
    assert len(groups.GROUPS) == 10


def test_what_each_group_can_reach():
    reach = {g.name: groups.highest_risk(g) for g in groups.GROUPS}
    assert reach["research"] == 3  # asking an AI website sends the owner's question there
    assert reach["career"] == 2 and reach["office"] == 2  # opening job sites; a report is a new file
    assert reach["communication"] == 4 and reach["document"] == 4 and reach["desktop"] == 4  # deleting a message
    assert all(g.does for g in groups.GROUPS)
    assert risk.level("make_report") == 2
