"""Screen tools (Jai Surya): screenshots, and reading the text on screen.

read_screen uses Windows' built-in OCR (Windows.Media.Ocr, offline, no key), so the agent can
answer "what's on my screen?" or "read this error" from the text.

click_on_screen finds words on the screen with the same OCR and clicks them ("click Add a comment",
"click the Name box"), in any app or browser. Buttons that send or post (Send, Post, Comment, Pay...)
are only pressed by send_now, which asks the owner first.
"""

from __future__ import annotations

import asyncio
import logging
import os
import re
import tempfile
from datetime import datetime
from pathlib import Path

from app.agents.base import Tool, params
from app.tools._shell import NOT_WINDOWS, WINRT_AWAIT, home, is_windows, known_folder, powershell

log = logging.getLogger(__name__)

MAX_TEXT = 4000
NO_OCR_LANGUAGE = ("Windows has no text-recognition (OCR) language installed. Add one in Settings > "
                   "Time & language > Language & region > English > Language options > Optical "
                   "character recognition.")
NO_SCREEN = "I couldn't capture the screen. Is the laptop locked, or on the sign-in screen?"

OCR = WINRT_AWAIT + r"""
[Windows.Storage.StorageFile,Windows.Storage,ContentType=WindowsRuntime] | Out-Null
[Windows.Media.Ocr.OcrEngine,Windows.Foundation,ContentType=WindowsRuntime] | Out-Null
[Windows.Graphics.Imaging.BitmapDecoder,Windows.Graphics,ContentType=WindowsRuntime] | Out-Null
$file = Await ([Windows.Storage.StorageFile]::GetFileFromPathAsync($env:ARG_PATH)) ([Windows.Storage.StorageFile])
$stream = Await ($file.OpenAsync([Windows.Storage.FileAccessMode]::Read)) `
  ([Windows.Storage.Streams.IRandomAccessStream])
$decoder = Await ([Windows.Graphics.Imaging.BitmapDecoder]::CreateAsync($stream)) `
  ([Windows.Graphics.Imaging.BitmapDecoder])
$bitmap = Await ($decoder.GetSoftwareBitmapAsync()) ([Windows.Graphics.Imaging.SoftwareBitmap])
$engine = [Windows.Media.Ocr.OcrEngine]::TryCreateFromUserProfileLanguages()
if (-not $engine) { $stream.Dispose(); 'NO_OCR_LANGUAGE'; exit }
$result = Await ($engine.RecognizeAsync($bitmap)) ([Windows.Media.Ocr.OcrResult])
$stream.Dispose()
$result.Lines | ForEach-Object { $_.Text }
"""
# The same OCR, word by word with where each word is: "line<TAB>x<TAB>y<TAB>width<TAB>height<TAB>text".
OCR_WORDS = OCR.replace("$result.Lines | ForEach-Object { $_.Text }", r"""$i = 0
foreach ($line in $result.Lines) {
  foreach ($w in $line.Words) { $r = $w.BoundingRect
    "$i`t$([int]$r.X)`t$([int]$r.Y)`t$([int]$r.Width)`t$([int]$r.Height)`t$($w.Text)" }
  $i++ }""")
# Clicking one of these sends, posts, pays or deletes something: only send_now does it, after a yes.
SEND_BUTTONS = {"send", "post", "comment", "reply", "submit", "publish", "tweet", "share", "upload", "pay",
                "pay now", "buy", "buy now", "place order", "order", "delete", "confirm", "send message"}
_TOKEN = re.compile(r"[^\W_]+")


def screenshot_folder() -> Path:
    return (known_folder("pictures") or home()) / "Screenshots"


def _grab(path: Path, all_screens: bool = True) -> None:
    from PIL import ImageGrab  # Pillow, from requirements-desktop.txt

    path.parent.mkdir(parents=True, exist_ok=True)
    ImageGrab.grab(all_screens=all_screens).save(path)


