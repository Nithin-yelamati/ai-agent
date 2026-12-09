"""Fill in web forms (Jai Surya).

The assistant drives its own Chrome window with Playwright: a separate, saved browser profile
(<data dir>/browser-profile), because Chrome doesn't let programs take over the owner's
everyday window. Log in to sites there once and they stay logged in.

Flow: open_form_page -> (read_form) -> get_my_details -> fill_form -> ask for anything missing
-> submit_form (always asks first).

Never filled, even if asked: passwords, OTPs, card numbers, CVVs, PINs. They're marked
"secret" and left for the owner to type. Saved details (name, email, phone, address...) live
only on this laptop (<data dir>/profile.json), and secrets / ID numbers are never saved.

Needs: pip install -r requirements-desktop.txt (playwright) and Chrome or Edge installed.
"""

from __future__ import annotations

import asyncio
import logging
import re

from app.agents.base import Tool, params
from app.tools._shell import JsonStore, data_dir

log = logging.getLogger(__name__)

PROFILE = JsonStore("profile.json", {"details": {}})
MAX_FIELDS = 40
MAX_OPTIONS = 15
PAGE_SETTLE_MS = 5000

_SECRET_AUTOCOMPLETE = {"current-password", "new-password", "one-time-code", "cc-number", "cc-csc",
                        "cc-exp", "cc-exp-month", "cc-exp-year"}
_SECRET_WORDS = re.compile(
    r"pass ?word|passcode|\botp\b|one[- ]?time|verification code|\bcvv|\bcvc|security code|card ?number|"
    r"credit card|debit card|\bpin\b|upi pin|\bmpin\b", re.I)
_DONT_SAVE = re.compile(r"aadh?aar|\bpan\b|passport|account number|acct|ssn|social security", re.I)
_YES = {"yes", "y", "true", "on", "1", "checked", "check", "tick", "ticked", "agree", "i agree", "agreed", "sure",
        "ok", "okay"}

