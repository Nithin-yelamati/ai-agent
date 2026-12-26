"""WhatsApp (Jai Surya): send and read messages in the WhatsApp Desktop app, or in WhatsApp Web
in the browser the owner names.

There is no WhatsApp API for personal accounts. With a number, send_whatsapp opens the chat
with the message typed in (whatsapp://send) and presses Enter, but only after checking that
WhatsApp really is the window in front. With a name, whatsapp_chat searches the chat list
like a person would: it types the name in WhatsApp's search box, reads the results on screen
and clicks the chat, asking which one when several match, so it never writes to the wrong
person. Without a message it reads the chat on screen, so it can be read out.
"""

from __future__ import annotations

import asyncio
import logging
import os
import re
from urllib.parse import urlencode

from app.agents.base import Tool, params
from app.tools._shell import NOT_WINDOWS, bring_to_front, foreground_title, is_windows
from app.tools._shell import foreground_exe as foreground_app

log = logging.getLogger(__name__)

VK_RETURN = 0x0D
VK_ESCAPE = 0x1B
KEYEVENTF_KEYUP = 0x2
LOAD_SECONDS = 4.0  # WhatsApp needs a moment to open the chat
WAIT_FOR_FRONT = 15.0  # seconds to wait for WhatsApp to start and come to the front
POLL_SECONDS = 0.5
NUDGE_EVERY = 1.5  # seconds between attempts to bring an open WhatsApp up from behind
WHATSAPP_CONFIRM = 'Send this WhatsApp to {name}: "{text}"?'
COLD_START_EXTRA = 2.0  # after a slow start, the chat itself still needs a moment
ALREADY_OPEN_SETTLE = 0.5  # switched to a running WhatsApp: its chat list is already there (18 Dec: 4 s every time)


def full_number(phone: str) -> str | None:
    """'+91 98765-43210', '0091...', '919876543210' or an Indian mobile '98765 43210' -> '+919876543210'.
    Anything else without a country code is None (we don't guess other countries)."""
    digits = re.sub(r"[\s\-().]", "", phone)
    if digits.startswith("00"):
        digits = "+" + digits[2:]
    if re.fullmatch(r"0?[6-9]\d{9}", digits):  # Indian mobile, maybe with a leading 0
        digits = "+91" + digits[-10:]
    elif re.fullmatch(r"91[6-9]\d{9}", digits):
        digits = "+" + digits
    return digits if re.fullmatch(r"\+\d{8,15}", digits) else None


def whatsapp_link(phone: str, text: str = "") -> str | None:
    digits = full_number(phone)
    if digits is None:
        return None
    query = {"phone": digits[1:]}
    if text:
        query["text"] = text
    return "whatsapp://send?" + urlencode(query)


def _open(link: str) -> None:
    os.startfile(link)


def _press_enter() -> None:
    import ctypes

    ctypes.windll.user32.keybd_event(VK_RETURN, 0, 0, 0)
    ctypes.windll.user32.keybd_event(VK_RETURN, 0, KEYEVENTF_KEYUP, 0)


def _press_escape() -> None:
    import ctypes

    ctypes.windll.user32.keybd_event(VK_ESCAPE, 0, 0, 0)
    ctypes.windll.user32.keybd_event(VK_ESCAPE, 0, KEYEVENTF_KEYUP, 0)


async def _open_chat(phone: str, text: str) -> dict | None:
    if not is_windows():
        return NOT_WINDOWS
    link = whatsapp_link(phone, text)
    if link is None:
        return {"error": "I need the phone number with country code, e.g. +919876543210."}
    try:
        await asyncio.to_thread(_open, link)
    except OSError:
        return {"error": "WhatsApp Desktop doesn't seem to be installed."}
    return None


async def _in_front() -> bool:
    return "whatsapp" in (await asyncio.to_thread(foreground_app)).lower()


async def _wait_until_in_front(load: float | None = None) -> bool:
    """Wait for WhatsApp to come to the front (a cold start can take 10 seconds), then for the chat to
    load: at least `load` seconds after opening, or COLD_START_EXTRA more if it came up late."""
    load = LOAD_SECONDS if load is None else load
    loop = asyncio.get_running_loop()
    start = loop.time()
    nudged = start
    while not await _in_front():
        if loop.time() - start >= WAIT_FOR_FRONT:
            return False
        if loop.time() - nudged >= NUDGE_EVERY:  # open but stuck behind (Windows only flashed it): bring it up
            nudged = loop.time()
            await asyncio.to_thread(bring_to_front, "whatsapp")
        await asyncio.sleep(POLL_SECONDS)
    waited = loop.time() - start
    await asyncio.sleep(load - waited if waited < load else COLD_START_EXTRA)
    return True