SHOT_KINDS = {"screen": "screen", "whole": "screen", "full": "screen", "everything": "screen",
              "window": "window", "app": "window", "this window": "window", "this app": "window",
              "area": "area", "part": "area", "region": "area", "snip": "area", "selection": "area"}
VK_LWIN = 0x5B
COPY_IMAGE = (
    "Add-Type -AssemblyName System.Windows.Forms, System.Drawing;"
    "$img = [System.Drawing.Image]::FromFile($env:ARG_PATH);"
    "[System.Windows.Forms.Clipboard]::SetImage($img); $img.Dispose()"
)
NO_WINDOW = "There's no app window in front to capture."


def _window_box() -> tuple[int, int, int, int]:
    """The window in front, in screen pixels (what the screenshot uses, whatever the scaling)."""
    import ctypes
    from ctypes import wintypes

    user32 = ctypes.windll.user32
    user32.SetThreadDpiAwarenessContext.restype = ctypes.c_void_p
    user32.SetThreadDpiAwarenessContext.argtypes = [ctypes.c_void_p]
    before = user32.SetThreadDpiAwarenessContext(ctypes.c_void_p(-4))  # per-monitor aware v2
    try:
        hwnd = user32.GetForegroundWindow()
        if not hwnd or user32.IsIconic(hwnd):
            raise LookupError(NO_WINDOW)
        rect = wintypes.RECT()
        # the visible frame, without the invisible resize border GetWindowRect includes
        if ctypes.windll.dwmapi.DwmGetWindowAttribute(hwnd, 9, ctypes.byref(rect), ctypes.sizeof(rect)) != 0:
            user32.GetWindowRect(hwnd, ctypes.byref(rect))
    finally:
        if before:
            user32.SetThreadDpiAwarenessContext(ctypes.c_void_p(before))
    if rect.right - rect.left < 10 or rect.bottom - rect.top < 10:
        raise LookupError(NO_WINDOW)
    return rect.left, rect.top, rect.right, rect.bottom


def _grab_window(path: Path) -> None:
    from PIL import ImageGrab

    box = _window_box()
    path.parent.mkdir(parents=True, exist_ok=True)
    ImageGrab.grab(bbox=box, all_screens=True).save(path)


async def _snip() -> dict:
    from app.tools.keyboard import _send, chord

    await asyncio.to_thread(_send, chord((VK_LWIN, 0x10, ord("S"))))  # Windows+Shift+S
    return {"snipping": True,
            "note": "Drag over the part to capture. Windows copies it (paste it anywhere) and saves it in "
                    "Pictures/Screenshots."}


async def take_screenshot(what: str = "screen", copy: bool = False) -> dict:
    kind = SHOT_KINDS.get((what or "screen").strip().lower())
    if kind is None:
        return {"error": f"I can take a screenshot of the screen, a window or an area, not {what!r}."}
    if kind != "screen" and not is_windows():
        return NOT_WINDOWS
    if kind == "area":
        return await _snip()
    path = screenshot_folder() / f"assistant-{datetime.now():%Y%m%d-%H%M%S}.png"
    try:
        await asyncio.to_thread(_grab_window if kind == "window" else _grab, path)
    except ImportError:
        return {"error": "Screenshots need Pillow: pip install -r requirements-desktop.txt"}
    except LookupError as exc:
        return {"error": str(exc)}
    except OSError:  # Pillow's "screen grab failed": locked, sign-in screen, or a secure desktop
        return {"error": NO_SCREEN}
    out = {"saved": path.name, "folder": str(path.parent), "path": str(path), "of": kind}
    from app.tools import files

    files._recent["last"] = path  # "send it to my phone", "open it" next
    if copy:
        done = await powershell(COPY_IMAGE, path=str(path))
        out["copied"] = done.returncode == 0
        if not out["copied"]:
            out["note"] = "Saved, but Windows didn't let me copy it."
    return out


