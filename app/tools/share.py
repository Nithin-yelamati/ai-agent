# ruff: noqa: E501  (tables of phrases)
"""Send a screenshot, photo, video or any file to a WhatsApp chat (Jai Surya).

19 Dec: there was no tool for this, so "send the last video" sent daddy the file's path as a message, three times, and
"copy that video and paste it" pasted the old screenshot, because Jarvis's own copy never reached Windows' clipboard.

- pick(): the file that is meant ("this screenshot", "the last video", "resume pdf"), before the owner is asked.
- describe(): how it is said: "the video from 30 June", never "D:\\Pictures\\Camera Roll\\WIN_2026...".
- send_whatsapp_file(): the chat is opened, the file pasted, and Enter pressed only when WhatsApp shows it attached.
- prepare(): the last look at a send before the question: a path as the message becomes the file itself, a browser nobody
  named is dropped, a saved number is said as its name.
"""

from __future__ import annotations

import asyncio
import datetime as dt
import logging
import os
import re
import time
from pathlib import Path

from app.agents.base import Tool, ToolCall, params
from app.tools import files, whatsapp
from app.tools._shell import NOT_WINDOWS, is_windows, known_folder, powershell

log = logging.getLogger(__name__)

KINDS = {  # kind -> file types, what it's called (en, te, hi said out loud)
    "screenshot": ({".png", ".jpg", ".jpeg"}, ("the screenshot", "స్క్రీన్‌షాట్", "स्क्रीनशॉट")),
    "photo": ({".png", ".jpg", ".jpeg", ".heic", ".webp", ".gif", ".bmp"}, ("the photo", "ఫోటో", "फोटो")),
    "video": ({".mp4", ".mov", ".mkv", ".avi", ".webm", ".m4v", ".3gp", ".wmv"}, ("the video", "వీడియో", "वीडियो")),
    "audio": ({".mp3", ".m4a", ".wav", ".ogg", ".opus", ".aac", ".flac"}, ("the audio", "ఆడియో", "ऑडियो")),
    "pdf": ({".pdf"}, ("the PDF", "పీడీఎఫ్", "पीडीएफ")),
    "file": (set(), ("the file", "ఫైల్", "फाइल")),
}
_KIND_SAID = [
    ("screenshot", r"screen\s?shots?|స్క్రీన్\u200c?\s?షాట్|स्क्रीन\s?शॉट"),
    ("photo", r"photos?|pictures?|images?|pics?|selfie|ఫోటో|పిక్చర్|ఇమేజ్|फोटो|फ़ोटो|तस्वीर|पिक्चर"),
    ("video", r"videos?|clips?|recordings?|వీడియో|वीडियो|विडियो"), ("audio", r"songs?|audios?|ఆడియో|పాట|ऑडियो|गाना"),
    ("pdf", r"pdfs?|పీడీఎఫ్|पीडीएफ"), ("file", r"files?|documents?|docs?|ఫైల్|డాక్యుమెంట్|फाइल|फ़ाइल|डॉक्यूमेंट")]
KIND = "(?:" + "|".join(words for _, words in _KIND_SAID) + ")"
MAX_BYTES = 2 * 1024 ** 3  # WhatsApp's own limit
LOOK_AT_MOST, LOOK_SECONDS = 20_000, 4.0
# A name a camera or a program made up: said by its date instead.
_MADE_UP = re.compile(r"^(?:WIN|IMG|VID|DSC|PXL|MVI|screen\s?shot|assistant|whatsapp (?:image|video)|photo|video|\d)[\W_]*\d", re.I)
_PATH = re.compile(r"^\s*\"?(?:(?:[A-Za-z]:[\\/]|\\\\|~[\\/]).+|/(?:[^/\n]+/)+[^/\n]+\.\w{2,5}\"?\s*$)", re.S)


def kind_said(text: str) -> str:
    return next((kind for kind, words in _KIND_SAID if re.search(rf"(?:\b|(?<=[\u0900-\u0DFF\s]))(?:{words})", text or "", re.I)), "")


def kind_of(path: Path) -> str:
    end = path.suffix.lower()
    if end in KINDS["screenshot"][0] and re.search(r"screen\s?shot|^assistant-", path.name, re.I):
        return "screenshot"
    return next((k for k in ("photo", "video", "audio", "pdf") if end in KINDS[k][0]), "file")


