"""Offline fallback for basic commands (Jai Surya), and the fast path for the plainest ones.

Fast path: a few commands are so plain that asking the AI only adds 2-20 s (volume, brightness,
mute, pause / next song, scrolling, "go back" / "reload" / tabs in the browser, the time). They run
at once, online or not, without an AI call (FAST below). Everything else goes to the AI first.

Wraps the real brain in the laptop app. When the AI service can't be reached (no internet,
Gemini down, or out of quota) simple commands still work, matched by patterns and run
straight on the laptop tools: open/switch apps, open websites (also in a named browser),
volume, brightness (numbers or words), mute, lock, screenshot, Wi-Fi/Bluetooth on, the time,
quick reminders, notes and to-dos.

Risky commands (close, shut down, send) are never run offline: they need the AI's
confirmation flow. Speaking offline also needs offline speech-to-text, which we don't have
yet, so with no internet at all this works in text mode (python -m app.desktop --mode text).
"""

from __future__ import annotations

import asyncio
import contextvars
import logging
import re
import socket
import time
from collections.abc import Awaitable, Callable
from datetime import datetime
from pathlib import Path
from typing import AsyncIterator

from app.agents import recent
from app.contracts import BrainOutput, CallContext, CallResult, Turn
from app.desktop import laptop_words, whatsapp_local, workplace
from app.tools import apps, files, notes, reminders, screen, social, system
from app.tools._shell import known_folder

log = logging.getLogger(__name__)

AI_HOST = ("generativelanguage.googleapis.com", 443)
OFFLINE_HELP = ("I'm offline right now, so I can only do simple things: open an app or a website, change "
                "the volume or brightness, pause or skip a song, like or subscribe, show the comments, lock the "
                "laptop, take a screenshot, set a quick reminder, or add a note or to-do.")
OFFLINE_HELP_IN = {
    "te-IN": "ఇంటర్నెట్ లేదు. ఇప్పుడు యాప్స్ ఓపెన్ చేయడం, వాల్యూమ్, అలారం, రిమైండర్ లాంటి చిన్న పనులు మాత్రమే చేయగలను.",
    "hi-IN": "इंटरनेट नहीं है। अभी मैं ऐप खोलना, वॉल्यूम, अलार्म और रिमाइंडर जैसे छोटे काम ही कर सकता हूँ।",
}

Handler = Callable[[re.Match], Awaitable[str]]


def _done(result: dict, ok: str) -> str:
    return result["error"] if "error" in result else ok


async def _open(m: re.Match) -> str:
    from app.tools import browser

    name = re.sub(r" (?:in|on) (?:my|this|the) (?:laptop|computer|pc)$", "", m["name"], flags=re.I)
    if browser.known_site(name):  # "open YouTube": the website, not an app called YouTube
        return _done(await browser.open_website(name), f"Opening {name}.")
    if known_folder(name):
        return _done(await files.open_file(name), f"Opening {name}.")
    return _done(await apps.open_app(name), f"Opening {name}.")


async def _whatsapp(m: re.Match) -> str:
    """'open WhatsApp', also as it gets misheard ('open what's up', 'open water': 18 Dec, it became WhatsApp Web,
    or a question): the app, at once, no AI."""
    return _done(await apps.open_app("WhatsApp"), "Opening WhatsApp.")


async def _switch(m: re.Match) -> str | None:
    name = m["name"] or m["name2"]
    out = await apps.switch_to_app(name)
    if out == apps.WHICH_APP:  # spoken straight to the owner offline, so ask them
        return "Which app? Say its name."
    if "error" in out and m["soft"]:  # 'show me the reviews', 'go to settings': maybe not an app at all
        return None
    return _done(out, f"Switched to {apps._last_app['name'] or name}.")  # "switch to it": say which


_NUMBER_WORDS = {"zero": 0, "one": 1, "two": 2, "three": 3, "four": 4, "five": 5, "six": 6, "seven": 7, "eight": 8,
                 "nine": 9, "ten": 10, "twenty": 20, "thirty": 30, "forty": 40, "fifty": 50, "sixty": 60,
                 "seventy": 70, "eighty": 80, "ninety": 90, "hundred": 100, "one hundred": 100,
                 "full": 100, "max": 100, "maximum": 100}
_LEVEL = r"(?P<n>\d{1,3}|" + "|".join(sorted(_NUMBER_WORDS, key=len, reverse=True)) + ")"


def _level(m: re.Match) -> int:
    n = m["n"].lower()
    return _NUMBER_WORDS[n] if n in _NUMBER_WORDS else int(n)


async def _media(m: re.Match) -> str:
    from app.tools import browser

    said = m.group(0).lower()
    if "next" in said or "skip" in said:
        action, ok = "next_track", "Next one."
    elif "previous" in said or "last" in said or "back" in said:
        if "video" in said and await asyncio.to_thread(browser._foreground_browser):
            # YouTube without a playlist: the previous video is the page before (the media key only restarts it)
            return _done(await browser.browser_control("go_back"), "Previous one.")
        action, ok = "previous_track", "Previous one."
    else:
        from app.desktop import media_pause

        # a real pause / play, not the toggle key (the video may already be paused for listening)
        wants_pause = bool(re.search(r"\b(?:pause|stop)\b", said))
        done = await asyncio.to_thread(media_pause.pause_now if wants_pause else media_pause.play_now)
        if done:
            return "Done."
        action, ok = "play_pause", "Done."
    return _done(await browser.browser_control(action), ok)


_SECONDS_WORDS = {"five": 5, "ten": 10, "fifteen": 15, "twenty": 20, "thirty": 30, "forty": 40, "fifty": 50,
                  "sixty": 60, "a few": 10}


async def _seek(m: re.Match) -> str:
    from app.tools import browser

    said = (m["n"] or m["n2"] or "").lower()
    seconds = int(said) if said.isdigit() else _SECONDS_WORDS.get(said, 10)
    if "minute" in (m.group(0) or "").lower():
        seconds *= 60
    back = bool(re.search(r"rewind|back", m.group(0), re.I))
    r = await browser.video_control("rewind" if back else "forward", seconds)
    return _done(r, f"{'Back' if back else 'Forward'} {r.get('seconds', seconds)} seconds.")


async def _replay(m: re.Match) -> str:
    from app.tools import browser

    return _done(await browser.video_control("restart"), "From the start.")


async def _open_log(m: re.Match) -> str:
    """'Open the Jarvis log': it lives in %LOCALAPPDATA%/ai-agent, where a file search doesn't look."""
    from app.desktop.background import _open_file, log_path

    path = log_path()
    if not path.exists():
        return "There's no log yet."
    await asyncio.to_thread(_open_file, path)
    return "Opening the Jarvis log."


async def _shortcut(m: re.Match) -> str:
    from app.tools import keyboard

    name = m["key"].lower().replace(" ", "_")
    return _done(await keyboard.press_shortcut(name), "Done.")


_SHORTS = r"(?:shorts?|shots?)"  # ("shots": how it is heard)


async def _play_short(m: re.Match) -> str:
    """'play the first short', 'play the short first video'."""
    from app.tools import browser

    said = (m["nth"] or m["nth2"] or "1").lower()
    out = await browser.play_shown_video(_ORDINALS.get(said) or int(said), shorts=True)
    return out["error"] if "error" in out else f"Playing {out['playing']}."


_ORDINALS = {"first": 1, "1st": 1, "second": 2, "2nd": 2, "third": 3, "3rd": 3, "fourth": 4, "4th": 4,
             "fifth": 5, "5th": 5, "sixth": 6, "6th": 6}


async def _play_nth(m: re.Match) -> str:
    """'play the first video' / 'ప్లేది ఫస్ట్ వీడియో': the video shown on the page (18 Dec: 'OK sir' and nothing)."""
    from app.tools import browser

    said = (m["nth"] or m["nth2"] or "1").lower()
    out = await browser.play_shown_video(_ORDINALS.get(said) or int(said))
    return out["error"] if "error" in out else f"Playing {out['playing']}."


async def _video_mute(m: re.Match) -> str:
    """'unmute the video': the video's own sound, never the laptop's (18 Dec: it muted the laptop)."""
    from app.tools import browser

    mute = not (m["un"] or m["un2"])
    out = await browser.video_control("mute" if mute else "unmute")
    return _done(out, "Muted the video." if mute else "Unmuted the video.")


async def _screenshots(m: re.Match) -> str:
    """'open the screenshot folder' / 'open my last screenshot': always the right one (18 Dec: the AI opened a
    screenshot for the folder, and took a new screenshot for 'open the screenshot')."""
    from app.tools import files

    folder = bool(m["folder"] or m["f2"] or re.search(r"folder|directory", m.group(0), re.I))
    out = await files.open_file("screenshot folder" if folder else "the screenshot")
    if "error" in out:
        return out["error"] if folder else "There are no screenshots yet."
    return "Opening the Screenshots folder." if folder else f"Opening {out['opened']}."


async def _count_files(m: re.Match) -> str:
    """'how many files are in this folder': the folder just opened, or the one open in File Explorer."""
    from app.tools import files

    where = (m["where"] or "this").strip().lower()
    if where in {"this", "that", "the", "it"}:
        where = "this folder"
    elif "screen" in where:  # 'the screen folder': 'screenshot' half heard
        where = "screenshot folder"
    else:
        where = re.sub(r"^(?:the|my) ", "", where)
    out = await files.list_folder(where)
    if "error" in out:
        return "Which folder? Open it, or say its name."
    name = Path(out["folder"]).name or out["folder"]
    return (f"{name} has {out['files']} file{'s' * (out['files'] != 1)}"
            + (f" and {out['folders']} folder{'s' * (out['folders'] != 1)}." if out["folders"] else "."))


async def _submit(m: re.Match) -> str:
    """'press Enter', 'click Post', 'post the comment': the owner says it, so it's pressed now (send_now asks
    first only when the AI decides to send by itself). 18 Dec: 'ఎంటర్ ప్రెస్ చేయండి' went to the WhatsApp agent."""
    from app.tools import screen
    from app.tools._shell import session_locked

    if session_locked():
        return "The laptop is locked, so I didn't press anything."
    groups = m.groupdict()
    button = (groups.get("button") or groups.get("b2") or groups.get("b3") or "enter").lower()
    out = await screen.send_now("Enter" if button in {"enter", "return"} else button.capitalize())
    if "error" in out:
        return out["error"]
    return "Pressed Enter." if button in {"enter", "return"} else f"Clicked {button.capitalize()}."


async def _scroll(m: re.Match) -> str:
    from app.tools import browser

    said = m.group(0).lower()
    if "stop" in said:
        return "Stopped." if browser.stop_scrolling() else "I wasn't scrolling."
    action = "auto_scroll_up" if " up" in said else "auto_scroll_down"
    if await asyncio.to_thread(browser._foreground_browser) is None:  # "open downloads. scroll": that window
        from app.agents.coordinator import WORKING_IN
        from app.tools import windows

        out = await windows.scroll_window("up" if " up" in said else "down")
        if "nothing to scroll" not in out.get("error", "") or WORKING_IN.get():  # never off to the browser (19 Dec)
            return out.get("error") or "Scrolled."
    return _done(await browser.browser_control(action), "Scrolling. Say stop when you want me to stop.")


# What the owner says -> browser_control action (keys in the browser in front).
_BROWSER_SAID = [("back", "go_back"), ("previous page", "go_back"), ("forward", "go_forward"),
                 ("reload", "reload"), ("refresh", "reload"), ("new tab", "new_tab"), ("next tab", "next_tab"),
                 ("previous tab", "previous_tab"), ("zoom in", "zoom_in"), ("zoom out", "zoom_out")]
_BROWSER_OK = {"go_back": "Gone back.", "go_forward": "Gone forward.", "reload": "Reloaded.",
               "new_tab": "New tab open.", "next_tab": "Next tab.", "previous_tab": "Previous tab.",
               "zoom_in": "Zoomed in.", "zoom_out": "Zoomed out."}


# "Stop listening for 10 minutes": a private talk or a meeting. The voice loop picks the request up
# (take_pause_request) and mutes the wake word, like the tray's Mute; Unmute there ends it sooner.
_pause = {"minutes": 0}
PAUSE_DEFAULT, PAUSE_MAX = 10, 120
_PAUSE_WORDS = {"five": 5, "ten": 10, "fifteen": 15, "twenty": 20, "thirty": 30, "half an hour": 30,
                "an hour": 60, "one hour": 60, "a few": 5}


def take_pause_request() -> int:
    minutes, _pause["minutes"] = _pause["minutes"], 0
    return minutes


async def _pause_listening(m: re.Match) -> str:
    said = (m["n"] or "").lower()
    minutes = int(said) if said.isdigit() else _PAUSE_WORDS.get(said, PAUSE_DEFAULT)
    if "hour" in (m.group(0) or "").lower() and said.isdigit():
        minutes *= 60
    minutes = min(max(minutes, 1), PAUSE_MAX)
    _pause["minutes"] = minutes
    return (f"Okay, I won't listen for {minutes} minutes. Unmute me from the tray icon to start sooner.")


async def _battery(m: re.Match) -> str:
    r = await system.battery_status()
    if "error" in r or not r.get("battery"):
        return r.get("error") or r.get("note", "")
    said = f"Battery is at {r['percent']}%"
    said += ", charging." if r.get("charging") else (f", about {r['time_left']} left." if r.get("time_left") else ".")
    return said + (f" {r['note']}" if r.get("note") else "")