async def ocr(path: Path) -> list[str]:
    out = await powershell(OCR, timeout=30, path=str(path))
    if out.returncode != 0:
        raise RuntimeError((out.stderr or "OCR failed").strip()[:200])
    lines = [line.strip() for line in out.stdout.splitlines() if line.strip()]
    if lines == ["NO_OCR_LANGUAGE"]:
        raise RuntimeError(NO_OCR_LANGUAGE)
    return lines


async def read_screen() -> dict:
    if not is_windows():
        return NOT_WINDOWS
    fd, name = tempfile.mkstemp(suffix=".png")
    os.close(fd)
    path = Path(name)
    try:
        try:
            await asyncio.to_thread(_grab, path, False)  # main screen: where the user is looking
        except ImportError:
            return {"error": "Reading the screen needs Pillow: pip install -r requirements-desktop.txt"}
        except OSError:
            return {"error": NO_SCREEN}
        try:
            lines = await ocr(path)
        except RuntimeError as exc:
            return {"error": str(exc)}
    finally:
        path.unlink(missing_ok=True)  # the screen may show private things: don't keep it
    text = "\n".join(line.strip() for line in lines if line.strip())
    if not text:
        return {"text": "", "note": "No readable text on the screen."}
    return {"text": text[:MAX_TEXT], "truncated": len(text) > MAX_TEXT}


# ---- the screen as a picture, for a question about it (app/agents/deep.py) ----------------------------------

LOOK_WIDTH, LOOK_QUALITY = 1600, 85  # pixels and JPEG quality: small text stays readable
_PRIVATE_PROGRAMS = frozenset("keepass.exe keepassxc.exe bitwarden.exe 1password.exe dashlane.exe lastpass.exe nordpass.exe "  # noqa: E501
                              "protonpass.exe credentialuibroker.exe".split())
_PRIVATE_TITLE = re.compile(
    r"pass ?words?|net ?banking|internet banking|online ?sbi|(?<!question )(?<!blood )(?<!river )(?<!test )\bbank(?:ing)?\b(?! (?:management|system|project|questions?))|\bupi\b|"  # noqa: E501
    r"phone ?pe|google pay|\bpaytm\b|pay ?pal|razor ?pay|checkout|payment|credit card|debit card|aadh?aar|digi ?locker|"
    r"\botp\b|two.factor|incognito|inprivate|private browsing", re.I)


def private_screen(program: str, title: str) -> str:
    """Why this window isn't shown to the AI, or ''."""
    if program.lower() in _PRIVATE_PROGRAMS or _PRIVATE_TITLE.search(title or ""):
        return "This window looks private, so I don't send a picture of it to Google's AI. I can still read its words aloud."  # noqa: E501
    return ""


_shown: dict = {"box": None, "hwnd": 0}  # the part of the screen in the last picture, and its window


async def click_at(across: float, down: float) -> bool:
    """Click this point of the last picture (0..1 from its left and top), if the same window is still there."""
    from app.tools import windows

    front = await asyncio.to_thread(windows._front)
    if _shown["box"] is None or front is None or front.hwnd != _shown["hwnd"]:
        return False
    if await asyncio.to_thread(_window_box) != _shown["box"]:
        return False  # moved or resized since
    left, top, right, bottom = _shown["box"]
    await asyncio.to_thread(_click, round(left + across * (right - left)), round(top + down * (bottom - top)))
    return True


