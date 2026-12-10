"""Ask an AI website (Jai Surya): "ask ChatGPT to write a leave letter", "ask Gemini what this means".

The question is typed into the site in the assistant's own browser window (the same one web forms
use, app/tools/forms.py), Enter is pressed, and the reply is read back once it stops growing. The
agent can then say it, copy it (copy_to_clipboard) or type it somewhere (type_text).

Sites change their pages often, so nothing here depends on one site's layout: the question goes into
the biggest visible text box, and the answer is the page text that is new after the question. Known
reply selectors are tried first because they give a cleaner answer. If a site needs a login, the owner
logs in once in that window (it is a saved profile) and asks again.
"""

from __future__ import annotations

import asyncio
import re

from app.agents.base import Tool, params
from app.tools import forms

AI_SITES = {
    "chatgpt": "https://chatgpt.com/",
    "gemini": "https://gemini.google.com/app",
    "claude": "https://claude.ai/new",
    "copilot": "https://copilot.microsoft.com/",
    "perplexity": "https://www.perplexity.ai/",
    "deepseek": "https://chat.deepseek.com/",
    "grok": "https://grok.com/",
}
_ALIASES = {"chat gpt": "chatgpt", "gpt": "chatgpt", "openai": "chatgpt", "open ai": "chatgpt",
            "google gemini": "gemini", "bard": "gemini", "bing": "copilot", "microsoft copilot": "copilot",
            "deep seek": "deepseek"}
# The newest reply on each site, when its page still looks like this (else: the new page text).
REPLY_SELECTORS = {
    "chatgpt": '[data-message-author-role="assistant"]',
    "gemini": "message-content",
    "claude": ".font-claude-response",
    "deepseek": ".ds-markdown",
    "perplexity": ".prose",
}
MAX_QUESTION = 4000
MAX_ANSWER = 4000
WAIT_SECONDS = 100  # long answers take a while (tools may run 120 s in all)
POLL_SECONDS = 1.5
_last: dict = {"site": None, "answer": ""}  # the last answer: "copy it", "save it as a PDF"
STEADY_POLLS = 3  # the answer stopped changing for this many polls: it's done

# Runs in the page: marks the biggest visible place to type (textarea or rich text box).
PROMPT_JS = r"""
() => {
  const visible = el => { const r = el.getBoundingClientRect(), s = getComputedStyle(el);
    return r.width > 40 && r.height > 10 && s.visibility !== 'hidden' && s.display !== 'none'; };
  const boxes = [...document.querySelectorAll('textarea, [contenteditable="true"], [role="textbox"]')]
    .filter(el => visible(el) && !el.disabled && !el.readOnly);
  if (!boxes.length) return false;
  const area = el => { const r = el.getBoundingClientRect(); return r.width * Math.max(r.height, 20); };
  boxes.sort((a, b) => area(b) - area(a));
  document.querySelectorAll('[data-agent-prompt]').forEach(el => el.removeAttribute('data-agent-prompt'));
  boxes[0].setAttribute('data-agent-prompt', '1');
  return true;
}
"""
REPLY_JS = r"""
sel => { const all = document.querySelectorAll(sel);
  return all.length ? (all[all.length - 1].innerText || '').trim() : null; }
"""
BUSY_JS = r"""
() => [...document.querySelectorAll('button, [role=button]')].some(b => {
  const t = (b.getAttribute('aria-label') || b.innerText || '').toLowerCase();
  return t.includes('stop') && b.getBoundingClientRect().width > 0; })
"""


def site_key(name: str) -> str | None:
    """'Chat GPT', 'chatgpt.com', 'ask gemini' -> 'chatgpt' / 'gemini'; None if not an AI site we know."""
    text = re.sub(r"\s+", " ", re.sub(r"\.(com|ai|app)\b", "", (name or "").lower())).strip()
    text = re.sub(r"^(?:ask|the|in|on)\s+", "", text)
    if text in AI_SITES:
        return text
    if text in _ALIASES:
        return _ALIASES[text]
    squashed = text.replace(" ", "")
    return squashed if squashed in AI_SITES else None


def _lines(text: str) -> list[str]:
    return [line.strip() for line in (text or "").splitlines() if line.strip()]


def new_answer(before: str, after: str, question: str) -> str:
    """The reply in the page text: what comes after the question, minus the page's own words
    (buttons, menus, 'ChatGPT can make mistakes') that were there before asking."""
    flat = re.sub(r"\s+", " ", question).strip()
    lines = _lines(after)
    start = 0
    key = flat[:60].lower()
    for i, line in enumerate(lines):
        if key and key in re.sub(r"\s+", " ", line).lower():
            start = i + 1  # the last place the question shows: the reply follows it
    chrome = set(_lines(before))
    return "\n".join(line for line in lines[start:] if line not in chrome).strip()


