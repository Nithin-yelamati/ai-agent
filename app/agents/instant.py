"""Instant replies: skip the second Gemini call for simple commands (in English, Telugu and Hindi).

A command like "open YouTube" normally costs two LLM round-trips: one to pick the tool, one to turn
the tool's result into a sentence ("Opening YouTube."). For the simple tools below the sentence is
predictable, so it is written here from the tool's arguments and result instead (saves 1-4 s).

Each function returns the sentence, or None to let the LLM write the reply as usual (an error, a
note to explain, anything unexpected).
"""

from __future__ import annotations

import re
from collections.abc import Callable
from typing import Any

Reply = Callable[[dict[str, Any], dict[str, Any]], "str | None"]


_NEEDS_READING = re.compile(r"\b(?:read|say|said|what|any|new|last|latest|tell|summar\w+|reply|replied|messages?)\b|చదువు|ఏం|ఏమ|పంప|पढ़|क्या|बता", re.I)  # noqa: E501
# Opening, switching or copying is often only the first step.
_FIRST_STEPS = {"open_app", "switch_to_app", "open_website", "open_folder", "open_file", "open_browser_profile", "press_shortcut",  # noqa: E501
                "read_whatsapp", "open_whatsapp_chat", "cut_or_copy_file", "switch_tab_to", "take_screenshot"}
_MORE = re.compile(
    r"\b(?:type|write|send|paste|click|press|scroll|read|search|tell|message|reply|delete|rename|move|comment|post|fill|download|summari[sz]e|"  # noqa: E501
    r"how many|what|which)\b|టైప్|రాయ|పంప|పేస్ట్|నొక్క|స్క్రోల్|చదువు|వెతుకు|ఏం|టైప|टाइप|लिख|भेज|पेस्ट|दबा|स्क्रॉल|पढ़|खोज|क्या", re.I)  # noqa: E501


def more_to_do(names: list[str], said: str) -> bool:
    """Was this only the first step of what was asked?"""
    words = said or ""
    if set(names) & {"press_shortcut"}:
        words = re.sub(r"\b(?:paste|press|copy|cut)\b|పేస్ట్|నొక్క|पेस्ट|दबा", "", words, flags=re.I)
    if set(names) & {"cut_or_copy_file"}:
        words = re.sub(r"\bwhich\b", "", words, flags=re.I)
    return bool(set(names) & _FIRST_STEPS) and bool(_MORE.search(words))


def _only_opens() -> bool:
    from app.agents.base import SAID

    return not _NEEDS_READING.search(SAID.get())


def _folder(path: str) -> str:
    from pathlib import PureWindowsPath

    return PureWindowsPath(path).name or str(path)


def _clean(result: dict) -> bool:
    return isinstance(result, dict) and not result.get("error") and (not result.get("note") or bool(result.get("deleted")))  # noqa: E501


def _where(folder: str) -> str:
    """'D:\\Pictures\\Screenshots' -> 'Pictures, Screenshots' (said, not spelled out)."""
    from pathlib import PureWindowsPath

    parts = PureWindowsPath(folder).parts[-2:] if folder else ()
    return ", ".join(p for p in parts if not p.endswith(("\\", ":"))) or "your Screenshots folder"


