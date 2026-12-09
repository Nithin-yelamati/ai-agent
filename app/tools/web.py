"""Browser agent tools: use websites step by step, like a person (Nithin).

Works in the assistant's own Chrome window (the same saved profile as app/tools/forms.py), so the
owner can watch, and sites the owner logged in to there stay logged in.

Each tool returns a short "look" at the page: title, address, some visible text and a numbered list
of the things that can be clicked or typed into (e1, e2, ...). The agent picks the next step from
that, so a task is: web_go -> web_click / web_type / web_select / web_scroll ... until done.

Safety:
- Buttons that pay, order, send, post, delete, book or submit are never clicked by web_click; they
  need web_click_final, which always asks the owner first (with the button's text).
- Passwords, OTPs, card numbers, CVVs and PINs are never typed: the owner types them in the window.
- Only http(s) addresses are opened.
"""

from __future__ import annotations

import logging
import re

from app.agents.base import Tool, params
from app.tools import forms

log = logging.getLogger(__name__)

MAX_ELEMENTS = 60
MAX_TEXT = 1800

# Clicking these changes something for real (money, messages, data): only with the owner's yes.
FINAL_WORDS = re.compile(
    r"\b(buy|pay|payment|place (your )?order|order now|checkout|check out|purchase|proceed to pay|"
    r"submit|send|post|publish|tweet|reply|delete|remove|cancel (my )?(order|booking|subscription)|"
    r"confirm|book( now)?|reserve|transfer|subscribe|unsubscribe|donate|apply now|sign and|"
    # GitHub and similar: these change a repository for real (tabs like "Commits" stay clickable)
    r"commit|merge|squash and merge|rebase and merge|(create|open) (draft )?pull request|"
    r"close (issue|pull request|with comment)|reopen|approve|comment|push|fork|archive)\b", re.I)

# Enter in these boxes sends or posts (chats, comments, replies), so it needs web_click_final instead.
MESSAGE_BOX = re.compile(r"\b(message|comment|reply|post|tweet|chat|caption|what's on your mind|write)", re.I)

# Runs inside the page: tags visible interactive elements with data-agent-el="eN" (stable across
# looks) and describes them; elements in view come first.
LOOK_JS = r"""
(maxEls) => {
  window.__agentE = window.__agentE || 0;
  const tag = el => el.dataset.agentEl || (el.dataset.agentEl = 'e' + (window.__agentE++));
  const clean = t => (t || '').replace(/\s+/g, ' ').trim().slice(0, 80);
  const box = el => el.getBoundingClientRect();
  const visible = el => {
    const r = box(el), s = getComputedStyle(el);
    return r.width > 1 && r.height > 1 && s.visibility !== 'hidden' && s.display !== 'none' && s.opacity !== '0';
  };
  const inView = el => { const r = box(el); return r.bottom > 0 && r.top < innerHeight; };
  const labelOf = el => {
    const a = el.getAttribute('aria-label'); if (a) return clean(a);
    if (el.labels && el.labels.length) return clean(el.labels[0].innerText);
    return clean(el.placeholder || el.title || el.alt || el.name || '');
  };
  const sel = 'a[href], button, input, select, textarea, [role=button], [role=link], [role=tab], ' +
              '[role=menuitem], [role=option], [role=checkbox], [role=radio], [role=switch], [role=combobox], ' +
              '[contenteditable=true], summary';
  const seen = new Set(), items = [];
  for (const el of document.querySelectorAll(sel)) {
    if (seen.has(el) || !visible(el) || el.disabled || el.getAttribute('aria-disabled') === 'true') continue;
    if (el.tagName === 'INPUT' && (el.type || '').toLowerCase() === 'hidden') continue;
    seen.add(el);
    const tagName = el.tagName.toLowerCase();
    const role = el.getAttribute('role') || '';
    let kind = role || tagName;
    if (tagName === 'input') kind = (el.type || 'text').toLowerCase();
    if (tagName === 'a') kind = 'link';
    if (el.isContentEditable && !role) kind = 'textbox';
    const typing = ['text', 'search', 'email', 'tel', 'url', 'number', 'password', 'textarea', 'textbox',
                    'combobox', 'date', 'time', 'datetime-local', 'month', 'week'].includes(kind);
    let text = typing ? labelOf(el) : clean(el.innerText || el.value || '') || labelOf(el);
    const item = {id: tag(el), kind, text, view: inView(el)};
    if (typing) {
      item.value = kind === 'password' ? (el.value ? '(typed)' : '') : clean(el.value || el.innerText || '');
      item.autocomplete = (el.getAttribute('autocomplete') || '').toLowerCase();
      item.name = el.name || '';
    }
    if (tagName === 'select') item.options = [...el.options].slice(0, 15).map(o => clean(o.text));
    if (kind === 'checkbox' || kind === 'radio' || role === 'switch')
      item.checked = el.checked || el.getAttribute('aria-checked') === 'true';
    if (tagName === 'a') item.href = (el.getAttribute('href') || '').slice(0, 100);
    if (!item.text && !typing && !item.href) continue;
    items.push(item);
  }
  items.sort((a, b) => (b.view ? 1 : 0) - (a.view ? 1 : 0));
  const body = document.body ? document.body.innerText : '';
  return {title: document.title, url: location.href, text: body.replace(/\s+\n/g, '\n').replace(/\n{2,}/g, '\n'),
          elements: items.slice(0, maxEls), more: Math.max(0, items.length - maxEls),
          scroll: {y: Math.round(scrollY), height: document.documentElement.scrollHeight, view: innerHeight}};
}
"""


