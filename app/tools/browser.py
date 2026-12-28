"""Browser tools (Jai Surya): search the web, open websites, play things on YouTube.

Opens pages in the default browser, or in a browser the owner names ("open YouTube in Brave").
"""

from __future__ import annotations

import asyncio
import contextvars
import json
import logging
import os
import re
import webbrowser
from urllib.parse import quote, quote_plus, urlparse

import httpx

from app.agents.base import Tool, params
from app.tools import profiles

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


NOT_OPENED = "none"  # no browser could be started at all

# Windows' default browser, from its ProgId (HKCU ... UrlAssociations\https\UserChoice): "MSEdgeHTM" -> edge
_PROG_IDS = (("brave", "brave"), ("chrome", "chrome"), ("msedge", "edge"), ("firefox", "firefox"))


def default_browser() -> str | None:
    """The browser Windows opens links in: brave, chrome, edge or firefox; None if another or unknown.
    24 Dec (Jai Surya): everything opens there unless the owner names a browser."""
    try:
        import winreg
    except ImportError:
        return None
    base = r"Software\Microsoft\Windows\Shell\Associations\UrlAssociations\https"
    # Newer Windows 11 keeps the choice in UserChoiceLatest and leaves the old UserChoice as it was (24 Dec: Chrome
    # chosen in Settings, UserChoice still said Edge)
    for place in (base + r"\UserChoiceLatest\ProgId", base + r"\UserChoiceLatest", base + r"\UserChoice"):
        try:
            with winreg.OpenKey(winreg.HKEY_CURRENT_USER, place) as key:
                prog_id = str(winreg.QueryValueEx(key, "ProgId")[0]).lower()
        except OSError:
            continue
        return next((name for part, name in _PROG_IDS if part in prog_id), None)
    return None


def _open(url: str) -> bool:
    """The default browser; False if none could be started."""
    try:
        return bool(webbrowser.open(url, new=2))
    except webbrowser.Error:
        return False


def launch_arguments(url: str, profile_folder: str | None) -> str:
    """Command-line arguments for a browser: the profile to use (if any), then the address.
    The address must be one argument: a space or quote in it could add browser flags."""
    if url and re.search(r'[\s"]', url):
        raise ValueError(f"unsafe address for a command line: {url[:80]!r}")
    parts = [f'--profile-directory="{profile_folder}"'] if profile_folder else []
    return " ".join([*parts, url] if url else parts)


def _open_in(url: str, browser: str | None = None, profile_folder: str | None = None, remembered: bool = True) -> str:
    """Open url in the named browser if it's installed (in the profile chosen for it, if any), else
    the default one. remembered=False: no profile asked for, so a browser that is open uses the window it has.
    Returns which was used."""
    key = browser_key(browser)
    if key:
        from app.tools.apps import find_app

        try:
            target = find_app(key)
            if target:
                folder = profile_folder or (profiles.remembered(key) if remembered else None)
                os.startfile(target, arguments=launch_arguments(url, folder))  # exe or Start Menu shortcut
                return key
        except Exception:
            log.warning("couldn't open %s in %s; using the default browser", url, key, exc_info=True)
    return "default" if _open(url) else NOT_OPENED


def _address_bar_keys(url: str) -> list[tuple[int, int, int]]:
    """Ctrl+L (the address bar in Chrome, Brave, Edge and Firefox), the address, then Enter."""
    from app.tools.keyboard import VK_RETURN, chord, key_events

    return chord((VK_CONTROL, ord("L"))) + key_events(url) + chord((VK_RETURN,))


def _type_into_tab(url: str, browser: str) -> bool:
    """Go to url in the tab that's open now, if `browser` is still the window in front."""
    import time

    from app.tools.keyboard import _send

    if _foreground_browser() != browser:  # checked right before typing: never type into another app
        return False
    keys = _address_bar_keys(url)
    _send(keys[:4])  # Ctrl+L
    time.sleep(0.15)  # let the address bar take focus
    _send(keys[4:])
    return True


async def _go(url: str, browser: str | None = None, new_tab: bool = False) -> str:
    """Open url in the browser the owner named, else in Windows' default browser (24 Dec: another browser only
    when the owner names it). Only if the default can't be read: the one in front, else the one used last.
    When that browser is the window in front, use the tab that's open ("open YouTube", then "open Gmail" stays
    in that tab); otherwise it opens a new tab. Returns the browser used."""
    from app.tools._shell import is_windows

    windows_ = is_windows()
    front = await asyncio.to_thread(_foreground_browser) if windows_ else None
    named = browser_key(browser)
    running = await asyncio.to_thread(open_browsers) if windows_ else []
    if front and front not in running:
        running.insert(0, front)
    if named:
        chosen = named
    elif running:  # a browser is open: the work goes on in it (24 Dec), the default one if several are
        default = await asyncio.to_thread(default_browser) if windows_ else None
        chosen = default if default in running else running[0]
    else:
        chosen = (await asyncio.to_thread(default_browser) if windows_ else None) or _last_browser["name"]
    if chosen and chosen == front and not new_tab and await asyncio.to_thread(_type_into_tab, url, chosen):
        return chosen
    if (chosen and chosen not in running and len(await asyncio.to_thread(_profiles_to_ask, chosen)) > 1
            and not (NO_QUESTIONS.get() and await asyncio.to_thread(profiles.remembered, chosen))):
        return ASK_PROFILE + chosen  # starting it: which profile? (the owner answers; open_browser_profile opens it)
    return await asyncio.to_thread(_open_in, url, chosen or browser, None, chosen not in running)


