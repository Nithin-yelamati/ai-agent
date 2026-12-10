"""Browser agent: page summaries and the safety rules (no real browser: CI has none)."""

import asyncio

from app.agents.tool_contract import check_tools
from app.agents.web import WebAgent
from app.tools import web


def run(coro):
    return asyncio.run(coro)


LOOK = {
    "title": "Shop", "url": "https://shop.example/cart", "text": "Amul Milk 1L Rs 68\n" * 200,
    "elements": [
        {"id": "e1", "kind": "search", "text": "Search products", "value": "", "view": True},
        {"id": "e2", "kind": "button", "text": "Add to cart", "view": True},
        {"id": "e3", "kind": "button", "text": "Place your order", "view": True},
        {"id": "e4", "kind": "password", "text": "Password", "value": "", "view": True},
        {"id": "e5", "kind": "text", "text": "Card number", "autocomplete": "cc-number", "view": False},
        {"id": "e6", "kind": "select", "text": "City", "options": ["Hyderabad", "Delhi"], "view": True},
        {"id": "e7", "kind": "submit", "text": "Search", "view": True},
    ],
    "more": 3, "scroll": {"y": 0, "height": 5000, "view": 800},
}


def test_summary_marks_final_and_secret_elements():
    out = web.summarize(LOOK)
    by_id = {e["id"]: e for e in out["elements"]}
    assert by_id["e3"]["final"] and "final" not in by_id["e2"] and "final" not in by_id["e7"]
    assert by_id["e4"]["secret"] and by_id["e5"]["secret"] and by_id["e5"]["offscreen"]
    assert by_id["e6"]["options"] == ["Hyderabad", "Delhi"]
    assert len(out["text"]) <= web.MAX_TEXT + 4 and out["more_elements"] == 3 and out["can_scroll_down"]


def test_final_words():
    for text in ["Buy now", "Place your order", "Pay ₹499", "Send", "Post", "Delete account", "Confirm booking",
                 "Book now", "Proceed to pay", "Submit application"]:
        assert web.is_final({"text": text}), text
    for text in ["Add to cart", "Search", "Next page", "Sign in", "View details", "Sender info"]:
        assert not web.is_final({"text": text}), text


def test_github_buttons_that_change_a_repo_ask_first():
    for text in ["Commit changes", "Commit changes...", "Merge pull request", "Squash and merge", "Rebase and merge",
                 "Create pull request", "Create draft pull request", "Close issue", "Close with comment",
                 "Reopen issue", "Approve", "Comment", "Push", "Fork", "Archive this repository"]:
        assert web.is_final({"text": text}), text
    for text in ["Commits", "Comments", "Code", "Issues", "Pull requests", "Add file", "Branches", "Merged",
                 "Compare & pull request", "Files changed"]:
        assert not web.is_final({"text": text}), text  # tabs and navigation stay normal clicks


def test_refuses_final_click_and_secret_typing_without_touching_the_browser():
    web._last.clear()
    web._last.update({e["id"]: e for e in LOOK["elements"]})
    assert "web_click_final" in run(web.web_click("e3"))["error"]
    assert "owner types it" in run(web.web_type("e4", "hunter2"))["error"]
    assert "owner types it" in run(web.web_type("e5", "4111 1111 1111 1111"))["error"]
    assert "web_look" in run(web.web_click("e99"))["error"]
    assert "No option like" in run(web.web_select("e6", "Mumbai"))["error"]
    assert "not 'Add to cart'" in run(web.web_click_final("e3", "Add to cart"))["error"]  # owner was asked wrong
    assert "isn't a web address" in run(web.web_go("javascript:alert(1)"))["error"]


def test_tools_follow_the_contract_and_final_click_asks_first():
    tools = {t.name: t for t in web.get_tools()}
    assert check_tools(list(tools.values())) == []
    assert tools["web_click_final"].confirm and "{label}" in tools["web_click_final"].confirm
    assert all(tools[n].confirm is None for n in ("web_click", "web_type", "web_go"))


def test_web_agent():
    agent = WebAgent(llm=None, owner="Nithin")
    assert agent.name == "web" and agent.max_steps >= 10 and agent.ask_timeout <= 120
    assert "never type them" in agent.instructions and "web_click_final" in agent.instructions


def test_enter_never_sends_a_message_without_asking():
    chat = {"id": "e8", "kind": "textbox", "text": "Type a message", "view": True}
    comment = {"id": "e9", "kind": "text", "text": "Add a comment...", "view": True}
    web._last.clear()
    web._last.update({e["id"]: e for e in [*LOOK["elements"], chat, comment]})
    assert "web_click_final" in run(web.web_type("e8", "hi", press_enter=True))["error"]
    assert "web_click_final" in run(web.web_type("e9", "nice", press_enter=True))["error"]
    assert web.enter_sends(chat) and web.enter_sends(comment)
    assert not web.enter_sends(LOOK["elements"][0])  # the search box: Enter searches
    assert not web.enter_sends({"kind": "textbox", "text": "Search messages"})
    assert not web.enter_sends({"kind": "text", "text": "City"})