# Runs inside the page: finds the visible form fields, tags each with data-agent-field="fN"
# (stable across scans), and describes them. Handles normal HTML inputs and ARIA widgets
# (Google Forms uses role=radio / role=checkbox).
SCAN_JS = r"""
() => {
  window.__agentN = window.__agentN || 0;
  const tag = el => el.dataset.agentField || (el.dataset.agentField = 'f' + (window.__agentN++));
  const clean = t => (t || '').replace(/\s+/g, ' ').trim().slice(0, 150);
  const visible = el => {
    const r = el.getBoundingClientRect(), s = getComputedStyle(el);
    return r.width > 0 && r.height > 0 && s.visibility !== 'hidden' && s.display !== 'none';
  };
  const byIds = ids => clean((ids || '').split(/\s+/).map(i => document.getElementById(i)?.innerText || '').join(' '));
  const labelOf = el => {
    if (el.getAttribute('aria-label')) return clean(el.getAttribute('aria-label'));
    const by = byIds(el.getAttribute('aria-labelledby')); if (by) return by;
    if (el.labels && el.labels.length) return clean(el.labels[0].innerText);
    const wrap = el.closest('label'); if (wrap) return clean(wrap.innerText);
    if (el.placeholder) return clean(el.placeholder);
    let p = el.parentElement;
    for (let i = 0; i < 4 && p; i++, p = p.parentElement) {
      const t = clean(p.innerText); if (t && t.length <= 150) return t;
    }
    return clean(el.name || el.id);
  };
  const groupLabel = el => {
    const g = el.closest('[role=radiogroup], fieldset, [role=group]');
    if (!g) return clean(el.name);
    if (g.tagName === 'FIELDSET') { const lg = g.querySelector('legend'); if (lg) return clean(lg.innerText); }
    return clean(g.getAttribute('aria-label')) || byIds(g.getAttribute('aria-labelledby')) || clean(el.name);
  };
  const required = el => el.required || el.getAttribute('aria-required') === 'true'
    || !!el.closest('[aria-required=true]');
  const fields = [], groups = {};
  const skip = new Set(['hidden', 'submit', 'button', 'image', 'reset', 'file']);

  for (const el of document.querySelectorAll('input, select, textarea')) {
    const type = el.tagName === 'INPUT' ? (el.type || 'text').toLowerCase() : el.tagName.toLowerCase();
    if (skip.has(type) || el.disabled || el.readOnly || !visible(el)) continue;
    if (type === 'radio') {
      const key = 'n:' + (el.name || tag(el));
      if (!groups[key]) {
        groups[key] = {id: tag(el), kind: 'radio', label: groupLabel(el), required: required(el), value: '',
                       options: [], name: el.name || '', autocomplete: ''};
        fields.push(groups[key]);
      }
      groups[key].options.push({id: tag(el), text: labelOf(el) || el.value});
      if (el.checked) groups[key].value = labelOf(el) || el.value;
      continue;
    }
    const f = {id: tag(el), kind: type === 'select-one' ? 'select' : type, label: labelOf(el), required: required(el),
               name: el.name || '', autocomplete: (el.getAttribute('autocomplete') || '').toLowerCase()};
    if (el.tagName === 'SELECT') {
      f.kind = 'select';
      f.options = [...el.options].filter(o => o.value !== '' || o.text.trim())
        .map(o => ({id: '', text: clean(o.text)}));
      f.value = el.selectedIndex >= 0 && el.value !== '' ? clean(el.options[el.selectedIndex].text) : '';
    } else if (type === 'checkbox') {
      f.value = el.checked ? 'yes' : '';
    } else {
      f.value = type === 'password' ? (el.value ? '(typed)' : '') : clean(el.value);
    }
    fields.push(f);
  }

  for (const el of document.querySelectorAll('[role=radio], [role=checkbox]')) {
    if (el.matches('input') || !visible(el) || el.getAttribute('aria-disabled') === 'true') continue;
    const text = clean(el.getAttribute('aria-label') || el.getAttribute('data-value') || el.innerText);
    if (el.getAttribute('role') === 'checkbox') {
      fields.push({id: tag(el), kind: 'checkbox', label: text, required: required(el), name: '', autocomplete: '',
                   value: el.getAttribute('aria-checked') === 'true' ? 'yes' : '', aria: true});
      continue;
    }
    const g = el.closest('[role=radiogroup]') || el.parentElement;
    const key = 'g:' + tag(g);
    if (!groups[key]) {
      groups[key] = {id: tag(el), kind: 'radio', label: groupLabel(el), required: required(el), value: '',
                     options: [], name: '', autocomplete: '', aria: true};
      fields.push(groups[key]);
    }
    groups[key].options.push({id: tag(el), text});
    if (el.getAttribute('aria-checked') === 'true') groups[key].value = text;
  }
  return {title: document.title, url: location.href, fields};
}
"""

SUBMIT_JS = r"""
() => {
  const visible = el => { const r = el.getBoundingClientRect(); return r.width > 0 && r.height > 0; };
  const words = /^(submit|send|register|sign ?up|apply|continue|next|save|book|confirm|done|proceed)\b/i;
  const tagIt = el => { el.dataset.agentSubmit = '1'; return (el.innerText || el.value || '').trim().slice(0, 40); };
  const field = document.querySelector('[data-agent-field]');
  const form = field && field.closest('form');
  const scope = form || document;
  for (const el of scope.querySelectorAll('button[type=submit], input[type=submit]')) if (visible(el)) return tagIt(el);
  for (const el of scope.querySelectorAll('button, [role=button], input[type=button]')) {
    const t = (el.innerText || el.value || el.getAttribute('aria-label') || '').trim();
    if (visible(el) && words.test(t)) return tagIt(el);
  }
  return null;
}
"""


# ---- pure helpers (unit-tested) -------------------------------------------------------