async def picture(whole: bool = False) -> tuple[bytes, str] | dict:
    """(the window in front as a JPEG, its title), or {"error"}. Nothing is kept on the disk."""
    import io

    from app.agents.privacy import mask_text
    from app.tools import _shell, windows

    if not is_windows():
        return NOT_WINDOWS
    front = await asyncio.to_thread(windows._front)
    title = front.title if front else ""
    program = await asyncio.to_thread(_shell._window_exe, front.hwnd) if front else ""
    if why := private_screen(program, title):
        return {"error": why}
    fd, name = tempfile.mkstemp(suffix=".png")
    os.close(fd)
    path = Path(name)
    try:
        _shown.update(box=None, hwnd=0)
        if front and not whole:
            _shown.update(box=await asyncio.to_thread(_window_box), hwnd=front.hwnd)
        await asyncio.to_thread(*((_grab, path, False) if whole or not front else (_grab_window, path)))
        try:  # read on the laptop first: a card or Aadhaar number never goes out in a picture
            words = "\n".join(await ocr(path))
        except RuntimeError:
            words = ""
        if mask_text(words) != words:
            return {"error": "There's a card or Aadhaar number on the screen, so I don't send a picture of it."}

        def small() -> bytes:
            from PIL import Image

            with Image.open(path) as shot:
                shot = shot.convert("RGB")
                shot.thumbnail((LOOK_WIDTH, LOOK_WIDTH))
                out = io.BytesIO()
                shot.save(out, "JPEG", quality=LOOK_QUALITY)
                return out.getvalue()

        return await asyncio.to_thread(small), title
    except ImportError:
        return {"error": "Seeing the screen needs Pillow: pip install -r requirements-desktop.txt"}
    except LookupError as exc:
        return {"error": str(exc)}
    except OSError:
        return {"error": NO_SCREEN}
    finally:
        path.unlink(missing_ok=True)


# "Read the reviews / comments / messages": where that part starts in the text on screen.
SECTIONS = {
    "reviews": r"review|ratings|రివ్యూ|సమీక్ష|समीक्षा|रिव्यू|விமர்சன|ವಿಮರ್ಶೆ",
    "comments": r"comment|కామెంట్|టిప్పణి|टिप्पणी|कमेंट",
    "messages": r"message|chat|మెసేజ్|संदेश|मैसेज",
}
READ_PAGES_MAX = 5


async def _screen_lines() -> list[str] | dict:
    got = await read_screen()
    if "error" in got:
        return got
    return [line for line in got.get("text", "").splitlines() if line.strip()]


async def _browser_page_text() -> str | None:
    """The page's text when a browser is in front (UI Automation: every language, the whole page); else None."""
    from app.tools import uia
    from app.tools._shell import foreground_exe

    if foreground_exe().lower().removesuffix(".exe") not in ("chrome", "brave", "msedge", "firefox"):
        return None
    got = await uia.page_text()
    return got.get("text") or None if "error" not in got else None


async def read_aloud(what: str = "", pages: int = 1) -> dict:
    """The text to read out as it is, from the reviews / comments / messages if asked: a web page's own text when
    a browser is in front (any language, the whole page), else the screen's (OCR, English) over `pages` screens
    (scrolling down with Page Down, without repeating lines already read)."""
    if not is_windows():
        return NOT_WINDOWS
    import re

    from app.tools.keyboard import _send, chord

    pages = min(max(int(pages or 1), 1), READ_PAGES_MAX)
    seen: set[str] = set()
    lines: list[str] = []
    page_text = await _browser_page_text()
    if page_text is not None:  # a web page: its real text, in any language, the whole page (no scrolling)
        lines = [line.strip() for line in page_text.splitlines() if line.strip()]
        pages = 0
    for page in range(pages):
        got = await _screen_lines()
        if isinstance(got, dict):
            return got
        new = [line for line in got if line not in seen]
        seen.update(got)
        lines += new
        if page + 1 < pages:
            await asyncio.to_thread(_send, chord((0x22,)))  # Page Down
            await asyncio.sleep(0.8)
    key = (what or "").strip().lower()
    pattern = SECTIONS.get(key) or SECTIONS.get(key.rstrip("s") + "s") or (re.escape(key) if key else "")
    if pattern:
        start = next((i for i, line in enumerate(lines) if re.search(pattern, line, re.IGNORECASE)), None)
        if start is None:
            return {"text": "\n".join(lines)[:MAX_TEXT],
                    "note": f"I couldn't see {what} on the screen: open or scroll to them, then ask again."}
        lines = lines[start:]
    text = "\n".join(lines)
    return {"text": text[:MAX_TEXT], "truncated": len(text) > MAX_TEXT, "pages_read": pages or "the whole page",
            "say": "Read it out as written: who, the rating, their words, one by one. Don't summarise or add "
                   "anything unless the owner asked for a summary."}


