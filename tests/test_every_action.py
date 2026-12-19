"""Every action Jarvis can take has an internal test (Jai Surya).

test_every_tool_has_a_test fails when a tool is added (or renamed) without one: its handler is called, or
its name is checked, in some tests/test_*.py. The same actions through the real AI are in tests/external/.
Below: the tools that had no test of their own yet.
"""

from __future__ import annotations

import asyncio
import re
import types
from pathlib import Path

import pytest

from app.agents.communication import CommunicationAgent
from app.agents.daily import DailyAgent
from app.agents.laptop import LaptopAgent
from app.agents.tool_contract import check_tools
from app.agents.web import WebAgent
from app.config import get_settings

TESTS = Path(__file__).parent


def run(coro):
    return asyncio.run(coro)


class NoLLM:
    async def generate(self, **kw):
        raise AssertionError("no AI in these tests")


def all_agents(container=None):
    settings = get_settings()
    container = container or types.SimpleNamespace(settings=settings)
    return [CommunicationAgent(container, NoLLM()), LaptopAgent(NoLLM(), owner="Sir"),
            DailyAgent(NoLLM(), owner="Sir"), WebAgent(NoLLM(), owner="Sir")]


def all_tools():
    return [(agent.name, name, tool) for agent in all_agents() for name, tool in sorted(agent.tools.items())]


def test_every_tool_has_a_test():
    tests = "\n".join(p.read_text(encoding="utf-8") for p in TESTS.glob("test_*.py") if p.name != Path(__file__).name)
    tests += "\n" + Path(__file__).read_text(encoding="utf-8").split("# ---- the tools that had no test")[-1]
    untested = []
    for agent, name, tool in all_tools():
        handler = getattr(tool.handler, "__name__", "")
        if not (re.search(rf"\b{re.escape(handler)}\(", tests) or f'"{name}"' in tests):
            untested.append(f"{agent}.{name}")
    assert untested == [], f"these actions have no internal test: {untested}"


def test_every_tool_follows_the_contract():
    for agent in all_agents():
        assert check_tools(list(agent.tools.values())) == [], agent.name


# ---- the tools that had no test of their own -----------------------------------------------------------------


def test_get_call_result_reports_a_placed_call():
    calls = {"c1": types.SimpleNamespace(status="completed", result={"answer": "Ravi will come at 6"})}

    async def get_call(call_id):
        return calls.get(call_id)

    container = types.SimpleNamespace(settings=get_settings(), store=types.SimpleNamespace(get_call=get_call))
    agent = next(a for a in all_agents(container) if a.name == "communication")
    get_call_result = agent.tools["get_call_result"].handler
    assert run(get_call_result(call_id="c1")) == {"status": "completed",
                                                   "result": {"answer": "Ravi will come at 6"}}
    assert "no call" in run(get_call_result(call_id="nope"))["error"]


def test_open_whatsapp_chat_opens_the_chat_by_number(monkeypatch):
    from app.tools import whatsapp

    opened = []
    monkeypatch.setattr(whatsapp, "is_windows", lambda: True)
    monkeypatch.setattr(whatsapp, "_open", opened.append)
    assert run(whatsapp.open_whatsapp_chat("98765 43210")) == {"opened_chat_with": "98765 43210"}
    assert opened == ["whatsapp://send?phone=919876543210"]  # the chat only: nothing typed, nothing sent
    assert "country code" in run(whatsapp.open_whatsapp_chat("12345"))["error"]


class FakePage:
    def __init__(self):
        self.did = []

    async def evaluate(self, script, arg=None):
        self.did.append(("scroll", arg))

    async def go_back(self, **kw):
        self.did.append(("back", None))


@pytest.fixture
def browser(monkeypatch):
    from app.tools import web

    page = FakePage()

    async def get_page():
        return page

    async def look():
        return {"title": "after"}

    monkeypatch.setattr(web, "BROWSER", types.SimpleNamespace(_lock=asyncio.Lock(), page=get_page))
    monkeypatch.setattr(web, "_look", look)
    return web, page


def test_web_scroll_down_and_up(browser):
    web, page = browser
    assert run(web.web_scroll()) == {"title": "after"}
    run(web.web_scroll("up"))
    assert page.did == [("scroll", 0.8), ("scroll", -0.8)]


def test_web_back_goes_back_and_a_failure_is_told_not_raised(browser, monkeypatch):
    web, page = browser
    assert run(web.web_back()) == {"title": "after"} and page.did == [("back", None)]

    async def broken():
        raise RuntimeError("Target page closed\nmore")

    monkeypatch.setattr(page, "go_back", lambda **kw: broken())
    assert run(web.web_back()) == {"error": "Target page closed"}