async def _self_check(m: re.Match) -> str:
    from app.tools.health import self_check

    return (await self_check())["summary"]


_PARTS = [  # what's said -> the part of diagnostics.check_laptop
    (r"virus|malware|security|antivirus|firewall|hack", "security"),
    (r"audio|sound|speaker|headphone|headset|mic|input|output", "audio"),
    (r"app|program|software", "apps"), (r"command prompt|cmd|powershell|terminal", "command prompt"),
    (r"file|folder|disk|drive|storage", "files"), (r"device|driver|hardware", "devices"),
    (r"update", "updates"), (r"internet|network|wi-?fi", "internet"),
    (r"speed|startup|start ?up", "speed")]


async def _check_laptop(m: re.Match) -> str:
    """'check my laptop', 'any problem with my audio': Windows is asked, no AI needed."""
    from app.tools import diagnostics

    part = next((p for words, p in _PARTS if m["part"] and re.search(words, m["part"], re.I)), "all")
    out = await diagnostics.check_laptop(part)
    return out.get("summary") or out["error"]


async def _virus_scan(m: re.Match) -> str:
    from app.tools import diagnostics

    out = await diagnostics.scan_for_viruses((m["folder"] or "").lower())
    return out.get("summary") or out["error"]


async def _settings(m: re.Match) -> str | None:
    """'open bluetooth settings'. Not one of Windows' pages ('open whatsapp settings'): the AI's."""
    from app.tools import _shell, diagnostics

    if diagnostics.settings_page(m["page"] or m["tool"] or "") is None:
        return None
    if await asyncio.to_thread(_shell.session_locked):
        return "The laptop is locked. Unlock it first."
    return _done(out := await diagnostics.open_settings(m["page"] or m["tool"] or ""), f"Opening {out.get('opened')}.")


# Takes some seconds: this is said first, so it doesn't seem deaf.
_TAKES_TIME = {_check_laptop: "checking"}


def said_first(text: str) -> str | None:
    from app.tools import doctor

    if (asked := laptop_words.local(text)) and asked[0] == "check":
        return doctor.text("checking")
    t = clean(text)
    key = next((_TAKES_TIME.get(handler) for pattern, handler in COMMANDS if pattern.match(t)), None)
    return doctor.text(key) if key else None


async def _profile(m: re.Match) -> str:
    """'open Surya profile', 'open Gmail in the Work profile': Chrome (or the browser named) in that profile, with no
    AI (28 Dec: 17 such requests in a week each waited 2-3 s for it)."""
    from app.tools import browser

    out = await browser.open_browser_profile(m["profile"].strip(), m["browser"] or "", (m["site"] or "").strip())
    if out.get("error") and "no " in out["error"].lower() and "profile like" in out["error"]:
        return None  # "open my Facebook profile": a page on a site, not a browser profile; the AI's
    if out.get("error"):
        names = out.get("matches") or out.get("profiles")
        return f"{out['error']}{' ' + ', '.join(names[:6]) + '.' if names else ''}"
    where = f"{out['opened'].title()} in the {out['profile']} profile"
    return f"Opening {m['site'].strip()} in {where}." if m["site"] else f"Opening {where}."


async def _profiles(m: re.Match) -> str:
    """'what profiles do I have': the browser's profiles, said."""
    from app.tools import browser

    out = await browser.list_browser_profiles(m["browser"] or "")
    if out.get("error"):
        return out["error"]
    names = out["profiles"]
    using = f" The one I use: {out['using']}." if out.get("using") else ""
    return f"{out['browser'].title()} has {len(names)} profiles: {', '.join(names)}.{using}"


async def _jarvis_window(m: re.Match) -> str:
    from app.desktop import panel

    out = await panel.open_jarvis_window()
    return out.get("error") or "Opening my window."


async def _jarvis_updates(m: re.Match) -> str:
    from app.desktop import updates

    out = await updates.check_for_updates()
    return out.get("say") or out.get("error") or out.get("summary") or "I checked: Jarvis is up to date."


async def _went_wrong(m: re.Match) -> str:
    """'what went wrong today': read from the log, no AI needed (and it works when the AI is the thing that went
    wrong). 'show me today's report' also opens the full report."""
    from app.tools.jarvis_self import what_went_wrong

    out = await what_went_wrong(m["day"] or m["d2"] or m["d3"] or "today", show=bool(m["show"]))
    return out.get("summary") or out.get("error", "")


async def _battery_in(language: str) -> str:
    from app.agents.instant import BATTERY

    r = await system.battery_status()
    if "error" in r or not r.get("battery"):
        return r.get("error") or r.get("note", "")
    return BATTERY[language].format(r["percent"])


async def _clear_typed(m: re.Match) -> str:
    from app.tools import keyboard

    r = await keyboard.clear_typed_text()
    return r.get("error") or "Removed what I typed."


async def _browser_key(m: re.Match) -> str:
    from app.tools import browser

    said = m.group(0).lower()
    action = next(a for words, a in _BROWSER_SAID if words in said)
    return _done(await browser.browser_control(action), _BROWSER_OK[action])


async def _site_in_browser(m: re.Match) -> str:
    from app.tools import browser

    r = await browser.open_website(m["site"], browser=m["browser"])
    return _done(r, f"Opening {m['site']} in {m['browser'].title()}.")


# "The video volume up" (వీడియో వాల్యూమ్ పెంచండి, वीडियो की आवाज़ कम करो): only the video / music app, never the
# laptop. The words are taken out so the usual volume commands match, and the target rides along.
_MEDIA_WORDS = re.compile(r"\b(?:the |this |my )?(?:youtube |video |song |music |movie |player )+(?:'s )?"
                          r"|(?:వీడియో|యూట్యూబ్|పాట|సినిమా)(?:ని|లో| )?\s*|(?:वीडियो|यूट्यूब|गाने|गाना|फिल्म)(?: की| का| के)?\s*",  # noqa: E501
                          re.IGNORECASE)
_VOLUME_WORDS = re.compile(r"volume|sound|వాల్యూమ్|సౌండ్|वॉल्यूम|आवाज|साउंड", re.IGNORECASE)
VOLUME_TARGET: contextvars.ContextVar[str] = contextvars.ContextVar("volume_target", default="")


# "the volume in the video that's playing", "the volume of the video? To 3%": where the volume is, said after it
_MEDIA_PLACE = re.compile(r"\b(?:in|of|on|for)\s+(?:the\s+|this\s+)?(?:youtube\s+)?"
                          r"(?:video|song|music|movie|player|youtube)"
                          r"\b(?:\s+(?:that|which)(?:'s|\s+is)?\s+(?:playing|on)\b|\s+playing\b)?"
                          r"|\b(?:that|which)(?:'s|\s+is)?\s+playing\b", re.IGNORECASE)


def media_volume(text: str) -> tuple[str, str]:
    """('video', the text without the video words) for a video / music volume command; else ('', text)."""
    if not (_VOLUME_WORDS.search(text) and (_MEDIA_WORDS.search(text + " ") or _MEDIA_PLACE.search(text))):
        return "", text
    said = _MEDIA_PLACE.sub(" ", text)
    said = re.sub(r"\s*[?.!,]+\s*(?=to\b)", " ", said, flags=re.IGNORECASE)  # "the volume? To 3%"
    said = _MEDIA_WORDS.sub(" ", said)
    said = re.sub(r"(వాల్యూమ్|సౌండ్)(?:ని|ను)", r"\1", said)  # "వాల్యూమ్ని" -> "వాల్యూమ్"
    return "video", " ".join(said.split())


async def _volume(m: re.Match) -> str:
    r = await system.set_volume(_level(m), target=VOLUME_TARGET.get())
    return _done(r, f"Volume set to {r.get('volume')}.")


async def _volume_full(m: re.Match) -> str:
    r = await system.set_volume(100, target=VOLUME_TARGET.get())
    return _done(r, f"Volume set to {r.get('volume')}.")


async def _louder(m: re.Match) -> str:
    return _done(await system.change_volume(20, target=VOLUME_TARGET.get()), "Turned it up.")


async def _quieter(m: re.Match) -> str:
    return _done(await system.change_volume(-20, target=VOLUME_TARGET.get()), "Turned it down.")


async def _mute(m: re.Match) -> str:
    r = await system.toggle_mute(not _UNMUTE_SAID.search(m.group(0)))
    return _done(r, _muted_words(r))


def _muted_words(r: dict) -> str:
    if "muted" not in r:
        return "Done."
    return "Muted." if r["muted"] else f"Sound is on, volume {r['volume']}."


async def _brightness(m: re.Match) -> str:
    r = await system.set_brightness(_level(m))
    return _done(r, f"Brightness set to {r.get('brightness')}.")


async def _brighter(m: re.Match) -> str:
    r = await system.change_brightness(20)
    return _done(r, f"Brightness is {r.get('brightness')}.")


async def _dimmer(m: re.Match) -> str:
    r = await system.change_brightness(-20)
    return _done(r, f"Brightness is {r.get('brightness')}.")


async def _lock(m: re.Match) -> str:
    return _done(await system.lock_screen(), "Locking the laptop.")


async def _screenshot(m: re.Match) -> str:
    r = await screen.take_screenshot()
    return _done(r, f"Screenshot saved in {r.get('folder')}.")


async def _window_screenshot(m: re.Match) -> str:
    r = await screen.take_screenshot("window")
    return _done(r, f"Screenshot of the window saved in {r.get('folder')}.")


async def _snip(m: re.Match) -> str:
    return _done(await screen.take_screenshot("area"), "Drag over the part you want.")


async def _copied_screenshot(m: re.Match) -> str:
    r = await screen.take_screenshot(copy=True)
    if r.get("copied"):
        return "Screenshot taken and copied. Paste it anywhere."
    return _done(r, f"Screenshot saved in {r.get('folder')}.")


async def _bluetooth(m: re.Match) -> str:
    state = (m["state"] or m["state2"]).lower()
    return _done(await system.set_bluetooth(state == "on"), f"Bluetooth is {state}.")


async def _wifi_on(m: re.Match) -> str:
    return _done(await system.set_wifi(True), "Wi-Fi is on.")


async def _cancel_shutdown(m: re.Match) -> str:
    return _done(await system.cancel_shutdown(), "Cancelled.")


async def _time(m: re.Match) -> str:
    return f"It's {datetime.now():%H:%M}."


async def _date(m: re.Match) -> str:
    return f"Today is {datetime.now():%A %d %B %Y}."


async def _remind_in(m: re.Match) -> str:
    minutes = int(m["n"]) * (60 if m["unit"].lower().startswith("h") else 1)
    r = await reminders.set_reminder(m["text"], in_minutes=minutes)
    return _done(r, f"Okay, I'll remind you {r.get('when')}.")


async def _remind_at(m: re.Match) -> str:
    r = await reminders.set_reminder(m["text"], time=m["time"], day=m["day"] or "")
    return _done(r, f"Okay, I'll remind you {r.get('when')}.")


_FEW = {"a few": 5, "five": 5, "ten": 10, "fifteen": 15, "twenty": 20, "thirty": 30}


async def _snooze(m: re.Match) -> str:
    said = (m["n"] or m["n2"] or "").lower()
    minutes = int(said) if said.isdigit() else _FEW.get(said, 10)
    r = await reminders.snooze_reminder(minutes)
    if r.get("error", "").startswith("Nothing went off"):  # spoken straight to the owner
        return "Nothing went off just now. Say what to remind you about, and when."
    return _done(r, f"Okay, again {r.get('when')}.")


async def _note(m: re.Match) -> str:
    return _done(await notes.add_note(m["text"] or m["text2"]), "Noted.")


async def _todo(m: re.Match) -> str:
    return _done(await notes.add_todo(m["text"]), f"Added {m['text']} to your to-do list.")


ALREADY = {"not liked": "It isn't liked.", "not subscribed": "You aren't subscribed.",
           "not following": "You aren't following them."}


async def _social(m: re.Match) -> str:
    action = (m["action"] or m["action2"]).lower()
    r = await social.social_action(action)
    if "already" in r:
        return ALREADY.get(r["already"], f"It's already {r['already']}.")
    if "done" in r:
        return r["done"][0].upper() + r["done"][1:] + "."
    return r.get("error") or r.get("note") or "I pressed it."


async def _comments(m: re.Match) -> str:
    return _done(await social.social_action("show_comments"), "Here are the comments.")


def _p(pattern: str) -> re.Pattern:
    return re.compile(rf"^(?:{pattern})$", re.IGNORECASE)  # group it: "a|b" must match whole too


