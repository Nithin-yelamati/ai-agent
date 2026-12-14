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
MAX_CLICKABLE = 60
MAX_PAGE_TEXT = 2500
RESUME_TYPES = {".pdf", ".doc", ".docx", ".rtf", ".txt"}
OPTIONS_WAIT_MS = 3000  # a custom dropdown's list can load its options from the site first
FILE_CHOOSER_WAIT_MS = 5000
_UPLOAD_BUTTON = re.compile(r"upload|attach|resume|\bcv\b|browse|choose file|select file", re.I)
_UPLOAD_ASK = re.compile(r"upload|attach|resume|\bcv\b|file|document|biodata", re.I)
# Pressing these sends something (an application, a sign-up, a payment): only press_on_page, which asks first.
SENDS = re.compile(r"^(easy apply|apply|submit|send|post|pay|place order|buy|register|sign ?up|create account|"
                   r"join now|agree (&|and) join|confirm|finish|done)\b", re.I)
PAGE_SETTLE_MS = 5000
BUTTON_WORDS = 5  # texts this short are buttons, where "Proceed to pay" / "Yes, delete" must be caught too


def is_final(text: str) -> bool:
    """Pressing this sends, pays, deletes or submits (press_on_page only, after the owner's yes). Short
    button texts are checked for any final word; long ones (job cards) only for how they start."""
    from app.tools.web import FINAL_WORDS

    text = (text or "").strip()
    return bool(SENDS.search(text)) or (len(text.split()) <= BUTTON_WORDS and bool(FINAL_WORDS.search(text)))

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
  const skip = new Set(['hidden', 'submit', 'button', 'image', 'reset']);

  for (const el of document.querySelectorAll('input, select, textarea')) {
    const type = el.tagName === 'INPUT' ? (el.type || 'text').toLowerCase() : el.tagName.toLowerCase();
    if (skip.has(type) || el.disabled || el.readOnly) continue;
    if (type === 'file') {  // resume uploads are often a hidden input behind an "Upload" button
      fields.push({id: tag(el), kind: 'file', label: labelOf(el) || 'Upload file', required: required(el),
                   name: el.name || '', autocomplete: '', value: el.files && el.files.length ? el.files[0].name : '',
                   accept: el.accept || ''});
      continue;
    }
    if (!visible(el)) continue;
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
    } else if (el.tagName === 'INPUT' && (el.getAttribute('role') === 'combobox' || el.closest('[role=combobox]')
               || el.getAttribute('aria-haspopup') === 'listbox' || el.getAttribute('aria-autocomplete') === 'list')) {
      f.kind = 'combobox';  // type to filter, then pick from the list (React-Select, Workday, Greenhouse...)
      f.value = clean(el.value);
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
  // Custom dropdowns drawn with divs / buttons: click, then pick an option from the list that opens.
  const unset = /^(select|choose|please select|pick|--|none selected)\b/i;
  for (const el of document.querySelectorAll('[role=combobox], [aria-haspopup=listbox]')) {
    if (el.matches('input, select, textarea') || el.querySelector('input, select') || !visible(el)
        || el.getAttribute('aria-disabled') === 'true') continue;
    const shown = clean(el.innerText);
    fields.push({id: tag(el), kind: 'combobox', label: labelOf(el), required: required(el), name: '',
                 autocomplete: '', value: unset.test(shown) ? '' : shown});
  }
  for (const el of document.querySelectorAll('[contenteditable=true], [contenteditable=""]')) {
    if (!visible(el) || (el.parentElement && el.parentElement.closest('[contenteditable=true], [contenteditable=""]')))
      continue;  // only the outer box of nested editors
    fields.push({id: tag(el), kind: 'text', label: labelOf(el) || 'Type here', required: required(el), name: '',
                 autocomplete: '', value: clean(el.innerText), editable: true});
  }
  return {title: document.title, url: location.href, fields};
}
"""

# Runs inside the page: what it says and what can be clicked (buttons, links, job cards), each
# tagged data-agent-click="cN" so click_on_page can find it again.
PAGE_JS = r"""
(max) => {
  window.__agentC = window.__agentC || 0;
  const clean = t => (t || '').replace(/\s+/g, ' ').trim();
  const visible = el => {
    const r = el.getBoundingClientRect(), s = getComputedStyle(el);
    return r.width > 0 && r.height > 0 && s.visibility !== 'hidden' && s.display !== 'none';
  };
  const items = [], seen = new Set();
  const sel = 'a[href], button, [role=button], [role=link], [role=tab], [role=option], [role=menuitem], '
            + 'input[type=submit], input[type=button], label.chip, [class*=chip], [class*=Chip]';
  for (const el of document.querySelectorAll(sel)) {
    if (!visible(el) || el.disabled || el.getAttribute('aria-disabled') === 'true') continue;
    const text = clean(el.innerText || el.value || el.getAttribute('aria-label') || el.title).slice(0, 120);
    if (!text || seen.has(el)) continue;
    seen.add(el);
    el.dataset.agentClick = el.dataset.agentClick || ('c' + (window.__agentC++));
    const kind = el.tagName === 'A' || el.getAttribute('role') === 'link' ? 'link' : 'button';
    items.push({id: el.dataset.agentClick, text, kind});
    if (items.length >= max) break;
  }
  const shown = [...document.querySelectorAll('[role=dialog], [aria-modal=true], dialog[open]')]
    .filter(d => visible(d) && d.getAttribute('aria-hidden') !== 'true');
  const main = shown[shown.length - 1] || [...document.querySelectorAll('main')].find(visible) || document.body;
  return {title: document.title, url: location.href, text: clean(main ? main.innerText : '').slice(0, 3000),
          dialog: main && main.getAttribute('role') === 'dialog', clickable: items};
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


def resume_path(value: str) -> str:
    """'resume' / 'my CV' -> the saved resume file; or a path that was said. '!reason' if there's none."""
    from pathlib import Path

    said = value.strip().strip('"')
    if _norm(said) in {"", "resume", "my resume", "cv", "my cv", "the resume", "biodata"}:
        said = PROFILE.load()["details"].get("resume", "")
        if not said:
            return "!no resume saved: ask the owner where it is, then save_my_details resume <path>"
    path = Path(said).expanduser()
    if not path.is_file():
        return f"!{path.name or said!r} isn't a file on this laptop"
    if path.suffix.lower() not in RESUME_TYPES:
        return f"!{path.name} isn't a document (pdf, doc, docx)"
    return str(path)


def find_clickable(items: list[dict], ref: str, number: int = 0) -> dict | list[dict] | None:
    """A button or link by id ('c4') or its words: exact, then starts with, then contains. Several that
    contain it and no number: all of them, to ask which."""
    for item in items:
        if item["id"] == ref:
            return item
    r = _norm(ref)
    if not r:
        return None
    for test in (lambda t: t == r, lambda t: t.startswith(r), lambda t: _has_words(t, r)):
        hits = [i for i in items if test(_norm(i["text"]))]
        if not hits:
            continue
        if number:
            return hits[number - 1] if 0 < number <= len(hits) else None
        if len(hits) == 1:
            return hits[0]
        else:
            exact_buttons = [i for i in hits if i["kind"] == "button"]
            return exact_buttons[0] if len(exact_buttons) == 1 else hits
    return None


def page_for_llm(info: dict) -> dict:
    out = {"title": info["title"], "url": info["url"], "text": info["text"][:MAX_PAGE_TEXT],
           "clickable": [f'{i["id"]}: {i["text"][:70]}' + (" (link)" if i["kind"] == "link" else "")
                         for i in info["clickable"]]}
    if info.get("dialog"):
        out["note"] = "A popup is open (e.g. Easy Apply): text and buttons are from it."
    return out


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
        self.clickable: list[dict] = []  # from the last read_page, for click_on_page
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
        elif kind == "combobox":
            return await self._choose(page, el, value)
        elif kind == "file":
            path = resume_path(value)
            if isinstance(path, str) and path.startswith("!"):
                return path[1:]
            await el.set_input_files(path)
        elif field.get("editable"):  # a chat-style box (Naukri's questions): click it, then type
            await el.click()
            await page.keyboard.press("Control+A")
            await page.keyboard.insert_text(value)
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

    async def _choose(self, page, el, value: str) -> str | None:
        """A custom dropdown: open it (typing to filter if it's a text box), then click the best option."""
        from playwright.async_api import TimeoutError as PlaywrightTimeout

        await el.click()
        typed = await el.evaluate("e => e.tagName === 'INPUT'")
        if typed:
            await el.fill(value)
        owns = await el.get_attribute("aria-controls") or await el.get_attribute("aria-owns")
        scope = f'[id="{owns}"] ' if owns else ""
        options = page.locator(f"{scope}[role=option]:visible")
        try:
            await options.first.wait_for(state="visible", timeout=OPTIONS_WAIT_MS)
        except PlaywrightTimeout:
            if typed:
                return None  # no list came up: the typed text is the answer (a free-text box)
            return "the list didn't open; try click_on_page on it, then on the option"
        texts = [" ".join(t.split()) for t in (await options.all_inner_texts())[:100]]
        option = pick_option([{"id": str(i), "text": t} for i, t in enumerate(texts)], value)
        if option is None:
            await page.keyboard.press("Escape")
            return f"no option like {value!r} (options: {', '.join(texts[:8])})"
        await options.nth(int(option["id"])).click()
        return None

    async def upload_by_button(self, value: str) -> str | None:
        """No file box on the page, only an "Upload resume" button that makes one: click it and give the
        file to the file picker it opens (Playwright catches the picker, so no Windows dialog shows)."""
        from playwright.async_api import TimeoutError as PlaywrightTimeout

        path = resume_path(value)
        if path.startswith("!"):
            return path[1:]
        page = await self.page()
        buttons = page.locator("button:visible, [role=button]:visible, label:visible, a:visible").filter(
            has_text=_UPLOAD_BUTTON)
        if await buttons.count() == 0:
            return "no upload button or file box on this page"
        try:
            async with page.expect_file_chooser(timeout=FILE_CHOOSER_WAIT_MS) as chooser:
                await buttons.first.click()
            await (await chooser.value).set_files(path)
        except PlaywrightTimeout:
            return "the upload button didn't open a file picker; try click_on_page on it"
        return None

    async def read_page(self) -> dict:
        page = await self.page()
        info = await page.evaluate(PAGE_JS, MAX_CLICKABLE)
        self.clickable = info["clickable"]
        return info

    async def click(self, item: dict) -> dict:
        page = await self.page()
        pages_before = len(page.context.pages)
        await page.locator(f'[data-agent-click="{item["id"]}"]').first.click(timeout=10000)
        await self.settle(page)
        newest = await self.page()
        if len(newest.context.pages) > pages_before:  # the job opened in a new tab: follow it
            await newest.bring_to_front()
            await self.settle(newest)
        self.fields = []
        return {"clicked": item["text"][:80], "title": await newest.title(), "url": newest.url}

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
                if field is None and _UPLOAD_ASK.search(ref) and not any(f["kind"] == "file" for f in BROWSER.fields):
                    try:
                        error = await BROWSER.upload_by_button(value)
                    except Exception as exc:
                        error = str(exc).splitlines()[0][:150]
                    if error:
                        problems.append({"field": ref, "error": error})
                    else:
                        filled.append(ref)
                elif field is None:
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


async def read_page() -> dict:
    async def go():
        async with BROWSER._lock:
            return page_for_llm(await BROWSER.read_page())

    return await _guard(go())


async def _click(ref: str, number: int, may_send: bool) -> dict:
    async with BROWSER._lock:
        if not BROWSER.clickable or not find_clickable(BROWSER.clickable, ref, number):
            await BROWSER.read_page()
        found = find_clickable(BROWSER.clickable, ref, number)
        if found is None:
            return {"error": f"There's no button or link like {ref!r} on the page.",
                    "clickable": [i["text"][:60] for i in BROWSER.clickable[:25]]}
        if isinstance(found, list):
            return {"error": f"Several match {ref!r}. Which one? Pass number (1 = first).",
                    "matches": [i["text"][:70] for i in found[:8]]}
        if is_final(found["text"]) and not may_send:
            return {"error": f"{found['text'][:40]!r} sends it: use press_on_page, which asks the owner first."}
        from app.tools import jobs

        page = await BROWSER.page()
        before = {"title": await page.title(), "url": page.url}
        try:
            out = await BROWSER.click(found)
        except Exception as exc:
            return {"error": f"Couldn't click {found['text'][:40]!r}: {str(exc).splitlines()[0][:120]}"}
        if may_send and jobs.is_job_page(before["url"]):
            jobs.note_application(before["title"], before["url"], found["text"])  # "which jobs did I apply to?"
        elif (seen := jobs.applied_before(out.get("url", ""))) is not None:
            out["already_applied"] = f"The owner applied to this job on {seen['when'].replace('T', ' ')}."
        out["page"] = page_for_llm(await BROWSER.read_page())
        return out


async def click_on_page(target: str, number: int = 0) -> dict:
    return await _guard(_click(target, int(number or 0), may_send=False))


async def press_on_page(button: str, number: int = 0) -> dict:
    return await _guard(_click(button, int(number or 0), may_send=True))


# Facts the owner asked Jarvis to remember ("remember my college is CBIT") that a form may need. Only these
# kinds, and never anything _SECRET_WORDS / _DONT_SAVE would refuse to save.
_FORM_FACT = re.compile(
    r"\b(?:name|e-?mail|phone|mobile|number|address|city|town|state|pin ?code|zip|born|birthday|birth|age|"
    r"gender|father|mother|college|university|school|degree|course|branch|semester|year|roll|cgpa|gpa|"
    r"percentage|company|job|role|experience|skills?|linkedin|github|portfolio|website|nationality)\b", re.I)


def _remembered_details() -> list[str]:
    """Form-ish facts from the laptop's own memory file (memory.json; empty when memories are in Firestore)."""
    from app.tools._shell import JsonStore

    facts = JsonStore("memory.json", {"facts": {}}).load().get("facts") or {}
    out = []
    for items in facts.values():
        for fact in items:
            text = str(fact.get("text", "")).strip()
            if text and _FORM_FACT.search(text) and not (_SECRET_WORDS.search(text) or _DONT_SAVE.search(text)):
                out.append(text)
    return out[:30]


async def get_my_details() -> dict:
    details = PROFILE.load()["details"]
    out: dict = {"details": details}
    remembered = _remembered_details()
    if remembered:  # "remember my college is CBIT" is here too, so the form doesn't ask again
        out["remembered"] = remembered
    if not details and not remembered:
        out["note"] = "No details saved yet."
    return out


def _detail_key(name: str) -> str:
    """'My email', 'the email', 'email' -> 'email'."""
    return re.sub(r"^(?:my|the) ", "", _norm(name)).replace(" ", "_")


async def save_my_details(name: str, value: str) -> dict:
    key = _detail_key(name)
    if not key or not value.strip():
        return {"error": "Give a name and a value, e.g. name='email', value='me@example.com'."}
    if _SECRET_WORDS.search(name) or _DONT_SAVE.search(name):
        return {"error": f"I don't save {name}: passwords, card details and ID numbers stay with you."}
    if key in {"resume", "cv"}:
        key = "resume"
        path = resume_path(value)
        if path.startswith("!"):
            return {"error": path[1:]}
        value = path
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
        "value": {"type": "string", "description": "text; for choices the option text; for checkboxes yes/no; "
                                                   "for a file upload 'resume' (the saved one) or a path"},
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
        Tool("read_page",
             "What the page in the assistant's browser says and what can be clicked on it (job lists, "
             "buttons, links, an Easy Apply popup), with ids for click_on_page.",
             params(), read_page, timeout=30),
        Tool("click_on_page",
             "Click a button, link, tab or job on the page in the assistant's browser, by its words or id from "
             "read_page: 'Login', 'Continue with Google', 'Next', 'Review', a job title. Not for buttons that "
             "send (Apply, Submit, Register): use press_on_page. Returns the new page.",
             params(["target"], target={"type": "string"},
                    number={"type": "integer", "description": "which match, if several (1 = first)"}),
             click_on_page, timeout=60),
        Tool("press_on_page",
             "Press a button that sends something on the page in the assistant's browser: 'Apply', 'Easy "
             "Apply', 'Submit application', 'Register', 'Sign up'. The owner is asked first.",
             params(["button"], button={"type": "string"},
                    number={"type": "integer", "description": "which match, if several (1 = first)"}),
             press_on_page, confirm='Press "{button}" on the page now?', timeout=60),
        Tool("get_my_details",
             "The owner's saved details for forms: name, email, phone, address, date of birth, etc., plus "
             "'remembered': things the owner asked you to remember that a form may need (use them; save a "
             "missing detail with save_my_details only after asking).",
             params(), get_my_details),
        Tool("save_my_details",
             "Save one of the owner's details for future forms, e.g. name='email', value='me@example.com', or "
             "answers job forms ask (notice_period, expected_salary, skills, degree, college, graduation_year, "
             "resume = the path of the resume file). Never for passwords, card details or ID numbers.",
             params(["name", "value"], name={"type": "string"}, value={"type": "string"}), save_my_details),
        Tool("forget_my_detail", "Delete one saved detail, e.g. 'address'.",
             params(["name"], name={"type": "string"}), forget_my_detail),
    ]