NOT_SEEN = {
    "en-IN": "I pressed Enter, but I can't see the message in the chat. Please check it.",
    "te-IN": "ఎంటర్ నొక్కాను, కానీ మెసేజ్ చాట్‌లో కనిపించడం లేదు. ఒకసారి చూడండి.",
    "hi-IN": "मैंने एंटर दबाया, पर मैसेज चैट में नहीं दिख रहा। एक बार देख लीजिए।",
}
SEEN_AFTER, SEEN_LOOKS = 0.6, 3  # seconds before each look at the chat, and how many


def message_seen(words: list[dict], text: str, box: tuple[int, int, int, int]) -> bool:
    """Is `text` in the open chat, and no longer in the message box? The chat list on the left doesn't count, nor do
    words the screen reader can't read (Telugu, Hindi): then the empty box ("Type a message") decides."""
    from app.tools import screen

    left, top, right, bottom = box
    chat = [w for w in words if w["x"] >= left + 0.3 * (right - left)]
    typing_from = bottom - 0.12 * (bottom - top)  # the message box is the lowest part
    hints = [m["y"] for m in screen.find_text(chat, "type a message") if m["y"] >= bottom - 0.3 * (bottom - top)]
    emptied = bool(hints)
    start = " ".join(re.findall(r"[A-Za-z0-9']+", text)[:4])
    if len(start) < max(2, 0.5 * len(text.split()[0])) or (not text.isascii() and not emptied):
        return emptied
    places = [m["y"] for m in screen.find_text(chat, start)]
    if emptied:  # the newest message stands right above the box (19 Dec: it was taken for an unsent one)
        return any(y < max(hints) - 12 for y in places) and not any(abs(y - max(hints)) <= 12 for y in places)
    return any(y < typing_from for y in places) and not any(y >= typing_from for y in places)


async def _seen_in_chat(text: str, browser: str = "") -> bool:
    from app.tools import screen

    for _ in range(SEEN_LOOKS):
        await asyncio.sleep(SEEN_AFTER)
        words = await _whatsapp_words(browser)
        if isinstance(words, dict):
            return False  # another window is in front
        try:
            box = await asyncio.to_thread(screen._window_box)
        except LookupError:
            return False
        if message_seen(words, text, box):
            return True
    log.info("pressed Enter, but the message isn't seen in the chat")
    return False


async def _sent(to: str, text: str, browser: str = "") -> dict:
    out = {"sent_whatsapp_to": to}
    return out if await _seen_in_chat(text, browser) else {**out, "not_seen": NOT_SEEN["en-IN"]}


async def send_whatsapp(phone: str, text: str) -> dict:
    if not text.strip():
        return {"error": "The message is empty."}
    problem = await _open_chat(phone, text)
    if problem:
        return problem
    if not await _wait_until_in_front() or not await _in_front():  # checked again right before Enter
        return {"error": "I typed the message in WhatsApp but it wasn't in front, so I didn't send it. "
                         "Press Enter in WhatsApp to send it."}
    await asyncio.to_thread(_press_enter)
    return await _sent(phone, text)


async def open_whatsapp_chat(phone: str) -> dict:
    problem = await _open_chat(phone, "")
    return problem or {"opened_chat_with": phone}


# ---- a chat by name: in the app, or in WhatsApp Web in a browser --------------------------

WEB_READY_SECONDS = 30.0  # WhatsApp Web can take a while to load the chats
SEARCH_SETTLE = 1.5  # the results list updates as the name is typed
OPEN_SETTLE = 1.2
SEARCH_BOX_WAIT = 5.0  # seconds to look for the app's search box (still drawing, or an old search in it)
SEARCH_BOX_POLL = 0.4
LOGGED_OUT = ("scan the qr", "scan to log in", "steps to log in", "log in with phone", "link with phone",
              "use whatsapp on your computer", "log into whatsapp")
SEARCH_LABELS = ("search or start a new chat", "search or start new chat", "search input textbox", "search")
MAX_CHAT_TEXT = 3000
AWAY = ("WhatsApp isn't the window in front any more (something else came up), so I stopped and didn't type "
        "or click anything else. Ask again.")


opened = {"chat": ""}  # the chat Jarvis opened last, as the owner calls it
NAMES: dict[str, str] = {}  # a saved contact's number (digits) -> the name, so a question never reads out a number