ASK_PROFILE = "ask-profile:"  # _go: no window of this browser is open and it has several profiles


def _profiles_to_ask(browser: str) -> list[str]:
    """The profile names to offer when this browser has to be started; [] if it has none to choose from."""
    if browser not in profiles.USER_DATA:
        return []
    return _profile_names(profiles.profiles(browser))


def open_browsers() -> list[str]:
    """The browsers with a window open, the most recently used first; never Jarvis's own window (Windows only)."""
    from app.tools._shell import _window_exe
    from app.tools.windows import _others

    found: list[str] = []
    for hwnd, title in _others(0):
        name = _BROWSER_PROCESSES.get(_window_exe(hwnd).lower().removesuffix(".exe"))
        if name and title.strip() != JARVIS_WINDOW_TITLE and name not in found:
            found.append(name)
    return found


def _which_profile(key: str, out: dict) -> dict:
    """Nothing done yet: ask which profile to start the browser in, naming them (24 Dec, Jai Surya)."""
    from urllib.parse import urlparse

    found = profiles.profiles(key)
    names = _profile_names(found)
    offered = [profiles.describe(p) for p in profiles.to_offer(found)]
    listed = ", ".join(offered[:-1]) + f" or {offered[-1]}" if len(offered) > 1 else "".join(offered)
    if len(offered) < len({n.lower() for n in names}):
        listed += ", or another one"
    wanted = out.get("opened") or out.get("opened_results_for") or out.get("searched") or ""
    host = urlparse(wanted).netloc.removeprefix("www.") if str(wanted).startswith("http") else wanted
    asked = f"Which {key.title()} profile should I open{f' {host} in' if host else ''}: {listed}?"
    return {"error": f"No {key.title()} window is open and it has several profiles, so nothing was opened yet. "
                     f"Ask the owner exactly: {asked!r} Then call open_browser_profile with their answer, "
                     f"browser={key!r} and site={wanted!r}.",
            "ask_owner": asked, "browser": key, "profiles": names, "wanted": wanted}


# A workflow step can't wait for an answer: it opens the profile chosen last time instead of asking (26 Dec: "run
# morning" stopped at "Which Chrome profile...?" and the answer then ran the morning briefing instead).
NO_QUESTIONS: contextvars.ContextVar[bool] = contextvars.ContextVar("browser_no_questions", default=False)


def _remember_browser(used: str) -> None:
    if used not in ("default", NOT_OPENED):
        _last_browser["name"] = used


def _result(out: dict, browser: str | None, used: str) -> dict:
    if used == NOT_OPENED:  # never say "opened" when nothing opened
        return {"error": "I couldn't start a web browser on this laptop."}
    if used.startswith(ASK_PROFILE):
        return _which_profile(used.removeprefix(ASK_PROFILE), out)
    _remember_browser(used)
    if browser and used == "default":
        out["note"] = f"{browser} isn't installed or wasn't found, so it opened in the default browser."
    elif used != "default":
        out["browser"] = used
    return out


# Characters a URL may keep as they are; everything else (space, ", \\, <, >, control characters, non-ASCII) is
# percent-encoded, so an address is always one clean argument when a browser is started with it.
_URL_SAFE = ":/?#[]@!$&'()*+,;=%~-._"


def site_url(site: str) -> str | None:
    """'github.com' / 'https://x.org/a' -> a safe http(s) URL; anything else -> None."""
    s = site.strip()
    if known := known_site(s):
        return known
    if not re.match(r"^https?://", s, re.I):
        if not _DOMAIN.match(s):
            return None
        s = "https://" + s
    s = quote(s, safe=_URL_SAFE)  # spaces, quotes, backslashes, control characters -> %XX
    parsed = urlparse(s)
    return s if parsed.scheme in ("http", "https") and parsed.netloc else None


SITE_SEARCH = {  # the address of each site's own search
    "youtube": YOUTUBE_RESULTS, "amazon": "https://www.amazon.in/s?k=", "flipkart": "https://www.flipkart.com/search?q=",  # noqa: E501
    "meesho": "https://www.meesho.com/search?q=", "wikipedia": "https://en.wikipedia.org/w/index.php?search=",
    "github": "https://github.com/search?q=", "netflix": "https://www.netflix.com/search?q=",
    "google maps": "https://www.google.com/maps/search/", "google": "https://www.google.com/search?q="}


async def search_site(site: str, query: str, browser: str | None = None) -> dict:
    """Search inside a website with its own search page."""
    name = re.sub(r"\s*(?:\.|dot)\s*(?:com|in)$", "", (site or "").strip().lower())
    if name not in SITE_SEARCH:
        return {"error": f"I don't know how to search inside {site}.", "can_search": list(SITE_SEARCH)}
    if not (query or "").strip():
        return {"error": f"What should I search for on {site}?"}
    used = await _go(SITE_SEARCH[name] + quote_plus(query.strip()), browser)
    return _result({"searched": query.strip(), "site": name.title().replace("Youtube", "YouTube").replace("Github", "GitHub")},  # noqa: E501
                   browser, used)


