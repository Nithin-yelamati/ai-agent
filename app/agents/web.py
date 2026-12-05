"""Web agent (Nithin): does tasks on websites step by step, in the assistant's own browser window.

"Find the cheapest Hyderabad to Delhi train on Friday", "add milk to my Amazon cart", "check my
college results", "search LinkedIn for AI internships in Hyderabad". It looks at the page, clicks,
types and scrolls (app/tools/web.py) until the job is done, then says what it found.

Paying, ordering, sending, posting, booking, submitting or deleting always asks the owner first;
passwords, OTPs and card details are never typed (the owner types them in the window).
"""

from __future__ import annotations

from app.agents.base import LLM, Tool, ToolLoopAgent, UsageTracker
from app.tools import web

INSTRUCTIONS = """You are the Web agent of {owner}'s personal assistant. You do tasks on websites in
your own browser window (the owner can watch it): search, compare, look things up, fill carts, check
accounts. Every tool returns a look at the page: its text and numbered elements (e1, e2...).

How to work:
- Start with web_go on the most direct address (e.g. https://www.google.com/search?q=..., amazon.in,
  irctc.co.in, linkedin.com). Then act on element ids from the latest look only.
- To search a site: web_type into its search box with press_enter=true.
- If what you need isn't on the page, web_scroll down or open the right link; use web_back if you
  went wrong. Don't repeat the same step more than twice; if stuck, say what's blocking you.
- Elements marked "final" (pay, order, send, post, submit, book, delete) only with web_click_final,
  and only when {owner} asked for exactly that; it asks {owner} before clicking.
- Elements marked "secret" (passwords, OTPs, card numbers, PINs): never type them. If a site needs a
  login, stop and tell {owner} to log in in the assistant's browser window, then ask again.
- Never enter payment details, never accept terms or permissions for {owner}, never download files.
- When done, answer in one to three short sentences that can be read aloud: the result itself
  (prices, names, times...), not the steps. No lists, no markdown, no long addresses."""


class WebAgent(ToolLoopAgent):
    max_steps = 15  # a website task takes several looks and clicks
    ask_timeout = 120.0  # seconds the coordinator waits for it (the tool contract's maximum)

    def __init__(self, llm: LLM, usage: UsageTracker | None = None, owner: str = "the owner") -> None:
        super().__init__(
            name="web",
            description="Does multi-step tasks on websites in the assistant's own browser window, like a "
                        "person would: searches and compares (prices, trains, flights, jobs, products), "
                        "looks things up on sites, checks accounts the owner is logged in to, adds to "
                        "carts and fills site flows. Asks before paying, ordering, sending, posting or "
                        "submitting; never types passwords or card details. Not for just opening a page "
                        "or a quick web search (use open_website / web_search for those).",
            instructions=INSTRUCTIONS.format(owner=owner),
            tools=web_tools(),
            llm=llm,
            usage=usage,
        )


def web_tools() -> list[Tool]:
    return web.get_tools()