def tokens(text: str) -> list[str]:
    """'Add a comment...' -> ['add', 'a', 'comment'] (any language's letters and digits)."""
    return _TOKEN.findall((text or "").lower())


def parse_words(stdout: str) -> list[dict]:
    words = []
    for row in stdout.splitlines():
        parts = row.split("\t", 5)
        if len(parts) != 6 or not parts[5].strip():
            continue
        try:
            line, x, y, w, h = (int(v) for v in parts[:5])
        except ValueError:
            continue
        words.append({"line": line, "x": x, "y": y, "w": w, "h": h, "text": parts[5].strip()})
    return words


def find_text(words: list[dict], target: str) -> list[dict]:
    """Places where the words of `target` appear in a row on one line: their centre, the line's text,
    and whether that line is exactly the target (a button or a box label on its own)."""
    want = tokens(target)
    if not want:
        return []
    lines: dict[int, list[dict]] = {}
    for word in words:
        lines.setdefault(word["line"], []).append(word)
    found = []
    for line in lines.values():
        flat = [(tok, i) for i, word in enumerate(line) for tok in tokens(word["text"])]
        toks = [tok for tok, _ in flat]
        for start in range(len(toks) - len(want) + 1):
            if toks[start:start + len(want)] != want:
                continue
            hit = line[flat[start][1]:flat[start + len(want) - 1][1] + 1]
            left, top = min(w["x"] for w in hit), min(w["y"] for w in hit)
            right, bottom = max(w["x"] + w["w"] for w in hit), max(w["y"] + w["h"] for w in hit)
            found.append({"x": (left + right) // 2, "y": (top + bottom) // 2,
                          "line": " ".join(w["text"] for w in line)[:80],
                          "words_on_line": len(toks), "whole_line": toks == want})
    return found


def best_match(found: list[dict], number: int = 0) -> dict | str:
    """The match to click, or why it's unclear. number counts from 1, top of the screen first.
    Without a number: the only match, or the only one that is a line on its own (a button)."""
    found = sorted(found, key=lambda m: (m["y"], m["x"]))
    if number:
        return found[number - 1] if 0 < number <= len(found) else f"I only see it {len(found)} times."
    if len(found) == 1:
        return found[0]
    alone = [m for m in found if m["whole_line"]]
    if len(alone) == 1:
        return alone[0]
    return "several"


async def _words() -> list[dict] | dict:
    fd, name = tempfile.mkstemp(suffix=".png")
    os.close(fd)
    path = Path(name)
    try:
        try:
            await asyncio.to_thread(_grab, path, False)
        except ImportError:
            return {"error": "Clicking on screen needs Pillow: pip install -r requirements-desktop.txt"}
        except OSError:
            return {"error": NO_SCREEN}
        out = await powershell(OCR_WORDS, timeout=30, path=str(path))
    finally:
        path.unlink(missing_ok=True)
    if out.returncode != 0:
        return {"error": (out.stderr or "Reading the screen failed").strip()[:200]}
    if out.stdout.strip() == "NO_OCR_LANGUAGE":
        return {"error": NO_OCR_LANGUAGE}
    return parse_words(out.stdout)