PRIVATE = {"brave": "--incognito", "chrome": "--incognito", "edge": "--inprivate", "firefox": "-private-window"}


async def private_window(browser: str | None = None) -> dict:
    """A new private (incognito) window of the browser named, else of the one in use."""
    from app.tools import apps

    name = BROWSERS.get((browser or "").strip().lower()) or await asyncio.to_thread(default_browser) \
        or await asyncio.to_thread(_foreground_browser) or _last_browser["name"] or "chrome"
    target = await asyncio.to_thread(apps.find_app, name)
    if target is None or name not in PRIVATE:
        return {"error": f"I couldn't find {name.title()} on this laptop."}
    await asyncio.to_thread(apps._launch_with, target, PRIVATE[name])
    _last_browser["name"] = name
    return {"private_window": name.title()}


async def web_search(query: str, browser: str | None = None) -> dict:
    used = await _go("https://www.google.com/search?q=" + quote_plus(query), browser)
    return _result({"searched": query}, browser, used)


def _said_web() -> bool:
    """Did the owner ask for WhatsApp Web (or a browser), not the app?"""
    from app.agents.base import SAID

    said = SAID.get()
    return not said or bool(re.search(r"\bweb\b|browser|chrome|brave|edge|firefox", said, re.I))  # no words: as asked


async def open_website(site: str, browser: str | None = None, new_tab: bool = False) -> dict:
    url = site_url(site)
    if url and "web.whatsapp.com" in url and not browser and not _said_web():
        from app.tools import apps  # 26 Dec: "open WhatsApp" asked which Chrome profile, with the app installed

        if "opened" in (out := await apps.open_app("WhatsApp")) or "switched_to" in out:
            return out
    if url is None:
        return {"error": f"{site!r} isn't a web address; use web_search for words."}
    used = await _go(url, browser, new_tab=bool(new_tab))
    return _result({"opened": url}, browser, used)


_VIDEO_RENDERER = re.compile(r'"videoRenderer":\{"videoId":"([\w-]{11})"')
_TITLE = re.compile(r'"title":\{"runs":\[\{"text":"((?:[^"\\]|\\.)*)"')


def parse_results(page: str) -> list[dict]:
    """The videos on a YouTube results page, in order: [{"id", "title"}] (no repeats, no ads or shorts).
    Falls back to bare ids (title "") if YouTube changed its page."""
    results: dict[str, str] = {}
    for m in _VIDEO_RENDERER.finditer(page):
        title = _TITLE.search(page, m.end(), m.end() + 4000)
        try:
            text = json.loads(f'"{title[1]}"') if title else ""
        except ValueError:
            text = ""
        results.setdefault(m[1], text)
    if not results:
        results = dict.fromkeys(_VIDEO_ID.findall(page), "")
    return [{"id": i, "title": t} for i, t in results.items()]


async def video_results(query: str) -> list[dict]:
    async with httpx.AsyncClient(timeout=8, headers={"Accept-Language": "en"}) as http:
        r = await http.get(YOUTUBE_RESULTS + quote_plus(query))
    return parse_results(r.text)


async def video_ids(query: str) -> list[str]:
    """YouTube's results for query, in order (no repeats): the same order youtube_choices reads out."""
    return [v["id"] for v in await video_results(query)]


def _profile_names(found: list[dict]) -> list[str]:
    names = [p["name"].lower() for p in found]
    return [profiles.describe(p, same_name=names.count(p["name"].lower()) > 1) for p in found]


async def _profile_browser(browser: str) -> str:
    """The browser named, else the one open, else Windows' default one, else Chrome."""
    from app.tools._shell import is_windows

    if key := browser_key(browser):
        return key
    running = await asyncio.to_thread(open_browsers) if is_windows() else []
    default = await asyncio.to_thread(default_browser) if is_windows() else None
    return (default if default in running else running[0]) if running else default or "chrome"


_PROFILE_BROWSER = {"type": "string",
                    "description": "chrome, brave or edge; leave out for the one open / the default one"}


async def list_browser_profiles(browser: str = "") -> dict:
    key = await _profile_browser(browser)
    if key not in profiles.USER_DATA:
        return {"error": f"I can only switch profiles in Chrome, Brave and Edge, not {browser}."}
    found = profiles.profiles(key)
    if not found:
        return {"error": f"I couldn't find any {key.title()} profiles on this laptop."}
    chosen = profiles.remembered(key)
    out = {"browser": key, "profiles": _profile_names(found)}
    if chosen:
        out["using"] = next(p["name"] for p in found if p["folder"] == chosen)
    return out