def is_secret(field: dict) -> bool:
    if field.get("kind") == "password" or field.get("autocomplete") in _SECRET_AUTOCOMPLETE:
        return True
    text = f"{field.get('label', '')} {field.get('name', '')}"
    return bool(_SECRET_WORDS.search(text))


def for_llm(scan: dict) -> dict:
    """Trim a page scan to what the LLM needs."""
    out = []
    for f in scan["fields"][:MAX_FIELDS]:
        item = {"id": f["id"], "label": f["label"] or "(no label)", "type": f["kind"]}
        if f.get("required"):
            item["required"] = True
        if f.get("value"):
            item["value"] = f["value"]
        if f.get("options"):
            item["options"] = [o["text"] for o in f["options"][:MAX_OPTIONS]]
        if is_secret(f):
            item["secret"] = True
        out.append(item)
    result = {"title": scan["title"], "url": scan["url"], "fields": out}
    if len(scan["fields"]) > MAX_FIELDS:
        result["more_fields"] = len(scan["fields"]) - MAX_FIELDS
    if not out:
        result["note"] = "No form fields found on this page."
    return result


def _norm(text: str) -> str:
    return re.sub(r"[^\w]+", " ", text.lower()).strip()


def _has_words(text: str, words: str) -> bool:
    """`words` appears in `text` as whole words: "no" is in "no thanks", not in "i don t know"."""
    return bool(words) and re.search(rf"(?<!\w){re.escape(words)}(?!\w)", text) is not None


def pick_option(options: list[dict], value: str) -> dict | None:
    """Best option for a spoken value: exact, then starts-with, then contains as whole words (either way)."""
    v = _norm(value)
    if not v:
        return None
    texts = [(o, _norm(o["text"])) for o in options]
    for test in (lambda t: t == v, lambda t: t.startswith(v), lambda t: _has_words(t, v),
                 lambda t: _has_words(v, t)):
        hits = [o for o, t in texts if test(t)]
        if hits:
            return hits[0]
    return None


def wants_ticked(value: str) -> bool:
    """A spoken answer for a checkbox: "Yes.", "yes please", "sure", "tick it" tick it; anything else unticks."""
    v = _norm(value)
    return v in _YES or v.split(" ")[0] in _YES - {"1", "on", "y"} or v in {"tick it", "check it"}


def find_field(fields: list[dict], ref: str) -> dict | None:
    """A field by id ('f3') or by its label ('Email address')."""
    for f in fields:
        if f["id"] == ref:
            return f
    r = _norm(ref)
    # Only "label contains what was asked": the reverse would let "Shoe size" fill "Size".
    for test in (lambda t: t == r, lambda t: bool(r) and r in t):
        hits = [f for f in fields if test(_norm(f["label"]))]
        if len(hits) == 1:
            return hits[0]
    return None


# ---- the assistant's browser ----------------------------------------------------------------