# Order matters: the first match wins.
COMMANDS: list[tuple[re.Pattern, Handler]] = [
    (_p(laptop_words.CHECK_ALL), _check_laptop),
    (_p(laptop_words.CHECK_PART), _check_laptop),
    (_p(laptop_words.ANY_PROBLEM), _check_laptop),
    (_p(laptop_words.ANY_VIRUS), _check_laptop),
    (_p(laptop_words.SCAN), _virus_scan),
    (_p(laptop_words.SETTINGS), _settings),
    (_p(r"(?:now )?(?:open|launch|start) (?:the |my )?(?:what'?s ?app|what'?s ?up|what is up|what'?s|water)"
        r"(?: app)?(?: now)?"), _whatsapp),
    (_p(r"what(?:'s| is) the time(?: now)?|what time is it(?: now)?|time"), _time),
    (_p(r"what (?:went|was going|has gone) wrong(?: with you)?(?: (?P<day>today|yesterday))?|"
        r"what (?:failed|didn'?t work)(?: (?P<d2>today|yesterday))?|how did you do(?: (?P<d3>today|yesterday))?|"
        r"(?:(?P<show>show|open)(?: me)?|give me|tell me)(?: the)? (?:today'?s|(?:your |the )?daily|your|jarvis'?s?)"
        r" (?:day )?report(?: for today)?"), _went_wrong),
    (_p(r"what(?:'s| is) (?:the date|today'?s date)(?: today)?|what day is it(?: today)?"), _date),
    (_p(r"remind me in (?P<n>\d+) (?P<unit>minutes?|mins?|hours?|hrs?) to (?P<text>.+)"), _remind_in),
    (_p(r"snooze(?: it| that| the alarm| the reminder)?(?: for (?P<n>\d+|a few|five|ten|fifteen|twenty|thirty)"
        r" minutes?)?|(?P<n2>\d+|five|ten) more minutes|remind me again(?: later)?"), _snooze),
    (_p(r"remind me (?:(?P<day>today|tomorrow) )?at (?P<time>\d{1,2}(?::\d{2})?\s*(?:am|pm)?) "
        r"(?:(?:today|tomorrow) )?to (?P<text>.+)"), _remind_at),
    (_p(r"(?:add|take|make) (?:a )?note(?: that)?:? (?P<text>.+)|note:? (?P<text2>.+)"), _note),
    (_p(r"add (?P<text>.+?) to (?:my )?(?:to-?do|todo)(?: list)?"), _todo),
    (_p(r"(?:(?:set|increase|decrease|change|turn|put|make|raise|reduce|lower)(?: up| down)? )?"
        r"(?:the |my )?(?:volume|sound)(?: up| down)? (?:to |at )?" + _LEVEL + r"(?: ?percent| ?%)?"), _volume),
    (_p(r"(?:put |turn |set )?(?:the )?volume (?:on |at |to )?(?P<n>full|max|maximum)|"
        r"(?P<n2>full|max|maximum) volume"), _volume_full),
    (_p(r"(?:turn (?:the |my )?(?:volume|sound) up|volume up|louder|"
        r"(?:increase|raise) (?:the |my )?(?:volume|sound))"), _louder),
    (_p(r"(?:turn (?:the |my )?(?:volume|sound) down|volume down|quieter|"
        r"(?:decrease|lower|reduce) (?:the |my )?(?:volume|sound))"), _quieter),
    (_p(r"(?P<un>un)?mute (?:the |this |my )?(?:youtube |video |song |music |movie )*"
        r"(?:youtube|video|song|music|movie)(?:'s)?(?: (?:sound|volume|audio))?|"
        r"(?:video|youtube) (?P<un2>un)?mute"), _video_mute),
    (_p(r"(?:now |ok |okay )?(?:play|open|start) (?:the )?"
        r"(?P<nth>first|second|third|fourth|fifth|sixth|1st|2nd|3rd|4th|5th|6th) "
        r"(?:video|one|result)(?: on the (?:page|screen))?|play video (?:number )?(?P<nth2>[1-6])"), _play_nth),
    (_p(r"(?:now |ok |okay )?(?:play|open|start) (?:the )?(?:(?P<nth>first|second|third|fourth|fifth|1st|2nd|3rd) (?:youtube )?" + _SHORTS  # noqa: E501
        + r"(?: video)?|" + _SHORTS + r"(?: (?P<nth2>first|second|third|fourth|fifth))?(?: videos?)?)"), _play_short),
    (_p(r"(?:mute|unmute)(?: the)?(?: sound| volume| speakers?| laptop)?"), _mute),
    (_p(r"(?:pause|resume|play|continue)(?: the)?(?: music| song| video| it| playing)?|"
        r"(?:play |go to |go back to )?(?:the )?(?:next|previous|last) (?:song|track|video)|"
        r"skip(?: this)?(?: song| track)?|"
        r"go back a (?:song|track)"), _media),
    (_p(r"(?:keep )?scroll(?:ing)?(?: (?:it|this|that|more|again|a (?:bit|little)|little bit|a little bit))*(?: (?:down|up))?(?: (?:more|again|a (?:bit|little)|little bit|a little bit))*"  # noqa: E501
        r"(?: (?:in |on )?(?:the |this |that |my )?(?:page|youtube(?: video| page)?|whats ?app(?: window| chat)?|window|chats?|screen|list))*(?: (?:down|up))?|"  # noqa: E501
        r"keep scrolling|stop scrolling"), _scroll),
    (_p(r"(?:rewind|fast forward|forward)(?: (?:it|the video|this|that))?(?:(?: by)? (?P<n>\d+|five|ten|fifteen|"
        r"twenty|thirty|forty|fifty|sixty|a few) ?(?:seconds?|secs?|minutes?))?|"
        r"(?:go|skip|jump|move) (?:back|ahead|forward)(?: (?:by )?(?P<n2>\d+|five|ten|fifteen|twenty|thirty|forty|"
        r"fifty|sixty|a few) ?(?:seconds?|secs?|minutes?))(?: in the video)?|skip ahead|skip forward"), _seek),
    (_p(r"(?:play|start|watch) (?:it|this|that|the video|the song|this video|that video)? ?(?:again|over)|replay"
        r"(?: (?:it|this|that|the video))?|restart (?:the |this )?(?:video|song)|(?:play|start)(?: it| the video)? "
        r"from the (?:beginning|start)|start (?:it )?(?:again|over)|(?:now )?(?:repeat|replay|play)(?: it| the video)? "
        r"from the (?:beginning|start)|(?:go )?(?:back )?to the (?:beginning|start)"), _replay),
    (_p(r"(?:(?:stop|quit) listening|(?:don't|do not) listen(?:ing)?)(?: to (?:me|us))?(?: for (?P<n>\d+|five|"
        r"ten|fifteen|twenty|thirty|a few|half an hour|an hour|one hour)(?: ?(?:minutes?|mins?|hours?))?)?"),
     _pause_listening),
    (_p(r"(?:how much |what(?:'s| is) (?:the |my )?)?(?:battery|charge)(?: (?:left|level|percentage|status))?|"
        r"how much (?:battery|charge) (?:do i have|is left)(?: now)?|(?:is it|am i) charging"), _battery),
    (_p(r"(?:check|test|diagnose) yourself|(?:run )?(?:a )?(?:self[- ]?check|self[- ]?test|health check)|"
        r"are you (?:working|ok|okay|alright)(?: properly)?|is everything (?:working|ok|okay)"), _self_check),
    (_p(r"(?:open|show)(?: me)?(?: the| your| my)? (?:jarvis'?s? )?(?:logs?|log file)(?: file)?"), _open_log),
    # "remove the typed text", "delete what you typed": Jarvis's own typing, never the owner's document (keyboard.py)
    (_p(r"(?:remove|delete|erase|clear|undo|backspace|take back)(?: the| what| all the)?(?: you| i)?(?: just)? "
        r"(?:typed|type|wrote|written)(?: text| message| words| it)?(?: (?:in|from) the (?:box|chat|message box))?|"
        r"clear the (?:text|message|typing) box|(?:remove|delete|erase) (?:that|the) (?:text|typing)"), _clear_typed),
    (_p(r"(?:go |navigate )?back(?: to the (?:last |previous )?page)?|go (?:to the )?previous page|"
        r"(?:go )?forward(?: a page)?|(?:reload|refresh)(?: the| this)?(?: page| tab)?|"
        r"(?:open )?(?:a )?new tab|(?:go to |switch to )?(?:the )?(?:next|previous) tab|zoom (?:in|out)"),
     _browser_key),
    (_p(r"(?P<key>copy|paste|cut|undo|redo|select all|save)(?: (?:that|this|it|the file|this file|everything))?"),
     _shortcut),
    (_p(r"(?:open|show)(?: me)?(?: the| my)? (?:screen ?shots?|screenshots) (?P<folder>folder|directory)|"
        r"(?:open|show)(?: me)?(?: the| my)? (?:folder|directory) (?:with|of|where|that)(?: has| keeps| saves)?"
        r"(?: the| my)? screen ?shots(?: are(?: saved)?)?|"
        r"(?:open|show)(?: me)? (?:all )?(?:the |my )?screen ?shot(?P<f2>s)|"
        r"(?:open|show)(?: me)?(?: the| my| that)?(?: last| latest| newest| recent)? screen ?shot"),
     _screenshots),
    (_p(r"how many (?:files|items|things)(?: are)?(?: there)?(?: are)? in (?P<where>this|that|the|it|my [a-z]+|"
        r"the [a-z ]+?)(?: folder)?"),
     _count_files),
    (_p(r"(?:press|hit|tap|click|push)(?: the| on)? (?P<button>enter|return)(?: key| button)?(?: now)?|"
        r"(?P<b2>enter) (?:press|dabao|daba do|nokku|nokkandi|kottu)(?: (?:karo|cheyyi|cheyyandi|chey))?"),
     _submit),
    (_p(r"(?:click|press|tap|hit)(?: the| on)? (?P<button>post|comment|send|reply|tweet|publish|submit|share)"
        r"(?: button)?(?: now)?|(?P<b3>post|publish|submit) (?:it|that|this|the comment|my comment|the post|the reply|"
        r"the review|my review)(?: now)?"), _submit),
    # "save the file that's showing on the screen": Ctrl+S in the window in front, not a file search
    (_p(r"(?P<key>save) (?:this|the|that) (?:file|document|note)(?: (?:that'?s|that is|which is) )?"
        r"(?:(?:showing|open|opened|shown) )?(?:on|in) (?:the |my )?(?:screen|front|window)?.*"), _shortcut),
    (_p(r"(?P<key>save) (?:the |this )?(?:file|document) (?:on|in) (?:the |my )?(?:screen|window).*"), _shortcut),
    (_p(r"(?:set |change |put )?(?:the )?(?:screen )?brightness (?:to |at )?" + _LEVEL + r"(?: ?percent| ?%)?"),
     _brightness),
    (_p(r"brighter|(?:increase|raise|turn up) (?:the )?(?:screen )?brightness|"
        r"(?:make )?(?:the )?screen brighter|"
        r"brightness (?:thoda |thodi |konchem |koncham )?(?:zyada|jyada|badhao|badha do|tej|penchu|ekkuva)"
        r"(?: karo| kar do| cheyyi| chey)?"), _brighter),
    (_p(r"dimmer|dim (?:the )?screen|(?:decrease|lower|reduce|turn down) (?:the )?(?:screen )?brightness|"
        r"(?:make )?(?:the )?screen dimmer|"
        r"brightness (?:thoda |thodi |konchem |koncham )?(?:kam|ghatao|tagginchu|takkuva)"
        r"(?: karo| kar do| cheyyi| chey)?"), _dimmer),
    (_p(r"lock(?: the)?(?: screen| laptop| computer| pc)?"), _lock),
    (_p(r"(?:take a )?screenshot|take a screen ?shot"), _screenshot),
    (_p(r"(?:take a )?screen ?shot (?:of )?(?:this|the|my) (?:window|app)|(?:take a )?window screen ?shot"),
     _window_screenshot),
    (_p(r"(?:take a )?screen ?shot of (?:a|an|the) (?:area|part|region|selection)(?: of the screen)?|"
        r"snip(?: the screen)?|(?:take a )?snip"), _snip),
    (_p(r"(?:take a )?screen ?shot and copy(?: it)?|copy (?:a )?screen ?shot"), _copied_screenshot),
    (_p(r"(?:turn|switch) (?P<state>on|off) (?:the )?bluetooth|bluetooth (?P<state2>on|off)"), _bluetooth),
    (_p(r"(?:turn|switch) on (?:the )?wi-?fi|wi-?fi on"), _wifi_on),
    (_p(r"cancel (?:the )?(?:shutdown|shut down|restart)"), _cancel_shutdown),
    (_p(r"(?P<action>like|unlike|dislike|subscribe|unsubscribe|follow|unfollow|share|save|upvote)"
        r"(?: (?:to )?(?:this|the|it|that|him|her|them|my))?"
        r"(?: (?:video|post|reel|short|channel|page|tweet|photo|song|account))?"
        r"|(?P<action2>subscribe|follow) (?:to )?(?:this|the) (?:channel|page|account)"), _social),
    (_p(r"(?:show|see|open)(?: me)?(?: the| all)? comments(?: below| on (?:this|the) (?:video|post))?"),
     _comments),  # "read the comments" is read_aloud (through the AI): reading them out, not just opening them
    # 28 Dec: these waited for the AI every time (profiles 17 times in a week)
    (_p(r"(?:open|use|switch to|go to) (?:(?P<site>.+?) (?:in|on|with|using) )?(?:the |my )?"
        r"(?!(?:my|the|your|his|her|their|our|this|that) profile)(?P<profile>[\w.@-]+(?: [\w.@-]+){0,2}?) "
        r"(?:chrome |brave |edge )?profile(?: (?:in|on) (?P<browser>chrome|brave|edge))?"),
     _profile),
    (_p(r"(?:what|which|list|show(?: me)?|tell me)(?: are| all)*(?: the| my)? (?:(?P<browser>chrome|brave|edge) )?"
        r"profiles(?: (?:do i have|are there|i have))?(?: in (?:chrome|brave|edge))?"), _profiles),
    (_p(r"(?:open|show)(?: me)? (?:your|the jarvis|jarvis'?s?) (?:window|app|dashboard|panel|home)|"
        r"open jarvis(?: window| app| dashboard)"), _jarvis_window),
    (_p(r"(?:check|look) for (?:jarvis |your )?updates|(?:is there|are there) (?:an |any )?updates? for "
        r"(?:you|jarvis)|are you up to date"), _jarvis_updates),
    (_p(r"switch to (?P<name>.+)|(?P<soft>go to|show(?: me)?) (?P<name2>\S+(?: \S+){0,2})"), _switch),
    (_p(r"(?:open|launch|start) (?:the )?(?P<browser>brave|chrome|google chrome|edge|firefox)(?: browser)?"
        r"(?:,? and| then)(?: then)? (?:open|go to) (?P<site>.+)"), _site_in_browser),
    (_p(r"(?:open|launch|start) (?P<site>.+?) (?:in|on) (?:the )?"
        r"(?P<browser>brave|chrome|google chrome|edge|firefox)(?: browser)?"), _site_in_browser),
    (_p(r"(?:open|launch|start|run) (?:the )?(?P<name>.+?)(?: app)?"), _open),
]


