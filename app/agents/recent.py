"""What was just done, so "it", "the same", "the other one" and "again" mean something (Jai Surya).

Every tool already remembered its own bit (the file opened last, the chat that is open, the last search), but nobody put
them together: the AI only saw the words that were spoken, and "send the same to Daddy" had no tool in view at all.

    note("send_whatsapp_to", {"name": "Mummy", "text": "I reached"}, result)     # every tool call (base.ToolLoopAgent)
    look()                                                                      # after a request done without the AI
    last("message")  ->  {"to": "Mummy", "text": "I reached"}
    context("send the same to Daddy")  ->  what the AI gets in Context.recent

Kept in memory only, for REMEMBER seconds, and never written to disk or the log.
"""

from __future__ import annotations

import logging
import re
import time
from collections import deque
from pathlib import Path
from typing import Any

log = logging.getLogger(__name__)

REMEMBER = 600.0  # seconds
ACTIONS, ARG = 4, 120  # the last actions the AI is told about, and how much of each detail
FOUND = 5  # files of the last list

_things: dict[str, tuple[float, Any]] = {}  # "file", "app", "chat", "message", "found", "site", "search" -> when, what
_did: deque[tuple[float, str, dict]] = deque(maxlen=12)
_seen: dict[str, Any] = {}
_count = {"n": 0}
clock = time.monotonic

# Words that point back at something.
POINTS_BACK = re.compile(
    r"\b(?:it|that|this|those|these|them|him|her|his|same|again|other|another|one|ones|instead|too|also|last|previous|"
    r"first|second|third|there|undo|continue|change|not)\b"
    r"|అది|అదే|దాన్ని|దాని|ఇది|ఇదే|దీన్ని|వాడి|అతని|ఆమె|కూడా|మళ్ళీ|మళ్లీ|ఇంకో|రెండో|మొదటి|బదులు|"
    r"वही|वो|वह|उसे|उसको|इसे|यही|भी|फिर|दूसरा|दूसरी|पहला|पहली|दोबारा|बजाय", re.I)

_SENDS = {"send_whatsapp", "send_whatsapp_to", "send_whatsapp_file", "send_sms"}
_SKIP = {"confirm_action", "find_tool", "run_tool", "recall", "find_contact", "recent_activity"}


def reset() -> None:
    _things.clear()
    _did.clear()
    _seen.clear()


def put(kind: str, what: Any) -> None:
    if what:
        _things[kind] = (clock(), what)


def drop(kind: str) -> None:
    _things.pop(kind, None)


def last(kind: str) -> Any:
    """The latest one, or None when there's none or it's too long ago."""
    at, what = _things.get(kind, (float("-inf"), None))
    return what if clock() - at <= REMEMBER else None


def when(kind: str) -> float:
    """When it was (clock()), -inf for never."""
    return _things.get(kind, (float("-inf"), None))[0]


def newest(*kinds: str) -> str:
    """Which of these kinds was touched last ('' for none); at the same moment, the one named first."""
    fresh = [(_things[k][0], -n, k) for n, k in enumerate(kinds) if last(k) is not None]
    return max(fresh)[2] if fresh else ""


def count() -> int:
    """How many actions so far: to see whether a request did anything."""
    return _count["n"]


def _who(args: dict, result: dict) -> str:
    from app.tools.whatsapp import name_of

    return str(args.get("name") or name_of(args.get("phone") or args.get("to") or "") or args.get("phone")
               or args.get("to") or result.get("sent_whatsapp_to") or "")