class FormBrowser:
    """One Chrome window for the whole session, started on first use."""

    def __init__(self, headless: bool = False) -> None:
        self.headless = headless
        self._pw = None
        self._ctx = None
        self.fields: list[dict] = []  # from the last scan, for fill_form
        self._lock = asyncio.Lock()

    async def _context(self):
        if self._ctx is not None:
            return self._ctx
        from playwright.async_api import async_playwright

        self._pw = await async_playwright().start()
        profile = data_dir() / "browser-profile"
        last_error: Exception | None = None
        for channel in ("chrome", "msedge", None):  # installed Chrome, then Edge, then Playwright's own
            try:
                self._ctx = await self._pw.chromium.launch_persistent_context(
                    str(profile), channel=channel, headless=self.headless, no_viewport=True)
                break
            except Exception as exc:
                last_error = exc
        if self._ctx is None:
            await self._pw.stop()
            self._pw = None
            raise RuntimeError(f"Couldn't start a browser (install Chrome): {last_error}")
        self._ctx.on("close", lambda *_: self._forget())
        return self._ctx

    def _forget(self) -> None:  # the owner closed the window: start fresh next time
        self._ctx = None
        self.fields = []

    async def close(self) -> None:
        if self._ctx is not None:
            await self._ctx.close()
        if self._pw is not None:
            await self._pw.stop()
        self._ctx = self._pw = None

    async def page(self, new: bool = False):
        ctx = await self._context()
        if new or not ctx.pages:
            return await ctx.new_page()
        return ctx.pages[-1]  # the newest tab: follows links that opened a new tab

    async def open(self, url: str):
        page = await self.page()
        await page.goto(url, wait_until="domcontentloaded", timeout=30000)
        await page.bring_to_front()
        await self.settle(page)
        return page

    @staticmethod
    async def settle(page) -> None:
        try:
            await page.wait_for_load_state("networkidle", timeout=PAGE_SETTLE_MS)
        except Exception:
            pass  # busy pages never go idle; the form is usually there by now

    async def scan(self) -> dict:
        page = await self.page()
        scan = await page.evaluate(SCAN_JS)
        self.fields = scan["fields"]
        return scan

    async def fill(self, field: dict, value: str) -> str | None:
        """Fill one field; returns an error message or None."""
        page = await self.page()
        kind = field["kind"]
        el = page.locator(f'[data-agent-field="{field["id"]}"]')
        if kind == "radio":
            option = pick_option(field["options"], value)
            if option is None:
                return f"no option like {value!r} (options: {', '.join(o['text'] for o in field['options'][:8])})"
            target = page.locator(f'[data-agent-field="{option["id"]}"]')
            await (target.click() if field.get("aria") else target.check())
        elif kind == "select":
            option = pick_option(field["options"], value)
            if option is None:
                return f"no option like {value!r} (options: {', '.join(o['text'] for o in field['options'][:8])})"
            await el.select_option(label=option["text"])
        elif kind == "checkbox":
            want = wants_ticked(value)
            if field.get("aria"):
                if (await el.get_attribute("aria-checked") == "true") != want:
                    await el.click()
            else:
                await el.set_checked(want)
        else:
            await el.fill(value)
        return None

    async def submit(self) -> dict:
        page = await self.page()
        label = await page.evaluate(SUBMIT_JS)
        if label is None:
            return {"error": "I couldn't find a submit button on this page."}
        before = page.url
        await page.locator('[data-agent-submit="1"]').first.click()
        await self.settle(page)
        page = await self.page()
        invalid = await page.evaluate("() => document.querySelectorAll('[data-agent-field]:invalid').length")
        text = await page.evaluate("() => (document.body ? document.body.innerText : '').trim().slice(0, 400)")
        return {"clicked": label or "submit", "page_changed": page.url != before, "title": await page.title(),
                "invalid_fields": invalid, "page_says": re.sub(r"\s+", " ", text)}


BROWSER = FormBrowser()


async def _guard(coro):
    try:
        return await coro
    except ImportError:
        return {"error": "Form filling needs Playwright: pip install -r requirements-desktop.txt"}


# ---- tools --------------------------------------------------------------------------------


async def open_form_page(url: str) -> dict:
    from app.tools.browser import site_url

    safe = site_url(url)
    if safe is None:
        return {"error": f"{url!r} isn't a web address."}

    async def go():
        async with BROWSER._lock:
            await BROWSER.open(safe)
            return for_llm(await BROWSER.scan())

    return await _guard(go())


async def read_form() -> dict:
    async def go():
        async with BROWSER._lock:
            return for_llm(await BROWSER.scan())

    return await _guard(go())