# What the fast commands say when they worked (anything else is a problem, said as it is).
_FAST_OK = {"Turned it up.", "Turned it down.", "Done.", "Next one.", "Previous one.", "Gone back.", "Reloaded.",
            "From the start.", "Back 10 seconds.", "Forward 10 seconds.",
            "Scrolling. Say stop when you want me to stop.", "Pressed Enter.", "Clicked Post.", "Clicked Comment.",
            "Clicked Send.", "Clicked Reply.", "Clicked Submit.", "Opening the Screenshots folder.",
            "Muted the video.", "Unmuted the video."}
# Handlers that run at once, before (instead of) asking the AI: plain, and safe to get wrong.
FAST: frozenset = frozenset({_time, _date, _volume, _volume_full, _louder, _quieter, _mute, _media, _scroll,
                             _seek, _replay,
                             _browser_key, _brightness, _brighter, _dimmer, _battery, _pause_listening,
                             _self_check, _went_wrong, _whatsapp, _submit,
                             _check_laptop, _virus_scan, _settings, _profile, _profiles, _jarvis_window,
                             _jarvis_updates,
                             _screenshots, _count_files, _play_nth, _play_short, _video_mute, _clear_typed})


# The same plain commands said in Telugu or Hindi (speech-to-text writes English words in that script:
# "వాల్యూమ్", "म्यूट"). Whole sentence -> the English command FAST understands. Replies: a short "done".
_TE_DO = r"(?:చేయి|చేయండి|చెయ్యి|చెయ్యండి|చేయ్)"
_HI_DO = r"(?:करो|कर दो|कीजिए|करिए)"
_TE_THAT = r"(?:(?:అది|ఇది|ఆ|ఈ) )?(?:(?:వీడియో|పేజీ|పేజ్|యూట్యూబ్|వాట్సాప్)(?:ని|ను|లో)? )?"  # 'అది వీడియోని స్క్రోల్ అప్'
SPOKEN_FAST = [(re.compile(rf"^(?:{p})$"), english) for p, english in [
    (r"(?:వాల్యూమ్|సౌండ్|వాయిస్) (?:కొంచెం )?(?:పెంచు|పెంచండి|ఎక్కువ " + _TE_DO + ")", "volume up"),
    (r"(?:వాల్యూమ్|సౌండ్|వాయిస్) (?:కొంచెం )?(?:తగ్గించు|తగ్గించండి|తగ్గియండి|తగ్గించేయండి|తక్కువ " + _TE_DO + ")",
     "volume down"),
    (r"(?:మ్యూట్|అన్‌?మ్యూట్) " + _TE_DO, "mute"),
    (r"(?:వాట్సాప్|వాట్సప్|వాట్సాప్‌|[Ww]hats[Aa]pp)(?:ని|ను)? (?:ఓపెన్ " + _TE_DO + "|తెరువు|తెరవండి)", "open whatsapp"),  # noqa: E501
    (r"(?:व्हाट्सएप|व्हाट्सऐप|वॉट्सऐप|[Ww]hats[Aa]pp) (?:खोलो|खोल दो|खोलिए|ओपन " + _HI_DO + ")", "open whatsapp"),
    (r"పాజ్ " + _TE_DO, "pause"),  # 'ప్లే చేయండి' is play, not pause (it was the same line before 18 Dec)
    (r"ప్లే " + _TE_DO, "play"),
    (r"(?:ఇప్పుడు )?(?:యూట్యూబ్(?:లో|లొ) ఉన్న )?(?:యూట్యూబ్ )?వీడియో(?:ని|ను)? (?:ప్లే|రెజ్యూమ్|స్టార్ట్) " + _TE_DO,
     "play the video"),
    (r"(?:యూట్యూబ్ )?వీడియో(?:ని|ను)? (?:పాజ్ " + _TE_DO + "|ఆపు|ఆపండి|ఆపేయండి|ఆపేయ్)", "pause the video"),
    (r"(?:वीडियो|गाना|यूट्यूब वीडियो) (?:चलाओ|चला दो|प्ले करो|प्ले कर दो|शुरू करो)", "play the video"),
    (r"(?:నెక్స్ట్|తర్వాతి|తరువాతి) (?:సాంగ్|పాట|వీడియో)(?: (?:పెట్టు|పెట్టండి|ప్లే " + _TE_DO + "))?", "next song"),
    (r"(?:ముందు|ముందటి|ప్రీవియస్) (?:సాంగ్|పాట|వీడియో)(?: (?:పెట్టు|పెట్టండి|ప్లే " + _TE_DO + "))?",
     "previous song"),
    (r"(?:వెనక్కి|బ్యాక్) (?:వెళ్ళు|వెళ్ళండి|వెళ్లు|వెళ్లండి|వెళ్దాం|పో|పోండి|పోదాం|పోవు)", "go back"),
    (r"(?:(?:పేజీ|పేజ్|వీడియో|వీడియోలు|వీడియోని|యూట్యూబ్)(?:ని|ను)? )?(?:రిఫ్రెష్|రీలోడ్) " + _TE_DO, "reload"),
    (r"(?:బ్యాటరీ|ఛార్జ్|చార్జ్)(?: ఎంత| ఎంత ఉంది| ఎంత మిగిలింది| ఎంతుంది)?", "battery"),
    (_TE_THAT + r"స్క్రోల్(?: డౌన్)?(?: " + _TE_DO + ")?", "scroll down"),
    (r"(?:नीचे )?स्क्रॉल(?: डाउन)?(?: " + _HI_DO + ")?", "scroll down"),
    (r"(?:రివైండ్ " + _TE_DO + "|వెనక్కి తిప్పు|కొంచెం వెనక్కి)", "rewind"),
    (r"(?:ఫార్వర్డ్ " + _TE_DO + "|ముందుకు తిప్పు|కొంచెం ముందుకు)", "skip ahead"),
    (r"(?:(?:వీడియో|వీడియోని|పాట|పాటని) )?(?:మళ్ళీ|మళ్లీ|మొదటి నుంచి|మొదటినుంచి) "
     r"(?:ప్లే " + _TE_DO + "|పెట్టు|పెట్టండి)", "play it again"),
    (r"(?:(?:వీడియో|వీడియోని|పాట|పాటని) )?(?:(?:మళ్ళీ|మళ్లీ|అగైన్) )?(?:మొదటి నుంచి|మొదటినుంచి|(?:బిగినింగ్|స్టార్టింగ్|స్టార్ట్) "
     r"(?:నుంచి|నుండి)) (?:ప్లే " + _TE_DO + "|పెట్టు|పెట్టండి)|(?:అగైన్ )?ప్లే ఫ్రమ్ (?:ది )?(?:బిగినింగ్|స్టార్ట్|స్టార్టింగ్)",
     "play it again"),
    (r"(?:బ్రైట్‌?నెస్|వెలుతురు) (?:కొంచెం )?(?:పెంచు|పెంచండి|ఎక్కువ " + _TE_DO + ")", "brighter"),
    (r"(?:బ్రైట్‌?నెస్|వెలుతురు) (?:కొంచెం )?(?:తగ్గించు|తగ్గించండి|తక్కువ " + _TE_DO + ")", "dimmer"),
    (_TE_THAT + r"స్క్రోల్ అప్(?: " + _TE_DO + ")?", "scroll up"),
    (r"(?:आवाज़|आवाज|वॉल्यूम|साउंड) (?:बढ़ाओ|बढ़ा दो|तेज़ " + _HI_DO + "|तेज " + _HI_DO + "|ज़्यादा " + _HI_DO + ")",
     "volume up"),
    (r"(?:आवाज़|आवाज|वॉल्यूम|साउंड) (?:कम " + _HI_DO + "|धीमी " + _HI_DO + "|घटाओ)", "volume down"),
    (r"म्यूट " + _HI_DO, "mute"),
    (r"(?:गाना|वीडियो) (?:रोको|पॉज़ " + _HI_DO + "|पॉज " + _HI_DO + ")", "pause"),
    (r"अगला (?:गाना|वीडियो)(?: (?:चलाओ|लगाओ))?", "next song"),
    (r"पिछला (?:गाना|वीडियो)(?: (?:चलाओ|लगाओ))?", "previous song"),
    (r"(?:पीछे|वापस) (?:जाओ|चलो)", "go back"),
    (r"(?:रिफ्रेश|रीलोड) " + _HI_DO, "reload"),
    (r"(?:रिवाइंड " + _HI_DO + "|थोड़ा पीछे " + _HI_DO + "|पीछे " + _HI_DO + ")", "rewind"),
    (r"(?:फॉरवर्ड " + _HI_DO + "|थोड़ा आगे " + _HI_DO + "|आगे " + _HI_DO + ")", "skip ahead"),
    (r"(?:(?:वीडियो|गाना) )?(?:फिर से|दोबारा|शुरू से) (?:चलाओ|लगाओ|चला दो)", "play it again"),
    (r"(?:ब्राइटनेस|रोशनी) (?:थोड़ा |थोड़ी )?(?:बढ़ाओ|बढ़ा दो|ज़्यादा " + _HI_DO + "|तेज़ " + _HI_DO + ")", "brighter"),
    (r"(?:ब्राइटनेस|रोशनी) (?:थोड़ा |थोड़ी )?(?:कम " + _HI_DO + "|घटाओ)", "dimmer"),
    (r"(?:बैटरी|चार्ज)(?: कितनी| कितना)?(?: है| बची है| बचा है)?", "battery"),
    (r"(?:सुनना बंद (?:करो|कर दो)|मत सुनो)", "stop listening"),
    (r"(?:వినడం|వినటం) (?:ఆపు|ఆపండి|ఆపేయ్|ఆపేయండి)", "stop listening"),
    # 'ఎంటర్ ప్రెస్ చేయండి' (heard 'ప్లేస్' on 18 Dec), 'एंटर दबाओ': Enter in the window in front
    (r"(?:ఎంటర్|[Ee]nter) (?:నొక్కు|నొక్కండి|నొక్కేయ్|కొట్టు|కొట్టండి|(?:ప్రెస్|ప్లేస్|press) " + _TE_DO + ")",
     "press enter"),
    (r"(?:एंटर|[Ee]nter) (?:दबाओ|दबा दो|दबाइए|दबाइये|मारो|(?:प्रेस|press) " + _HI_DO + ")", "press enter"),
    (r"(?:కామెంట్|పోస్ట్|రివ్యూ|రిప్లై)?\s?(?:పోస్ట్|పబ్లిష్) " + _TE_DO, "post it"),
    (r"స్క్రీన్‌?షాట్(?:ల|లు|స్)? ఫోల్డర్(?:ని|ను)? (?:ఓపెన్ " + _TE_DO + "|తెరువు|చూపించు)", "open the screenshot folder"),  # noqa: E501
    (r"(?:లాస్ట్ |చివరి )?స్క్రీన్‌?షాట్(?:ని|ను)? (?:ఓపెన్ " + _TE_DO + "|తెరువు|చూపించు)", "open the screenshot"),
    (r"स्क्रीनशॉट(?:्स)? (?:का |वाला )?(?:फ़ोल्डर|फोल्डर) (?:खोलो|खोल दो|दिखाओ|ओपन " + _HI_DO + ")",
     "open the screenshot folder"),
    (r"(?:आखिरी |लास्ट )?स्क्रीनशॉट (?:खोलो|खोल दो|दिखाओ|ओपन " + _HI_DO + ")", "open the screenshot"),
    (r"(?:ఈ |ఆ )?ఫోల్డర్‌?(?:లో|లొ) (?:ఎన్ని|ఎంత) (?:ఫైల్స్|ఫైళ్ళు|ఫైల్లు|ఫైళ్లు)(?: ఉన్నాయి)?",
     "how many files are in this folder"),
    (r"(?:इस |उस )?(?:फ़ोल्डर|फोल्डर) में (?:कितनी|कितने) (?:फ़ाइलें|फाइलें|फ़ाइल|फाइल)(?: हैं| है)?",
     "how many files are in this folder"),
    (r"(?:कमेंट|पोस्ट|रिव्यू|रिप्लाई)?\s?(?:पोस्ट|पब्लिश) " + _HI_DO, "post it"),
    # 'ఈరోజు ఏం తప్పు జరిగింది', 'आज क्या गलत हुआ': Jarvis's own day from the log
    (r"(?:ఈరోజు|ఈ రోజు|ఇవాళ) (?:ఏం|ఏమి|ఏమేం) (?:తప్పు|తప్పులు) (?:జరిగింది|జరిగాయి)|(?:ఈరోజు|ఇవాళ) (?:ఏం|ఏమి) పని చేయలేదు",  # noqa: E501
     "what went wrong today"),
    (r"(?:నిన్న) (?:ఏం|ఏమి|ఏమేం) (?:తప్పు|తప్పులు) (?:జరిగింది|జరిగాయి)", "what went wrong yesterday"),
    (r"आज (?:क्या|क्या क्या) (?:गलत|ग़लत) (?:हुआ|हुआ है)|आज क्या (?:काम )?नहीं (?:हुआ|चला)", "what went wrong today"),
    (r"कल (?:क्या|क्या क्या) (?:गलत|ग़लत) (?:हुआ|हुआ था)", "what went wrong yesterday"),
    *[(rf"(?:{te})(?: బటన్)? (?:నొక్కు|నొక్కండి|క్లిక్ {_TE_DO})", f"click {en}") for te, en in
      [("పోస్ట్", "post"), ("కామెంట్", "comment"), ("సెండ్", "send"), ("రిప్లై", "reply"), ("సబ్మిట్", "submit")]],
    *[(rf"(?:{hi})(?: बटन)? (?:दबाओ|दबा दो|(?:क्लिक) {_HI_DO})", f"click {en}") for hi, en in
      [("पोस्ट", "post"), ("कमेंट", "comment"), ("सेंड", "send"), ("रिप्लाई", "reply"), ("सबमिट", "submit")]],
]]
_SPOKEN_FILLER = re.compile(r"^(?:(?:జార్విస్|जार्विस|jarvis)[,.!? ]*)?(?:ఇప్పుడు|నౌ|अब|now)?\s*"
                            r"|[,.!?। ]*(?:జార్విస్|जार्विस|jarvis)?[,.!?। ]*$",
                            re.I)
