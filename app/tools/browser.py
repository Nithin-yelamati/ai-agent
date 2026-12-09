"""Browser tools (Jai Surya): search the web, open websites, play things on YouTube.

Opens pages in the default browser, or in a browser the owner names ("open YouTube in Brave").
"""

from __future__ import annotations

import asyncio
import logging
import os
import re
import webbrowser
from urllib.parse import quote_plus, urlparse

import httpx

from app.agents.base import Tool, params

YOUTUBE_RESULTS = "https://www.youtube.com/results?search_query="
_VIDEO_ID = re.compile(r'"videoId":"([\w-]{11})"')
_DOMAIN = re.compile(r"^[\w-]+(\.[\w-]+)+(/.*)?$")

# Sites people name without an address: "open Gmail", "open my Instagram".
KNOWN_SITES = {
    "gmail": "https://mail.google.com", "google mail": "https://mail.google.com",
    "inbox": "https://mail.google.com", "mail": "https://mail.google.com",
    "youtube": "https://www.youtube.com", "google": "https://www.google.com",
    "google drive": "https://drive.google.com", "drive": "https://drive.google.com",
    "google calendar": "https://calendar.google.com", "google maps": "https://maps.google.com",
    "maps": "https://maps.google.com", "google docs": "https://docs.google.com",
    "whatsapp web": "https://web.whatsapp.com", "instagram": "https://www.instagram.com",
    "facebook": "https://www.facebook.com", "linkedin": "https://www.linkedin.com",
    "github": "https://github.com", "twitter": "https://x.com", "x": "https://x.com",
    "amazon": "https://www.amazon.in", "flipkart": "https://www.flipkart.com",
    "netflix": "https://www.netflix.com", "chatgpt": "https://chatgpt.com", "claude": "https://claude.ai",
    # ordering, booking and streaming
    "swiggy": "https://www.swiggy.com", "zomato": "https://www.zomato.com", "blinkit": "https://blinkit.com",
    "zepto": "https://www.zeptonow.com", "bigbasket": "https://www.bigbasket.com",
    "myntra": "https://www.myntra.com", "meesho": "https://www.meesho.com",
    "irctc": "https://www.irctc.co.in", "makemytrip": "https://www.makemytrip.com",
    "redbus": "https://www.redbus.in", "bookmyshow": "https://in.bookmyshow.com",
    "uber": "https://m.uber.com", "ola": "https://book.olacabs.com", "rapido": "https://www.rapido.bike",
    "hotstar": "https://www.hotstar.com", "prime video": "https://www.primevideo.com",
}


def known_site(name: str) -> str | None:
    n = re.sub(r"\s+", " ", name.strip().lower())
    n = re.sub(r"^(open |the |my )+", "", n)
    n = re.sub(r" (website|site|account|app)$", "", n)
    return KNOWN_SITES.get(n)


log = logging.getLogger(__name__)

# Browsers the owner can name. Values are app names that app.tools.apps knows how to find.
BROWSERS = {
    "chrome": "chrome", "google chrome": "chrome", "brave": "brave", "brave browser": "brave",
    "edge": "edge", "microsoft edge": "edge", "firefox": "firefox", "mozilla firefox": "firefox",
}
BROWSER_PARAM = {"type": "string",
                 "description": "Only if the owner named a browser, e.g. 'Brave', 'Chrome', 'Edge', 'Firefox'."}


def browser_key(name: str | None) -> str | None:
    if not name:
        return None
    n = re.sub(r"\s+", " ", name.strip().lower())
    n = re.sub(r"^(the|my) ", "", n)
    return BROWSERS.get(n)


def _open(url: str) -> None:
    webbrowser.open(url, new=2)


def _open_in(url: str, browser: str | None = None) -> str:
    """Open url in the named browser if it's installed, else the default one. Returns which was used."""
    key = browser_key(browser)
    if key:
        from app.tools.apps import find_app

        try:
            target = find_app(key)
            if target:
                os.startfile(target, arguments=url)  # Windows: exe or Start Menu shortcut + the URL
                return key
        except Exception:
            log.warning("couldn't open %s in %s; using the default browser", url, key, exc_info=True)
    _open(url)
    return "default"