async def _reply(page, site: str, before: str, question: str) -> str:
    selector = REPLY_SELECTORS.get(site)
    if selector:
        try:
            text = await page.evaluate(REPLY_JS, selector)
        except Exception:
            text = None
        if text:
            return text
    after = await page.evaluate("() => document.body ? document.body.innerText : ''")
    return new_answer(before, after, question)


async def ask_on_page(page, question: str, site: str = "", wait: float = WAIT_SECONDS) -> dict:
    """Type the question on an open AI page, send it, and wait for the whole answer."""
    if not await page.evaluate(PROMPT_JS):
        return {"error": "I couldn't find where to type on that page. If it asks you to log in, log in once "
                         "in my browser window, then ask again."}
    before = await page.evaluate("() => document.body ? document.body.innerText : ''")
    box = page.locator('[data-agent-prompt="1"]').first
    await box.click()
    await page.keyboard.insert_text(question)
    await page.keyboard.press("Enter")
    loop = asyncio.get_running_loop()
    end = loop.time() + wait
    last, steady = "", 0
    while loop.time() < end:
        await asyncio.sleep(POLL_SECONDS)
        answer = await _reply(page, site, before, question)
        busy = await page.evaluate(BUSY_JS)
        steady = steady + 1 if answer and answer == last and not busy else 0
        last = answer
        if steady >= STEADY_POLLS:
            break
    if not last:
        return {"error": "No answer came back. The site may want a login or a captcha: have a look at my "
                         "browser window."}
    out = {"answer": last[:MAX_ANSWER], "truncated": len(last) > MAX_ANSWER}
    if steady < STEADY_POLLS:
        out["note"] = "It was still writing when I stopped waiting; this is what it had so far."
    return out


async def ask_ai_website(question: str, site: str = "chatgpt") -> dict:
    key = site_key(site or "chatgpt")
    if key is None:
        return {"error": f"I don't know the AI site {site!r}.", "sites": list(AI_SITES)}
    question = (question or "").strip()
    if not question:
        return {"error": "What should I ask?"}
    if len(question) > MAX_QUESTION:
        return {"error": f"That question is too long (max {MAX_QUESTION} characters)."}

    async def go():
        async with forms.BROWSER._lock:
            try:
                page = await forms.BROWSER.open(AI_SITES[key])
                out = await ask_on_page(page, question, key)
            except RuntimeError as exc:  # no browser could start
                return {"error": str(exc)}
            except Exception as exc:  # the site timed out or changed under us
                log_text = str(exc).splitlines()[0][:150] if str(exc) else type(exc).__name__
                return {"error": f"{key} didn't work just now: {log_text}"}
            if out.get("answer"):
                _last.update(site=key, answer=out["answer"])
            return {"site": key, "asked": question, **out}

    return await forms._guard(go())


async def copy_ai_answer() -> dict:
    """'Copy it' after an AI answered: the whole answer goes on the clipboard."""
    from app.tools.keyboard import copy_to_clipboard

    if not _last["answer"]:
        return {"error": "There's no AI answer to copy yet: ask one first."}
    out = await copy_to_clipboard(_last["answer"])
    if "error" in out:
        return out
    return {"copied": f"{_last['site']}'s answer", "characters": len(_last["answer"]),
            "note": "Paste it anywhere (press_shortcut paste)."}


def get_tools() -> list[Tool]:
    return [
        Tool("ask_ai_website",
             "Ask ChatGPT, Gemini, Claude, Copilot, Perplexity, DeepSeek or Grok on its website (in the "
             "assistant's own browser window) and get the answer back as text, to say it, copy it or type it "
             "somewhere. Only when the owner names one of these AIs ('ask ChatGPT to write a leave letter').",
             params(["question"], question={"type": "string", "description":
                                            "the full prompt you wrote from what the owner said (with its "
                                            "details, length, tone and format), not their raw words"},
                    site={"type": "string", "enum": list(AI_SITES)}),
             ask_ai_website, timeout=120),
        Tool("copy_ai_answer",
             "Copy the last answer from ChatGPT / Gemini / another AI site to the clipboard ('copy it', "
             "'copy the letter'), so the owner can paste it anywhere.",
             params(), copy_ai_answer),
    ]
