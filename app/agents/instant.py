"""Instant replies: skip the second Gemini call for simple commands (in English, Telugu and Hindi).

A command like "open YouTube" normally costs two LLM round-trips: one to pick the tool, one to turn
the tool's result into a sentence ("Opening YouTube."). For the simple tools below the sentence is
predictable, so it is written here from the tool's arguments and result instead (saves 1-4 s).

Each function returns the sentence, or None to let the LLM write the reply as usual (an error, a
note to explain, anything unexpected).
"""

from __future__ import annotations

from collections.abc import Callable
from typing import Any

Reply = Callable[[dict[str, Any], dict[str, Any]], "str | None"]


def _clean(result: dict) -> bool:
    return isinstance(result, dict) and not result.get("error") and not result.get("note")


def _where(folder: str) -> str:
    """'D:\\Pictures\\Screenshots' -> 'Pictures, Screenshots' (said, not spelled out)."""
    from pathlib import PureWindowsPath

    parts = PureWindowsPath(folder).parts[-2:] if folder else ()
    return ", ".join(p for p in parts if not p.endswith(("\\", ":"))) or "your Screenshots folder"


def _browser(result: dict) -> str:
    b = result.get("browser")
    return f" in {b.title()}" if isinstance(b, str) and b and b != "default" else ""


# After the owner's yes: "Sent it to ...", in the tool's own words
SENDS = {"send_whatsapp_to", "send_whatsapp", "send_whatsapp_file"}

INSTANT_REPLIES: dict[str, Reply] = {
    "send_whatsapp_to": lambda a, r: r.get("not_seen") or f"Sent it to {r['sent_whatsapp_to']}."
    if r.get("sent_whatsapp_to") else None,
    "send_whatsapp_file": lambda a, r: r.get("not_seen") or f"Sent {r['said']} to {r['sent_whatsapp_to']}."
    if r.get("sent_file") else None,
    "send_whatsapp": lambda a, r: r.get("not_seen") or "Sent it." if r.get("sent_whatsapp_to") else None,
    "type_text": lambda a, r: (f'Typed "{a["text"]}".' if len(a.get("text", "")) <= 60 else "Typed it.")
    if r.get("typed_characters") and a.get("text") and not r.get("not_done") else None,
    "clear_typed_text": lambda a, r: ("I emptied the message box. A message that was already sent, I can't "
                                       "delete." if r.get("emptied") else "Removed what was typed.")
    if r.get("removed") else None,
    "open_app": lambda a, r: f"Opening {r['opened']}." if r.get("opened") else None,
    "close_app": lambda a, r: f"Closed {r['closed']}." if r.get("closed") else None,
    "switch_to_app": lambda a, r: f"Switched to {a.get('name') or 'it'}." if r.get("switched_to") else None,
    "open_website": lambda a, r: f"Opening {a.get('site', 'it')}{_browser(r)}." if r.get("opened") else None,
    "web_search": lambda a, r: f"Searching for {a['query']}{_browser(r)}." if a.get("query") else None,
    "play_youtube": lambda a, r: f"Playing {a['query']} on YouTube{_browser(r)}." if a.get("query") else None,
    "set_volume": lambda a, r: f"Volume set to {r['volume']}." if "volume" in r else None,
    "change_volume": lambda a, r: ("The video was already at full volume, so I turned the laptop up."
                                   if r.get("laptop_up") else
                                   "Turned it up." if r.get("changed_by", 0) > 0 else "Turned it down.")
    if "changed_by" in r else None,
    "toggle_mute": lambda a, r: "Done." if r.get("toggled_mute") else None,
    "set_brightness": lambda a, r: f"Brightness set to {r['brightness']}." if "brightness" in r else None,
    "set_reminder": lambda a, r: f"Reminder set for {r['when']}: {a.get('text', '').strip()}."
    if r.get("when") and a.get("text", "").strip() else None,
    "set_alarm": lambda a, r: f"Alarm set for {r['when']}." if r.get("when") else None,
    "open_email": lambda a, r: "Opening that email." if r.get("opened_email") else None,
    "send_to_my_phone": lambda a, r: "Sent to your phone." if r.get("sent_to_phone") else None,
    "open_browser_profile": lambda a, r: f"Opening {r['opened'].title()} in the {r['profile']} profile."
    if r.get("opened") and r.get("profile") else None,
    "open_file": lambda a, r: f"Opening {r['opened']}." if r.get("opened") else None,
    "lock_screen": lambda a, r: "Locked." if r.get("locked") else None,
    "take_screenshot": lambda a, r: f"Screenshot saved in {_where(r.get('folder', ''))}"
    + (" and copied." if r.get("copied") else ".")
    if r.get("saved") else None,
    "battery_status": lambda a, r: (f"Battery is at {r['percent']}%" + (", charging." if r.get("charging") else
                                    f", about {r['time_left']} left." if r.get("time_left") else "."))
    if r.get("battery") and "percent" in r and not r.get("note") else None,
    "send_file_to_my_phone": lambda a, r: f"Sent {r['sent_to_phone']} to your phone."
    if r.get("sent_to_phone") else None,
    "self_check": lambda a, r: r.get("summary"),
    "check_laptop": lambda a, r: r.get("summary"),
    "fix_laptop": lambda a, r: r.get("summary"),
    "scan_for_viruses": lambda a, r: r.get("summary"),
    "open_settings": lambda a, r: f"Opening {r['opened']}." if r.get("opened") else None,
    "open_jarvis_log": lambda a, r: "Opening my log." if r.get("opened") else None,
    "what_went_wrong": lambda a, r: r.get("summary"),
    "stop_listening": lambda a, r: (f"Okay, I won't listen for {r['not_listening_for_minutes']} minutes. "
                                    "Unmute me from the tray icon to start sooner.")
    if r.get("not_listening_for_minutes") else None,
    "quit_jarvis": lambda a, r: "Goodbye, sir." if r.get("quitting") else None,
    "play_shown_video": lambda a, r: f"Playing {r['playing']}." if r.get("playing") else None,
    "press_dialog_button": lambda a, r: f"Pressed {r['pressed']}." if r.get("pressed") else None,
    "video_control": lambda a, r: {"rewind": f"Back {r.get('seconds', 10)} seconds.",
                                   "forward": f"Forward {r.get('seconds', 10)} seconds.",
                                   "restart": "From the start.", "previous_video": "Previous one.",
                                   "next_video": "Next one.", "play_pause": "Done.", "mute": "Muted the video.",
                                   "unmute": "Unmuted the video."}.get(r.get("done")),
    "add_todo": lambda a, r: f"Added {r['added_todo']} to your to-do list." if r.get("added_todo")
    else f"{r['already_on_list']} is already on your to-do list." if r.get("already_on_list") else None,
    "add_note": lambda a, r: "Noted." if r.get("saved_note") else None,
    "set_bluetooth": lambda a, r: f"Bluetooth is {r['Bluetooth']}." if r.get("Bluetooth") in ("on", "off") else None,
    "list_reminders": lambda a, r: _reminders(r.get("reminders")),
    "disk_space": lambda a, r: _drives(r.get("drives")),
}
# Results said in English only: in Telugu / Hindi the LLM words them (a fixed "done" would hide them).
ENGLISH_ONLY = {"self_check", "list_reminders", "disk_space", "what_went_wrong", "scan_for_viruses"}
IN_THEIR_LANGUAGE = {"check_laptop", "fix_laptop"}  # the tool's own summary already is
SAY_AT_MOST = 3  # more reminders than this: the LLM groups them instead of a long list


