# ruff: noqa: E501  (tables of phrases)
"""Searching inside a website, as it is said (Jai Surya).

    parse("search for video songs in YouTube")                  ->  ("youtube", "video songs")
    parse("now search in Amazon dot in search bar. For Moto G60 Pro")  ->  ("amazon", "Moto G60 Pro")
    parse("search in the search bar for moto g60", "flipkart")  ->  ("flipkart", "moto g60")     # the site that is open
    parse("search amazon dot in in brave")                      ->  ("amazon", "")               # just the site

19 Dec log: each of these became a Google search for "in Amazon dot in search bar. For Moto G60 Pro".
"""

from __future__ import annotations

import re

from app.tools.browser import SITE_SEARCH

_I = re.IGNORECASE
_SITE = r"(?:the\s+)?(?P<site>" + "|".join(sorted((re.escape(s) for s in SITE_SEARCH), key=len, reverse=True)) + r")(?:\s+(?:official|app|website|site))?(?:\s*(?:dot|\.)\s*(?:in|com))?"
_BAR = r"(?:(?:the\s+|its\s+)?search\s+(?:bar|box|portal|engine|field|option)|there|here)"
_VERB = r"(?:search|find|look|type)"
_FOR = r"(?:\s*[.,:]?\s*(?:for|about|and\s+(?:search|type|find)(?:\s+for)?)\b)"
_LEAD = re.compile(r"^(?:(?:ok|okay|now|no|so|then|and|please|jarvis|hey|can you|could you|i want you to)\b[,.!? ]*)+", _I)
_IN_BROWSER = re.compile(r"\s+(?:in|on|using)\s+(?:the\s+|my\s+)?(?P<b>brave|chrome|edge|firefox)(?:\s+browser)?$", _I)
_PATTERNS = [re.compile(rf"^(?:{p})$", _I) for p in (
    rf"{_VERB}\s+(?:in|on|inside)\s+{_SITE}(?:\s+{_BAR})?{_FOR}?\s*[.,:]?\s+(?P<q>.+)",
    rf"{_VERB}\s+{_SITE}(?:\s+{_BAR})?{_FOR}\s+(?P<q>.+)",
    rf"{_VERB}\s+(?:for\s+)?(?P<q>.+?)\s+(?:in|on|from|inside)\s+{_SITE}(?:\s+{_BAR})?",
    rf"{_SITE}\s*(?:lo|mein|me|pe|par|లో|లొ|में|पर|पे)\s+(?P<q>.+?)\s+(?:search|సెర్చ్|వెతుకు|వెతకండి|सर्च|खोजो|ढूंढो|ढूँढो)(?:\s+\S+){{0,2}}")]
_HERE = [re.compile(rf"^(?:{p})$", _I) for p in (
    rf"{_VERB}\s+(?:in|on)\s+{_BAR}{_FOR}?\s*[.,:]?\s+(?P<q>.+)", rf"{_VERB}\s+(?:for\s+)?(?P<q>.+?)\s+(?:in|on)\s+{_BAR}")]
_ONLY_SITE = re.compile(rf"^{_VERB}\s+(?:for\s+)?{_SITE}$", _I)
_NOT_THEIRS = re.compile(r"^(?:for|about|that|there\s+is|is\s+there|a|an|any|the|mobiles?|phones?|products?|items?|called|named|something|like)\s+", _I)


def _words(q: str) -> str:
    """'that there is a mobile called Moto G60 Pro' -> 'Moto G60 Pro'"""
    q = q.strip(" .,:;!?\"'")
    if m := re.match(r"^(?:that\s+)?(?:there\s+is\s+)?(?:an?\s+)?(?:\w+\s+){0,2}(?:called|named)\s+(?P<name>.+)$", q, _I):
        return m["name"].strip()
    while (shorter := _NOT_THEIRS.sub("", q)) != q and re.match(r"(?:for|about|that|there\s+is|is\s+there)\b", q, _I):
        q = shorter
    return q


def parse(text: str, open_site: str = "") -> tuple[str, str, str] | None:
    """(site, the words, browser or ''), or None. Words '' : only the site was named. `open_site`: the one opened last."""
    t = " ".join((text or "").split()).strip(" .!?।")
    t = re.sub(r"\b(\w+)\s+dot\s+(in|com)\b", r"\1 dot \2", _LEAD.sub("", t), flags=_I)
    browser = ""
    if m := _IN_BROWSER.search(t):
        browser, t = m["b"].lower(), t[:m.start()]
    if m := _ONLY_SITE.match(t):
        return m["site"].lower(), "", browser
    for pattern in _PATTERNS:
        if (m := pattern.match(t)) and (q := _words(m["q"])) and len(q) > 1:
            return m["site"].lower(), q, browser
    site = next((s for s in SITE_SEARCH if s in (open_site or "").lower()), "")
    for pattern in _HERE if site else []:
        if (m := pattern.match(t)) and (q := _words(m["q"])):
            return site, q, browser
    return None