def _browser(result: dict) -> str:
    b = result.get("browser")
    return f" in {b.title()}" if isinstance(b, str) and b and b != "default" else ""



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
    "new_folder": lambda a, r: f"Made the folder {r['made_folder']}." if r.get("made_folder") else None,
    "copy_file": lambda a, r: f"Copied {r['copied']} to {_folder(r['to'])}." if r.get("copied") and r.get("to") else None,  # noqa: E501
    "move_file": lambda a, r: f"Moved {r['moved']} to {_folder(r['to'])}." if r.get("moved") and r.get("to") else None,
    "paste_file": lambda a, r: f"Pasted {r['moved']} in {_folder(r['to'])}." if r.get("moved") and r.get("to") else None,  # noqa: E501
    "rename_file": lambda a, r: f"Renamed it to {r['to']}." if r.get("renamed") and r.get("to") else None,
    "delete_file": lambda a, r: f"Deleted {r['deleted']}. It's in the Recycle Bin." if r.get("deleted") else None,
    "undo_file_change": lambda a, r: f"Put {r['name']} back." if r.get("undone") and r.get("name") else None,
    "cancel_shutdown": lambda a, r: "Cancelled." if r.get("cancelled") else None,
    "click_on_screen": lambda a, r: f"Clicked {r['clicked']}." if r.get("clicked") else None,
    "social_action": lambda a, r: f"{r['done'][:1].upper()}{r['done'][1:]}."
    if isinstance(r.get("done"), str) and r.get("checked") is not False else None,
    "complete_todo": lambda a, r: f"Ticked off {r['completed']}." if r.get("completed") else None,
    "remove_todo": lambda a, r: f"Took {r['removed']} off your list." if r.get("removed") else None,
    "cancel_reminder": lambda a, r: f"Cancelled {r['cancelled']}." if isinstance(r.get("cancelled"), str) else None,
    "snooze_reminder": lambda a, r: f"Again {r['when']}." if r.get("snoozed") and r.get("when") else None,
    "open_folder": lambda a, r: f"Opened {r['opened']}." if r.get("opened") else None,
    "scroll_window": lambda a, r: f"Scrolled {r['scrolled']}." if r.get("scrolled") else None,
    "press_shortcut": lambda a, r: {"copy": "Copied.", "cut": "Cut it.", "paste": "Pasted.", "undo": "Undone.", "redo": "Redone.",  # noqa: E501
                                    "save": "Saved.", "select_all": "Selected everything."}.get(r.get("pressed")),
    "browser_control": lambda a, r: {"go_back": "Gone back.", "go_forward": "Gone forward.", "reload": "Reloaded.",
                                     "new_tab": "New tab open.", "next_tab": "Next tab.", "previous_tab": "Previous tab.",  # noqa: E501
                                     "scroll_down": "Scrolled down.", "scroll_up": "Scrolled up.", "zoom_in": "Zoomed in.",  # noqa: E501
                                     "zoom_out": "Zoomed out.", "pause": "Paused.", "next_track": "Next one.",
                                     "previous_track": "Previous one."}.get(r.get("done")),
    "cut_or_copy_file": lambda a, r: f"Copied {r['copied']}." if r.get("copied") else f"Cut {r['cut']}." if r.get("cut") else None,  # noqa: E501
    "read_whatsapp": lambda a, r: f"Opened the chat with {a.get('name') or r['opened_chat']}."
    if r.get("opened_chat") and _only_opens() else None,
    "open_whatsapp_chat": lambda a, r: "Opened the chat." if r.get("opened_chat_with") else None,
    "open_app": lambda a, r: f"Opening {r['opened']}." if r.get("opened") else None,
    "close_app": lambda a, r: f"Closed {r['closed']}." if r.get("closed") else None,
    "switch_to_app": lambda a, r: f"Switched to {a.get('name') or 'it'}." if r.get("switched_to") else None,
    "open_website": lambda a, r: f"Opening {a.get('site', 'it')}{_browser(r)}." if r.get("opened") else None,
    "web_search": lambda a, r: f"Searching for {a['query']}{_browser(r)}." if a.get("query") else None,
    "search_site": lambda a, r: f"Searching {r['site']} for {r['searched']}{_browser(r)}." if r.get("site") else None,
    "private_window": lambda a, r: f"Opened a private window in {r['private_window']}." if r.get("private_window") else None,  # noqa: E501
    "press_keys": lambda a, r: f"Pressed {r['pressed_keys']}." if r.get("pressed_keys") else None,
    "play_youtube": lambda a, r: f"Playing {a['query']} on YouTube{_browser(r)}." if a.get("query") else None,
    "set_volume": lambda a, r: f"Volume set to {r['volume']}." if "volume" in r else None,
    "change_volume": lambda a, r: ("The video was already at full volume, so I turned the laptop up."
                                   if r.get("laptop_up") else
                                   "Turned it up." if r.get("changed_by", 0) > 0 else "Turned it down.")
    if "changed_by" in r else None,
    "toggle_mute": lambda a, r: (("Muted." if r["muted"] else f"Sound is on, volume {r.get('volume')}.")
                                 if "muted" in r else "Done.") if r.get("toggled_mute") else None,
    "set_brightness": lambda a, r: f"Brightness set to {r['brightness']}." if "brightness" in r else None,
    "set_reminder": lambda a, r: f"Reminder set for {r['when']}: {a.get('text', '').strip()}."
    if r.get("when") and a.get("text", "").strip() else None,
    "set_alarm": lambda a, r: f"Alarm set for {r['when']}." if r.get("when") else None,
    "open_email": lambda a, r: "Opening that email." if r.get("opened_email") else None,
    "send_to_my_phone": lambda a, r: "Sent to your phone." if r.get("sent_to_phone") else None,
    "open_browser_profile": lambda a, r: f"Opening {r['opened'].title()} in the {r['profile']} profile."
    if r.get("opened") and r.get("profile") else None,
    "open_file": lambda a, r: f"Opening {r['opened']}." if r.get("opened") else None,
    "shutdown_computer": lambda a, r: "Shutting down. Say cancel the shutdown to stop it." if r.get("shutting_down") else None,  # noqa: E501
    "restart_computer": lambda a, r: "Restarting. Say cancel the restart to stop it." if r.get("restarting") else None,
    "sleep_computer": lambda a, r: "Going to sleep." if r.get("sleeping_in_seconds") else None,
    "lock_screen": lambda a, r: "Locked." if r.get("locked") else None,
    "take_screenshot": lambda a, r: f"Screenshot saved in {_where(r.get('folder', ''))}"
    + (" and copied." if r.get("copied") else ".")
    if r.get("saved") else None,
    "battery_status": lambda a, r: (f"Battery is at {r['percent']}%" + (", charging." if r.get("charging") else
                                    f", about {r['time_left']} left." if r.get("time_left") else "."))
    if r.get("battery") and "percent" in r and not r.get("note") else None,
    "send_file_to_my_phone": lambda a, r: f"Sent {r['sent_to_phone']} to your phone."
    if r.get("sent_to_phone") else None,
    "ask_about_file": lambda a, r: r.get("summary"),
    "look_at_screen": lambda a, r: r.get("summary"),
    "think_hard": lambda a, r: r.get("summary"),
    "choose_voice": lambda a, r: f"This is my {r['voice']} voice." if r.get("voice") else None,
    "click_by_look": lambda a, r: f"Clicked {r['clicked']}." if r.get("clicked") else None,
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
    "run_workflow": lambda a, r: r.get("say") if not r.get("error") else None,  # what the steps found, as said
    "restart_jarvis": lambda a, r: ("Restarting myself. I'll be back in about 20 seconds."
                                    if r.get("restarting") else None),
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
    "ai_usage_today": lambda a, r: r.get("said"),
    "open_jarvis_window": lambda a, r: "Opening my window." if r.get("opened") else None,
    "make_report": lambda a, r: (f"Done: {r['rows']} file{'s' * (r['rows'] != 1)} in {r['file']}"
                                 + (f", {r['total']:,.2f} in all" if r.get("total") else "")
                                 + (f"; {len(r['without_a_total'])} without a total I could read"
                                    if r.get("without_a_total") else "")
                                 + ".") if r.get("file") else None,
    "export_memory": lambda a, r: (f"Saved {r['facts']} fact{'s' * (r['facts'] != 1)} and {r['contacts']} "
                                   f"contact{'s' * (r['contacts'] != 1)} to a file on the laptop.")
    if "saved_to" in r else None,
    "memory_choice": lambda a, r: None if "memory_on" not in r else (
        ("My memory is on" if r["memory_on"] else "My memory is off: I won't save or use anything new")
        + (f", and I forget facts after {r['keep_days']} days." if r.get("keep_days") else ".")),
}
# Results said in English only: in Telugu / Hindi the LLM words them (a fixed "done" would hide them).
ENGLISH_ONLY = {"self_check", "list_reminders", "disk_space", "what_went_wrong", "scan_for_viruses", "ai_usage_today",
                "make_report", "export_memory", "memory_choice"}
IN_THEIR_LANGUAGE = {"check_laptop", "fix_laptop",  # the tool's own summary already is
                     "ask_about_file", "look_at_screen", "think_hard"}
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