# ---- pure helpers (unit-tested) -------------------------------------------------------


def is_final(element: dict) -> bool:
    """Would clicking this do something real (pay, send, delete, submit...)? Decided by its words:
    a submit-type "Search" button is harmless, a "Place your order" link is not."""
    return bool(FINAL_WORDS.search(f"{element.get('text', '')} {element.get('name', '')}"))


def enter_sends(element: dict) -> bool:
    """Would pressing Enter in this box send a message or post? Search boxes never do."""
    words = f"{element.get('text', '')} {element.get('name', '')}"
    if element.get("kind") == "search" or re.search(r"\bsearch\b", words, re.I):
        return False
    return element.get("kind") in {"textbox", "textarea"} or bool(MESSAGE_BOX.search(words))


def is_secret_input(element: dict) -> bool:
    return forms.is_secret({"kind": element.get("kind"), "autocomplete": element.get("autocomplete", ""),
                            "label": element.get("text", ""), "name": element.get("name", "")})


def summarize(look: dict) -> dict:
    """The page as the LLM sees it: short, numbered, with secret and final things marked."""
    elements = []
    for e in look["elements"]:
        item = {"id": e["id"], "kind": e["kind"], "text": e.get("text") or "(no text)"}
        for key in ("value", "options", "checked"):
            if e.get(key) not in (None, "", []):
                item[key] = e[key]
        if not e.get("view"):
            item["offscreen"] = True
        if e["kind"] in {"password", "text", "email", "tel", "number", "textbox"} and is_secret_input(e):
            item["secret"] = True  # the owner types it
        elif is_final(e):
            item["final"] = True  # web_click_final only, after the owner says yes
        elements.append(item)
    text = look.get("text", "").strip()
    out = {"title": look.get("title", ""), "url": look.get("url", ""),
           "text": text[:MAX_TEXT] + (" ..." if len(text) > MAX_TEXT else ""), "elements": elements}
    if look.get("more"):
        out["more_elements"] = look["more"]
    scroll = look.get("scroll") or {}
    if scroll and scroll.get("height", 0) > scroll.get("y", 0) + scroll.get("view", 0) + 50:
        out["can_scroll_down"] = True
    return out


# ---- browser actions ------------------------------------------------------------------------

BROWSER = forms.BROWSER  # one window for forms and browsing
_last: dict[str, dict] = {}  # element id -> description, from the latest look


async def _look() -> dict:
    page = await BROWSER.page()
    await BROWSER.settle(page)
    page = await BROWSER.page()
    raw = await page.evaluate(LOOK_JS, MAX_ELEMENTS)
    _last.clear()
    _last.update({e["id"]: e for e in raw["elements"]})
    return summarize(raw)


async def _guard(coro) -> dict:
    try:
        return await coro
    except ImportError:
        return {"error": "The browser agent needs Playwright: pip install -r requirements-desktop.txt"}
    except Exception as exc:  # a step failing shouldn't crash the agent: tell it what happened
        log.warning("web step failed: %s", exc)
        return {"error": str(exc).splitlines()[0][:200]}


def _element(element_id: str) -> tuple[dict | None, dict | None]:
    e = _last.get(element_id.strip())
    if e is None:
        return None, {"error": f"No element {element_id!r} on the last look; call web_look for fresh ids."}
    return e, None


async def _locator(element_id: str):
    page = await BROWSER.page()
    return page, page.locator(f'[data-agent-el="{element_id.strip()}"]').first


async def web_go(url: str) -> dict:
    from app.tools.browser import site_url

    safe = site_url(url)
    if safe is None:
        return {"error": f"{url!r} isn't a web address."}

    async def go():
        async with BROWSER._lock:
            await BROWSER.open(safe)
            return await _look()

    return await _guard(go())


async def web_look() -> dict:
    async def go():
        async with BROWSER._lock:
            return await _look()

    return await _guard(go())


