"""Asking an AI website: which site, where the answer is, and waiting for it to finish (no real browser)."""

import asyncio

import pytest

from app.tools import ai_sites


def run(coro):
    return asyncio.run(coro)


def test_site_key():
    assert ai_sites.site_key("ChatGPT") == "chatgpt"
    assert ai_sites.site_key("chat gpt") == "chatgpt"
    assert ai_sites.site_key("chatgpt.com") == "chatgpt"
    assert ai_sites.site_key("ask Gemini") == "gemini"
    assert ai_sites.site_key("Deep Seek") == "deepseek"
    assert ai_sites.site_key("bing") == "copilot"
    assert ai_sites.site_key("my friend") is None


def test_new_answer_is_what_follows_the_question_without_the_page_chrome():
    before = "New chat\nSearch chats\nAsk anything\nChatGPT can make mistakes."
    after = ("New chat\nSearch chats\nWrite a two line poem about rain\n"
             "Rain taps the window,\nthe street shines like glass.\nCopy\nAsk anything\n"
             "ChatGPT can make mistakes.")
    answer = ai_sites.new_answer(before, after, "Write a two line   poem about rain")
    assert answer == "Rain taps the window,\nthe street shines like glass.\nCopy"
    assert ai_sites.new_answer("a", "a\nb", "not on the page") == "b"


class FakePage:
    """An AI page: after Enter, the reply grows for a few polls, then stops."""

    def __init__(self, reply_parts, box=True, selector_reply=None, forever=False):
        self.parts = list(reply_parts)
        self.forever = forever  # it never finishes writing
        self.shown = ""
        self.box = box
        self.typed = []
        self.sent = False
        self.selector_reply = selector_reply
        self.keyboard = self

    async def evaluate(self, script, arg=None):
        if script == ai_sites.PROMPT_JS:
            return self.box
        if script == ai_sites.BUSY_JS:
            return bool(self.parts) or self.forever
        if script == ai_sites.REPLY_JS:
            return self.selector_reply
        if self.sent and self.forever:
            self.shown += "a"
        elif self.sent and self.parts:  # the page text, read while the answer is being written
            self.shown += self.parts.pop(0)
        question = "\n".join(self.typed) if self.sent else ""
        return "Menu\nAsk anything\n" + (question + "\n" + self.shown if self.sent else "")

    def locator(self, selector):
        return self

    @property
    def first(self):
        return self

    async def click(self):
        pass

    async def insert_text(self, text):
        self.typed.append(text)

    async def press(self, key):
        assert key == "Enter"
        self.sent = True


@pytest.fixture
def fast(monkeypatch):
    real_sleep = asyncio.sleep
    monkeypatch.setattr(ai_sites.asyncio, "sleep", lambda s: real_sleep(0))


def test_ask_on_page_waits_for_the_whole_answer(fast):
    page = FakePage(["Dear sir,", " I need leave", " on Friday."])
    out = run(ai_sites.ask_on_page(page, "write a leave letter", "copilot"))
    assert out == {"answer": "Dear sir, I need leave on Friday.", "truncated": False}
    assert page.typed == ["write a leave letter"]


def test_ask_on_page_prefers_the_sites_reply_box(fast):
    page = FakePage([], selector_reply="Clean answer")
    assert run(ai_sites.ask_on_page(page, "hi", "chatgpt"))["answer"] == "Clean answer"


def test_ask_on_page_without_a_box_asks_for_a_login(fast):
    out = run(ai_sites.ask_on_page(FakePage([], box=False), "hi", "claude"))
    assert "log in" in out["error"]


def test_ask_on_page_gives_what_it_has_when_time_runs_out(fast):
    page = FakePage([], forever=True)
    out = run(ai_sites.ask_on_page(page, "hi", "copilot", wait=0.5))
    assert out["answer"].startswith("a") and "still writing" in out["note"]


def test_ask_on_page_with_no_answer(fast):
    out = run(ai_sites.ask_on_page(FakePage([]), "hi", "copilot", wait=0.5))
    assert "No answer" in out["error"]


def test_ask_ai_website_checks_before_opening_anything(monkeypatch):
    async def never(*a, **k):
        raise AssertionError("no browser for a bad request")

    monkeypatch.setattr(ai_sites.forms.BROWSER, "open", never)
    assert "sites" in run(ai_sites.ask_ai_website("hi", "my friend"))
    assert "What should I ask" in run(ai_sites.ask_ai_website("  ", "chatgpt"))["error"]
    assert "too long" in run(ai_sites.ask_ai_website("x" * 5000))["error"]


def test_ask_ai_website_opens_the_site(monkeypatch, fast):
    opened = []
    page = FakePage(["Hello!"])

    async def open_page(url):
        opened.append(url)
        return page

    monkeypatch.setattr(ai_sites.forms.BROWSER, "open", open_page)
    out = run(ai_sites.ask_ai_website("say hello", "Chat GPT"))
    assert opened == ["https://chatgpt.com/"] and out["site"] == "chatgpt" and out["answer"] == "Hello!"
    assert out["asked"] == "say hello"  # so the assistant can tell the owner what it asked


def test_ask_ai_website_reports_a_broken_site(monkeypatch):
    async def broken(url):
        raise TimeoutError("Timeout 30000ms exceeded.")

    monkeypatch.setattr(ai_sites.forms.BROWSER, "open", broken)
    assert "didn't work" in run(ai_sites.ask_ai_website("hi", "gemini"))["error"]


def test_the_laptop_agent_writes_its_own_prompt():
    from app.agents.laptop import LaptopAgent
    from tests.test_agents import ScriptedLLM

    agent = LaptopAgent(ScriptedLLM(), owner="Jai Surya")
    rules = agent.instructions
    assert "write the prompt yourself" in rules and "Never add facts" in rules
    assert "read_screen or read_clipboard first" in rules and "Sign it Jai Surya" in rules
    desc = agent.tools["ask_ai_website"].parameters["properties"]["question"]["description"]
    assert "not their raw words" in desc
