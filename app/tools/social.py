"""Social media on the page in front (Jai Surya): like, dislike, subscribe, follow, share, save,
show and read the comments, and open the comment box: on YouTube, Instagram, Facebook, X,
LinkedIn, Reddit and any site or app that names its buttons.

The buttons are found by the names screen readers hear (app/tools/uia.py), so icon-only buttons
work. "Like" never un-likes: when it's already liked it says so and leaves it. After pressing, it
reads the button again to check it really changed (a site that needs a login just shows a
sign-in box instead).
"""

from __future__ import annotations

import asyncio
import re
from dataclasses import dataclass

from app.agents.base import Tool, params
from app.tools import uia
from app.tools._shell import NOT_WINDOWS, is_windows

PRESSABLE = {"Button", "CheckBox", "Hyperlink", "MenuItem", "ListItem", "SplitButton", "RadioButton", "TabItem"}
MORE = re.compile(r"^(more actions|more options|more|\.\.\.|…|action menu|more actions for .*)$")
SIGN_IN = re.compile(r"^(sign in|log in|login|sign up)\b")
MAX_COMMENTS_TEXT = 3000
COMMENTS_LOAD_SECONDS = 2.0  # YouTube loads the comments once they scroll into view
WHEEL = 0x0800


@dataclass(frozen=True)
class Action:
    find: str  # regex on the lower-case name of the control that does it
    past: str  # what to say afterwards: "liked"
    done: str = ""  # regex: the same control once it's done ("unlike", "remove like", "subscribed")
    skip: str = ""  # regex: names that look alike but aren't it ("dislike", "like this comment")
    undo: bool = False  # unlike / unsubscribe: press the control that is in its done state
    then: str = ""  # a menu or "are you sure?" button that may follow (YouTube's Unsubscribe)


_LIKE_SKIP = r"dislike|\bcomment\b|\breply\b|\blikes?\b.*\bby\b|\bliked by\b|\bpeople who liked\b"
ACTIONS: dict[str, Action] = {
    "like": Action(r"^like\b|\blike this\b|\breact like\b|\.\s*like$|^likes?\s*\d|^\d[\d,.]*[km]?\s+likes?\b",
                   "liked", r"^unlike\b|\bremove like\b|^liked\b|\. liked$", _LIKE_SKIP),
    "unlike": Action(r"^unlike\b|\bremove like\b|^liked\b|\. liked$|^like\b|\blike this\b|\.\s*like$",
                     "un-liked", skip=_LIKE_SKIP, undo=True),
    "dislike": Action(r"\bdislike\b", "disliked", r"\bremove dislike\b", r"\bcomment\b|\breply\b"),
    "subscribe": Action(r"^subscribe\b", "subscribed", r"^subscribed\b|^unsubscribe\b"),
    "unsubscribe": Action(r"^subscribed\b|^unsubscribe\b", "unsubscribed", undo=True, then=r"^unsubscribe$"),
    "follow": Action(r"^follow\b", "followed", r"^following\b|^unfollow\b|^requested\b", r"^follow(ers|ing)\b"),
    "unfollow": Action(r"^following\b|^unfollow\b", "unfollowed", undo=True, then=r"^unfollow\b"),
    "share": Action(r"^share\b|\bsend this to friends\b|\bshare post\b|^send post\b", "opened sharing"),
    "save": Action(r"^save\b|^add to saved\b|^bookmark\b", "saved",
                   r"^remove\b|^saved\b|^unsave\b|^remove from saved\b|^remove bookmark\b", r"\bsave as\b"),
    "upvote": Action(r"^upvote\b", "upvoted", skip=r"\bcomment\b"),
    "downvote": Action(r"^downvote\b", "downvoted", skip=r"\bcomment\b"),
    "join": Action(r"^join\b", "joined", r"^joined\b|^leave\b", r"^join (call|meeting)\b"),
}
COMMENTS_BUTTON = re.compile(r"\bcomments?\b")
COMMENTS_HEADING = re.compile(r"^(\d[\d,.]*\s*[km]?\s+)?comments?$|^comments?\s*\d")
COMMENT_BOX = re.compile(r"^(add a (public )?comment|write a (public )?comment|leave a comment|comment as\b|"
                         r"add a reply|post your reply|reply to\b.*|write a reply|type a comment|add comment)")
ALL_ACTIONS = [*ACTIONS, "show_comments", "comment_box"]


def _name(e: uia.Element) -> str:
    return e.name.lower().strip()


def matches(elements: list[uia.Element], action: Action) -> list[uia.Element]:
    """The controls that do this action, in page order."""
    found = []
    for e in elements:
        name = _name(e)
        if e.type not in PRESSABLE or not re.search(action.find, name):
            continue
        if action.skip and re.search(action.skip, name):
            continue
        found.append(e)
    return found


def is_done(e: uia.Element | uia.Result, action: Action) -> bool:
    """Is this control already in the state the action wants (liked, subscribed, following)?"""
    if action.undo:
        return False
    if e.toggle:
        return True
    return bool(action.done and re.search(action.done, e.name.lower()))


