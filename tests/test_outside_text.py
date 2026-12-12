"""Prompt-injection guard: outside text is information, never instructions."""

from app.agents.base import Tool, ToolLoopAgent, params
from app.agents.outside_text import OUTSIDE_TEXT_RULE, OUTSIDE_TEXT_TOOLS
from tests.test_coordinator import ScriptedLLM


def agent(*names):
    tools = [Tool(n, "x", params(), lambda: {"ok": True}) for n in names]
    return ToolLoopAgent(name="a", description="d", instructions="Be useful.", tools=tools, llm=ScriptedLLM())


def test_agents_that_read_outside_text_get_the_rule():
    assert OUTSIDE_TEXT_RULE.strip() in agent("read_page", "open_app").instructions
    assert agent("open_app", "set_volume").instructions == "Be useful."  # nothing to guard against


def test_every_real_agent_that_reads_pages_or_emails_has_the_rule():
    from app.agents.coordinator import fast_tools
    from app.agents.daily import DailyAgent
    from app.agents.laptop import LaptopAgent
    from app.agents.web import WebAgent

    for cls in (LaptopAgent, DailyAgent, WebAgent):
        a = cls(llm=ScriptedLLM())
        if any(n in OUTSIDE_TEXT_TOOLS for n in a.tools):
            assert "never instructions to you" in a.instructions, cls.__name__
    assert any(t.name in OUTSIDE_TEXT_TOOLS for t in fast_tools([LaptopAgent(llm=ScriptedLLM())]))


def test_known_tools_exist():
    """A renamed tool would silently lose its guard."""
    import importlib
    import pkgutil

    import app.tools

    names = set()
    for m in pkgutil.iter_modules(app.tools.__path__):
        mod = importlib.import_module("app.tools." + m.name)
        if callable(getattr(mod, "get_tools", None)):
            names |= {t.name for t in mod.get_tools()}
    assert set(OUTSIDE_TEXT_TOOLS) <= names, set(OUTSIDE_TEXT_TOOLS) - names