async def open_browser_profile(profile: str, browser: str = "", site: str = "") -> dict:
    """Open the browser in one of its profiles ("Chrome, Work profile") and remember that choice."""
    key = await _profile_browser(browser)
    if key not in profiles.USER_DATA:
        return {"error": f"I can only switch profiles in Chrome, Brave and Edge, not {browser}."}
    found = profiles.profiles(key)
    if not found:
        return {"error": f"I couldn't find any {key.title()} profiles on this laptop."}
    hits = profiles.match(found, profile)
    if not hits:
        return {"error": f"There's no {key.title()} profile like {profile!r}.", "profiles": _profile_names(found)}
    if len(hits) > 1:  # two profiles called "dash": ask, never guess
        return {"error": "Several profiles match; ask the owner which one.",
                "matches": [profiles.describe(p, same_name=True) for p in hits]}
    url = site_url(site) if site.strip() else ""
    if url is None:
        return {"error": f"{site!r} isn't a web address."}
    chosen = hits[0]
    used = await asyncio.to_thread(_open_in, url, key, chosen["folder"])
    if used in ("default", NOT_OPENED):
        return {"error": f"{key.title()} isn't installed or wasn't found."}
    profiles.remember(key, chosen["folder"])  # next time this browser opens, it's this profile
    _last_browser["name"] = key
    out = {"opened": key, "profile": chosen["name"], "remembered": True}
    if url:
        out["site"] = url
    return out


async def youtube_choices(query: str, count: int = 5) -> dict:
    """The top results' titles, so the owner can pick ("NTR Janhvi Kapoor song" has several)."""
    query = (query or "").strip()
    if not query:
        return {"error": "What should I look for on YouTube?"}
    try:
        found = await video_results(query)
    except httpx.HTTPError:
        return {"error": "I couldn't reach YouTube right now."}
    count = max(1, min(int(count or 5), 8))
    _last_youtube.update(query=query, result=0)  # "play the second one" now means this list
    return {"query": query, "results": [{"number": n, "title": v["title"][:100] or "(no title)"}
                                        for n, v in enumerate(found[:count], 1)]}


async def first_video(query: str) -> str | None:
    ids = await video_ids(query)
    return ids[0] if ids else None


# The last YouTube search, so "play the second one" / "play the next one" can follow it.
_last_youtube: dict = {"query": "", "browser": None, "result": 0}


async def play_youtube(query: str = "", browser: str | None = None, result: int = 0, again: bool = False) -> dict:
    follow_up = not (query or "").strip()  # "play the second one": same search, same browser
    query = (query or "").strip() or _last_youtube["query"]
    if not query:
        return {"error": "Nothing was searched on YouTube yet, so there's no list to pick from. "
                         "Ask the owner what to play (a song or video name)."}
    if follow_up:
        browser = browser or _last_youtube["browser"]
        if again and not result:  # "play that again": the same one
            result = _last_youtube.get("result", 0) or 1
        elif not result:  # "play another one" / "the next video": the one after the last played
            result = _last_youtube.get("result", 0) + 1
    result = max(1, int(result or 1))
    try:
        if result == 1:
            video = await first_video(query)
        else:
            ids = await video_ids(query)
            video = ids[result - 1] if len(ids) >= result else None
    except httpx.HTTPError:
        video = None
    _last_youtube.update(query=query, browser=browser, result=result)
    from app.agents import recent

    recent.drop("link")  # "send the link to Ravi" never means the video before this one
    if video is None:  # couldn't pick one: show the results instead
        used = await _go(YOUTUBE_RESULTS + quote_plus(query), browser)
        return _result({"opened_results_for": query}, browser, used)
    link = f"https://www.youtube.com/watch?v={video}"
    used = await _go(link, browser)
    recent.put("link", {"url": link, "of": query})
    out = {"playing": query} if result == 1 else {"playing": query, "result": result}
    out["link"] = link  # for "... and send the link to Ravi"
    return _result(out, browser, used)


# ---- the owner's own browser: tabs, pages, and media keys ------------------------

VK_CONTROL, VK_SHIFT, VK_MENU = 0x11, 0x10, 0x12  # Ctrl, Shift, Alt
VK_LEFT, VK_RIGHT, VK_PRIOR, VK_NEXT, VK_HOME, VK_END = 0x25, 0x27, 0x21, 0x22, 0x24, 0x23
VK_TAB, VK_F5, VK_F11 = 0x09, 0x74, 0x7A
VK_OEM_PLUS, VK_OEM_MINUS = 0xBB, 0xBD
VK_MEDIA_NEXT, VK_MEDIA_PREV, VK_MEDIA_PLAY_PAUSE = 0xB0, 0xB1, 0xB3
KEYUP = 0x2

