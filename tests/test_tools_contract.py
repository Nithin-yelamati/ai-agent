"""Contract 3 (Brain ⇄ Tools): every tool module in app/tools/ must pass the checker."""

import importlib
import pkgutil
from dataclasses import replace

import pytest

import app.tools
from app.agents.base import Tool, params
from app.agents.communication import CommunicationAgent
from app.db.call_store import MemoryCallStore
from app.tools.contract import check_tool, check_tools
from app.voice.container import build_container
from tests.fakes import SETTINGS, FakeSTT, FakeTelephony, FakeTTS

TOOL_MODULES = [m.name for m in pkgutil.iter_modules(app.tools.__path__, "app.tools.")
                if m.name != "app.tools.contract"]


@pytest.mark.parametrize("module_name", TOOL_MODULES or ["(no tool modules yet)"])
def test_every_tool_module_follows_the_contract(module_name):
    if not TOOL_MODULES:
        pytest.skip("no tool modules in app/tools yet")
    # Rule: importing a tool module must work on the server / CI, without desktop-only packages.
    module = importlib.import_module(module_name)
    if not hasattr(module, "get_tools"):
        return  # helper module
    tools = module.get_tools()
    assert tools and all(isinstance(t, Tool) for t in tools), f"{module_name}.get_tools() must return Tools"
    assert check_tools(tools) == []


def test_communication_agent_tools_follow_the_contract():
    c = build_container(replace(SETTINGS, voice_mode="simple"), store=MemoryCallStore(),
                        telephony=FakeTelephony(), stt=FakeSTT(), tts=FakeTTS())
    agent = CommunicationAgent(c, llm=None)
    assert check_tools(list(agent.tools.values())) == []


# ---- the checker itself -----------------------------------------------------------


async def open_app(name: str, maximized: bool = False) -> dict:
    return {"opened": name}


def good(**changes) -> Tool:
    tool = Tool("open_app", "Open an application by name, e.g. 'VS Code', 'Chrome'.",
                params(["name"], name={"type": "string"}, maximized={"type": "boolean"}), open_app)
    return replace(tool, **changes)


def problems(tool: Tool) -> str:
    return " | ".join(check_tool(tool))


def test_good_tool_passes():
    assert check_tool(good()) == []
    assert check_tool(good(confirm="Open {name}?")) == []


def test_name_and_description():
    assert "snake_case" in problems(good(name="OpenApp"))
    assert "description too short" in problems(good(description="opens"))


def test_schema_problems():
    assert "JSON-schema object" in problems(good(parameters={"name": "string"}))
    assert "needs a JSON type" in problems(good(parameters=params(["name"], name={"type": "str"})))
    p = params(["name"], name={"type": "string"}, tags={"type": "array"})
    assert "needs 'items'" in problems(good(parameters=p, handler=lambda name, tags=None: {}))
    assert "not in properties" in problems(good(parameters=params(["nme"], name={"type": "string"})))


def test_handler_must_match_parameters():
    assert "handler has no argument 'maximized'" in problems(good(handler=lambda name: {}))
    assert "has no default, so it must be required" in problems(
        good(parameters=params([], name={"type": "string"})))
    assert "the LLM can't fill it" in problems(good(handler=lambda name, secret, maximized=False: {}))
    assert check_tool(good(handler=lambda **kw: {})) == []


def test_confirm_placeholders_and_timeout():
    assert "{path}" in problems(good(confirm="Delete {path}?"))
    assert "timeout" in problems(good(timeout=0))
    assert "timeout" in problems(good(timeout=600))


def test_duplicate_names():
    assert "used twice" in " ".join(check_tools([good(), good()]))