def name_of(phone: str) -> str:
    return NAMES.get(re.sub(r"\D", "", phone or "")[-10:], "")


def remember_names(contacts) -> None:
    for c in contacts:
        if digits := re.sub(r"\D", "", getattr(c, "phone", "") or "")[-10:]:
            NAMES[digits] = c.name


KNOWN_CHATS, MOST_KNOWN = "whatsapp_chats.json", 200
NEAR = 0.66  # how alike a half-heard name must be ("meeting home" for "Nithin home")


def known_chats() -> list[str]:
    from app.tools._shell import JsonStore

    return list(JsonStore(KNOWN_CHATS, {"names": []}).load().get("names", []))


NICKNAMES = "nicknames.json"  # what the owner calls a chat -> the name it is saved under


def nickname(name: str) -> str:
    """The chat the owner means by this name ("remember that Mummy means Amma Jio"), or the name itself."""
    from app.tools._shell import JsonStore

    return JsonStore(NICKNAMES, {}).load().get(name.strip().lower(), name)


def save_nickname(name: str, chat: str) -> None:
    from app.tools._shell import JsonStore

    store = JsonStore(NICKNAMES, {})
    store.save({**store.load(), name.strip().lower(): chat.strip()})


def _chat_opened(name: str) -> None:
    """Remembered, so a half-heard name can be asked about, and so the speech-to-text listens for it."""
    from app.tools._shell import JsonStore

    opened["chat"] = name
    try:
        names = known_chats()
        if name.lower() not in {n.lower() for n in names}:
            JsonStore(KNOWN_CHATS, {"names": []}).save({"names": [*names, name][-MOST_KNOWN:]})
    except OSError:
        log.debug("couldn't remember the chat", exc_info=True)


def _alike(a: str, b: str) -> float:
    from difflib import SequenceMatcher

    a, b = a.lower(), b.lower()
    one, two = a.split(), b.split()
    same = len(one) == len(two) > 1 and any(x == y for x, y in zip(one, two, strict=True))
    return SequenceMatcher(None, a, b, autojunk=False).ratio() + (0.1 if same else 0)


def near_chats(name: str) -> list[str]:
    """Known chats that sound like `name`, the likeliest first; [] if it is one of them."""
    known = known_chats()
    if name.lower() in {n.lower() for n in known}:
        return []
    scored = sorted(((_alike(name, n), n) for n in known), reverse=True)
    return [n for score, n in scored if score >= NEAR][:3]


def _box_above_filters(words: list[dict]) -> tuple[int, int] | None:
    """The middle of the search box, from where it stands: just above the row "All  Unread  Favourites  Groups". Its
    own words can't be trusted: with an old search in it, it only says "Nithin home" (19 Dec)."""
    for unread in sorted((w for w in words if w["text"].lower() == "unread"), key=lambda w: w["y"]):
        row = [w for w in words if abs(w["y"] - unread["y"]) <= unread["h"] and w["x"] < unread["x"]]
        first = next((w for w in row if w["text"].lower() == "all"), None)
        if first is None:
            continue
        above = [w for w in words if 0 < first["y"] - w["y"] <= 5 * max(first["h"], 12)
                 and first["x"] - 60 <= w["x"] <= unread["x"] + 400 and w["y"] + w["h"] <= first["y"]]
        if above:
            line = max(above, key=lambda w: w["y"])
            return unread["x"], line["y"] + line["h"] // 2
    return None


def _logged_out(text: str) -> bool:
    text = text.lower()
    return any(k in text for k in LOGGED_OUT)


def pick_chat(words: list[dict], name: str, below_y: int) -> dict | list[str] | None:
    """After typing the name in the search box: the chat to click (below the box), or the
    different chats that match (to ask which), or None. A line that is exactly the name wins;
    otherwise there must be exactly one chat whose name line contains it."""
    from app.tools.screen import find_text, tokens

    found = [m for m in find_text(words, name) if m["y"] > below_y + 12]
    if not found:
        return None
    exact = sorted((m for m in found if m["whole_line"]), key=lambda m: m["y"])
    if exact:
        return exact[0]
    want = len(tokens(name))
    names = [m for m in found if m["words_on_line"] <= want + 3]  # "Amma Hyd", not a long message preview
    lines = list(dict.fromkeys(m["line"] for m in sorted(names, key=lambda m: m["y"])))
    if len(lines) == 1:
        return min(names, key=lambda m: m["y"])
    return lines[:5] or None