def _result(out: dict, browser: str | None, used: str) -> dict:
    if browser and used == "default":
        out["note"] = f"{browser} isn't installed or wasn't found, so it opened in the default browser."
    elif used != "default":
        out["browser"] = used
    return out


def site_url(site: str) -> str | None:
    """'github.com' / 'https://x.org/a' -> a safe http(s) URL; anything else -> None."""
    s = site.strip()
    if known := known_site(s):
        return known
    if not re.match(r"^https?://", s, re.I):
        if not _DOMAIN.match(s):
            return None
        s = "https://" + s
    parsed = urlparse(s)
    return s if parsed.scheme in ("http", "https") and parsed.netloc else None


async def web_search(query: str, browser: str | None = None) -> dict:
    used = await asyncio.to_thread(_open_in, "https://www.google.com/search?q=" + quote_plus(query), browser)
    return _result({"searched": query}, browser, used)


async def open_website(site: str, browser: str | None = None) -> dict:
    url = site_url(site)
    if url is None:
        return {"error": f"{site!r} isn't a web address; use web_search for words."}
    used = await asyncio.to_thread(_open_in, url, browser)
    return _result({"opened": url}, browser, used)


async def video_ids(query: str) -> list[str]:
    """YouTube's results for query, in order (no repeats)."""
    async with httpx.AsyncClient(timeout=8, headers={"Accept-Language": "en"}) as http:
        r = await http.get(YOUTUBE_RESULTS + quote_plus(query))
    return list(dict.fromkeys(_VIDEO_ID.findall(r.text)))


async def first_video(query: str) -> str | None:
    ids = await video_ids(query)
    return ids[0] if ids else None


# The last YouTube search, so "play the second one" / "play the next one" can follow it.
_last_youtube: dict = {"query": "", "browser": None}


async def play_youtube(query: str = "", browser: str | None = None, result: int = 1) -> dict:
    follow_up = not (query or "").strip()  # "play the second one": same search, same browser
    query = (query or "").strip() or _last_youtube["query"]
    if not query:
        return {"error": "What should I play? Say a song or video name."}
    if follow_up:
        browser = browser or _last_youtube["browser"]
    result = max(1, int(result or 1))
    try:
        if result == 1:
            video = await first_video(query)
        else:
            ids = await video_ids(query)
            video = ids[result - 1] if len(ids) >= result else None
    except httpx.HTTPError:
        video = None
    _last_youtube.update(query=query, browser=browser)
    if video is None:  # couldn't pick one: show the results instead
        used = await asyncio.to_thread(_open_in, YOUTUBE_RESULTS + quote_plus(query), browser)
        return _result({"opened_results_for": query}, browser, used)
    used = await asyncio.to_thread(_open_in, f"https://www.youtube.com/watch?v={video}", browser)
    out = {"playing": query} if result == 1 else {"playing": query, "result": result}
    return _result(out, browser, used)


def get_tools() -> list[Tool]:
    return [
        Tool("web_search", "Search Google in the browser, e.g. 'cheap flights to Delhi'.",
             params(["query"], query={"type": "string"}, browser=BROWSER_PARAM), web_search),
        Tool("open_website", "Open a website by its address ('github.com', 'irctc.co.in') or a well-known name "
             "('Gmail', 'YouTube', 'Instagram', 'Google Drive').",
             params(["site"], site={"type": "string"}, browser=BROWSER_PARAM), open_website),
        Tool("play_youtube",
             "Play a song or video on YouTube in the browser, e.g. 'Naatu Naatu song'. Plays the top result; "
             "result=2 plays the second one, and so on. For 'play the second video' or 'play the next one' "
             "after an earlier YouTube request, leave query empty to reuse the last search.",
             params([], query={"type": "string"}, browser=BROWSER_PARAM,
                    result={"type": "integer", "description": "which search result, 1 = top (default)"}),
             play_youtube),
    ]