def _fits(path: Path, kind: str) -> bool:
    if kind in ("", "file"):
        return path.is_file()
    if kind == "screenshot":
        return path.is_file() and kind_of(path) == "screenshot"
    if kind == "photo" and kind_of(path) == "screenshot":
        return False  # "the last photo" is one they took
    return path.is_file() and path.suffix.lower() in KINDS[kind][0]


def _newest(folder: Path, kind: str) -> Path | None:
    """The newest file of this kind in `folder` and one level of folders inside it."""
    best, best_at, seen, end = None, 0.0, 0, time.monotonic() + LOOK_SECONDS
    inside = [folder]
    for depth in (0, 1):
        deeper = []
        for place in inside:
            try:
                entries = list(os.scandir(place))
            except OSError:
                continue
            for e in entries:
                seen += 1
                if seen > LOOK_AT_MOST or time.monotonic() > end:
                    return best
                if e.name.startswith((".", "~$")) or e.name.lower() in ("desktop.ini", "thumbs.db"):
                    continue
                try:
                    if e.is_dir():
                        deeper.append(Path(e.path))
                    elif (at := e.stat().st_mtime) > best_at and _fits(Path(e.path), kind):
                        best, best_at = Path(e.path), at
                except OSError:
                    continue
        inside = deeper if depth == 0 else []
    return best


_LAST = re.compile(r"\b(?:last|latest|newest|recent)\b|చివరి|లాస్ట్|లేటెస్ట్|आखिरी|लास्ट|पिछला|पिछली|ताज़ा", re.I)
_ONLY_POINTS = re.compile(rf"^(?:(?:the|this|that|my|a|an|it|last|latest|newest|recent|most|one|ఈ|ఆ|నా|చివరి|లాస్ట్|లేటెస్ట్|यह|ये|वो|वह|"
                          rf"मेरा|मेरी|आखिरी|लास्ट|पिछला|पिछली|{KIND})(?:ని|ను)?\s*)+$", re.I)


def pick(said: str) -> Path | None:
    """The file that is meant, or None."""
    said = (said or "").strip().strip('"')
    if _PATH.match(said):
        path = Path(said).expanduser()
        return path if path.is_file() else None
    kind = kind_said(said)
    if not said or _ONLY_POINTS.match(said):
        if not _LAST.search(said):  # "this video": the one just copied, opened or saved
            for last in (files._clipboard["path"], files._recent["last"]):
                if last is not None and Path(last).is_file() and _fits(Path(last), kind):
                    return Path(last)
        last = files._recent["last"]
        if last is not None and Path(last).is_dir() and (found := _newest(Path(last), kind)):
            return found  # the folder just opened: "open camera roll", "send the last video"
        if kind == "screenshot":
            from app.tools.screen import screenshot_folder

            places = [screenshot_folder()]
        elif kind in ("photo", "video"):
            places = [known_folder(n) for n in ("pictures", "videos", "downloads", "desktop")]
        else:
            places = [known_folder(n) for n in ("downloads", "documents", "desktop")]
        found = [f for place in places if place and place.is_dir() and (f := _newest(place, kind))]
        return max(found, key=files._modified) if found else None
    bare = re.sub(rf"\b(?:called|named|the|my|file|document)\b|{KIND}$", " ", said, flags=re.I)
    words = files._query_words(bare) or files._query_words(said)
    hits, _ = files.search(" ".join(words), files.search_roots(), deadline=time.monotonic() + LOOK_SECONDS)
    hits = [h for h in hits if h.is_file() and _fits(h, "" if kind == "file" else kind)]
    return max(hits, key=files._modified) if hits else None


def _when(path: Path, now: dt.datetime | None = None) -> str:
    at, now = dt.datetime.fromtimestamp(path.stat().st_mtime), now or dt.datetime.now()
    if at.date() == now.date():
        return f"from {at.strftime('%I:%M %p').lstrip('0')} today"
    if at.date() == now.date() - dt.timedelta(days=1):
        return "from yesterday"
    return f"from {at.day} {at:%B}" + (f" {at.year}" if at.year != now.year else "")


def describe(path: Path | str, language: str = "en-IN") -> str:
    """"the video from 30 June", "the PDF My resume"."""
    path = Path(path)
    i = {"te": 1, "hi": 2}.get((language or "en")[:2], 0)
    what = KINDS[kind_of(path)][1][i]
    if not _MADE_UP.match(path.name):
        return f"{what} {path.stem}"
    if i:
        return f"{what} ({dt.datetime.fromtimestamp(path.stat().st_mtime):%d-%m, %H:%M})"
    return f"{what} {_when(path)}"