async def _web_search_box(timeout: float) -> object | dict:
    """Wait for WhatsApp Web's search box in the browser in front; an error if it needs a login."""
    from app.tools import uia

    loop = asyncio.get_running_loop()
    start = loop.time()
    while True:
        got = await uia.window_elements()
        if isinstance(got, dict):
            return got
        title, elements = got
        if "whatsapp" not in title.lower():  # another window came to the front: never use its search box
            elements = []
        elif _logged_out(" ".join(e.name for e in elements)):
            return {"error": "WhatsApp Web isn't logged in in that browser. Scan the QR code with your phone "
                             "once (WhatsApp > Linked devices), then ask again."}
        boxes = [e for e in elements if e.type in ("Edit", "Document", "ComboBox")
                 and any(label in e.name.lower() for label in SEARCH_LABELS) and e.on_screen]
        if boxes:
            return min(boxes, key=lambda e: e.y)
        if loop.time() - start >= timeout:
            if not elements:
                return {"error": AWAY}
            return {"error": "WhatsApp Web didn't finish loading. Is the internet on?"}
        await asyncio.sleep(1.0)


def inside(words: list[dict], box: tuple[int, int, int, int]) -> list[dict]:
    left, top, right, bottom = box
    return [w for w in words if w["x"] >= left and w["x"] + w["w"] <= right and w["y"] >= top
            and w["y"] + w["h"] <= bottom]


async def _whatsapp_words(browser: str) -> list[dict] | dict:
    """The words on screen inside WhatsApp's window, and only while WhatsApp is the window in front:
    never another app's text (the owner may have clicked somewhere else meanwhile)."""
    from app.tools import screen

    if not await _still_whatsapp(browser):
        return {"error": AWAY}
    try:
        box = await asyncio.to_thread(screen._window_box)
    except LookupError:
        return {"error": AWAY}
    words = await screen._words()
    if isinstance(words, dict):
        return words
    if not await _still_whatsapp(browser):
        return {"error": AWAY}
    return inside(words, box)


async def _click_in_whatsapp(x: int, y: int, browser: str) -> dict | None:
    from app.tools import screen

    if not await _still_whatsapp(browser):  # checked right before every click
        return {"error": AWAY}
    await asyncio.to_thread(screen._click, x, y)
    return None


def screen_lines(words: list[dict]) -> str:
    lines: dict[int, list[str]] = {}
    for word in words:
        lines.setdefault(word["line"], []).append(word["text"])
    return "\n".join(" ".join(line) for line in lines.values())


async def _app_search_box() -> int | dict:
    """WhatsApp Desktop: click the search box above the chat list. Returns its y (the results are below it).

    It's found by its grey "Search..." words, which are gone while an earlier search is still typed in it (19 Dec:
    "Nithin" was left there, and every chat after that got "I can't see WhatsApp's search box"). So: ask Windows
    for the box by name too, clear the old search with Esc, and keep looking for a few seconds."""
    from app.tools import screen

    loop = asyncio.get_running_loop()
    start, cleared = loop.time(), False
    while True:
        words = await _whatsapp_words("")
        if isinstance(words, dict):
            return words
        if _logged_out(" ".join(w["text"] for w in words)):
            return {"error": "WhatsApp isn't logged in on this laptop. Link it to your phone once "
                             "(WhatsApp > Linked devices), then ask again."}
        for label in SEARCH_LABELS:
            found = sorted(screen.find_text(words, label), key=lambda m: (m["y"], m["x"]))
            if found:
                if problem := await _click_in_whatsapp(found[0]["x"], found[0]["y"], ""):
                    return problem
                return found[0]["y"]
        if place := _box_above_filters(words):
            if problem := await _click_in_whatsapp(*place, ""):
                return problem
            return place[1]
        below = await _named_search_box()
        if below is not None:
            return below
        if loop.time() - start >= SEARCH_BOX_WAIT:
            log.warning("WhatsApp's search box not found: %d words read, top of the window: %s", len(words),
                        " ".join(w["text"] for w in sorted(words, key=lambda w: w["y"])[:12])[:160])
            return {"error": "I can't see WhatsApp's search box. Is WhatsApp open and showing the chats?"}
        if not cleared:
            cleared = True
            if problem := await _clear_search():
                return problem
        await asyncio.sleep(SEARCH_BOX_POLL)