DONE_IN = {"te-IN": "సరే, అయిపోయింది.", "hi-IN": "ठीक है, हो गया।"}
# What a fast command did, said in Telugu or Hindi: not one 'done' for everything (18 Dec: 'సరే, అయిపోయింది.' 13 times,
# and the owner couldn't tell what had happened).
SAID_IN = {
    "Turned it up.": ("పెంచాను.", "बढ़ा दिया।"), "Turned it down.": ("తగ్గించాను.", "कम कर दिया।"),
    "Next one.": ("తర్వాతది పెట్టాను.", "अगला लगा दिया।"), "Previous one.": ("ముందుది పెట్టాను.", "पिछला लगा दिया।"),
    "Gone back.": ("వెనక్కి వెళ్ళాను.", "पीछे चला गया।"), "Reloaded.": ("రిఫ్రెష్ చేశాను.", "रीलोड कर दिया।"),
    "From the start.": ("మొదటి నుంచి పెట్టాను.", "शुरू से लगा दिया।"),
    "Back 10 seconds.": ("10 సెకన్లు వెనక్కి.", "10 सेकंड पीछे।"),
    "Forward 10 seconds.": ("10 సెకన్లు ముందుకు.", "10 सेकंड आगे।"),
    "Scrolling. Say stop when you want me to stop.": ("స్క్రోల్ చేస్తున్నాను. ఆపమంటే ఆపుతాను.",
                                                       "स्क्रॉल कर रहा हूँ। रोकना हो तो बोलिए।"),
    "Pressed Enter.": ("ఎంటర్ నొక్కాను.", "एंटर दबा दिया।"), "Clicked Post.": ("పోస్ట్ నొక్కాను.", "पोस्ट दबा दिया।"),
    "Clicked Comment.": ("కామెంట్ నొక్కాను.", "कमेंट दबा दिया।"), "Clicked Send.": ("సెండ్ నొక్కాను.", "सेंड दबा दिया।"),  # noqa: E501
    "Clicked Reply.": ("రిప్లై నొక్కాను.", "रिप्लाई दबा दिया।"), "Clicked Submit.": ("సబ్మిట్ నొక్కాను.", "सबमिट दबा दिया।"),  # noqa: E501
    "Opening the Screenshots folder.": ("స్క్రీన్‌షాట్స్ ఫోల్డర్ ఓపెన్ చేస్తున్నాను.", "स्क्रीनशॉट फ़ोल्डर खोल रहा हूँ।"),  # noqa: E501
    "Muted the video.": ("వీడియో మ్యూట్ చేశాను.", "वीडियो म्यूट कर दिया।"),
    "Unmuted the video.": ("వీడియో అన్‌మ్యూట్ చేశాను.", "वीडियो अनम्यूट कर दिया।"),
    "Done.": ("అయిపోయింది.", "हो गया।"),
}
_SAID_PATTERNS = [  # replies with a number or a name in them
    (re.compile(r"^Volume set to (\d+)\.$"), ("వాల్యూమ్ {0} కి పెట్టాను.", "आवाज़ {0} पर कर दी।")),
    (re.compile(r"^Brightness set to (\d+)\.$"), ("బ్రైట్‌నెస్ {0} కి పెట్టాను.", "ब्राइटनेस {0} पर कर दी।")),
    (re.compile(r"^Back (\d+) seconds\.$"), ("{0} సెకన్లు వెనక్కి.", "{0} सेकंड पीछे।")),
    (re.compile(r"^Forward (\d+) seconds\.$"), ("{0} సెకన్లు ముందుకు.", "{0} सेकंड आगे।")),
    (re.compile(r"^Playing (.+)\.$"), ("{0} ప్లే చేస్తున్నాను.", "{0} चला रहा हूँ।")),
    (re.compile(r"^Opening (.+)\.$"), ("{0} ఓపెన్ చేస్తున్నాను.", "{0} खोल रहा हूँ।")),
    (re.compile(r"^(.+) has (\d+) files?\.$"), ("{0} లో {1} ఫైల్స్ ఉన్నాయి.", "{0} में {1} फ़ाइलें हैं।")),
    (re.compile(r"^(.+) has (\d+) files? and (\d+) folders?\.$"),
     ("{0} లో {1} ఫైల్స్, {2} ఫోల్డర్లు ఉన్నాయి.", "{0} में {1} फ़ाइलें और {2} फ़ोल्डर हैं।")),
]


def said_in(reply: str, language: str) -> str:
    """A fast command's English reply in the owner's language, saying what was done."""
    if language not in ("te-IN", "hi-IN") or not reply:
        return reply
    i = 0 if language == "te-IN" else 1
    if reply in SAID_IN:
        return SAID_IN[reply][i]
    for pattern, said in _SAID_PATTERNS:
        if m := pattern.match(reply):
            return said[i].format(*m.groups())
    return DONE_IN[language] if reply in _FAST_OK else reply
PAUSED_IN = {"te-IN": "సరే, {n} నిమిషాలు వినను.", "hi-IN": "ठीक है, {n} मिनट तक नहीं सुनूँगा।"}


# Numbers said in Telugu or Hindi, or English numbers written in their script ('ఫిఫ్టీ పర్సెంట్', 'पचास')
_SAID_NUMBERS = {
    "పది": 10, "ఇరవై": 20, "ముప్పై": 30, "ముప్ఫై": 30, "నలభై": 40, "యాభై": 50, "అరవై": 60, "డెబ్బై": 70,
    "ఎనభై": 80, "తొంభై": 90, "వంద": 100, "సగం": 50, "జీరో": 0, "టెన్": 10, "ట్వంటీ": 20, "థర్టీ": 30, "ఫార్టీ": 40,
    "ఫోర్టీ": 40, "ఫిఫ్టీ": 50, "సిక్స్టీ": 60, "సెవెంటీ": 70, "ఎయిటీ": 80, "ఎయిట్టీ": 80, "నైంటీ": 90,
    "హండ్రెడ్": 100, "ఫుల్": 100, "వన్": 1, "టూ": 2, "త్రీ": 3, "ఫోర్": 4, "ఫైవ్": 5, "సిక్స్": 6, "సెవెన్": 7,
    "ఎయిట్": 8, "నైన్": 9,
    "दस": 10, "बीस": 20, "तीस": 30, "चालीस": 40, "पचास": 50, "साठ": 60, "सत्तर": 70, "अस्सी": 80, "नब्बे": 90,
    "सौ": 100, "आधा": 50, "आधी": 50, "ज़ीरो": 0, "जीरो": 0, "टेन": 10, "ट्वेंटी": 20, "थर्टी": 30, "फोर्टी": 40,
    "फ़िफ्टी": 50, "फिफ्टी": 50, "सिक्सटी": 60, "सेवेंटी": 70, "सेवंटी": 70, "एटी": 80, "नाइंटी": 90, "हंड्रेड": 100,
    "फुल": 100}
_SAID_NUM = r"(?P<n>\d{1,3}|" + "|".join(sorted(_SAID_NUMBERS, key=len, reverse=True)) + ")"
_SAID_LEVEL = re.compile(
    r"(?:వాల్యూమ్|సౌండ్|आवाज़|आवाज|वॉल्यूम|साउंड)(?:ని|ను| को)?\s+(?:.*?\s)?" + _SAID_NUM
    + r"\s*(?:%|పర్సెంట్|పర్సెంటు|శాతం|శాతానికి|परसेंट|प्रतिशत|percent)?\s*(?:కి|కు|కీ| पर| तक| पे)?\s*"
    r"(?:పెట్టు|పెట్టండి|పెట్టేయండి|తగ్గించు|తగ్గించండి|తగ్గియండి|తగ్గించేయండి|పెంచు|పెంచండి|చేయి|చేయండి|చెయ్యి|చేయ్|"
    r"సెట్ \S+|करो|कर दो|कीजिए|करिए|रखो|रख दो|घटाओ|घटा दो|बढ़ाओ|बढ़ा दो|कम करो|कम कर दो)$")
# English said in Telugu letters, verb first: 'డిక్రీస్ వాల్యూమ్ టూ టూ పర్సెంట్' (decrease the volume to two percent)
_SAID_EN_LEVEL = re.compile(
    r"(?:డిక్రీస్|ఇంక్రీస్|సెట్|రెడ్యూస్|చేంజ్|టర్న్)(?: ది)? (?:వాల్యూమ్|సౌండ్)(?: (?:టు|టూ))? " + _SAID_NUM
    + r"\s*(?:%|పర్సెంట్|పర్సెంటు)?$")
_UNMUTE_SAID = re.compile(r"అన్‌?\s?మ్యూట్|अन\s?म्यूट|\bunmute\b", re.IGNORECASE)
_MUTE_SAID = re.compile(r"మ్యూట్|म्यूट|\bmute\b", re.IGNORECASE)
_VIDEO_SAID = re.compile(r"వీడియో|యూట్యూబ్|వీడియో|वीडियो|यूट्यूब|\bvideo\b|\byoutube\b", re.IGNORECASE)
_NTH_SAID = {"ఫస్ట్": 1, "మొదటి": 1, "ఒకటో": 1, "సెకండ్": 2, "రెండో": 2, "రెండవ": 2, "థర్డ్": 3, "మూడో": 3,
             "మూడవ": 3, "ఫోర్త్": 4, "నాలుగో": 4, "నాలుగవ": 4, "ఫిఫ్త్": 5, "ఐదో": 5, "ఐదవ": 5,
             "पहला": 1, "पहली": 1, "फर्स्ट": 1, "फ़र्स्ट": 1, "दूसरा": 2, "दूसरी": 2, "सेकंड": 2, "तीसरा": 3, "तीसरी": 3,  # noqa: E501
             "थर्ड": 3, "चौथा": 4, "चौथी": 4, "पांचवा": 5, "पांचवीं": 5, "पाँचवाँ": 5}
_NTH_VIDEO = re.compile(
    r"^(?:ప్లే\S*\s+|प्ले\s+)?(?:ది\s+|द\s+)?(?P<o>" + "|".join(sorted(_NTH_SAID, key=len, reverse=True)) + r")\s*"
    r"(?:వీడియో|वीडियो)(?:ని|ను|ది)?(?:\s+(?:ప్లే\s*\S*|పెట్టు|పెట్టండి|ఓపెన్\s*\S*|చూపించు|चलाओ|चला दो|"
    r"प्ले\s*\S*(?: दो)?|लगाओ|खोलो))?$")
_NTH_WORD = {1: "first", 2: "second", 3: "third", 4: "fourth", 5: "fifth"}


def spoken_fast(text: str) -> str | None:
    """'వాల్యూమ్ పెంచు' -> 'volume up' (None if it isn't one of the plain commands). 'వీడియో వాల్యూమ్ పెంచు' ->
    'video volume up', so the volume stays on the video. 'వీడియో వాల్యూమ్ ఫిఫ్టీ పర్సెంట్కి తగ్గించండి' -> 'video
    volume to 50'; 'అన్మ్యూట్ ది వీడియో' -> 'unmute the video'; 'ప్లేది ఫస్ట్ వీడియో' -> 'play the first video'."""
    original = " ".join(_SPOKEN_FILLER.sub("", text.strip()).split())
    if len(original.split()) <= 7 and _MUTE_SAID.search(original) and _VIDEO_SAID.search(original):
        return "unmute the video" if _UNMUTE_SAID.search(original) else "mute the video"
    if (nth := _NTH_VIDEO.match(original)) and _NTH_SAID[nth["o"]] in _NTH_WORD:
        return f"play the {_NTH_WORD[_NTH_SAID[nth['o']]]} video"
    target, text = media_volume(text)
    said = " ".join(_SPOKEN_FILLER.sub("", text.strip()).split())
    if level := _SAID_LEVEL.search(said) or _SAID_EN_LEVEL.match(said):
        n = level["n"]
        n = _SAID_NUMBERS.get(n) if not n.isdigit() else int(n)
        if n is not None and 0 <= n <= 100:
            return f"{'video ' if target else ''}volume to {n}"
    english = next((english for pattern, english in SPOKEN_FAST if pattern.match(said)), None)
    if english and target and english in ("volume up", "volume down"):
        return f"video {english}"
    return english