def why_not(path: Path) -> str:
    if why := files.protected(path):
        return why
    size = path.stat().st_size
    return "That file is empty." if not size else "That file is over 2 GB; WhatsApp won't take it." if size > MAX_BYTES else ""


# ---- sending ---------------------------------------------------------------------------------------------

ATTACH_LOOKS, ATTACH_EVERY = 8, 0.8  # looks at WhatsApp for the attached file, and seconds between them


def _chat_words(words: list[dict], box: tuple[int, int, int, int]) -> set[str]:
    left, _, right, _ = box
    return {w["text"].lower() for w in words if w["x"] >= left + 0.3 * (right - left) and len(w["text"]) > 2}


def attached(words: list[dict], before: set[str], box: tuple[int, int, int, int], name: str) -> bool:
    """Does WhatsApp show the file, ready to send? It asks for a caption, or names the file, or (a picture) the chat
    that was there is covered."""
    now = _chat_words(words, box)
    if any("caption" in w for w in now):
        return True
    stem = {t.lower() for t in re.findall(r"[A-Za-z0-9_.-]{4,}", name)}
    if {w for w in now if any(w == s or (len(s) > 6 and w.startswith(s[:7])) for s in stem)} - before:
        return True
    return len(before) >= 4 and len(now & before) < 0.4 * len(before)


async def _look() -> tuple[list[dict], tuple[int, int, int, int]] | None:
    from app.tools import screen

    words = await whatsapp._whatsapp_words("")
    if isinstance(words, dict):
        return None
    try:
        return words, await asyncio.to_thread(screen._window_box)
    except LookupError:
        return None


async def to_clipboard(path: Path) -> bool:
    """The file itself on Windows' clipboard, as Explorer's Copy does."""
    out = await powershell("Set-Clipboard -LiteralPath $env:ARG_PATH", path=str(path))
    return out.returncode == 0


async def send_whatsapp_file(file: str, name: str = "", phone: str = "", caption: str = "") -> dict:
    if not is_windows():
        return NOT_WINDOWS
    path = await asyncio.to_thread(pick, file)
    if path is None:
        return {"error": f"I couldn't find {file!r}."}
    if why := why_not(path):
        return {"error": why}
    if phone:
        if problem := await whatsapp._open_chat(phone, ""):
            return problem
        if not await whatsapp._wait_until_in_front():
            return {"error": "WhatsApp didn't come to the front, so I sent nothing."}
        to = whatsapp.name_of(phone) or name or phone
    elif name:
        out = await whatsapp.whatsapp_chat(name, exact=True)
        if out.get("error"):
            return out
        to = out.get("opened_chat") or name
    else:
        return {"error": "To whom? Say the name as it is saved in WhatsApp."}
    if (seen := await _look()) is None:
        return {"error": whatsapp.AWAY}
    before = _chat_words(*seen)
    if not await to_clipboard(path):
        return {"error": "Windows didn't let me copy the file, so I sent nothing."}
    if not await whatsapp._in_front():  # checked right before every key
        return {"error": whatsapp.AWAY}
    from app.tools.keyboard import SHORTCUTS, _send, chord, key_events

    await asyncio.to_thread(_send, chord(SHORTCUTS["paste"]))
    for _ in range(ATTACH_LOOKS):
        await asyncio.sleep(ATTACH_EVERY)
        if (seen := await _look()) is None:
            return {"error": "Another window came up while the file was being attached, so I didn't send it."}
        if attached(seen[0], before, seen[1], path.name):
            break
    else:
        low = sorted(seen[0], key=lambda w: -w["y"])[:10]
        log.warning("the file didn't show up in WhatsApp; lowest words: %s",
                    " ".join(w["text"] for w in reversed(low))[:160])
        return {"error": f"I pasted {describe(path)}, but I can't see it attached in WhatsApp, so I didn't press Send. "
                         "If you see it there, say press Enter."}
    if caption.strip():
        await asyncio.to_thread(_send, key_events(caption.strip()))
        await asyncio.sleep(0.3)
    if not await whatsapp._in_front():
        return {"error": "WhatsApp went out of the front before I pressed Send, so the file isn't sent."}
    await asyncio.to_thread(whatsapp._press_enter)
    done = {"sent_file": path.name, "said": describe(path), "sent_whatsapp_to": to}
    for _ in range(ATTACH_LOOKS):
        await asyncio.sleep(ATTACH_EVERY)
        if (seen := await _look()) is None:
            break
        if not attached(seen[0], before, seen[1], ""):
            return done
    return {**done, "not_seen": whatsapp.NOT_SEEN["en-IN"]}