async def fill_form(entries: list) -> dict:
    async def go():
        async with BROWSER._lock:
            if not BROWSER.fields:
                await BROWSER.scan()
            filled, problems = [], []
            for entry in entries:
                ref, value = str(entry.get("field", "")), str(entry.get("value", ""))
                field = find_field(BROWSER.fields, ref)
                if field is None:
                    problems.append({"field": ref, "error": "no such field; use read_form for the ids"})
                elif is_secret(field):
                    problems.append({"field": field["label"], "error": "secret field: the owner must type it"})
                else:
                    try:
                        error = await BROWSER.fill(field, value)
                    except Exception as exc:  # one stubborn field mustn't stop the rest
                        error = str(exc).splitlines()[0][:150]
                    if error:
                        problems.append({"field": field["label"], "error": error})
                    else:
                        filled.append(field["label"])
            scan = await BROWSER.scan()
            missing = [f["label"] for f in scan["fields"]
                       if f.get("required") and not f.get("value") and not is_secret(f)]
            out: dict = {"filled": filled, "still_required": missing[:15]}
            if problems:
                out["problems"] = problems
            secrets = [f["label"] for f in scan["fields"] if is_secret(f) and not f.get("value")]
            if secrets:
                out["owner_must_type"] = secrets
            return out

    return await _guard(go())


async def submit_form() -> dict:
    async def go():
        async with BROWSER._lock:
            result = await BROWSER.submit()
            BROWSER.fields = []
            return result

    return await _guard(go())


async def get_my_details() -> dict:
    details = PROFILE.load()["details"]
    return {"details": details} if details else {"details": {}, "note": "No details saved yet."}


def _detail_key(name: str) -> str:
    """'My email', 'the email', 'email' -> 'email'."""
    return re.sub(r"^(?:my|the) ", "", _norm(name)).replace(" ", "_")


async def save_my_details(name: str, value: str) -> dict:
    key = _detail_key(name)
    if not key or not value.strip():
        return {"error": "Give a name and a value, e.g. name='email', value='me@example.com'."}
    if _SECRET_WORDS.search(name) or _DONT_SAVE.search(name):
        return {"error": f"I don't save {name}: passwords, card details and ID numbers stay with you."}
    data = PROFILE.load()
    data["details"][key] = value.strip()
    PROFILE.save(data)
    return {"saved": key}


async def forget_my_detail(name: str) -> dict:
    key = _detail_key(name)
    data = PROFILE.load()
    if data["details"].pop(key, None) is None:
        return {"error": f"Nothing saved as {name!r}."}
    PROFILE.save(data)
    return {"forgot": key}


def get_tools() -> list[Tool]:
    entry = {"type": "object", "properties": {
        "field": {"type": "string", "description": "field id from read_form (e.g. 'f3'), or its label"},
        "value": {"type": "string", "description": "text; for choices the option text; for checkboxes yes/no"},
    }, "required": ["field", "value"]}
    return [
        Tool("open_form_page",
             "Open a web page with a form in the assistant's own browser window and list its fields "
             "(id, label, type, options, required). Use for 'fill in this form', registrations, applications.",
             params(["url"], url={"type": "string"}), open_form_page, timeout=60),
        Tool("read_form",
             "List the form fields on the page currently open in the assistant's browser (after the owner "
             "navigated, logged in, or moved to the next page of a form).",
             params(), read_form, timeout=30),
        Tool("fill_form",
             "Fill several fields at once on the page in the assistant's browser. Doesn't submit. Returns what "
             "was filled, what's still required, and secret fields the owner must type themselves.",
             params(["entries"], entries={"type": "array", "items": entry}), fill_form, timeout=60),
        Tool("submit_form",
             "Press the form's submit / next button in the assistant's browser and report what the page says.",
             params(), submit_form, confirm="Submit the form now?", timeout=60),
        Tool("get_my_details",
             "The owner's saved details for forms: name, email, phone, address, date of birth, etc.",
             params(), get_my_details),
        Tool("save_my_details",
             "Save one of the owner's details for future forms, e.g. name='email', value='me@example.com'. "
             "Never for passwords, card details or ID numbers.",
             params(["name", "value"], name={"type": "string"}, value={"type": "string"}), save_my_details),
        Tool("forget_my_detail", "Delete one saved detail, e.g. 'address'.",
             params(["name"], name={"type": "string"}), forget_my_detail),
    ]