def clean(text: str) -> str:
    t = re.sub(r"[.!?]+$", "", text.strip())
    for _ in range(3):  # "Ok. Can you please open ..." -> "open ..."
        t = re.sub(r"^(?:hey jarvis|jarvis|ok|okay|k|alright|all right|so|now|please|can you|could you|will you)"
                   r"[,.!? ]+", "", t,
                   flags=re.I)
    for _ in range(2):  # "go back, Jarvis, please" -> "go back"
        t = re.sub(r"[,.!? ]+(?:please|jarvis)$", "", t, flags=re.I)
    return t.strip()


def understands(text: str) -> bool:
    """Is this one of the basic commands? (Only checks; runs nothing.)"""
    from app.tools import dialogs

    t = clean(text)
    return bool(dialogs.button_said(t)) or any(pattern.match(t) for pattern, _ in COMMANDS)


async def handle(text: str, fast_only: bool = False) -> str | None:
    """Run a basic command; None if it isn't one (with fast_only: if it isn't one of FAST)."""
    target, text = media_volume(text)
    token = VOLUME_TARGET.set(target or VOLUME_TARGET.get())
    try:
        return await _handle(text, fast_only)
    finally:
        VOLUME_TARGET.reset(token)


async def _handle(text: str, fast_only: bool = False) -> str | None:
    t = clean(text)
    from app.tools import dialogs

    button = dialogs.button_said(t) or dialogs.button_said(text.strip())
    if button:  # "click yes", "అవును నొక్కు", "कैंसल दबाओ": a dialog button, at once
        try:
            r = await dialogs.press_dialog_button(button)
        except Exception as exc:
            log.exception("dialog button failed: %s", t)
            return f"That didn't work: {exc}"
        return r.get("error") or f"Pressed {r.get('pressed', button)}."
    for pattern, handler in COMMANDS:
        m = pattern.match(t)
        if m:
            if fast_only and handler not in FAST:
                return None
            try:
                return await handler(m)
            except Exception as exc:
                log.exception("offline command failed: %s", t)
                return f"That didn't work: {exc}"
    return None


_POINTS_BACK = re.compile(r"\b(?:both|all of them|them|these|those|everything)\b|రెండూ|దోనों|दोनों", re.I)

class OnlineCheck:
    """Can we reach the AI service? Cached briefly so it costs nothing per turn."""

    def __init__(self, host: tuple[str, int] = AI_HOST, timeout: float = 1.5) -> None:
        self.host, self.timeout = host, timeout
        self._value: bool | None = None
        self._checked = 0.0

    def _probe(self) -> bool:
        try:
            socket.create_connection(self.host, timeout=self.timeout).close()
            return True
        except OSError:
            return False

    async def __call__(self) -> bool:
        ttl = 20.0 if self._value else 5.0
        if self._value is None or time.monotonic() - self._checked > ttl:
            self._value = await asyncio.to_thread(self._probe)
            self._checked = time.monotonic()
        return self._value


def _ai_down_messages() -> set[str]:
    try:
        from app.agents.coordinator import OUT_FOR_TODAY, RATE_LIMITED, UNAVAILABLE
    except Exception:  # pragma: no cover - coordinator deps missing
        return set()
    return {m.strip() for table in (RATE_LIMITED, UNAVAILABLE, OUT_FOR_TODAY) for m in table.values()}


STOPPED = {"en-IN": "Stopped.", "hi-IN": "रोक दिया।", "te-IN": "ఆపేశాను."}


def _stops_what_we_started(text: str) -> bool:
    """A plain "stop" ("Jarvis, stop", "ruko", "ఆపు") while something we started keeps going (scrolling).
    Stops it and says True; anything else (or nothing running) is left for the brain."""
    from app.agents.coordinator import is_stop
    from app.tools import browser

    if not browser.is_scrolling() or not is_stop(text):
        return False
    return browser.stop_scrolling()


def local_stop(text: str) -> bool:
    from app.agents.coordinator import is_stop

    return is_stop(text) and not _ONLY_NO.match(text.strip())


LOCKED_HELP = "The laptop is locked, so I can only change the volume or brightness, or pause or skip a song."


async def _locked_laptop(ctx: CallContext) -> bool:
    """Heard by the laptop's own mic while Windows is locked (see app/agents/locked.py)."""
    if ctx.direction != "local" or ctx.from_number != "local":
        return False
    from app.tools._shell import session_locked

    try:
        return await asyncio.to_thread(session_locked)
    except Exception:
        return False


NO_SENDING = {
    "en-IN": "There's no internet, so I can't send messages now.",
    "te-IN": "ఇంటర్నెట్ లేదు, ఇప్పుడు మెసేజ్ పంపలేను.",
    "hi-IN": "इंटरनेट नहीं है, अभी मैसेज नहीं भेज सकता।",
}


def _there_is(name: str) -> bool:
    """Is there really an app, a site or a folder called this?"""
    from app.tools import browser

    return bool(known_folder(name) or browser.known_site(name) or apps.KNOWN_APPS.get(apps.normalize(name))
                or apps.find_app(name))


_ONLY_WAKE = re.compile(r"^(?:hey|hi|hello|ok|okay|హే|హాయ్|हे|हाय)[,.! ]+(?:j[ae]r(?:v|w|r)?[ie]\w*|jair\w+|జా\w*ి\S*స్|జార్విస్|जार्विस|जारिस)[.!? ]*$", re.I)  # noqa: E501
I_LISTEN = ("Yes, I'm listening.", "చెప్పండి, వింటున్నాను.", "जी, बोलिए।")
# en, te, hi
TAUGHT = ("Got it. I'll hear it as {means} from now on.", "సరే. ఇకపై దాన్ని {means} అని తీసుకుంటాను.",
          "ठीक है। अब से मैं इसे {means} समझूँगा।")
LEARNED = ("I've learned {n}: {words}.", "నేను {n} నేర్చుకున్నాను: {words}.", "मैंने {n} सीखे हैं: {words}।")
NONE_LEARNED = ('None yet. Say: I said this, not that.', "ఇంకా ఏమీ లేవు.", "अभी तक कोई नहीं।")
FORGOTTEN = ("Forgotten.", "మర్చిపోయాను.", "भूल गया।")
NOT_LEARNED = ("I hadn't learned that one.", "అది నేను నేర్చుకోలేదు.", "वह मैंने सीखा ही नहीं था।")
_PLAYS = re.compile(r"\b(?:play|playing|put on|search|find|listen)\b", re.I)
_ON_YOUTUBE = re.compile(r"\byou\s?tube\b", re.I)
_LOFI = re.compile(r"\b(?:lo[ -]fi|low[ -]?fi|lo five|low five|lofy|loafy|low fight|la fi|low[ -]?key|lo key)"
                   r"(?= (?:music|songs?|beats|radio|hip)\b)", re.I)
IT_WITHIN = 180.0  # seconds "send it to Ravi" means what was just sent or opened
_ONLY_YES = re.compile(r"^(?:yes|yeah|yep|yes please|go ahead|అవును|हाँ|हां|जी हाँ)(?:[,. ]+(?:jarvis|sir))?[.!\s]*$", re.I)  # noqa: E501
NOTHING_WAITS = ("I'm not waiting for a yes to anything. What should I do?", "ఏ ప్రశ్నా పెండింగ్‌లో లేదు. ఏం చేయమంటారు?",  # noqa: E501
                 "कोई सवाल बाकी नहीं है। क्या करूँ?")
ALL_STOPPED = ("Okay, everything is cancelled.", "సరే, అన్నీ ఆపేశాను.", "ठीक है, सब रोक दिया।")
ONLY_SO_MANY = ("I only listed {n}.", "{n} మాత్రమే ఉన్నాయి.", "सिर्फ़ {n} ही हैं।")
CALLED = ("Okay, {nick} is the chat {chat}.", "సరే, {nick} అంటే {chat} చాట్.", "ठीक है, {nick} मतलब {chat} की चैट।")
WHAT_WAS_IT = ("I don't know what it was before. Say a number.", "ముందు ఎంత ఉందో తెలియదు. నంబర్ చెప్పండి.",
               "पहले कितना था, पता नहीं। नंबर बोलिए।")
PUT_BACK = ("Put {name} back.", "{name} మళ్ళీ అక్కడే పెట్టాను.", "{name} वापस रख दिया।")
CONFIRM_WITHIN = 60.0  # seconds "Close this tab?" waits for its yes
BETWEEN_STEPS = 1.0  # between two commands said together
NOT_THAT = {"en-IN": "I couldn't do that part.", "te-IN": "ఆ భాగం చేయలేకపోయాను.", "hi-IN": "वह हिस्सा नहीं कर पाया।"}
# Nothing to do, and nothing for an AI: "Okay." after "No." (19 Dec: the chat model answered "Hello there").
_JUST_OK = re.compile(r"^(?:ok(?:ay)?|no|nope|yes|yeah|fine|alright|sure|thanks?(?: you)?|thank you|stop|never ?mind|leave it|"  # noqa: E501
                      r"సరే|ఓకే|వద్దు|అవును|కాదు|థాంక్స్|ఆపు|ठीक है|नहीं|हाँ|हां|शुक्रिया|रुको)(?:[,. ]+(?:jarvis|sir))?[.!\s]*$", re.I)  # noqa: E501
_ONLY_NO = re.compile(r"^(?:no|nope|not that|no,? not that|వద్దు|కాదు|అది కాదు|नहीं|वो नहीं)(?:[,. ]+(?:jarvis|sir))?[.!\s]*$", re.I)  # noqa: E501
_ONLY_OKAY = re.compile(r"^(?:ok(?:ay)?|alright|fine|సరే|ఓకే|ठीक है|ओके)(?:[,. ]+(?:jarvis|sir))?[.!\s]*$", re.I)
OKAY = {"en-IN": "Okay.", "te-IN": "సరే.", "hi-IN": "ठीक है।"}