def _move(x: int, y: int) -> None:
    """Put the mouse at screen pixels (the screenshot's pixels, whatever the display scaling is)."""
    import ctypes

    user32 = ctypes.windll.user32
    user32.SetThreadDpiAwarenessContext.restype = ctypes.c_void_p
    user32.SetThreadDpiAwarenessContext.argtypes = [ctypes.c_void_p]
    before = user32.SetThreadDpiAwarenessContext(ctypes.c_void_p(-4))  # per-monitor aware v2
    try:
        if not user32.SetCursorPos(int(x), int(y)):
            raise OSError("Windows didn't let me move the mouse")
    finally:
        if before:
            user32.SetThreadDpiAwarenessContext(ctypes.c_void_p(before))


def _click(x: int, y: int) -> None:
    """Left-click at screen pixels."""
    import ctypes

    _move(x, y)
    ctypes.windll.user32.mouse_event(0x0002, 0, 0, 0, 0)  # left down
    ctypes.windll.user32.mouse_event(0x0004, 0, 0, 0, 0)  # left up


def _right_click(x: int, y: int) -> None:
    """Right-click at screen pixels (a message's own menu in WhatsApp)."""
    import ctypes

    _move(x, y)
    ctypes.windll.user32.mouse_event(0x0008, 0, 0, 0, 0)  # right down
    ctypes.windll.user32.mouse_event(0x0010, 0, 0, 0, 0)  # right up


def _window() -> str:
    from app.tools.keyboard import _window as window

    return window()


async def _click_text(text: str, number: int, prefer_button: bool = False) -> dict:
    # Both at once: the control Windows names (pressed through UI Automation, no mouse, right even if the window
    # moves) is used when there is exactly one; else the words read from the screen, as before.
    reading = asyncio.ensure_future(_words())
    try:
        named = await _named_one(text, prefer_button)
    except Exception:
        log.debug("looking up the named controls failed", exc_info=True)
        named = None
    if named is not None and (pressed := await _click_named(text, prefer_button, named)):
        reading.cancel()
        await asyncio.gather(reading, return_exceptions=True)
        return pressed
    words = await reading
    if isinstance(words, dict):
        return words
    found = find_text(words, text)
    if not found:
        return {"error": f"I can't see {text!r} on the screen.",
                "hint": "It may be further down (browser_control scroll_down) or worded differently: "
                        "read_screen shows what's there."}
    match = best_match(found, number)
    if match == "several" and prefer_button:  # a Post button: the shortest line, lowest on the screen
        match = min(found, key=lambda m: (m["words_on_line"], -m["y"]))
    if isinstance(match, str):
        if match != "several":
            return {"error": match}
        lines = [m["line"] for m in sorted(found, key=lambda m: (m["y"], m["x"]))][:5]
        return {"error": f"I see {text!r} {len(found)} times. Which one? (number, from the top)",
                "places": lines}
    try:
        await asyncio.to_thread(_click, match["x"], match["y"])
    except OSError as exc:
        return {"error": str(exc)}
    await asyncio.sleep(0.4)  # let the click land (a box opens, a page changes)
    out = {"clicked": text, "on_line": match["line"]}
    if title := _window():
        out["window"] = title
    return out


def named_matches(elements: list, text: str) -> list:
    """Controls whose screen-reader name is these words (an icon button called 'Search' or 'Like')."""
    want = tokens(text)
    if not want:
        return []
    exact = [e for e in elements if tokens(e.name) == want]
    return exact or [e for e in elements if tokens(e.name)[:len(want)] == want and e.type != "Text"]


def _sends(name: str) -> bool:
    words = tokens(name)
    return any(" ".join(words[:n]) in SEND_BUTTONS for n in range(1, min(len(words), 3) + 1))


async def _named_one(text: str, may_send: bool = False):
    """(window title, the one on-screen control with this screen-reader name), or None (none, or several)."""
    from app.tools import uia

    got = await uia.window_elements()
    if isinstance(got, dict):
        return None
    title, elements = got
    found = [e for e in named_matches(elements, text) if e.on_screen and e.type != "Document"
             and (may_send or not _sends(e.name))]
    return (title, found[0]) if len(found) == 1 else None  # several: the OCR answer (which asks which) is clearer