# ---- the last look before the question ---------------------------------------------------------------------

_BROWSER_SAID = re.compile(r"\b(?:chrome|edge|brave|firefox|browser|whats\s?app web|web)\b|క్రోమ్|బ్రౌజర్|బ్రేవ్|"
                           r"ब्राउज़र|ब्राउज़र|क्रोम|ब्रेव", re.I)


def browser_named(said: str) -> bool:
    return bool(_BROWSER_SAID.search(said or ""))


def prepare(call: ToolCall, tools: dict) -> ToolCall | str:
    """The call as it should be asked about, or why it can't be (said to the owner instead of the question)."""
    from app.agents.base import SAID

    name, args = call.name, dict(call.args or {})
    if name not in ("send_whatsapp", "send_whatsapp_to", "send_whatsapp_file"):
        return call
    if args.get("browser") and SAID.get() and not browser_named(SAID.get()):
        args.pop("browser")  # 19 Dec: the AI chose a browser by itself: "WhatsApp Web isn't logged in"
    if name != "send_whatsapp_file" and _PATH.match(str(args.get("text", ""))) and "send_whatsapp_file" in tools:
        name = "send_whatsapp_file"
        args = {"file": args["text"], **{k: args[k] for k in ("name", "phone") if args.get(k)}}
    if name == "send_whatsapp_file":
        path = pick(str(args.get("file", "")))
        if path is None:
            return f"I couldn't find {str(args.get('file') or 'that file')[:60]}. Which file should I send?"
        if why := why_not(path):
            return why
        if not (args.get("name") or args.get("phone")):
            return f"Who should I send {describe(path)} to?"
        args["file"] = str(path)
    return ToolCall(id=call.id, name=name, args=args)


def question(call: ToolCall, asked: str) -> str:
    """The question as it's said: the file by what it is, and a saved number by its name."""
    args = call.args or {}
    who = args.get("name") or whatsapp.name_of(args.get("phone", "")) or args.get("phone", "")
    if call.name == "send_whatsapp_file":
        return f"Send {describe(args['file'])} to {who} on WhatsApp?"
    if call.name == "send_whatsapp" and who != args.get("phone"):
        return whatsapp.WHATSAPP_CONFIRM.format(name=who, text=args.get("text", ""))
    return asked


def get_tools() -> list[Tool]:
    return [Tool(
        "send_whatsapp_file",
        "Send a file to a WhatsApp chat: a screenshot, photo, video, PDF, any document ('send this screenshot to "
        "Daddy', 'send the last video', 'share my resume with Ravi', 'paste that photo in this chat'). Never send a "
        "file's path as a message. file = a path, or the owner's words ('the last video', 'this screenshot'). "
        "With a saved phone number pass phone, else name.",
        params(["file"], file={"type": "string", "description": "a path, or the owner's words for the file"},
               name={"type": "string", "description": "the chat's name, every word as said"},
               phone={"type": "string", "description": "number with country code, if known"},
               caption={"type": "string", "description": "only if the owner said one"}),
        send_whatsapp_file, confirm="Send {file} to {name}{phone} on WhatsApp?", timeout=90)]


# ---- understood without an AI --------------------------------------------------------------------------------

_DET = (r"(?:(?:the|this|that|my|a|an|last|latest|recent|newest|most|just|ఈ|ఆ|నా|చివరి|లాస్ట్|లేటెస్ట్|यह|ये|वो|वह|मेरा|मेरी|"
        r"आखिरी|लास्ट|पिछला|पिछली)\s+)*")
_WHO = r"(?P<who>[^\s,.!?]+(?:\s+[^\s,.!?]+){0,2}?)"
_HERE = (r"(?:\s+(?:in|on|into|to|here\s+in)\s+(?:the\s+|this\s+|that\s+|my\s+|his\s+|her\s+)?"
         r"(?:whats\s?app(?:\s+chat)?|chat)|\s+here)")