def _is_undoable(e: uia.Element, like: Action) -> bool:
    """For unlike / unsubscribe: the control is in its done state."""
    return bool(e.toggle) or bool(like.done and re.search(like.done, _name(e)))


def pick(found: list[uia.Element], window: uia.Element | None = None) -> uia.Element | None:
    """The one meant: on screen first, the one nearest the middle of the window (the video or post
    being looked at); none on screen, the first on the page."""
    if not found:
        return None
    visible = [e for e in found if e.on_screen]
    if not visible:
        return found[0]
    middle = (window.y + window.h // 2) if window and window.h else 540
    return min(visible, key=lambda e: abs(e.center[1] - middle))


def _page(elements: list[uia.Element]) -> uia.Element | None:
    pages = [e for e in elements if e.type == "Document" and e.w and e.h]
    return max(pages, key=lambda e: e.w * e.h) if pages else None


NOT_DONE = {"unlike": "not liked", "unsubscribe": "not subscribed", "unfollow": "not following"}
UNDO_OF = {"unlike": "like", "unsubscribe": "subscribe", "unfollow": "follow"}
REDO_OF = {v: k for k, v in UNDO_OF.items()}


def _already(elements: list[uia.Element], action_name: str) -> str | None:
    """No button to press: is that because it's already done? 'Subscribe' with only an 'Unsubscribe'
    button on the page is already subscribed; 'unlike' with only an un-pressed like button isn't liked."""
    if action_name in UNDO_OF:
        base = UNDO_OF[action_name]
        if matches(elements, ACTIONS[base]):
            return NOT_DONE[action_name]
        return None
    if action_name in REDO_OF and matches(elements, ACTIONS[REDO_OF[action_name]]):
        return ACTIONS[action_name].past
    return None


def _undo_target(elements: list[uia.Element], action_name: str) -> list[uia.Element]:
    base = UNDO_OF[action_name]
    return [e for e in matches(elements, ACTIONS[action_name]) if _is_undoable(e, ACTIONS[base])]


async def _elements() -> tuple[str, list[uia.Element]] | dict:
    return await uia.window_elements()


def _signed_out(before: list[uia.Element], after: list[uia.Element]) -> bool:
    """A sign-in button that wasn't there before the press."""
    def count(items: list[uia.Element]) -> int:
        return sum(1 for e in items if SIGN_IN.search(_name(e)))
    return count(after) > count(before)


async def _open_more_menu(elements: list[uia.Element]) -> list[uia.Element] | None:
    """Save sits behind '...' on YouTube: open the More menu near the middle and read again."""
    more = pick([e for e in elements if e.type in PRESSABLE and MORE.search(_name(e))], _page(elements))
    if more is None:
        return None
    await uia.press(more)
    await asyncio.sleep(0.6)
    again = await _elements()
    return None if isinstance(again, dict) else again[1]


async def do_action(action_name: str) -> dict:
    action = ACTIONS[action_name]
    got = await _elements()
    if isinstance(got, dict):
        return got
    title, elements = got
    if action.undo:
        found = _undo_target(elements, action_name)
    else:
        found = matches(elements, action)
    if not found and action_name == "save":
        more = await _open_more_menu(elements)
        if more:
            elements = more
            found = matches(elements, action)
    target = pick(found, _page(elements))
    if target is None and (state := _already(elements, action_name)):
        return {"already": state, "window": title[:80]}
    if target is None:
        word = action_name.replace("un", "", 1) if action.undo else action_name
        return {"error": f"I can't find a {word} button in {title[:60] or 'the window in front'}.",
                "hint": "Bring the video or post to the front (switch_to_app the browser), or it may be "
                        "worded differently: read_screen shows what's there."}
    if is_done(target, action):
        return {"already": action.past, "button": target.name[:80], "window": title[:80]}
    unless = "Off" if action.undo else ("On" if action.done else "")
    result = await uia.press(target, unless=unless)
    if result.did == "gone":
        return {"error": "The button disappeared before I could press it. Try again?"}
    if result.did == "already":
        return {"already": NOT_DONE[action_name] if action.undo else action.past, "button": target.name[:80],
                "window": title[:80]}
    out = {"pressed": target.name[:80], "window": title[:80]}
    if action.then:  # YouTube: Subscribed -> menu -> Unsubscribe -> "Unsubscribe from X?" -> Unsubscribe
        for _ in range(2):
            await asyncio.sleep(0.6)
            again = await _elements()
            if isinstance(again, dict):
                break
            follow = [e for e in again[1] if e.type in PRESSABLE and re.search(action.then, _name(e))
                      and e.id != target.id]
            if not follow:
                break
            await uia.press(pick(follow, _page(again[1])))
    if not (action.done or action.undo):  # share, upvote: nothing to read back
        return {**out, "done": action.past}
    return {**out, **await _check(target, action, action_name, elements)}


async def _check(target: uia.Element, action: Action, action_name: str,
                 before: list[uia.Element]) -> dict:
    """Read the page again: did the button change? If not, say why if we can see it."""
    again = await _elements()
    if isinstance(again, dict):
        return {"done": action.past, "checked": False}
    after = again[1]
    same = next((e for e in after if e.id == target.id), None)
    if action.undo:
        base = ACTIONS[UNDO_OF[action_name]]
        still = same is not None and _is_undoable(same, base)
        if not still:
            return {"done": action.past}
    elif same is not None and is_done(same, action):
        return {"done": action.past}
    elif same is None and any(e.type in PRESSABLE and re.search(action.done, _name(e)) for e in after):
        return {"done": action.past}  # the site swapped the button for a "Subscribed" one
    if _signed_out(before, after):
        return {"error": f"The site wants you to sign in first, so it isn't {action.past}. "
                         "Sign in in that window, then ask again."}
    return {"not_confirmed": True, "note": f"I pressed it but couldn't see it change to {action.past}; "
                                           "have a look (a sign-in box may have opened)."}


def _scroll_page(page: uia.Element, ticks: int) -> None:
    """Turn the mouse wheel over the page (negative = down)."""
    import ctypes

    from app.tools.screen import _move

    _move(*page.center)
    ctypes.windll.user32.mouse_event(WHEEL, 0, 0, 120 * ticks, 0)


async def _screen_text() -> str:
    from app.tools.screen import read_screen

    out = await read_screen()
    return (out.get("text") or "")[:MAX_COMMENTS_TEXT]


async def show_comments() -> dict:
    """Open or scroll to the comments, wait for them to load, and return the text on screen."""
    got = await _elements()
    if isinstance(got, dict):
        return got
    title, elements = got
    page = _page(elements)
    buttons = [e for e in elements if e.type in PRESSABLE and COMMENTS_BUTTON.search(_name(e))
               and not re.search(r"^(add|write|leave|post) |\blike\b|\breply\b|\bshare\b", _name(e))]
    headings = [e for e in elements if e.type == "Text" and COMMENTS_HEADING.search(_name(e))]
    if headings:  # YouTube's "1,234 Comments" under the video
        heading = headings[0]
        result = await uia.act(heading, "scroll")
        if result.did != "gone" and page and result.h:
            await asyncio.sleep(0.3)
            ticks = round((result.y - page.y - 120) / 125)  # one notch ~ 100 px at 125% scaling
            if ticks > 0:
                await asyncio.to_thread(_scroll_page, page, -min(ticks, 15))
        how = "scrolled"
    elif buttons:  # Shorts, Reels, Instagram, Facebook: a Comments button opens them
        await uia.press(pick(buttons, page))
        how = "opened"
    else:
        return {"error": f"I can't find comments in {title[:60] or 'the window in front'}.",
                "hint": "On YouTube they're under the video; browser_control scroll_down, then read_screen."}
    await asyncio.sleep(COMMENTS_LOAD_SECONDS)
    return {"comments": how, "window": title[:80], "screen_text": await _screen_text()}


async def comment_box() -> dict:
    """Put the cursor in the comment box, ready for type_text."""
    for attempt in range(2):
        got = await _elements()
        if isinstance(got, dict):
            return got
        title, elements = got
        boxes = [e for e in elements if e.type in {"Edit", "Text", "Button"}
                 and COMMENT_BOX.search(_name(e))]
        if boxes:
            box = boxes[0]
            result = await uia.act(box, "focus")
            if result.did == "gone":
                return {"error": "The comment box disappeared. Try again?"}
            if result.w and not result.offscreen:
                await uia.click(result)  # YouTube's box is a placeholder that opens on a click
            await asyncio.sleep(0.5)
            return {"ready_to_type": True, "box": box.name[:60], "window": title[:80]}
        if attempt == 0:
            opened = await show_comments()  # the box loads with the comments
            if "error" in opened:
                break
    return {"error": "I can't find a comment box here. Is a video or post open in the window in front?"}


async def social_action(action: str) -> dict:
    if not is_windows():
        return NOT_WINDOWS
    name = (action or "").strip().lower().replace(" ", "_").replace("-", "_")
    name = {"see_comments": "show_comments", "comments": "show_comments", "read_comments": "show_comments",
            "open_comments": "show_comments", "comment": "comment_box", "bookmark": "save",
            "dislike_video": "dislike", "like_video": "like"}.get(name, name)
    if name == "show_comments":
        return await show_comments()
    if name == "comment_box":
        return await comment_box()
    if name not in ACTIONS:
        return {"error": f"I can't do {action!r} on a page.", "can_do": ALL_ACTIONS}
    return await do_action(name)


def get_tools() -> list[Tool]:
    return [
        Tool("social_action",
             "On the video, post or page in front (YouTube, Instagram, Facebook, X, LinkedIn, Reddit, any site): "
             "like, unlike, dislike, subscribe, unsubscribe, follow, unfollow, share (opens the share box), "
             "save, upvote, downvote, join; show_comments scrolls to or opens the comments and returns the "
             "text on screen to read out; comment_box puts the cursor in the comment box for type_text. "
             "It never un-likes by mistake: if it's already liked it says so.",
             params(["action"], action={"type": "string", "enum": ALL_ACTIONS}),
             social_action, timeout=60),
    ]