async def _click(element_id: str, final: bool) -> dict:
    async def go():
        async with BROWSER._lock:
            e, err = _element(element_id)
            if err:
                return err
            if is_final(e) and not final:
                return {"error": f"{e.get('text') or element_id!r} is a final button (it pays, sends, deletes "
                                 "or submits): use web_click_final, which asks the owner first."}
            page, el = await _locator(element_id)
            pages = len(page.context.pages)
            await el.scroll_into_view_if_needed(timeout=5000)
            await el.click(timeout=8000)
            if len(page.context.pages) > pages:
                await (await BROWSER.page()).bring_to_front()  # it opened a new tab: follow it
            return {"clicked": e.get("text") or element_id, **(await _look())}

    return await _guard(go())


async def web_click(element_id: str) -> dict:
    return await _click(element_id, final=False)


def _same_label(said: str, actual: str) -> bool:
    a, b = forms._norm(said), forms._norm(actual)
    return bool(a and b) and (a in b or b in a)


async def web_click_final(element_id: str, label: str = "") -> dict:
    """Pay / order / send / submit / delete: the tool's confirm asks the owner before this runs.

    The owner was asked about `label`, so the button must really say that."""
    e = _last.get(element_id.strip())
    if e is not None and not _same_label(label, e.get("text", "")):
        return {"error": f"That button says {e.get('text')!r}, not {label!r}. Ask again with its real text."}
    return await _click(element_id, final=True)


async def web_type(element_id: str, text: str, press_enter: bool = False) -> dict:
    async def go():
        async with BROWSER._lock:
            e, err = _element(element_id)
            if err:
                return err
            if is_secret_input(e):
                return {"error": "That's a password / OTP / card field: the owner types it in the browser window."}
            if press_enter and enter_sends(e):
                return {"error": "Enter would send this. Type it without press_enter, then use web_click_final "
                                 "on the Send / Post button so the owner is asked first."}
            page, el = await _locator(element_id)
            await el.scroll_into_view_if_needed(timeout=5000)
            if e["kind"] in {"textbox", "combobox"} and not await el.evaluate("x => 'value' in x"):
                await el.click(timeout=8000)
                await page.keyboard.type(text, delay=10)
            else:
                await el.fill(text, timeout=8000)
            if press_enter:
                await el.press("Enter")
            return {"typed_into": e.get("text") or element_id, **(await _look())}

    return await _guard(go())


async def web_select(element_id: str, option: str) -> dict:
    async def go():
        async with BROWSER._lock:
            e, err = _element(element_id)
            if err:
                return err
            choice = forms.pick_option([{"text": o} for o in e.get("options") or []], option)
            if choice is None:
                return {"error": f"No option like {option!r}. Options: {', '.join((e.get('options') or [])[:10])}"}
            _, el = await _locator(element_id)
            await el.select_option(label=choice["text"], timeout=8000)
            return {"selected": choice["text"], **(await _look())}

    return await _guard(go())


async def web_scroll(direction: str = "down") -> dict:
    async def go():
        async with BROWSER._lock:
            page = await BROWSER.page()
            step = -0.8 if direction.strip().lower() == "up" else 0.8
            await page.evaluate("s => window.scrollBy(0, innerHeight * s)", step)
            return await _look()

    return await _guard(go())


async def web_back() -> dict:
    async def go():
        async with BROWSER._lock:
            page = await BROWSER.page()
            await page.go_back(wait_until="domcontentloaded", timeout=15000)
            return await _look()

    return await _guard(go())


def get_tools() -> list[Tool]:
    eid = {"type": "string", "description": "element id from the last look, e.g. 'e12'"}
    return [
        Tool("web_go", "Open a web address in the assistant's browser window and look at the page.",
             params(["url"], url={"type": "string"}), web_go),
        Tool("web_look", "Look at the current page again (fresh element ids).", params([]), web_look),
        Tool("web_click", "Click a link, button, tab or menu item. Not for final buttons (pay, order, send, "
             "submit, delete): use web_click_final for those.", params(["element_id"], element_id=eid), web_click),
        Tool("web_click_final",
             "Click a final button (pay, place order, send, post, submit, book, delete, confirm). The owner is "
             "asked first. label = the button's text.",
             params(["element_id", "label"], element_id=eid, label={"type": "string"}),
             web_click_final, confirm='Should I click "{label}" on this page?'),
        Tool("web_type", "Type into a text box. press_enter=true to search / send the box.",
             params(["element_id", "text"], element_id=eid, text={"type": "string"},
                    press_enter={"type": "boolean"}), web_type),
        Tool("web_select", "Choose an option in a dropdown.",
             params(["element_id", "option"], element_id=eid, option={"type": "string"}), web_select),
        Tool("web_scroll", "Scroll the page to see more.",
             params([], direction={"type": "string", "enum": ["down", "up"]}), web_scroll),
        Tool("web_back", "Go back to the previous page.", params([]), web_back),
    ]