_SO_FAR = (r"(?:\s+(?:that\s+)?(?:you|i|we)(?:'ve|\s+have)?\s+(?:just\s+|recently\s+)?"
           r"(?:took|taken|copied|saved|opened|downloaded|recorded|made))")
_GIVE = r"(?:send|share|forward|attach|paste)"
_LEADS = r"(?:(?:i\s+(?:want|need)(?:\s+you)?\s+to|you|and|then|so|now|just|also|directly)\s+)*"
_TE_GIVE = (r"(?:పంపు|పంపండి|పంపించు|పంపించండి|పంపేయ్|సెండ్\s*(?:చేయి|చేయండి|చెయ్యి|చెయ్|చెయ్యండి)|"
            r"షేర్\s*(?:చేయి|చేయండి|చెయ్యి|చెయ్)|పెట్టు|పెట్టండి)")
_HI_GIVE = r"(?:भेजो|भेज\s+दो|भेजिए|(?:सेंड|शेयर)\s*(?:करो|कर\s+दो|कीजिए))"
_ASKS = [re.compile(rf"^(?:{p})$", re.I) for p in (
    rf"{_LEADS}{_GIVE}\s+(?:me\s+)?(?P<file>{_DET}{KIND}){_SO_FAR}?{_HERE}?(?:\s+(?:to|with)\s+{_WHO}(?:'s\s+chat)?)?{_HERE}?",
    rf"{_LEADS}{_GIVE}\s+{_WHO}\s+(?P<file>(?:the|this|that|my|a|last|latest)\s+{_DET}{KIND}){_HERE}?",
    rf"{_LEADS}{_GIVE}\s+(?P<file>(?:the\s+|my\s+)?[\w.-]+(?:\s+[\w.-]+){{0,3}}?\s+{KIND})\s+(?:to|with)\s+{_WHO}{_HERE}?",
    rf"{_LEADS}copy\s+(?P<file>{_DET}{KIND}){_SO_FAR}?\s+(?:and|then)\s+(?:then\s+)?{_GIVE}"
    rf"(?:\s+(?:it|that|this|{_DET}{KIND}))?{_HERE}?(?:\s+to\s+{_WHO})?{_HERE}?",
    rf"(?:{_WHO}\s?(?:కి|కు)\s+)?(?P<file>{_DET}{KIND}(?:ని|ను)?)\s+{_TE_GIVE}",
    rf"(?P<file>{_DET}{KIND}(?:ని|ను)?)\s+{_WHO}\s?(?:కి|కు)\s+{_TE_GIVE}",
    rf"(?:{_WHO}\s+को\s+)?(?P<file>{_DET}{KIND})\s+{_HI_GIVE}", rf"(?P<file>{_DET}{KIND})\s+{_WHO}\s+को\s+{_HI_GIVE}")]
_ELSEWHERE = re.compile(r"\b(?:e-?mail|gmail|telegram|instagram|my\s+(?:phone|mobile)|folder|desktop|documents|downloads|"
                        r"drive|notepad|word)\b|ఫోల్డర్|మెయిల్|నా ఫోన్|फोल्डर|ईमेल|मेरे फोन", re.I)
_ANY_ONE = re.compile(rf"^(?:a|an|ఒక|एक)\s+{KIND}$", re.I)
_NOBODY = re.compile(r"^(?:me|it|him|her|them|this|that|the|chat|here|whats\s?app|this chat|the chat|same chat|same person)$", re.I)


def parse(text: str) -> tuple[str, str] | None:
    """(the file as said, '' if it must be asked; to whom, '' for the open chat), or None if no file is to be sent."""
    from app.desktop.workplace import tidy

    sentences = re.split(r"(?<=[.!?।])\s+", (text or "").strip())
    for part in dict.fromkeys((text or "", sentences[-1], *sentences)):
        t = tidy(part)
        if not t or _ELSEWHERE.search(t):
            continue
        for pattern in _ASKS:
            if m := pattern.match(t):
                who = (m.groupdict().get("who") or "").strip()
                who = re.sub(r"^(?:my|the)\s+|(?:'s|’s)$|\s+(?:chat|on whats\s?app|in whats\s?app)$", "", who, flags=re.I)
                said = re.sub(r"(?:ని|ను)$", "", m["file"].strip())
                return "" if _ANY_ONE.match(said) else said, "" if _NOBODY.match(who) else who
    return None