# action -> keys pressed together (modifiers first). Works in Chrome, Brave, Edge and Firefox.
BROWSER_KEYS: dict[str, tuple[int, ...]] = {
    "new_tab": (VK_CONTROL, ord("T")),
    "close_tab": (VK_CONTROL, ord("W")),
    "reopen_closed_tab": (VK_CONTROL, VK_SHIFT, ord("T")),
    "next_tab": (VK_CONTROL, VK_TAB),
    "previous_tab": (VK_CONTROL, VK_SHIFT, VK_TAB),
    "go_back": (VK_MENU, VK_LEFT),
    "go_forward": (VK_MENU, VK_RIGHT),
    "reload": (VK_F5,),
    "scroll_down": (VK_NEXT,),
    "scroll_up": (VK_PRIOR,),
    "top_of_page": (VK_HOME,),
    "bottom_of_page": (VK_END,),
    "fullscreen": (VK_F11,),
    "last_tab": (VK_CONTROL, ord("9")),
    "zoom_in": (VK_CONTROL, VK_OEM_PLUS),
    "zoom_out": (VK_CONTROL, VK_OEM_MINUS),
}
# Media keys reach whatever is playing (YouTube in any browser, Spotify...): no window needed.
MEDIA_KEYS: dict[str, int] = {
    "play_pause": VK_MEDIA_PLAY_PAUSE, "next_track": VK_MEDIA_NEXT, "previous_track": VK_MEDIA_PREV,
}
# "Scroll down" keeps scrolling, like reading, until "stop": arrow keys every SCROLL_TICK seconds, while
# the browser stays in front (switching to another app stops it), for at most SCROLL_MAX_SECONDS.
VK_UP, VK_DOWN = 0x26, 0x28
AUTO_SCROLL = {"auto_scroll_down": VK_DOWN, "auto_scroll_up": VK_UP}
SCROLL_TICK = 0.3
SCROLL_MAX_SECONDS = 300
_scrolling: dict = {"task": None}
BROWSER_ACTIONS = [*BROWSER_KEYS, "go_to_tab", *AUTO_SCROLL, "stop_scrolling", *MEDIA_KEYS]
_BROWSER_PROCESSES = {"chrome": "chrome", "brave": "brave", "msedge": "edge", "firefox": "firefox"}
_last_browser: dict = {"name": None}


def chord(keys: tuple[int, ...]) -> list[tuple[int, int, int]]:
    from app.tools.keyboard import chord as keyboard_chord

    return keyboard_chord(keys)


MAX_TAB = 50


def tab_keys(number: int) -> list[tuple[int, ...]]:
    """The chords that reach tab `number`: Ctrl+1..8 for the first eight; past that, Ctrl+8 then Ctrl+Tab
    (Ctrl+9 would jump to the *last* tab, whichever number that is)."""
    number = min(max(number, 1), MAX_TAB)
    if number <= 8:
        return [(VK_CONTROL, ord(str(number)))]
    return [(VK_CONTROL, ord("8"))] + [(VK_CONTROL, VK_TAB)] * (number - 8)


JARVIS_WINDOW_TITLE = "Jarvis"  # app/desktop/panel_page.html: Jarvis's own window, an Edge/Chrome app window


def _foreground_browser() -> str | None:
    """The browser in front, if the window in front is one (Windows only). Jarvis's own window runs in Edge, but
    it is no browser: 24 Dec, "open Gmail" with it in front typed the address into it and nothing opened."""
    from app.tools._shell import foreground_exe, foreground_title

    exe = foreground_exe().lower().removesuffix(".exe")
    browser = _BROWSER_PROCESSES.get(exe)
    if browser and foreground_title().strip() == JARVIS_WINDOW_TITLE:
        return None
    return browser


async def _bring_browser_to_front(browser: str | None) -> str | None:
    """Put a browser window in front: the named one, else the one in front / last used / any open."""
    from app.tools.apps import switch_to_app

    named = browser_key(browser)
    if not named:
        in_front = await asyncio.to_thread(_foreground_browser)
        if in_front:
            return in_front
    default = None if named else await asyncio.to_thread(default_browser)
    for name in dict.fromkeys(n for n in (named, default, _last_browser["name"], "brave", "chrome", "edge", "firefox")
                              if n):
        out = await switch_to_app(name)
        if "switched_to" in out:
            await asyncio.sleep(0.35)  # let the window come to the front before the keys
            return name
        if named:
            break  # the owner named this one: don't control a different browser
    return None


def is_scrolling() -> bool:
    task = _scrolling["task"]
    return task is not None and not task.done()


def stop_scrolling() -> bool:
    """Stop an auto-scroll ("stop"). True if one was running."""
    if not is_scrolling():
        return False
    _scrolling["task"].cancel()
    _scrolling["task"] = None
    return True


SCROLL_EVERY = 0.9  # seconds between two notches of the wheel: slow enough to read


async def _scroll_loop(vk: int, browser: str) -> None:
    """With the mouse wheel over the page: arrow keys went to the tabs and menus when those had the focus (19 Dec)."""
    from app.tools import screen, windows

    loop = asyncio.get_running_loop()
    end = loop.time() + SCROLL_MAX_SECONDS
    while loop.time() < end:
        if await asyncio.to_thread(_foreground_browser) != browser:
            break  # the owner went to another app: never scroll that one
        try:
            box = await asyncio.to_thread(screen._window_box)
        except (LookupError, OSError):
            break
        if not await asyncio.to_thread(windows.wheel_here, box, -1 if vk == VK_DOWN else 1):
            break  # the owner took the mouse somewhere else
        await asyncio.sleep(SCROLL_EVERY)


# ---- the video in front: rewind, forward, from the start ------------------------------------------------------

# Players that take the same keys as YouTube's (Left/Right seek, Home = start). Keys go only to one of these or a
# browser in front, never to whatever else has focus (an editor would get arrow presses).
PLAYERS = {"vlc", "video.ui", "microsoft.media.player", "wmplayer", "mpc-hc64", "mpc-hc", "potplayermini64",
           "potplayermini", "mpv"}
