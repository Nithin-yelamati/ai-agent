"""Delete a WhatsApp message the owner sent (Jai Surya). Asked for most often of what Jarvis couldn't do (Dec log).

    "delete the message I sent to Daddy"       -> the newest of the owner's messages in that chat, for everyone
    "delete the hello I sent to Ravi"          -> the newest of the owner's messages with those words
    "delete it only for me"                    -> for_everyone=false

Like a person would: open the chat (whatsapp.whatsapp_chat, which asks when several chats match), find the owner's
own message on screen (theirs are on the right of the chat), right-click it, press Delete, then "Delete for
everyone" (or "Delete for me"), and look for "You deleted this message" before saying it's done.

Safety: it always asks first (level 4, app/agents/risk.py); every click is checked to be inside WhatsApp, with
WhatsApp still in front; only the owner's own messages (right side) are ever picked; when WhatsApp no longer offers
"for everyone" (the message is too old), it cancels and says so, and never quietly deletes it only for the owner.
"""

from __future__ import annotations

import asyncio
import logging
import re

from app.agents.base import Tool, params

log = logging.getLogger(__name__)

MENU_SETTLE = 0.7  # the right-click menu and the dialog need a moment to appear
DIALOG_SETTLE = 0.8
DONE_SETTLE = 1.0
CHAT_SETTLE = 1.5  # a chat opened by its number: its messages need a moment to show
MENU_REACH = 450  # pixels around the right-click where its menu can be
_TIME_ONLY = re.compile(r"^[\d:.\s]*(?:am|pm)?[\s✓✔]*$", re.I)