async def _named_search_box() -> int | dict | None:
    """The search box as Windows knows it (also when it has text in it), clicked: its lower edge, or None."""
    from app.tools import uia

    got = await uia.window_elements()
    if isinstance(got, dict):
        return None
    boxes = [e for e in got[1] if e.type in ("Edit", "ComboBox") and e.on_screen
             and any(label in e.name.lower() for label in SEARCH_LABELS)]
    if not boxes:
        return None
    if not await _still_whatsapp(""):
        return {"error": AWAY}
    box = min(boxes, key=lambda e: e.y)
    await uia.click(box)
    return box.y + box.h


async def _clear_search() -> dict | None:
    """Esc, only while WhatsApp is in front: no old search is left for the next request."""
    if not await _still_whatsapp(""):
        return {"error": AWAY}
    await asyncio.to_thread(_press_escape)
    return None


async def _open_whatsapp(browser: str) -> dict | None:
    """WhatsApp in front: the app, or WhatsApp Web in the browser the owner named."""
    from app.tools import apps
    from app.tools import browser as browsers

    if browser:
        out = await browsers.open_website("whatsapp web", browser=browser)
        return out if "error" in out else None
    running = "switched_to" in await apps.switch_to_app("WhatsApp")
    if not running:
        out = await apps.open_app("WhatsApp")
        if "error" in out:
            return {"error": "WhatsApp Desktop isn't installed. Say which browser has WhatsApp Web, "
                             "e.g. 'on WhatsApp in Chrome'."}
    if not await _wait_until_in_front(ALREADY_OPEN_SETTLE if running else None):
        return {"error": "WhatsApp didn't come to the front. Open it once, then ask again."}
    return None


async def _type(text: str) -> None:
    from app.tools.keyboard import SHORTCUTS, _send, chord, key_events

    await asyncio.to_thread(_send, chord(SHORTCUTS["select_all"]) + key_events(text))


async def _still_whatsapp(browser: str) -> bool:
    if browser:
        return "whatsapp" in (await asyncio.to_thread(foreground_title)).lower()
    return await _in_front()


_SPELLINGS = [["mummy", "mommy", "mom", "amma", "mum", "mama", "mother", "maa"],
              ["daddy", "dad", "papa", "nanna", "father", "appa"], ["bro", "brother", "anna"], ["sis", "sister", "akka"]]  # noqa: E501


def other_spellings(name: str) -> list[str]:
    """"mommy" may be saved as "Mummy" (19 Dec): the other ways to write the same person, the likeliest first."""
    said = name.strip().lower()
    group = next((g for g in _SPELLINGS if said in g), [])
    return [g for g in group if g != said][:3]


async def whatsapp_chat(name: str, text: str = "", browser: str = "", exact: bool = False) -> dict:
    """_whatsapp_chat; interrupted halfway ("no", "stop"), the name isn't left in the search box (19 Dec: it was,
    and the next request couldn't find the box)."""
    try:
        return await _whatsapp_chat(name, text, browser, exact)
    except asyncio.CancelledError:
        if not browser and is_windows() and "whatsapp" in foreground_app().lower():
            _press_escape()
        raise