SEEK_STEP = 5  # seconds per arrow press on YouTube (and most web players)
VIDEO_ACTIONS = ["rewind", "forward", "restart", "previous_video", "next_video", "play_pause", "mute", "unmute"]
# YouTube's own mute button: "Mute (m)" while it plays with sound, "Unmute (m)" while it's muted.
_MUTE_BUTTON = {True: re.compile(r"^mute\b", re.I), False: re.compile(r"^unmute\b", re.I)}


async def _video_mute(mute: bool) -> dict:
    """'Unmute the video' (18 Dec: it restarted the video, then muted the laptop): the browser's / player's own
    sound in Windows, and YouTube's mute button when the page shows it."""
    from app.desktop import app_volume
    from app.tools import uia

    try:
        apps = await asyncio.to_thread(app_volume.mute_media, mute)
    except Exception:
        apps = None
    pressed = False
    if await asyncio.to_thread(_foreground_browser):
        got = await uia.window_elements()
        if not isinstance(got, dict):
            button = next((e for e in got[1] if e.type == "Button" and _MUTE_BUTTON[mute].match(e.name.strip())),
                          None)
            if button is not None:
                pressed = (await uia.press(button)).did != "gone"
    if not apps and not pressed:
        return {"error": "No video or music app is open."}
    return {"done": "mute" if mute else "unmute"}


def _paused_for_listening() -> bool:
    """A video Jarvis paused while listening: 'pause' keeps it paused instead of toggling it back on."""
    try:
        from app.desktop import media_pause
    except Exception:
        return False
    return media_pause.current is not None and media_pause.current.keep_paused()


def _player_in_front() -> bool:
    from app.tools._shell import foreground_exe

    exe = foreground_exe().lower().removesuffix(".exe")
    return exe in PLAYERS or exe in _BROWSER_PROCESSES


async def video_control(action: str, seconds: int = 10) -> dict:
    """Rewind / forward `seconds`, play again from the start, or the previous / next video, in the video player or
    browser in front (or the browser, brought to the front)."""
    from app.tools._shell import NOT_WINDOWS, is_windows
    from app.tools.keyboard import _send

    if not is_windows():
        return NOT_WINDOWS
    action = (action or "").strip().lower().replace(" ", "_").replace("-", "_")
    if action in ("mute", "unmute"):
        return await _video_mute(action == "mute")
    if action == "previous_video" and await asyncio.to_thread(_foreground_browser):
        # YouTube without a playlist: the previous video is the page before (the media key only restarts it)
        await asyncio.to_thread(_send, chord(BROWSER_KEYS["go_back"]))
        return {"done": action}
    if action == "play_pause" and _paused_for_listening():
        return {"done": "play_pause"}
    if action in ("previous_video", "next_video", "play_pause"):  # media keys reach whatever is playing
        key = {"previous_video": VK_MEDIA_PREV, "next_video": VK_MEDIA_NEXT, "play_pause": VK_MEDIA_PLAY_PAUSE}
        await asyncio.to_thread(_send, chord((key[action],)))
        return {"done": action}
    if action not in ("rewind", "forward", "restart"):
        return {"error": f"I can't do {action!r} to a video.", "can_do": VIDEO_ACTIONS}
    if not await asyncio.to_thread(_player_in_front) and await _bring_browser_to_front(None) is None:
        return {"error": "No video player or browser is open."}
    if action == "restart":
        await asyncio.to_thread(_send, chord((VK_HOME,)))
        return {"done": "restart"}
    seconds = min(max(int(seconds or 10), 1), 600)
    presses = min(max(round(seconds / SEEK_STEP), 1), 24)
    key = VK_LEFT if action == "rewind" else VK_RIGHT
    await asyncio.to_thread(_send, [event for _ in range(presses) for event in chord((key,))])
    return {"done": action, "seconds": presses * SEEK_STEP}


# "Play the second video on the page": the video links the page shows, as screen readers see them. A video
# link is wide and carries its title; menu links (Home, Shorts, Subscriptions...) are narrow or one word.
NOT_VIDEOS = {"home", "shorts", "subscriptions", "you", "history", "library", "explore", "trending", "music",
              "gaming", "news", "sports", "settings", "help", "send feedback", "youtube home", "all"}
ROW = 80  # px: links whose tops are this close are on the same row
VIDEO_HINT = re.compile(r"\d+\s*(?:views?|minutes?|seconds?|hours?|mins?)\b|\bago\b", re.IGNORECASE)


_SHORT = re.compile(r"\bplay short\b|\bshorts?$", re.I)  # how YouTube names the links of its Shorts


