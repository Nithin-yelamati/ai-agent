"""Every tool has a risk level, and the risky ones ask first (app/agents/risk.py)."""

import importlib
import pkgutil

import app.tools
from app.agents import risk
from app.agents.base import Tool, params
from app.brain.memory import InMemoryStore, Memory, memory_tools


def all_tools() -> list[Tool]:
    tools = []
    for m in pkgutil.iter_modules(app.tools.__path__, "app.tools."):
        module = importlib.import_module(m.name)
        if hasattr(module, "get_tools"):
            tools += module.get_tools()
    return tools + memory_tools(Memory(InMemoryStore()))


def test_every_risky_tool_asks_first():
    tools = all_tools()
    assert len(tools) > 140
    assert risk.problems(tools) == []


def test_the_levels():
    assert risk.level("read_whatsapp") == risk.level("list_folder") == risk.level("battery_status") == 1
    assert risk.level("set_volume") == risk.level("open_app") == risk.level("move_file") == 2
    assert risk.level("send_whatsapp_to") == risk.level("submit_form") == risk.level("place_call") == 3
    assert risk.level("delete_file") == risk.level("shutdown_computer") == risk.level("forget_everything") == 4
    assert risk.level("some_new_tool") == 2


def test_the_rule_catches_a_new_risky_tool():
    def nothing() -> dict:
        return {}

    unsafe = [Tool("delete_photos", "Delete photos, e.g. 'old ones'.", params(), nothing),
              Tool("send_fax", "Send a fax, e.g. to the office.", params(), nothing)]
    found = risk.problems(unsafe)
    assert any("delete_photos" in p for p in found) and any("send_fax" in p for p in found)


def test_every_exception_has_a_reason_and_is_level_3():
    for name, why in risk.WITHOUT_ASKING.items():
        assert risk.level(name) == 3 and len(why) > 10, name