async def _whatsapp_chat(name: str, text: str = "", browser: str = "", exact: bool = False) -> dict:
    """Open the chat with `name` (as saved in WhatsApp); send `text` if given, else read the chat. With `exact`, and
    whenever something is sent, another spelling that is found is asked about, not used."""
    if not is_windows():
        return NOT_WINDOWS
    from app.tools import uia

    name = nickname((name or "").strip())
    if not name:
        return {"error": "Whose chat? Say the name as it is saved in WhatsApp."}
    if problem := await _open_whatsapp(browser):
        return problem
    if browser:  # WhatsApp Web: the search box has a name the browser tells us
        box = await _web_search_box(WEB_READY_SECONDS)
        if isinstance(box, dict):
            return box
        if not await _still_whatsapp(browser):
            return {"error": AWAY}
        await uia.act(box, "focus")
        await uia.click(box)
        below = box.y + box.h
    else:
        below = await _app_search_box()
        if isinstance(below, dict):
            return below
    await asyncio.sleep(0.3)
    if not await _still_whatsapp(browser):
        return {"error": AWAY}
    await _type(name)  # select-all first: replaces an old search
    await asyncio.sleep(SEARCH_SETTLE)
    words = await _whatsapp_words(browser)
    if isinstance(words, dict):
        return words
    chat = pick_chat(words, name, below)
    for other in other_spellings(name) if chat is None else []:
        if not await _still_whatsapp(browser):
            return {"error": AWAY}
        await _type(other)
        await asyncio.sleep(SEARCH_SETTLE)
        words = await _whatsapp_words(browser)
        if isinstance(words, dict):
            return words
        found = pick_chat(words, other, below)
        if isinstance(found, dict):
            if text or exact:
                if not browser:
                    await _clear_search()
                return {"error": f"There's no WhatsApp chat called {name!r}. Did you mean {other.title()}?",
                        "did_you_mean": [other.title()]}
            name, chat = other.title(), found
            break
    if not isinstance(chat, dict) and not browser:
        await _clear_search()
    if chat is None:
        near = near_chats(name)
        return {"error": f"There's no WhatsApp chat called {name!r}. "
                + (f"Did you mean {' or '.join(near)}?" if near else "Say the name as it is saved, or the number."),
                **({"did_you_mean": near} if near else {})}
    if isinstance(chat, list):  # the names are in the sentence: the AI once asked only "Which Nithin chat?"
        return {"error": f"Several chats match {name!r}: {', '.join(chat)}. Which one?", "chats": chat}
    if problem := await _click_in_whatsapp(chat["x"], chat["y"], browser):
        return problem
    await asyncio.sleep(OPEN_SETTLE)
    if not browser:
        _chat_opened(name)
    if not text:
        seen = await _whatsapp_words(browser)  # only WhatsApp's window, never the rest of the screen
        if isinstance(seen, dict):
            return seen
        return {"opened_chat": chat["line"], "screen_text": screen_lines(seen)[:MAX_CHAT_TEXT]}
    if len(text) > 2000:
        return {"error": "That message is too long to type at once."}
    if not await _still_whatsapp(browser):  # checked again right before typing and Enter
        return {"error": "WhatsApp wasn't in front any more, so I didn't send it."}
    from app.tools.keyboard import forget_typed

    await _type(text)  # the chat opens with the cursor in the message box; a half-typed draft there is replaced
    forget_typed()
    await asyncio.sleep(0.3)
    if not await _still_whatsapp(browser):
        return {"error": "WhatsApp went out of the front before I pressed Enter, so the message is typed "
                         "but not sent."}
    await asyncio.to_thread(_press_enter)
    return {**await _sent(chat["line"], text, browser), "in": browser or "WhatsApp app"}


async def send_whatsapp_to(name: str, text: str, browser: str = "") -> dict:
    if not (text or "").strip():
        return {"error": "The message is empty. What should I send?"}
    return await whatsapp_chat(name, text, browser)


async def read_whatsapp(name: str, browser: str = "") -> dict:
    return await whatsapp_chat(name, "", browser)


def get_tools() -> list[Tool]:
    phone = {"type": "string", "description": "number with country code, e.g. +919876543210"}
    chat_name = {"type": "string", "description": "the whole name exactly as the owner said it, every word: "
                                                  "'Nithin home' is 'Nithin home', never just 'Nithin'"}
    in_browser = {"type": "string", "description": "only if the owner named a browser (chrome, edge, brave, "
                                                   "firefox); leave out for the WhatsApp app"}
    return [
        Tool("send_whatsapp", "Send a WhatsApp message to a phone NUMBER from the laptop's WhatsApp app. For a "
             "name use send_whatsapp_to. Never make the words up: if the owner didn't say what to send, ask.",
             params(["phone", "text"], phone=phone, text={"type": "string"}), send_whatsapp,
             confirm='Send this WhatsApp to {phone}: "{text}"?', timeout=30),
        Tool("open_whatsapp_chat", "Open someone's WhatsApp chat by phone NUMBER. For a name ('open Daddy's chat') "
             "use read_whatsapp, which finds the chat by name in WhatsApp itself.",
             params(["phone"], phone=phone), open_whatsapp_chat),
        Tool("send_whatsapp_to",
             "Send a WhatsApp message to a contact or group by name, as said (no number needed: WhatsApp's own "
             "search finds it), in the WhatsApp app or in WhatsApp Web in the browser the owner names ('on "
             "WhatsApp in Chrome'). Never make the words up: if the owner didn't say what to send, ask.",
             params(["name", "text"], name=chat_name, text={"type": "string"}, browser=in_browser),
             send_whatsapp_to, confirm=WHATSAPP_CONFIRM, timeout=90),
        Tool("read_whatsapp",
             "Open a contact's or group's WhatsApp chat by name ('open Daddy's chat', 'what did Ravi say on "
             "WhatsApp') and return the messages on screen, to read out or summarise. In the app, or WhatsApp "
             "Web in the browser the owner names.",
             params(["name"], name=chat_name, browser=in_browser), read_whatsapp, timeout=90),
    ]