def shown_shorts(elements) -> list:
    """The page's Shorts in reading order."""
    seen, out = set(), []
    for e in elements:
        name = " ".join(e.name.split())
        if e.type == "Hyperlink" and e.on_screen and _SHORT.search(name) and len(name) > 10 and name.lower() not in seen:  # noqa: E501
            seen.add(name.lower())
            out.append(e)
    return sorted(out, key=lambda e: (e.y // ROW, e.x))


def shown_videos(elements) -> list:
    """The page's video links in reading order (row by row, left to right), each title once."""
    seen, out = set(), []
    for e in elements:
        name = " ".join(e.name.split())
        if e.type != "Hyperlink" or not e.on_screen or e.w < 150:
            continue
        if len(name) < 25 and not VIDEO_HINT.search(name):  # a channel name ("Battleworld Central"), not a video
            continue
        if name.lower() in NOT_VIDEOS or name.lower() in seen:
            continue
        seen.add(name.lower())
        out.append(e)
    return sorted(out, key=lambda e: (e.y // ROW, e.x))


def _same_video(pick, fresh: list, number: int):
    """The one picked, in a newer look at the page: by its title, else the one at the same place."""
    start = " ".join(pick.name.lower().split())[:30]
    return next((v for v in fresh if " ".join(v.name.lower().split())[:30] == start), None) or next(
        (v for v in fresh if abs(v.x - pick.x) < 60 and abs(v.y - pick.y) < 60), None)


async def play_shown_video(number: int = 1, shorts: bool = False) -> dict:
    """Click the `number`-th video shown on the page in the browser (YouTube home, results, up next...)."""
    from app.tools import uia
    from app.tools._shell import NOT_WINDOWS, is_windows

    if not is_windows():
        return NOT_WINDOWS
    if not await asyncio.to_thread(_foreground_browser) and await _bring_browser_to_front(None) is None:
        return {"error": "No browser is open."}
    got = await uia.window_elements()
    if isinstance(got, dict):
        return got
    _title, elements = got
    look = shown_shorts if shorts else shown_videos
    videos = look(elements)
    number = max(int(number or 1), 1)
    if not videos:
        return {"error": f"I can't see any {'Shorts' if shorts else 'videos'} on the page."}
    if number > len(videos):
        return {"error": f"I can only see {len(videos)} videos on the screen.",
                "shown": [v.name[:80] for v in videos]}
    pick = videos[number - 1]
    from app.agents import recent

    recent.drop("link")  # another video is on now, and its address isn't known
    result = await uia.press(pick)
    if result.did == "gone":  # YouTube redraws its list while a video plays: look again, once
        again = await uia.window_elements()
        if not isinstance(again, dict):
            same = _same_video(pick, look(again[1]), number)
            if same is not None:
                # 19 Dec: four times out of four it was "gone" again by the time it was pressed, as YouTube makes its
                # list anew all the time. Its place on the screen stays: a click there.
                if (await uia.press(same)).did == "gone":
                    if not await asyncio.to_thread(_foreground_browser):
                        return {"error": "Another window came up, so I didn't click."}
                    await uia.click(same)
                return {"playing": same.name[:120], "number": number}
        return {"error": "The page changed before I could click it. Say it again and I'll look again."}
    return {"playing": pick.name[:120], "number": number}


async def _working_elsewhere() -> bool:
    """Is the owner in a window that isn't a browser, and didn't speak of a page or a browser?"""
    from app.agents.base import SAID
    from app.agents.coordinator import WORKING_IN

    if not WORKING_IN.get() or re.search(r"\b(?:page|site|website|browser|tab|chrome|brave|edge|firefox|youtube)\b", SAID.get(), re.I):  # noqa: E501
        return False
    return await asyncio.to_thread(_foreground_browser) is None


async def browser_control(action: str, browser: str | None = None, number: int | None = None) -> dict:
    from app.tools._shell import NOT_WINDOWS, is_windows
    from app.tools.keyboard import _send

    if not is_windows():
        return NOT_WINDOWS
    action = (action or "").strip().lower().replace(" ", "_").replace("-", "_")
    if action == "stop_scrolling":
        return {"stopped_scrolling": stop_scrolling()}
    if "scroll" in action and not browser and await _working_elsewhere():  # "scroll" in WhatsApp scrolled Brave (19 Dec)  # noqa: E501
        from app.tools import windows

        return await windows.scroll_window("up" if action.endswith("up") else "down")
    if action in AUTO_SCROLL:
        stop_scrolling()  # one at a time: "scroll up" after "scroll down" turns around
        used = await _bring_browser_to_front(browser)
        if used is None:
            return {"error": f"{browser or 'A browser'} isn't open."}
        _last_browser["name"] = used
        _scrolling["task"] = asyncio.ensure_future(_scroll_loop(AUTO_SCROLL[action], used))
        return {"scrolling": action.removeprefix("auto_scroll_"), "browser": used,
                "note": "It keeps scrolling until the owner says stop (stop_scrolling)."}
    if action == "play_pause" and _paused_for_listening():
        return {"done": "pause"}  # it's paused for listening: "pause" means keep it paused (the key would play it)
    if action in MEDIA_KEYS:
        await asyncio.to_thread(_send, chord((MEDIA_KEYS[action],)))
        return {"done": action}
    if action == "go_to_tab":
        if not number:
            return {"error": "Which tab number?"}
        if int(number) > MAX_TAB:
            return {"error": f"I can only count up to tab {MAX_TAB}."}
        presses = tab_keys(int(number))
    elif action in BROWSER_KEYS:
        presses = [BROWSER_KEYS[action]]
    else:
        return {"error": f"I can't do {action!r} in the browser.", "can_do": BROWSER_ACTIONS}
    used = await _bring_browser_to_front(browser)
    if used is None:
        return {"error": f"{browser or 'A browser'} isn't open."}
    _last_browser["name"] = used
    if action in ("scroll_down", "scroll_up"):
        from app.tools import windows

        out = await windows._scroll_by_wheel("up" if action == "scroll_up" else "down")
        return out if out.get("error") else {"done": action, "browser": used}
    await asyncio.to_thread(_send, [event for keys in presses for event in chord(keys)])
    out: dict = {"done": action, "browser": used}
    if action == "go_to_tab":
        out["tab"] = int(number)
    return out


def get_tools() -> list[Tool]:
    return [
        Tool("search_site", "Search inside a website: YouTube, Amazon, Flipkart, Meesho, Wikipedia, GitHub, Netflix, Google "  # noqa: E501
             "Maps ('search Moto G60 on Flipkart', 'search for video songs in YouTube', 'search in the search bar for ...': the "  # noqa: E501
             "site that is open).",
             params(["site", "query"], site={"type": "string", "enum": list(SITE_SEARCH)},
                    query={"type": "string", "description": "only the words to look for"}, browser=BROWSER_PARAM), search_site),  # noqa: E501
        Tool("private_window", "Open a new private / incognito window in the browser.", params(browser=BROWSER_PARAM), private_window),  # noqa: E501
        Tool("web_search", "Search Google in the browser, e.g. 'cheap flights to Delhi'.",
             params(["query"], query={"type": "string"}, browser=BROWSER_PARAM), web_search),
        Tool("open_website", "Open a website by its address ('github.com', 'irctc.co.in') or a well-known name "
             "('Gmail', 'YouTube', 'Instagram', 'Google Drive'). Uses the tab open in front when the browser "
             "is in front; new_tab=true only if the owner asks for a new tab.",
             params(["site"], site={"type": "string"}, browser=BROWSER_PARAM,
                    new_tab={"type": "boolean", "description": "only when the owner says 'in a new tab'"}),
             open_website),
        Tool("play_youtube",
             "Play a song or video on YouTube in the browser, e.g. 'Naatu Naatu song'. Plays the top result; "
             "result=2 plays the second one, and so on. After an earlier YouTube search, leave query empty: "
             "'play the second video' = result 2; 'play another one' / 'the next video' = no result (the one "
             "after the last played); 'play that again' = again=true.",
             params([], query={"type": "string"}, browser=BROWSER_PARAM,
                    result={"type": "integer", "description": "which search result, 1 = top; leave out for "
                                                              "'another one'"},
                    again={"type": "boolean", "description": "replay the video just played"}),
             play_youtube),
        Tool("open_browser_profile",
             "Open Chrome, Brave or Edge in one of its profiles ('open Chrome with my Work profile', 'use the "
             "Surya profile'), optionally at a site. It is remembered: later pages in that browser open in the "
             "same profile. If several profiles match, ask the owner which one.",
             params(["profile"], profile={"type": "string", "description": "the profile name as the owner said it"},
                    browser=_PROFILE_BROWSER,
                    site={"type": "string", "description": "optional site to open, e.g. 'gmail'"}),
             open_browser_profile),
        Tool("list_browser_profiles", "List the profiles of Chrome, Brave or Edge, and the one in use.",
             params([], browser=_PROFILE_BROWSER),
             list_browser_profiles),
        Tool("youtube_choices",
             "List the top YouTube results' titles without playing anything. Use it when the owner names "
             "actors, a movie or a singer but not one song ('NTR Janhvi Kapoor song', 'Devara songs'): read "
             "out the different songs briefly and ask which one, then play_youtube with no query and "
             "result=<its number>.",
             params(["query"], query={"type": "string"},
                    count={"type": "integer", "description": "how many, default 5"}),
             youtube_choices),
        Tool("browser_control",
             "Control the owner's own browser and media: tabs (new_tab, close_tab, reopen_closed_tab, next_tab, "
             "previous_tab, go_to_tab with number, last_tab) and pages (go_back, go_forward, reload, "
             "scroll_down, scroll_up, "
             "top_of_page, bottom_of_page, fullscreen, zoom_in, zoom_out), and whatever is playing in any app "
             "(play_pause to pause or resume music/videos, next_track, previous_track). 'Scroll down' / 'keep "
             "scrolling' is auto_scroll_down (it keeps going until stop_scrolling); scroll_down is one page.",
             params(["action"], action={"type": "string", "enum": BROWSER_ACTIONS}, browser=BROWSER_PARAM,
                    number={"type": "integer", "description": "tab number, only for go_to_tab"}),
             browser_control),
        Tool("play_shown_video",
             "Play a video that is shown on the page in the browser, by its place: 'play the second video', "
             "'open the first result', 'the third one on the home page' (YouTube home, search results, up next). "
             "number counts row by row, left to right. Not for a named song: that's play_youtube.",
             params(["number"], number={"type": "integer", "description": "1 = the first video on screen"}),
             play_shown_video, timeout=40),
        Tool("video_control",
             "The video playing in front (YouTube, any site, VLC, Media Player): rewind or forward some seconds "
             "('go back 10 seconds', 'rewind', 'skip ahead 30 seconds'), restart ('play it again', 'from the "
             "beginning', 'replay'), previous_video / next_video, play_pause, mute / unmute (the video's own sound, "
             "never the laptop's: 'unmute the video').",
             params(["action"], action={"type": "string", "enum": VIDEO_ACTIONS},
                    seconds={"type": "integer", "description": "for rewind / forward, default 10"}),
             video_control),
    ]