async def _click_named(text: str, may_send: bool = False, named=None) -> dict | None:
    """Press an on-screen control by its screen-reader name. Only send_now (asked first) may press one
    that sends or posts."""
    from app.tools import uia

    named = named or await _named_one(text, may_send)
    if named is None:
        return None
    title, element = named
    found = [element]
    result = await uia.press(found[0])
    if result.did == "gone":
        return None
    out = {"clicked": text, "button": found[0].name[:80]}
    if title:
        out["window"] = title[:80]
    return out


async def click_on_screen(text: str, number: int = 0) -> dict:
    if not is_windows():
        return NOT_WINDOWS
    if " ".join(tokens(text)) in SEND_BUTTONS:
        return {"error": f"{text!r} sends or posts something: use send_now, which asks the owner first."}
    return await _click_text(text, int(number or 0))


async def send_now(button: str) -> dict:
    """Send or post what was typed: press Enter, or click the named button (Post, Comment, Send...)."""
    if not is_windows():
        return NOT_WINDOWS
    if " ".join(tokens(button)) in {"", "enter", "press enter", "return"}:
        from app.tools.keyboard import VK_RETURN, _send, chord, forget_typed

        await asyncio.to_thread(_send, chord((VK_RETURN,)))
        forget_typed()
        out = {"pressed": "Enter"}
        if title := _window():
            out["window"] = title
        return out
    return await _click_text(button, 0, prefer_button=True)


def get_tools() -> list[Tool]:
    return [
        Tool("read_screen",
             "Read the text currently on the main screen (OCR), to answer 'what's on my screen?', "
             "'read this error', or to help with what the owner is looking at.",
             params(), read_screen, timeout=40),
        Tool("read_aloud",
             "Read out what's on screen as it is: reviews or ratings (Amazon, Flipkart, Zomato, Swiggy, BookMyShow, "
             "Google Maps, the Play Store...), comments (YouTube, Instagram), messages (WhatsApp, Telegram) or the "
             "page. what = reviews / comments / messages to start there; pages = how many screens to read, "
             "scrolling down (1-5; 'read more' = call again with more pages).",
             params(what={"type": "string", "description": "reviews, comments, messages, or empty for all"},
                    pages={"type": "integer", "description": "screens to read, default 1"}),
             read_aloud, timeout=90),
        Tool("take_screenshot",
             "Take a NEW screenshot (not to open one: 'open the screenshot' is open_file) and save it in "
             "Pictures/Screenshots: of the whole screen, just the window in "
             "front ('screenshot of this window'), or an area the owner drags over ('snip', 'screenshot of a "
             "part'). copy=true also puts the picture on the clipboard, to paste in a chat or email.",
             params(what={"type": "string", "enum": ["screen", "window", "area"]},
                    copy={"type": "boolean", "description": "also copy the picture, to paste it"}),
             take_screenshot),
        Tool("click_on_screen",
             "Click words you can see on the screen, in any app or web page: a box ('Add a comment', "
             "'Search', 'First name'), a link or a button. Not for buttons that send or post (use send_now). "
             "If the words appear several times, it asks which one: pass number (1 = top of the screen).",
             params(["text"], text={"type": "string", "description": "the words as shown on screen"},
                    number={"type": "integer", "description": "which match, counted from the top"}),
             click_on_screen, timeout=40),
        Tool("send_now",
             "Send or post what was just typed: click its button ('Comment', 'Post', 'Send', 'Reply') or press "
             "'Enter'. The owner is asked first.",
             params(["button"], button={"type": "string",
                                         "description": "the button's words as on screen, or 'Enter'"}),
             send_now, confirm="Press {button} now to send or post it?", timeout=40),
    ]