def _reminders(items) -> str | None:
    if not isinstance(items, list):
        return None
    if not items:
        return "You have no reminders."
    if len(items) > SAY_AT_MOST:
        return None
    said = [f"{i['text']}, {i['when']}" if i.get("kind") != "alarm" else f"an alarm {i['when']}" for i in items]
    if len(items) == 1:
        return f"You have one reminder: {said[0]}."
    return f"You have {len(items)} reminders: " + "; ".join(said) + "."


def _drives(drives) -> str | None:
    if not isinstance(drives, list) or not drives or any(d.get("note") for d in drives):
        return None  # a nearly full drive: the LLM offers to help clear it
    return "Free space: " + "; ".join(f"{d['drive']} {d['free_gb']:g} GB of {d['total_gb']:g} GB" for d in drives) + "."

# Telugu / Hindi (Jai Surya): a short fixed sentence too, so a command said in Telugu doesn't wait
# for one more Gemini call. Names stay as said ("YouTube ఓపెన్ చేశాను"); anything else is "done".
OPENED = {"te-IN": "{} ఓపెన్ చేశాను.", "hi-IN": "{} खोल दिया।"}
PLAYING = {"te-IN": "YouTube లో {} ప్లే చేస్తున్నాను.", "hi-IN": "YouTube पर {} चला रहा हूँ।"}
DONE = {"te-IN": "సరే, అయిపోయింది.", "hi-IN": "ठीक है, हो गया।"}
BATTERY = {"te-IN": "బ్యాటరీ {}% ఉంది.", "hi-IN": "बैटरी {}% है।"}


def _localized(call: Any, result: dict, language: str) -> str:
    a = call.args or {}
    if call.name in IN_THEIR_LANGUAGE:
        return result["summary"]
    if result.get("not_seen"):
        from app.tools.whatsapp import NOT_SEEN

        return NOT_SEEN[language]
    if call.name == "open_website" and a.get("site"):
        return OPENED[language].format(a["site"])
    if call.name == "open_app" and result.get("opened"):
        return OPENED[language].format(result["opened"])
    if call.name == "open_browser_profile":
        return OPENED[language].format(f"{result['opened'].title()} ({result['profile']})")
    if call.name == "play_youtube" and a.get("query"):
        return PLAYING[language].format(a["query"])
    if call.name == "open_file":
        return OPENED[language].format(result["opened"])
    if call.name == "battery_status":
        return BATTERY[language].format(result["percent"])
    return DONE[language]

# Words that mean the owner asked for more than one thing: then the LLM must plan the rest.
MULTI_STEP = (" and ", " then ", " also ", " after ", " before ", " if ", " when ", " but ",
              " aur ", " phir ", " tarvatha ", " taruvatha ",  # Hindi / Telugu typed in English letters
              " और ", " फिर ", " बाद ", " మరియు ", "తర్వాత", "తరువాత", " కూడా ")


def single_request(text: str) -> bool:
    t = f" {text.lower()} "
    return not any(w in t for w in MULTI_STEP)


def instant_reply(calls: list[tuple[Any, dict]], language: str = "en-IN") -> str | None:
    """One sentence for these (call, result) pairs, or None if the LLM should reply."""
    localized = language in DONE
    if not language.startswith("en") and not localized:
        return None
    parts = []
    for call, result in calls:
        make = INSTANT_REPLIES.get(call.name)
        if make is None or not _clean(result) or (localized and call.name in ENGLISH_ONLY):
            return None
        try:
            sentence = make(call.args or {}, result)
        except (KeyError, TypeError, ValueError):
            return None
        if not sentence:
            return None
        parts.append(_localized(call, result, language) if localized else sentence)
    if localized:
        parts = list(dict.fromkeys(parts))  # "done. done." -> "done."
    return " ".join(parts) if parts else None