class OfflineFallbackBrain:
    """Brain wrapper: the real brain when it works, basic commands when it can't."""

    def __init__(self, primary, is_online: Callable[[], Awaitable[bool]] | None = None) -> None:
        self.primary = primary
        self.is_online = is_online or OnlineCheck()
        self.ai_down = _ai_down_messages()
        self._last_text = ""  # the latest request, for offline_announce
        self._whatsapp = None
        from app.desktop.workplace import Workplace

        self._guessed: dict[str, tuple[str, float, str]] = {}  # "Did you mean ...?", when, what was heard
        self.place = Workplace()  # the window the owner works in
        self._ask_words: dict[str, float] = {}  # conversation -> when "What should I type?" was asked
        self._closing: dict[str, float] = {}  # conversation -> when "Close this tab?" was asked
        self._last_command: tuple[str, float] | None = None  # for "do it again"

    # ---- what the laptop does by itself, one command at a time ------------------------------------------

    def _knows(self, text: str) -> bool:
        """Could _by_itself do this? (Nothing is run.)"""
        from app.desktop import whatsapp_local, window_words

        t = clean(media_volume(text)[1])
        if laptop_words.local(text):
            return True
        if window_words.window_command(text) or spoken_fast(text):
            return True
        if any(pattern.match(t) and handler in FAST for pattern, handler in COMMANDS):
            return True
        if (chat := whatsapp_local.parse(text)) and chat.kind == "open":
            return True
        knows = getattr(self.primary, "knows", None)
        return bool(callable(knows) and knows(text))

    async def _by_itself(self, ctx: CallContext, text: str, locked: bool) -> str | None:
        """Do one command without any AI and say what happened; None if it isn't one."""
        from app.desktop import whatsapp_local, window_words

        local = ctx.direction == "local"
        named = getattr(self.primary, "workflow_named", None)
        if local and not locked and callable(named) and (done := await named(text)) is not None:
            return done  # "start my development environment": the owner's own steps, without the AI choosing
        if local and (asked := laptop_words.local(text)):
            if locked:
                return LOCKED_HELP
            if (told := await self._doctor(*asked)) is not None:
                return told
        if local and (found := window_words.window_command(text)):
            if locked:
                return LOCKED_HELP
            kind, args = found
            if args.get("action") == "close":
                self._closing[ctx.call_id] = time.monotonic()
                return window_words.CLOSE_TAB[window_words.index(ctx.language)]
            log.info("window command, no AI call: %s -> %s %s", text, kind, args)
            try:
                result = await window_words.run(kind, args)
            except Exception as exc:
                log.exception("window command failed: %s", text)
                result = {"error": f"That didn't work: {exc}"}
            return window_words.reply(kind, args, result, ctx.language)
        fast = await handle(text, fast_only=True)  # "volume up", "go back": no AI call needed
        english = None if fast is not None else spoken_fast(text)  # "వాల్యూమ్ పెంచు", "अगला गाना"
        if english == "battery" and ctx.language in DONE_IN:  # the number, in their language
            fast = await _battery_in(ctx.language)
        elif english:
            fast = await handle(english, fast_only=True)
            if english == "stop listening" and ctx.language in PAUSED_IN and _pause["minutes"]:
                fast = PAUSED_IN[ctx.language].format(n=_pause["minutes"])
            elif fast is not None:
                fast = said_in(fast, ctx.language)
        if fast is not None:
            log.info("fast command, no AI call: %s", text)
            return said_in(fast, ctx.language)
        if local and not locked and (chat := whatsapp_local.parse(text)) and chat.kind == "open":
            return await self.whatsapp().open(ctx.call_id, chat, ctx.language)  # "open daddy chat": no AI needed
        now, asks = getattr(self.primary, "now", None), getattr(self.primary, "asks", None)
        if callable(asks) and asks(text) and not await self.is_online():
            return None  # with no internet nothing is closed or switched off, so it isn't asked either
        return await now(ctx, text) if callable(now) and not locked else None

    async def _doctor(self, what: str, part: str) -> str | None:
        """The System Doctor (app/tools/doctor.py), asked in any of the three languages."""
        from app.tools import diagnostics, doctor

        if what == "scan":
            out = await diagnostics.scan_for_viruses()
            if out.get("scanning") and doctor.index():
                return doctor.FIXES["old_scan"].done[doctor.index()] + "."
            return out.get("summary") or out["error"]
        if what == "fix":
            if question := doctor.ask_again():
                return question
            if part == "it":
                return None  # nothing was checked lately: "it" is something else
        out = await diagnostics.check_laptop(part)
        return out.get("summary") or out["error"]

    async def _answer_to_fix(self, ctx: CallContext, history: list[Turn], text: str) -> AsyncIterator[str]:
        """The yes or no to "I can unmute the sound. Shall I?"."""
        from app.agents.coordinator import clear_answer
        from app.tools import doctor

        last = next((t.text for t in reversed(history) if t.role == "assistant"), "")
        if not doctor.waiting(last) or self._ai_waits(ctx):
            return
        said = clear_answer(text)
        if said is None and (laptop_words.local(text) or ("",))[0] == "fix":
            said = True  # "fix it"
        if said is None:
            return
        if not said:
            doctor.WAITING.update(at=0.0, asked="", fixes=[])
            yield doctor.text("left")
            return
        yield doctor.text("fixing") + " "
        yield (await doctor.fix())["summary"]

    async def _answer_to_close(self, ctx: CallContext, text: str) -> str | None:
        """The yes or no to "Close this tab?"; None if nothing waits or it's something else."""
        asked = self._closing.pop(ctx.call_id, None)
        if asked is None or time.monotonic() - asked > CONFIRM_WITHIN:
            return None
        from app.agents.coordinator import clear_answer
        from app.desktop import window_words

        said = clear_answer(text)
        if said is None:
            return None
        if not said:
            return window_words.KEPT[window_words.index(ctx.language)]
        result = await window_words.run("tab", {"action": "close"})
        return window_words.reply("tab", {"action": "close"}, result, ctx.language)

    def whatsapp(self):
        """WhatsApp from the words alone (app/desktop/whatsapp_local.py), with the real brain's tools."""
        if self._whatsapp is None:
            from app.brain.memory import DEFAULT_USER
            from app.desktop.offline_brain import find_tool
            from app.desktop.whatsapp_local import LocalWhatsApp

            self._whatsapp = LocalWhatsApp(
                lambda name: find_tool(self.primary, name), getattr(self.primary, "memory", None),
                getattr(self.primary, "user_id", DEFAULT_USER))
        return self._whatsapp

    def __getattr__(self, name: str):  # memory, user_id, ... (used for speech key terms)
        return getattr(self.primary, name)

    def opening(self, ctx: CallContext) -> AsyncIterator[BrainOutput]:
        return self.primary.opening(ctx)

    def _running(self, ctx: CallContext) -> bool:
        """A request of the AI still runs in the background, or that can't be told."""
        jobs = getattr(self.primary, "_jobs", None)
        return not isinstance(jobs, dict) or bool(jobs.get(ctx.call_id))

    def _ai_waits(self, ctx: CallContext) -> bool:
        """The AI's own question ("Close Chrome?") is waiting for an answer."""
        get_pending = getattr(self.primary, "_get_pending", None)
        return bool(callable(get_pending) and get_pending(ctx.call_id))

    async def _here(self, ctx: CallContext, text: str) -> str | None:
        """What is said about the window in front: typing, sending or removing it (app/desktop/workplace.py)."""
        from app.desktop import whatsapp_local, window_words, workplace
        from app.tools import share, whatsapp

        asked = self._ask_words.pop(ctx.call_id, None)
        here = workplace.parse(text, chat=self.place.chat, typed=self.place.typed)
        if here is None and asked is not None and time.monotonic() - asked <= workplace.ASK_WITHIN:
            if whatsapp_local._DROP_IT.match(text.strip()):
                return workplace.say("left", ctx.language)
            if not (understands(clean(text)) or spoken_fast(text) or window_words.window_command(text)
                    or whatsapp_local.parse(text)):
                here = workplace.Here("type", text.strip())  # the answer to "What should I type?"
        if (file := share.parse(text)) is not None and (here is None or here.kind not in ("clear", "unsend", "type")):
            said, who = file
            in_chat = self.place.in_whatsapp or re.search(r"whats\s?app|\bchat\b|వాట్సాప్|व्हाट्सएप", text, re.I)
            giving = not re.search(r"\b(?:paste|attach)\b", text, re.I)  # "paste that photo" in Word is Word's
            if (who or whatsapp.opened["chat"]) and (in_chat or giving):
                if not await self.is_online():
                    return NO_SENDING.get(ctx.language, NO_SENDING["en-IN"])
                log.info("a file for WhatsApp, no AI call: %s -> %r", text, said)
                return await self.whatsapp().ask_file(ctx.call_id, said, who or whatsapp.opened["chat"], ctx.language)
        if here is None or (here.kind != "what_to_type" and whatsapp_local.parse(text)):
            return None
        log.info("in %s, no AI call: %s -> %s", self.place.describe() or "the window in front", text, here.kind)
        if here.kind == "what_to_type":
            self._ask_words[ctx.call_id] = time.monotonic()
            return workplace.say("what_to_type", ctx.language)
        sends = here.kind in ("say", "what_to_say", "send_typed")
        if sends and not await self.is_online():  # offline, nothing is ever sent
            return NO_SENDING.get(ctx.language, NO_SENDING["en-IN"])
        if here.kind in ("say", "what_to_say"):
            request = whatsapp_local.Request("send", self.place.chat, here.text, sure=True)
            ask = self.whatsapp().ask_what if here.kind == "what_to_say" else self.whatsapp().ask
            return ask(ctx.call_id, request, ctx.language)
        return await workplace.do(here, self.place, ctx.language)

    def _as_meant(self, text: str) -> str:
        """Small things the speech-to-text gets wrong in a way that only has one meaning here."""
        text = re.sub(r"\b(?:[a-z] ){2,}[a-z]\b", lambda m: m[0].replace(" ", ""), text, flags=re.I)  # "m u m m y"
        text = re.sub(r"[.,]\s*((?:in|on) whats\s?app)\b", r" \1", text, flags=re.I)  # "Open X chat. In WhatsApp."
        if self.place.in_whatsapp or re.search(r"whats\s?app", text, re.I):
            text = re.sub(r"\bchart\b", "chat", text, flags=re.I)
        text = _LOFI.sub("lofi", text) if _PLAYS.search(text) else text  # (28 Dec) nobody plays "low five music"
        if _PLAYS.search(text) and _ON_YOUTUBE.search(text):  # on Spotify it may be the downloaded songs
            text = re.sub(r"\boff\s?line(?= (?:music|songs?|beats)\b)", "lofi", text, flags=re.I)
        # "open downloads folder in File Explorer" opened File Explorer only
        return re.sub(r"(\bfolder) in (?:the |my )?(?:file |windows )?explorer\b", r"\1", text, flags=re.I)

    def _taught(self, ctx: CallContext, history: list[Turn], text: str) -> tuple[str | None, str]:
        """(what to say, _) when a word is taught, listed or forgotten; else (None, the request with taught words put
        right). "I said lofi music, not lovely music" also does the last request again as it was meant."""
        from app.desktop import learned
        from app.tools import whatsapp

        i = {"te": 1, "hi": 2}.get((ctx.language or "en")[:2], 0)
        try:
            said = learned.parse(text)
            if said is None:
                return None, learned.fix(text)
            if said.kind == "list":
                words = learned.known()
                some = "; ".join(f'"{h}" is {m}' for h, m in words[-6:])
                return LEARNED[i].format(n=len(words), words=some) if words else NONE_LEARNED[i], text
            if said.kind in ("forget", "forget_all"):
                return (FORGOTTEN if learned.forget(said.heard) else NOT_LEARNED)[i], text
            people = {learned.tidy(n) for n in (*whatsapp.known_chats(), *whatsapp.NAMES.values())}
            if said.heard in people or self._knows(said.heard):
                return None, text  # a person or a command of its own: right this once, by the AI, never for good
            learned.learn(said.heard, said.means)
            log.info("learned: %r is %r", said.heard, said.means)
            before = next((t.text for t in reversed(history) if t.role == "user"), "")
            if said.kind == "correct" and (meant := learned.fix(before)) != before:
                return None, meant
            return TAUGHT[i].format(means=said.means), text
        except Exception:
            log.exception("the taught words failed")
            return None, text

    def _said_plainly(self, ctx: CallContext, text: str) -> str:
        """A simple command with a false start, words too many or in other letters, as the laptop knows it."""
        from app.desktop import compound, plainly, workplace

        if self._question_waits(ctx):  # an answer stays as it was said
            return text

        def knows(said: str) -> bool:
            return bool(self._knows(said) or compound.split(said, self._knows)
                        or workplace.parse(said, chat=self.place.chat, typed=self.place.typed))

        plain = plainly.plainly(text, knows, plainly.last_level())
        if plain != text:
            log.info("%r is %r", text, plain)
        return plain

    def _makes_sense(self, text: str) -> bool:
        """Does this mean something to Jarvis as it is?"""
        from app.agents.tool_words import hinted
        from app.desktop import workplace

        return bool(self._knows(text) or understands(clean(text)) or hinted(text) or _ONLY_OKAY.match(text.strip())
                    or _ONLY_NO.match(text.strip()) or _JUST_OK.match(text.strip())
                    or workplace.parse(text, chat=self.place.chat, typed=self.place.typed))

    def _as_heard(self, ctx: CallContext, history: list[Turn], text: str) -> tuple[str, str | None]:
        """(the request, None), with a command that was heard wrong put right; or (text, "Did you mean ...?")."""
        from app.agents.coordinator import clear_answer
        from app.desktop import learned, misheard
        from app.tools import whatsapp

        guess, at, as_said = self._guessed.pop(ctx.call_id, ("", 0.0, ""))
        last = next((t.text for t in reversed(history) if t.role == "assistant"), "").rstrip()
        if guess and time.monotonic() - at <= CONFIRM_WITHIN:
            said = clear_answer(text)
            if said:
                if guess not in misheard.ASKED.replace("\n", "|").split("|"):
                    learned.learn(as_said, guess, anywhere=False)  # the same words again: done without the question
                return guess, None
            if said is False:  # a chat we don't know yet may really be called that
                return (as_said, None) if guess.endswith(" chat") else (text, misheard.say("again", ctx.language))
        if last.endswith(("?", "？")) or self._ai_waits(ctx):
            return text, None  # an answer, a name...: theirs to say as they like
        opens = re.match(r"\W*(?:(?:ok|okay|now|please|jarvis)\W+)*open\b", text, re.I)
        if not misheard.known_slip(text) and not opens and self._makes_sense(text):
            return text, None
        if _POINTS_BACK.search(text):  # "now close both": about what was just done, never a misheard app (26 Dec)
            return text, None
        try:
            chats = [*dict.fromkeys([*whatsapp.known_chats(), *whatsapp.NAMES.values()])]
            found = misheard.meant(text, chats, _there_is)
        except Exception:
            log.debug("guessing a misheard command failed", exc_info=True)
            return text, None
        if found is None:
            return text, None
        log.info("heard %r, taken for %r%s", text, found.phrase, "" if found.sure else ": asking")
        if found.sure:
            return found.phrase, None
        self._guessed[ctx.call_id] = (found.phrase, time.monotonic(), text)
        return text, misheard.say("ask", ctx.language, phrase=found.phrase)

    async def respond(self, ctx: CallContext, history: list[Turn], user_text: str) -> AsyncIterator[BrainOutput]:
        """_respond, in the window the owner works in (it stays the one until they say otherwise)."""
        if ctx.direction != "local" or await _locked_laptop(ctx):
            async for out in self._respond(ctx, history, user_text):
                yield out
            return
        from app.agents.coordinator import WORKING_IN

        await self.place.hold(user_text)
        user_text = self._as_meant(user_text)
        if not self._question_waits(ctx):
            taught, user_text = self._taught(ctx, history, user_text)
            if taught:
                yield taught
                return
        if _ONLY_WAKE.match(user_text.strip()):  # "Hey jarice" while it listens: no AI, and no "how can I help with your code"  # noqa: E501
            yield I_LISTEN[{"te": 1, "hi": 2}.get((ctx.language or "en")[:2], 0)]
            return
        user_text = self._said_plainly(ctx, user_text)
        before, waited = recent.count(), self._question_waits(ctx)
        done, user_text = await self._follow(ctx, history, user_text)
        if done is not None:
            recent.look()  # the file just opened is "it" now, not the list it came from
            yield done
            await self.place.settle(user_text)
            return
        user_text, question = await asyncio.to_thread(self._as_heard, ctx, history, user_text)
        if question:
            yield question
            return
        WORKING_IN.set(self.place.describe())
        try:
            async for out in self._respond(ctx, history, user_text):
                yield out
        finally:
            recent.look()
            if not waited and not (_ONLY_OKAY.match(user_text.strip()) or _ONLY_NO.match(user_text.strip())):
                # for "do it again": this request if it did something, else nothing (never an older one)
                here = workplace.parse(user_text, chat=self.place.chat, typed=self.place.typed)
                did = recent.count() > before or self._knows(user_text) or (here is not None and here.kind == "type")
                self._last_command = (user_text, recent.clock()) if did else None
            await self.place.settle(user_text)

    def _question_waits(self, ctx: CallContext) -> bool:
        """Some question of ours waits for its answer: the next words are for that."""
        now = time.monotonic()
        return bool(self._ai_waits(ctx) or self.whatsapp().waits(ctx.call_id) or ctx.call_id in self._ask_words
                    or any(now - at <= CONFIRM_WITHIN for at in (self._closing.get(ctx.call_id, float("-inf")),
                                                                  self._guessed.get(ctx.call_id, ("", float("-inf")))[1])))  # noqa: E501

    async def _follow(self, ctx: CallContext, history: list[Turn], text: str) -> tuple[str | None, str]:
        """(what was done or asked, text) for a follow-up done here, else (None, the request to go on with)."""
        from app.desktop import follow_up
        from app.tools import whatsapp

        follow = follow_up.parse(text)
        if follow is None:
            return None, text
        recent.look()
        i = {"te": 1, "hi": 2}.get((ctx.language or "en")[:2], 0)
        if follow.kind == "cancel_all":
            return self._cancel_all(ctx, i), text
        if follow.kind == "say_again":
            said = next((t.text for t in reversed(history) if t.role == "assistant"), "").strip()
            return said or None, text
        if self._question_waits(ctx):
            return None, text
        if follow.kind == "again":
            at = recent.when("message")
            command, then = self._last_command or ("", float("-inf"))
            if re.search(r"\bmore$|కొంచెం$|थोड़ा$|और$", follow_up.tidy(text), re.I) and not self._knows(command):
                return None, text  # "more" after an answer: more of the answer, the AI's
            if command and then >= at and recent.clock() - then <= recent.REMEMBER:
                log.info("again: %s", command)
                return None, command
            if recent.clock() - at > IT_WITHIN:
                return None, text
            follow = follow_up.Follow("same_to", (recent.last("message") or {}).get("to", ""))
        if follow.kind == "undo":
            return await self._undo(text, i)
        if follow.kind == "close_it":
            return None, f"close {recent.last('app')}" if recent.newest("app", "site", "file", "chat") == "app" else text  # noqa: E501
        if follow.kind == "search_there":
            on = " on youtube" if re.search(r"you\s?tube", str(recent.last("site") or ""), re.I) else ""
            return None, f"search for {follow.text}{on}"
        if follow.kind == "nth":
            if recent.newest("found", "search", "site") != "found":
                return None, text
            listed = recent.last("found")
            if follow.number > len(listed):
                return ONLY_SO_MANY[i].format(n=len(listed)), text
            out = await files.open_file(str(listed[follow.number - 1]))
            return said_in(_done(out, f"Opening {out.get('opened')}."), ctx.language), text
        if follow.kind == "nickname":
            chat = whatsapp.opened["chat"] if re.fullmatch(r"this|the open|this whats\s?app", follow.text, re.I) else follow.text  # noqa: E501
            if not chat:
                return None, text
            whatsapp.save_nickname(follow.name, chat)
            return CALLED[i].format(nick=follow.name, chat=chat), text
        return await self._give(ctx, follow), text

    async def _give(self, ctx: CallContext, follow) -> str | None:
        """"The same to Daddy", "send it to Ravi", "tell him ...": the question to ask, or None (the AI's)."""
        what, name = None, follow.name
        if follow.kind == "to_them":
            person = recent.last("person")
            if self.place.chat or not person or re.match(r"(?:the |that )?(?:same|it|that|this)\b", follow.text, re.I):
                return None
            what, name = {"text": follow.text}, person
        elif follow.kind == "same_to":
            what = recent.last("message")
        elif follow.kind == "it_to" and (kind := recent.newest("message", "file", "found")):
            if recent.clock() - recent.when(kind) <= IT_WITHIN:
                found = recent.last(kind)
                if kind == "found" and len(found) > 1:
                    return self.whatsapp().ask_which(ctx.call_id, found, name, ctx.language)
                if kind != "message":
                    found = {"file": str(found[0] if kind == "found" else found)}
                what = found
        elif follow.kind == "link_to" and (link := recent.last("link")):
            what = {"text": link["url"], "shown": f"the YouTube link for {link['of']}"}
        if not what or not name:
            return None
        if not await self.is_online():
            return NO_SENDING.get(ctx.language, NO_SENDING["en-IN"])
        log.info("a follow-up, no AI call: %s", follow.kind)
        if what.get("file"):
            return await self.whatsapp().ask_file(ctx.call_id, what["file"], name, ctx.language)
        request = whatsapp_local.Request("send", name, what.get("text", ""), shown=what.get("shown", ""), sure=True)
        return self.whatsapp().ask(ctx.call_id, request, ctx.language)

    def stop_everything(self, call_id: str) -> None:
        """The tray's emergency stop (LocalAssistant.emergency_stop): as "cancel everything", without a word."""
        from types import SimpleNamespace

        self._cancel_all(SimpleNamespace(call_id=call_id), 0)

    def _cancel_all(self, ctx: CallContext, i: int) -> str:
        """No question of ours waits any more, and nothing of ours keeps running."""
        from app.tools import browser, doctor

        self.whatsapp().drop(ctx.call_id)
        for waiting in (self._guessed, self._closing, self._ask_words, getattr(self.primary, "_pending", {})):
            waiting.pop(ctx.call_id, None)
        doctor.WAITING.update(at=0.0, asked="", fixes=[])
        stop = getattr(self.primary, "stop_background", None)
        if callable(stop):
            stop(ctx.call_id)
        browser.stop_scrolling()
        return ALL_STOPPED[i]

    async def _undo(self, text: str, i: int) -> tuple[str | None, str]:
        """The change of just now taken back: the volume, the brightness, or a moved file. Anything else: as before."""
        from app.desktop import plainly

        level, moved = plainly.put_back(), files._last_change.get("at")
        if level and (moved is None or level[1] > moved):
            return (None, level[0]) if level[0] else (WHAT_WAS_IT[i], text)
        if moved is not None and time.monotonic() - moved <= IT_WITHIN:
            out = await files.undo_file_change()
            return out.get("error") or PUT_BACK[i].format(name=out.get("name", "it")), text
        return None, text

    async def _respond(self, ctx: CallContext, history: list[Turn], user_text: str) -> AsyncIterator[BrainOutput]:
        self._last_text = user_text
        from app.tools import doctor

        doctor.LANGUAGE.set(ctx.language or "en-IN")  # what the doctor finds is said in it
        if _stops_what_we_started(user_text):  # "stop" while it scrolls: stop that, at once, no AI call
            stop_running = getattr(self.primary, "stop_background", None)
            if callable(stop_running):
                stop_running(ctx.call_id)  # a request running in the background stops too
            yield STOPPED.get(ctx.language, STOPPED["en-IN"])
            return
        locked = await _locked_laptop(ctx)  # notes, apps, screenshots: not for a voice at the locked laptop
        from app.desktop import compound, whatsapp_local

        chat = None
        if ctx.direction == "local" and not locked:  # a "yes" to what this brain asked itself
            fixed = False
            async for said in self._answer_to_fix(ctx, history, user_text):
                fixed = True
                yield said
            if fixed:
                return
            done = await self._answer_to_close(ctx, user_text)
            done = done or await self.whatsapp().answer(ctx.call_id, user_text, ctx.language)
            if done is not None:
                yield done
                return
            chat = whatsapp_local.parse(user_text)
            if not self._ai_waits(ctx):
                last = next((t.text for t in reversed(history) if t.role == "assistant"), "")
                if _ONLY_OKAY.match(user_text.strip()) and not last.rstrip().endswith(("?", "？")):
                    yield OKAY.get(ctx.language, OKAY["en-IN"])  # 19 Dec: the AI was asked for a "Sure, sir."
                    return
                if _ONLY_YES.match(user_text.strip()) and last and not last.rstrip().endswith(("?", "？")):
                    yield NOTHING_WAITS[{"te": 1, "hi": 2}.get((ctx.language or "en")[:2], 0)]  # never a yes to an old question  # noqa: E501
                    return
                if _ONLY_NO.match(user_text.strip()) and last and not last.rstrip().endswith(("?", "？")):
                    from app.desktop import workplace  # 19 Dec: "No." made the AI open another folder

                    yield workplace.say("instead", ctx.language)
                    return
                if chat is not None and chat.kind == "send" and self.place.in_whatsapp:
                    chat.sure = True  # WhatsApp is in front: it's a WhatsApp message
                if (done := await self._here(ctx, user_text)) is not None:
                    yield done
                    return
                if local_stop(user_text) and not self._running(ctx):
                    yield OKAY.get(ctx.language, OKAY["en-IN"])  # nothing of ours is running: no AI for that
                    return
        steps = compound.split(user_text, self._knows) if ctx.direction == "local" else []
        if steps:  # "open downloads. scroll": one after the other
            log.info("%d commands in one: %s", len(steps), " | ".join(steps))
            for n, step in enumerate(steps):
                if n:
                    await asyncio.sleep(BETWEEN_STEPS)  # let the window of the step before come up
                yield (await self._by_itself(ctx, step, locked) or NOT_THAT.get(ctx.language, NOT_THAT["en-IN"])) + " "
            return
        if first := said_first(user_text):
            yield first + " "
        done = await self._by_itself(ctx, user_text, locked)
        if done is None and chat is not None and chat.kind == "send" and chat.sure and await self.is_online():
            done = self.whatsapp().ask(ctx.call_id, chat, ctx.language)  # read back; sent on a yes
        if done is not None:
            yield done
            return
        if not await self.is_online():
            if chat is not None and chat.kind == "send":  # offline, nothing is ever sent
                yield NO_SENDING.get(ctx.language, NO_SENDING["en-IN"])
                return
            said = await handle(user_text, fast_only=locked)
            offline_brain = getattr(self.primary, "offline_reply", None)  # the rules of offline_brain.py
            if said is None and not locked and callable(offline_brain):
                said = await offline_brain(ctx, user_text)
            yield said or (LOCKED_HELP if locked else OFFLINE_HELP_IN.get(ctx.language, OFFLINE_HELP))
            return
        first = True
        async for chunk in self.primary.respond(ctx, history, user_text):
            if first and isinstance(chunk, str) and chunk.strip() in self.ai_down:
                if _JUST_OK.match(user_text.strip()):
                    yield OKAY.get(ctx.language, OKAY["en-IN"])
                    return
                if chat is not None and chat.kind == "send":  # no AI could: read it back, then send on a yes
                    yield self.whatsapp().ask(ctx.call_id, chat, ctx.language)
                    return
                local = await handle(user_text, fast_only=locked)  # AI is down: maybe we can do it ourselves
                yield local or self._no_ai(chunk, user_text, ctx.language)
                return
            if first and isinstance(chunk, str) and ctx.direction == "local":
                self.whatsapp().asked_by_the_ai(ctx.call_id, chunk)  # its own "Should I send ...?" waits for the yes
            first = False
            yield chunk

    def _no_ai(self, message: str, said: str, language: str) -> str:
        """A request nobody could do: "I couldn't do that", not only "the AI is at its limit"."""
        from app.agents.coordinator import OUT_FOR_TODAY, RATE_LIMITED
        from app.agents.honesty import AT_LIMIT
        from app.desktop.offline_chat import asks_to_act

        if message.strip() in {*OUT_FOR_TODAY.values(), *RATE_LIMITED.values()} and asks_to_act(said):
            return AT_LIMIT.get(language, AT_LIMIT["en-IN"])
        return message

    def offline_announce(self, announce: Callable):
        """Wraps the real brain's announce. A slow request finishes in the background and its result
        is announced later; if that result is "the AI is down", do the request with the offline
        commands instead when it is one of them ("open settings", "volume to 100")."""

        def wrapped(text: str, language: str | None = None):
            request = self._last_text
            if text.strip() not in self.ai_down or not request:
                return announce(text, language)

            async def fallback() -> None:
                local = await handle(request)
                out = announce(local or text, language)
                if asyncio.iscoroutine(out):
                    await out

            return asyncio.ensure_future(fallback())

        return wrapped

    async def summarize(self, ctx: CallContext, history: list[Turn]) -> CallResult:
        try:
            return await self.primary.summarize(ctx, history)
        except Exception as exc:
            log.warning("summary failed (offline?): %s", exc)
            return CallResult(summary="Session ended (summary unavailable offline).", outcome="completed")
