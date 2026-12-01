"""Browser tools (Jai Surya): search the web, open websites, play things on YouTube.

Opens pages in the default browser. Filling in forms needs browser automation and comes later.
"""

from __future__ import annotations

import asyncio
import re
import webbrowser
from urllib.parse import quote_plus, urlparse

import httpx

from app.agents.base import Tool, params

YOUTUBE_RESULTS = "https://www.youtube.com/results?search_query="
_VIDEO_ID = re.compile(r'"videoId":"([\w-]{11})"')
_DOMAIN = re.compile(r"^[\w-]+(\.[\w-]+)+(/.*)?$")


def _open(url: str) -> None:
    webbrowser.open(url, new=2)


def site_url(site: str) -> str | None:
    """'github.com' / 'https://x.org/a' -> a safe http(s) URL; anything else -> None."""
    s = site.strip()
    if not re.match(r"^https?://", s, re.I):
        if not _DOMAIN.match(s):
            return None
        s = "https://" + s
    parsed = urlparse(s)
    return s if parsed.scheme in ("http", "https") and parsed.netloc else None


async def web_search(query: str) -> dict:
    await asyncio.to_thread(_open, "https://www.google.com/search?q=" + quote_plus(query))
    return {"searched": query}


async def open_website(site: str) -> dict:
    url = site_url(site)
    if url is None:
        return {"error": f"{site!r} isn't a web address; use web_search for words."}
    await asyncio.to_thread(_open, url)
    return {"opened": url}


async def first_video(query: str) -> str | None:
    async with httpx.AsyncClient(timeout=8, headers={"Accept-Language": "en"}) as http:
        r = await http.get(YOUTUBE_RESULTS + quote_plus(query))
    m = _VIDEO_ID.search(r.text)
    return m.group(1) if m else None


async def play_youtube(query: str) -> dict:
    try:
        video = await first_video(query)
    except httpx.HTTPError:
        video = None
    if video is None:  # couldn't pick one: show the results instead
        await asyncio.to_thread(_open, YOUTUBE_RESULTS + quote_plus(query))
        return {"opened_results_for": query}
    await asyncio.to_thread(_open, f"https://www.youtube.com/watch?v={video}")
    return {"playing": query}


def get_tools() -> list[Tool]:
    return [
        Tool("web_search", "Search Google in the browser, e.g. 'cheap flights to Delhi'.",
             params(["query"], query={"type": "string"}), web_search),
        Tool("open_website", "Open a website by its address, e.g. 'github.com' or 'irctc.co.in'.",
             params(["site"], site={"type": "string"}), open_website),
        Tool("play_youtube",
             "Play a song or video on YouTube in the browser: plays the top result, e.g. 'Naatu Naatu song'.",
             params(["query"], query={"type": "string"}), play_youtube),
    ]