def lines_of(words: list[dict]) -> list[dict]:
    """The lines on screen: their text, left and right edges and middle."""
    out: dict[int, dict] = {}
    for w in words:
        line = out.setdefault(w["line"], {"text": [], "x0": w["x"], "x1": w["x"] + w["w"], "y0": w["y"],
                                          "y1": w["y"] + w["h"]})
        line["text"].append(w["text"])
        line["x0"], line["x1"] = min(line["x0"], w["x"]), max(line["x1"], w["x"] + w["w"])
        line["y0"], line["y1"] = min(line["y0"], w["y"]), max(line["y1"], w["y"] + w["h"])
    return [{"text": " ".join(v["text"]), "x0": v["x0"], "x1": v["x1"], "x": (v["x0"] + v["x1"]) // 2,
             "y": (v["y0"] + v["y1"]) // 2} for v in out.values()]


def my_messages(words: list[dict], box: tuple[int, int, int, int]) -> list[dict]:
    """The owner's own messages in the open chat, top to bottom: lines on the right of the chat pane (others'
    messages start at its left), below the chat's name and above the message box."""
    left, top, right, bottom = box
    width, height = right - left, bottom - top
    pane = left + 0.3 * width  # the chat list is on the left
    found = []
    for line in lines_of(words):
        if line["x0"] < pane or not (top + 0.12 * height <= line["y"] <= bottom - 0.12 * height):
            continue
        if line["x1"] < right - 0.12 * width:  # doesn't reach the right side: someone else's
            continue
        if line["x0"] < pane + 0.12 * (right - pane):  # starts at the pane's left edge: someone else's, or a date
            continue
        if _TIME_ONLY.match(line["text"]) or re.search(r"you deleted this message|this message was deleted",
                                                       line["text"], re.I):
            continue
        found.append(line)
    return sorted(found, key=lambda m: m["y"])


def pick(words: list[dict], box: tuple[int, int, int, int], text: str = "") -> dict | None:
    """The owner's newest message, or the newest one with these words."""
    from app.tools import screen

    mine = my_messages(words, box)
    if text:
        want = screen.tokens(text)
        mine = [m for m in mine if want and " ".join(want) in " ".join(screen.tokens(m["text"]))]
    return mine[-1] if mine else None


def near(found: list[dict], x: int, y: int) -> list[dict]:
    return [m for m in found if abs(m["x"] - x) <= MENU_REACH and abs(m["y"] - y) <= MENU_REACH]


async def _words(browser: str) -> tuple[list[dict], tuple[int, int, int, int]] | dict:
    from app.tools import screen, whatsapp

    words = await whatsapp._whatsapp_words(browser)
    if isinstance(words, dict):
        return words
    try:
        box = await asyncio.to_thread(screen._window_box)
    except LookupError:
        return {"error": whatsapp.AWAY}
    return words, box


async def _press(browser: str, x: int, y: int, right: bool = False) -> dict | None:
    from app.tools import screen, whatsapp

    if not await whatsapp._still_whatsapp(browser):
        return {"error": whatsapp.AWAY}
    await asyncio.to_thread(screen._right_click if right else screen._click, x, y)
    return None


async def _cancel() -> None:
    from app.tools import whatsapp

    await asyncio.to_thread(whatsapp._press_escape)


# (name) -> the number of Jarvis's one contact by exactly that name, or None. The coordinator sets it. 26 Dec: "the
# Daddy chat" wasn't found, because in WhatsApp the chat has another name; sending to Daddy works by number.
NUMBER_FOR: dict = {"find": None}


async def _open_by_number(name: str) -> dict | None:
    """The chat opened through Jarvis's contact's number (WhatsApp Desktop only); None if there's no such contact."""
    from app.tools import whatsapp

    find = NUMBER_FOR["find"]
    phone = await find(name) if find else None
    link = whatsapp.whatsapp_link(phone) if phone else None
    if link is None:
        return None
    await asyncio.to_thread(whatsapp._open, link)
    if not await whatsapp._wait_until_in_front(None):
        return {"error": "WhatsApp didn't come to the front. Open it once, then ask again."}
    await asyncio.sleep(CHAT_SETTLE)
    return {"opened_chat": name, "by_number": True}


async def delete_whatsapp_message(name: str, text: str = "", for_everyone: bool = True, browser: str = "") -> dict:
    from app.tools import screen, whatsapp
    from app.tools._shell import NOT_WINDOWS, is_windows

    if not is_windows():
        return NOT_WINDOWS
    opened = await whatsapp.whatsapp_chat(name, "", browser, exact=True)
    if "error" in opened and not browser and (by_number := await _open_by_number(name)) is not None:
        opened = by_number  # saved in WhatsApp under another name: Jarvis's contact's number opens it
    if "error" in opened:
        return opened
    chat = opened.get("opened_chat", name)
    got = await _words(browser)
    if isinstance(got, dict):
        return got
    words, box = got
    message = pick(words, box, text)
    if message is None:
        what = f'a message of yours with "{text}"' if text else "a message of yours"
        return {"error": f"I can't see {what} in the chat with {chat}. If it's further up, scroll up and ask again."}
    if problem := await _press(browser, message["x"], message["y"], right=True):
        return problem
    await asyncio.sleep(MENU_SETTLE)
    got = await _words(browser)
    if isinstance(got, dict):
        return got
    menu = [m for m in near(screen.find_text(got[0], "delete"), message["x"], message["y"]) if m["words_on_line"] <= 2]
    if not menu:
        await _cancel()
        return {"error": "WhatsApp's menu didn't show Delete, so I deleted nothing."}
    if problem := await _press(browser, menu[0]["x"], menu[0]["y"]):
        return problem
    await asyncio.sleep(DIALOG_SETTLE)
    got = await _words(browser)
    if isinstance(got, dict):
        return got
    choice = "delete for everyone" if for_everyone else "delete for me"
    buttons = screen.find_text(got[0], choice)
    if not buttons:
        await _cancel()
        if for_everyone and screen.find_text(got[0], "delete for me"):
            return {"error": "WhatsApp no longer lets this one be deleted for everyone (it's too old), so I "
                             "deleted nothing. Say 'delete it only for me' to remove it on your side.",
                    "message": message["text"][:80]}
        return {"error": "WhatsApp didn't show the delete choices, so I deleted nothing."}
    if problem := await _press(browser, buttons[0]["x"], buttons[0]["y"]):
        return problem
    await asyncio.sleep(DONE_SETTLE)
    after = await _words(browser)
    if isinstance(after, dict):
        return {"deleted": message["text"][:80], "in": chat, "not_checked": True}
    if for_everyone:
        done = bool(screen.find_text(after[0], "you deleted this message"))
    else:
        done = not any(m["text"] == message["text"] for m in my_messages(*after))
    if screen.find_text(after[0], "ok") and not done:  # "Delete for everyone?" can need one more OK
        ok = [m for m in screen.find_text(after[0], "ok") if m["whole_line"]]
        if ok and not await _press(browser, ok[0]["x"], ok[0]["y"]):
            await asyncio.sleep(DONE_SETTLE)
            again = await _words(browser)
            done = not isinstance(again, dict) and bool(screen.find_text(again[0], "you deleted this message"))
    out = {"deleted": message["text"][:80], "in": chat, "for": "everyone" if for_everyone else "you only"}
    return out if done else {**out, "not_seen": "I pressed Delete, but I can't see it gone in the chat. Please check."}


def get_tools() -> list[Tool]:
    return [
        Tool("delete_whatsapp_message",
             "Delete a WhatsApp message the owner sent: the newest one in a chat, or the newest with these words "
             "('delete the message I sent to Daddy', 'delete the hello I sent Ravi', 'unsend it'). For everyone by "
             "default (WhatsApp allows that for about 2 days); for_everyone=false removes it only on the owner's side. "
             "Only the owner's own messages; never someone else's.",
             params(["name"],
                    name={"type": "string", "description": "the chat, exactly as the owner said it"},
                    text={"type": "string", "description": "words from that message, if the owner said which one"},
                    for_everyone={"type": "boolean", "description": "false only when the owner says 'only for me'"},
                    browser={"type": "string", "description": "only if the owner named a browser (WhatsApp Web)"}),
             delete_whatsapp_message, timeout=60,
             confirm="Delete your WhatsApp message in the chat with {name}?"),
    ]