def note(tool: str, args: dict, result: Any) -> None:
    """After every tool call. Never raises: a follow-up is a bonus."""
    try:
        an_agent = tool.startswith("ask_") and tool.endswith("_agent")
        if tool in _SKIP or an_agent or not isinstance(result, dict):
            return
        if result.get("error") or result.get("did_you_mean"):
            return
        args = args or {}
        _did.append((clock(), tool, args))
        _count["n"] += 1
        if tool in _SENDS and (to := _who(args, result)):
            words = str(args.get("text") or args.get("message") or "")
            put("message", {"to": to, **({"file": str(args["file"])} if args.get("file") else {"text": words})})
            put("person", to)
        elif tool in ("read_whatsapp", "open_whatsapp_chat") and (to := _who(args, result)):
            put("chat", to)
            put("person", to)
        elif tool in ("open_app", "switch_to_app"):
            put("app", args.get("name"))
        elif tool == "close_app":
            _things.pop("app", None)
        elif tool in ("open_website", "search_site"):
            put("site", args.get("site"))
        elif tool in ("web_search", "play_youtube"):
            put("search", args.get("query"))
        look()
    except Exception:
        log.debug("couldn't record what a tool just did", exc_info=True)


JUST_DONE = 120.0  # seconds: asking to do it again so soon is a slip (28 Dec)
_OPENS = {"close_app": ("open_app", "switch_to_app")}  # what undoes a close: then closing again makes sense


def _same(a: dict, b: dict) -> bool:
    def plain(d: dict) -> dict:
        return {k: str(v).strip().lower() for k, v in (d or {}).items() if v not in (None, "")}
    return plain(a) == plain(b)


def just_did(tool: str, args: dict, within: float = JUST_DONE) -> bool:
    """Was exactly this done in the last `within` seconds, and not undone since ('open Spotify' after
    'close Spotify')? 26 Dec: after Spotify was closed, the AI asked "Close Spotify?" twice more."""
    now, name = clock(), str((args or {}).get("name") or "").strip().lower()
    for at, did, did_args in reversed(_did):
        if now - at > within:
            return False
        if did in _OPENS.get(tool, ()) and str(did_args.get("name") or "").strip().lower() == name:
            return False
        if did == tool and _same(did_args, args):
            return True
    return False


def look() -> None:
    """What the tools themselves remember, if it changed since the last look (also for what was done without the AI)."""
    try:
        from app.tools import apps, files, whatsapp

        for kind, what in (("found", list(files._recent.get("found") or [])), ("file", files._recent.get("last")),
                           ("app", apps._last_app.get("name")), ("chat", whatsapp.opened.get("chat"))):
            if what and _seen.get(kind) != what:
                put(kind, what)
                if kind == "chat":
                    put("person", what)
            _seen[kind] = what
    except Exception:
        log.debug("couldn't update what is on screen now", exc_info=True)


def _short(value: Any) -> Any:
    return value[:ARG] if isinstance(value, str) else value


def tools() -> list[str]:
    """The tools of the last actions, the latest first: a follow-up usually needs the same one again."""
    return list(dict.fromkeys(t for at, t, _ in reversed(_did) if clock() - at <= REMEMBER))[:3]


def points_back(said: str) -> bool:
    return bool(POINTS_BACK.search(said or "")) or len((said or "").split()) <= 3


def context(said: str) -> dict:
    """For Context.recent: only when the words point back at something, and only what is still fresh."""
    if not points_back(said):
        return {}
    out: dict = {}
    if message := last("message"):
        out["last_message_sent"] = {k: _short(Path(v).name if k == "file" else v) for k, v in message.items()}
    if file := last("file"):
        out["last_file"] = str(file)
    if found := last("found"):
        out["files_listed"] = [f"{n}. {Path(f).name}" for n, f in enumerate(found[:FOUND], 1)]
    names = {"chat": "whatsapp_chat", "app": "last_app", "site": "last_site", "search": "last_search"}
    for kind, name in names.items():
        if what := last(kind):
            out[name] = _short(str(what))
    done = [{"tool": t, **{k: _short(v) for k, v in a.items()}} for at, t, a in _did if clock() - at <= REMEMBER]
    if done:
        out["did"] = done[-ACTIONS:]
    return out
