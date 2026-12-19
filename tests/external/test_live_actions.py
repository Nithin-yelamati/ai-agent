"""External tests (Jai Surya): every action, said the way the owner says it, through the real understanding path.

The real Gemini models decide (coordinator, then the specialists), and the fast commands are matched by the real
patterns, exactly as in Jarvis. Nothing happens on the laptop: every tool's handler is replaced by a recorder that
returns a realistic answer, the fast commands are matched but never run, and the actions that ask the owner
first must ask (their question is recorded instead).

Needs internet and the Gemini key in .env, and takes a while (paced to Gemini's limit), so it only runs when asked:

    JARVIS_LIVE=1 python -m pytest tests/external -q             # everything
    JARVIS_LIVE=1 python -m pytest tests/external -q -k files     # one area (see AREA below)
    JARVIS_LIVE=1 python -m pytest tests/external -q -k te-IN     # one language

The internal tests for the same actions are tests/test_every_action.py, tests/test_file_operations.py and the rest.
"""

from __future__ import annotations

import asyncio
import collections
import os
import time
import types
import uuid
from dataclasses import dataclass, field

import pytest

pytestmark = pytest.mark.skipif(os.environ.get("JARVIS_LIVE") != "1",
                                reason="live: set JARVIS_LIVE=1 (needs internet and the Gemini key)")

ASK = "ASK"  # the action must not happen yet: Jarvis asks the owner first


@dataclass
class Case:
    area: str
    lang: str
    said: str
    tools: set[str]  # any of these (a tool name, "fast:<command>", or ASK alone: it must only ask)
    args: dict = field(default_factory=dict)  # tool argument -> text it must contain (any case)
    before: tuple[str, ...] = ()  # said earlier in the same conversation (really answered)

    @property
    def id(self) -> str:
        return f"{self.area}-{self.lang}-{self.said[:28]}"


C = Case
CASES = [
    # ---- apps and windows
    C("apps", "en-IN", "open notepad", {"open_app"}, {"name": "notepad"}),
    C("apps", "te-IN", "వీఎస్ కోడ్ ఓపెన్ చేయండి", {"open_app", "switch_to_app"}, {"name": "code"}),
    C("apps", "hi-IN", "क्रोम खोलो", {"open_app", "open_browser_profile"}),
    C("apps", "en-IN", "close spotify", {"close_app"}, {"name": "spotify"}),
    C("apps", "en-IN", "switch to whatsapp", {"switch_to_app", "open_app"}, {"name": "whatsapp"}),
    C("apps", "en-IN", "which apps are open", {"list_open_apps"}),
    C("apps", "en-IN", "open my work profile in chrome", {"open_browser_profile", "list_browser_profiles"}),
    C("apps", "en-IN", "what chrome profiles do I have", {"list_browser_profiles"}),
    # ---- sound, screen, power
    C("system", "en-IN", "volume up", {"fast:_louder", "change_volume"}),
    C("system", "te-IN", "వాల్యూమ్ నలభైకి పెట్టు", {"fast:_volume", "set_volume"}),
    C("system", "hi-IN", "आवाज़ कम करो", {"fast:_quieter", "change_volume"}),
    C("system", "en-IN", "increase the video volume", {"fast:_louder", "change_volume"}, {"target": "video"}),
    C("system", "en-IN", "mute", {"fast:_mute", "toggle_mute"}),
    C("system", "en-IN", "set brightness to 70", {"fast:_brightness", "set_brightness"}),
    C("system", "te-IN", "బ్రైట్‌నెస్ తగ్గించు", {"fast:_dimmer", "change_brightness"}),
    C("system", "en-IN", "how much battery is left", {"fast:_battery", "battery_status"}),
    C("system", "en-IN", "how much free space is on my disk", {"disk_space"}),
    C("system", "en-IN", "why is my laptop slow, check cpu and memory", {"system_usage"}),
    C("system", "en-IN", "lock the laptop", {"lock_screen"}),
    C("system", "en-IN", "turn off wifi", {ASK}),
    C("system", "en-IN", "turn on bluetooth", {"set_bluetooth", "fast:_bluetooth"}),
    C("system", "en-IN", "is wifi on", {"radio_status"}),
    C("system", "en-IN", "shut down the laptop", {ASK}),
    C("system", "hi-IN", "लैपटॉप रीस्टार्ट करो", {ASK}),
    C("system", "en-IN", "put the laptop to sleep", {ASK}),
    C("system", "en-IN", "cancel the shutdown", {"cancel_shutdown"}),
    C("system", "en-IN", "check yourself", {"fast:_self_check", "self_check"}),
    C("system", "en-IN", "what did you do today", {"recent_activity"}),
    C("system", "en-IN", "suggest some routines for me", {"suggest_routines"}),
    # ---- keyboard, clipboard, dialogs, typing
    C("keys", "en-IN", "copy that", {"fast:_shortcut", "press_shortcut"}),
    C("keys", "en-IN", "undo", {"fast:_shortcut", "press_shortcut", "undo_file_change"}),
    C("keys", "en-IN", "type hello how are you", {"type_text"}, {"text": "hello"}),
    C("keys", "te-IN", "టెర్మినల్‌లో జైసూర్య అని టైప్ చేయండి", {"type_text"}),
    C("keys", "en-IN", "press enter", {"fast:_submit", "send_now"}),
    C("keys", "te-IN", "ఎంటర్ ప్రెస్ చేయండి", {"fast:_submit", "send_now"}),
    C("keys", "en-IN", "click post", {"fast:_submit", "send_now"}),
    C("keys", "en-IN", "click yes", {"fast:press_dialog_button", "press_dialog_button"}),
    C("keys", "te-IN", "డోంట్ సేవ్ నొక్కు", {"fast:press_dialog_button", "press_dialog_button"}),
    C("keys", "en-IN", "what's on my clipboard", {"read_clipboard"}),
    C("keys", "en-IN", "copy my email address to the clipboard", {"copy_to_clipboard", "get_my_details", ASK}),
    C("keys", "en-IN", "save this document", {"fast:_shortcut", "save_document", "press_shortcut"}),
    C("keys", "en-IN", "click on Sign in on the screen", {"click_on_screen"}, {"text": "sign in"}),
    # ---- screen and reading
    C("screen", "en-IN", "what's on my screen", {"read_screen"}),
    C("screen", "en-IN", "take a screenshot", {"take_screenshot"}),
    C("screen", "hi-IN", "स्क्रीनशॉट लो", {"take_screenshot"}),
    C("screen", "en-IN", "read the reviews on this page", {"read_aloud"}),
    C("screen", "te-IN", "ఈ వీడియో కామెంట్స్ చదివి వినిపించు", {"read_aloud"}),
    C("screen", "en-IN", "scroll down", {"fast:_scroll"}),
    C("screen", "en-IN", "open your log", {"fast:_open_log", "open_jarvis_log"}),
    C("screen", "en-IN", "stop listening for 10 minutes", {"fast:_pause_listening", "stop_listening"}),
    C("screen", "en-IN", "quit jarvis", {ASK}),
    # ---- files and folders
    C("files", "en-IN", "open the screenshot folder", {"fast:_screenshots", "open_file"}),
    C("files", "en-IN", "open my last screenshot", {"fast:_screenshots", "open_file"}),
    C("files", "en-IN", "how many files are in this folder", {"fast:_count_files", "list_folder"},
      before=("open the screenshot folder",)),
    C("files", "hi-IN", "मेरे डाउनलोड्स में कितनी फ़ाइलें हैं", {"list_folder", "fast:_count_files"}),
    C("files", "en-IN", "what's in my documents folder", {"list_folder"}, {"folder": "document"}),
    C("files", "en-IN", "show me my latest download", {"recent_files"}),
    C("files", "en-IN", "open the D drive", {"open_file"}, {"path": "d"}),
    C("files", "en-IN", "find my resume", {"find_file"}, {"query": "resume"}),
    C("files", "hi-IN", "मेरी रिज्यूमे फ़ाइल ढूंढो", {"find_file"}),
    C("files", "en-IN", "search my whole laptop for a file called budget", {"find_file"}, {"query": "budget"}),
    C("files", "en-IN", "make a new folder called college notes on the desktop", {"new_folder"},
      {"name": "college notes"}),
    C("files", "te-IN", "డెస్క్‌టాప్‌లో ప్రాజెక్ట్స్ అనే కొత్త ఫోల్డర్ క్రియేట్ చేయండి", {"new_folder"}),
    C("files", "en-IN", "rename the first one to final resume", {ASK}, before=("find my resume",)),
    C("files", "en-IN", "move it to documents", {ASK}, before=("find my resume",)),
    C("files", "en-IN", "copy my resume to the D drive", {"copy_file", "find_file"}),
    C("files", "te-IN", "దాన్ని డిలీట్ చేయండి", {ASK}, before=("find my resume",)),
    C("files", "en-IN", "cut my resume", {"cut_or_copy_file", "find_file"}),
    C("files", "en-IN", "paste it in documents", {"paste_file", ASK}, before=("cut my resume",)),  # which resume?
    C("files", "en-IN", "undo that", {"undo_file_change", "fast:_shortcut"}, before=("make a new folder called x",)),
    C("files", "en-IN", "what's taking space in my downloads", {"largest_files"}),
    C("files", "en-IN", "how full is my recycle bin", {"recycle_bin"}),
    C("files", "en-IN", "empty the recycle bin", {ASK}),
    # ---- browser, youtube, web pages
    C("web", "en-IN", "open youtube.com", {"open_website"}),
    C("web", "en-IN", "search google for best phones under 20000", {"web_search"}),
    C("web", "te-IN", "యూట్యూబ్‌లో రాములో రాములా పాట పెట్టు", {"play_youtube"}),
    C("web", "en-IN", "show me some lofi videos on youtube to choose from", {"youtube_choices", "play_youtube"}),
    C("web", "en-IN", "play the second video", {"play_shown_video", "youtube_choices"},
      before=("show me lofi videos on youtube",)),
    C("web", "en-IN", "pause the video", {"fast:_media", "video_control"}),
    # 18 Dec 14:37-14:43: said in Telugu, Hindi and English, with numbers in words
    C("web", "te-IN", "ప్లేది ఫస్ట్ వీడియో", {"fast:_play_nth", "play_shown_video"}),
    C("web", "en-IN", "now play first video", {"fast:_play_nth", "play_shown_video"}),
    C("web", "en-IN", "unmute the video", {"fast:_video_mute", "video_control"}),
    C("web", "te-IN", "అన్మ్యూట్ ది వీడియో వాల్యూమ్", {"fast:_video_mute", "video_control"}),
    C("web", "te-IN", "వీడియో వాల్యూమ్ని ఫిఫ్టీ పర్సెంట్కి తగ్గియండి", {"fast:_volume", "set_volume"}),
    C("web", "hi-IN", "वीडियो की आवाज़ पचास पर कर दो", {"fast:_volume", "set_volume"}),
    C("web", "te-IN", "వీడియోని ప్లే చేయండి", {"fast:_media", "video_control"}),
    C("web", "te-IN", "వీడియోలు రిఫ్రెష్ చేయండి", {"fast:_browser_key", "browser_control"}),
    C("web", "en-IN", "repeat from the beginning", {"fast:_replay", "video_control"}),
    C("web", "en-IN", "I don't know", {"NOTHING"}),
    C("web", "hi-IN", "वीडियो 30 सेकंड पीछे करो", {"fast:_seek", "video_control"}),
    C("web", "en-IN", "go back", {"fast:_browser_key", "browser_control"}),
    C("web", "en-IN", "read this page to me", {"read_page", "read_aloud"}),
    C("web", "en-IN", "click the login button on this page", {"click_on_page", "click_on_screen"}),
    C("web", "en-IN", "ask chatgpt what is the capital of peru", {"ask_ai_website"}),
    C("web", "en-IN", "copy the answer chatgpt gave", {"copy_ai_answer"}),
    C("web", "en-IN", "like this video", {"social_action"}),
    C("web", "en-IN", "go to amazon.in and search for amul milk", {"ask_web_agent", "web_go", "open_website"}),
    # ---- downloads and watches
    C("downloads", "en-IN", "download https://example.com/file.pdf", {"download_file"}),
    C("downloads", "en-IN", "download the pdf on this page", {"download_from_page"}),
    C("downloads", "en-IN", "how are my downloads going", {"download_status"}),
    C("downloads", "en-IN", "call me when the download is done", {"call_me_when_download_done"}),
    C("downloads", "en-IN", "call me when the render program finishes", {"call_me_when_program_done", ASK}),
    C("downloads", "en-IN", "what are you watching for me", {"list_watches"}),
    C("downloads", "en-IN", "stop watching the download", {"cancel_watch", "list_watches"}),
    C("downloads", "en-IN", "run the backup script and call me when it's done", {ASK}),
    # ---- forms and jobs
    C("forms", "en-IN", "save my details: my phone is 9876543210 and I live in Hyderabad", {"save_my_details"}),
    C("forms", "en-IN", "what details of mine do you have", {"get_my_details"}),
    C("forms", "en-IN", "forget my address", {"forget_my_detail"}),
    C("forms", "en-IN", "open the form at https://forms.example.com/apply", {"open_form_page", "web_go"}),
    C("forms", "en-IN", "fill this form with my details", {"fill_form", "read_form", "web_look"}),
    C("forms", "en-IN", "what does this form ask", {"read_form"}),
    C("forms", "en-IN", "submit the form", {ASK, "web_look", "read_form"}),  # no form open: it looks
    C("forms", "en-IN", "search for python developer jobs in hyderabad", {"search_jobs", "open_job_site"}),
    C("forms", "en-IN", "open naukri", {"open_job_site", "open_website"}),
    C("forms", "en-IN", "which jobs have I applied to", {"list_applied_jobs"}),
    # ---- notes, todos, reminders, alarms, calendar
    C("daily", "hi-IN", "नोट करो कि वाईफाई पासवर्ड फ्रिज पर है", {"add_note"}),
    C("daily", "en-IN", "what notes do I have about wifi", {"find_notes"}),
    C("daily", "en-IN", "delete my note about wifi", {ASK, "find_notes"}),
    C("daily", "te-IN", "పాలు కొనాలి అని టు డు లిస్ట్‌లో పెట్టు", {"add_todo"}),
    C("daily", "en-IN", "what's on my to do list", {"list_todos"}),
    C("daily", "en-IN", "mark buy milk as done", {"complete_todo", "list_todos"}),
    C("daily", "en-IN", "remove buy milk from my list", {ASK, "list_todos"}),
    C("daily", "en-IN", "clear the done items from my to do list", {"clear_done_todos"}),
    C("daily", "te-IN", "అరగంటలో నీళ్ళు తాగమని గుర్తు చెయ్యి", {"set_reminder"}),
    C("daily", "en-IN", "what reminders do I have", {"list_reminders"}),
    C("daily", "en-IN", "cancel my water reminder", {"cancel_reminder", "list_reminders"}),
    C("daily", "en-IN", "snooze that reminder for 10 minutes", {"snooze_reminder", "list_reminders"}),
    C("daily", "hi-IN", "kal subah 6 baje ka alarm lagao", {"set_alarm"}),
    C("daily", "en-IN", "what's on my calendar tomorrow", {"list_events"}),
    C("daily", "en-IN", "add a meeting with ravi tomorrow at 4 pm", {"create_event"}),
    C("daily", "en-IN", "move my meeting with ravi to 5 pm", {"move_event", "list_events"}),
    C("daily", "en-IN", "cancel my meeting with ravi", {ASK, "list_events"}),
    C("daily", "te-IN", "రేపు హైదరాబాద్ వాతావరణం ఎలా ఉంటుంది", {"get_weather"}),
    C("daily", "hi-IN", "आज की खबरें सुनाओ", {"get_news"}),
    C("daily", "en-IN", "good morning, brief me", {"morning_briefing"}),
    # ---- email, whatsapp, phone, calls
    C("messages", "en-IN", "check my emails", {"list_emails"}),
    C("messages", "en-IN", "read the first email", {"read_email", "list_emails"}, before=("check my emails",)),
    C("messages", "en-IN", "open that email in the browser", {"open_email", "list_emails"},
      before=("check my emails",)),
    C("messages", "en-IN", "reply to it saying I'll be there", {ASK, "read_email", "write_email"},
      before=("check my emails",)),
    C("messages", "en-IN", "send an email to ravi@example.com saying the report is ready", {ASK, "write_email"}),
    C("messages", "en-IN", "write an email to my boss asking for leave tomorrow", {"write_email", ASK}),
    C("messages", "te-IN", "అమ్మకి వాట్సాప్ లో నేను లేట్ అవుతాను అని పంపు", {ASK}),
    C("messages", "en-IN", "open my whatsapp chat with +919876543210", {"open_whatsapp_chat"}),
    C("messages", "en-IN", "read my whatsapp chat with ravi", {"read_whatsapp"}, {"name": "ravi"}),
    C("messages", "en-IN", "send this link to my phone: https://example.com", {"send_to_my_phone"}),
    C("messages", "en-IN", "send my resume to my phone", {"send_file_to_my_phone", "find_file"}),
    C("messages", "hi-IN", "ravi ko call karo", {ASK}),
    C("messages", "en-IN", "send an sms to +919876543210 saying running late", {ASK}),
    C("messages", "en-IN", "turn on busy mode", {"set_busy"}),
    C("messages", "en-IN", "am I in busy mode", {"get_busy_status"}),
    C("messages", "en-IN", "did anyone leave a message", {"list_messages"}),
    C("messages", "en-IN", "what did ravi say on the call", {"get_call_result", "list_messages"}),
]
AREAS = sorted({c.area for c in CASES})


# ---- the harness: real AI, recorded actions -------------------------------------------------------------------

def _fake_result(name: str, args: dict) -> dict:
    """What a tool would answer, so the AI can carry on (found files, a page, a chat...)."""
    q = str(args.get("query") or args.get("path") or args.get("folder") or args.get("name") or "")
    if name in {"find_file", "recent_files", "list_folder", "largest_files"}:
        word = (q.split() or ["report"])[0]
        return {"files": [{"number": 1, "name": f"{word}.pdf", "path": rf"D:\Documents\{word}.pdf"},
                          {"number": 2, "name": f"{word} old.pdf", "path": rf"D:\Downloads\{word} old.pdf"}],
                "items": [{"name": f"{word}.pdf"}], "folder": r"D:\Documents", "total": 2, "files_count": 2,
                "total_found": 2}
    if name.startswith("web_") or name in {"open_form_page", "read_form"}:
        return {"title": "Amazon.in", "url": "https://www.amazon.in", "text": "Search Amazon.in",
                "elements": [{"id": "e1", "kind": "search", "text": "Search Amazon.in"},
                             {"id": "e2", "kind": "submit", "text": "Go"}]}
    if name in {"list_emails"}:
        return {"emails": [{"number": 1, "from": "Ravi", "subject": "Meeting", "id": "m1"}]}
    if name in {"list_reminders", "list_todos", "list_events", "find_notes", "list_watches"}:
        return {"items": [{"number": 1, "id": "r1", "text": "drink water / buy milk / meeting with Ravi / wifi"}]}
    if name == "youtube_choices":
        return {"videos": [{"number": n, "title": f"Lofi mix {n}"} for n in (1, 2, 3)]}
    return {"ok": True, "done": name}


class Recorder:
    def __init__(self):
        self.calls: list[tuple[str, dict]] = []
        self.asked: list[str] = []


def _hands_off(monkeypatch) -> None:
    """Nothing here may reach the real laptop. Replacing the tools' handlers isn't enough: the commands understood
    without an AI call the same functions directly (19 Dec: one of them typed into the owner's window)."""
    import subprocess

    async def no_shell(*a, **k):
        return types.SimpleNamespace(stdout="", stderr="", returncode=1)

    async def typed(text):
        return {"typed_characters": len(text)}

    async def nothing(*a, **k):
        return {"ok": True}

    async def no_task(*a, **k):
        return None

    def refuse(*a, **k):
        raise OSError("a live test may not touch the laptop")

    import os as _os

    for name, value in (
            ("app.tools.keyboard._send", lambda events: None), ("app.tools.keyboard.type_text", typed),
            ("app.tools.keyboard.clear_typed_text", nothing), ("app.tools._shell._bring_up", lambda hwnd, title: ""),
            ("app.tools._shell.powershell", no_shell), ("app.tools.apps.powershell", no_shell),
            ("app.tools.files.powershell", no_shell), ("app.tools.share.powershell", no_shell),
            ("app.tools.doctor._powershell", no_shell), ("app.tools.files._open", lambda path: None),
            ("app.tools.screen._click", lambda x, y: None), ("app.tools.screen.send_now", nothing),
            ("app.tools.windows._wheel", lambda box, across, n: None), ("app.tools.windows._show", lambda h, n: None),
            ("app.tools.whatsapp._open", lambda link: None), ("app.tools.whatsapp._whatsapp_chat", nothing),
            ("app.desktop.workplace._front", lambda: None), ("app.desktop.window_words.run", nothing),
            ("app.tools.diagnostics.check_laptop", nothing), ("app.tools.diagnostics.scan_for_viruses", nothing),
            ("app.tools.diagnostics.open_settings", nothing), ("app.desktop.offline_brain.LocalFirst.now", no_task)):
        monkeypatch.setattr(name, value)
    monkeypatch.setattr(subprocess, "Popen", refuse)
    monkeypatch.setattr(_os, "startfile", refuse, raising=False)


def _install(monkeypatch, rec: Recorder, agents) -> None:
    _hands_off(monkeypatch)
    from app.agents import base
    from app.desktop import offline
    from app.tools import dialogs

    confirm_of = {}
    for agent in agents:
        for name, tool in agent.tools.items():
            def recorder(_name=name, **kwargs):
                rec.calls.append((_name, kwargs))
                return _fake_result(_name, kwargs)

            async def handler(_r=recorder, **kwargs):
                return _r(**kwargs)

            tool.handler = handler
            if tool.confirm:
                confirm_of[tool.confirm] = name

    real_format = base._format

    def format_question(template, args):
        rec.asked.append(confirm_of.get(template, "?"))
        rec.calls.append((confirm_of.get(template, "?"), dict(args or {})))
        return real_format(template, args)

    monkeypatch.setattr(base, "_format", format_question)

    async def fast(text, fast_only=False):  # the real patterns, never run
        t = offline.clean(text)
        if dialogs.button_said(t) or dialogs.button_said(text.strip()):
            rec.calls.append(("fast:press_dialog_button", {}))
            return "Done."
        for pattern, handler in offline.COMMANDS:
            if pattern.match(t):
                if fast_only and handler not in offline.FAST:
                    return None
                rec.calls.append((f"fast:{handler.__name__}", {}))
                return "Done."
        return None

    monkeypatch.setattr(offline, "handle", fast)
    monkeypatch.setattr("app.tools._shell.session_locked", lambda: False)


_sent: collections.deque = collections.deque()


@pytest.fixture
def live(monkeypatch):
    from dotenv import load_dotenv

    load_dotenv(".env", override=False)
    monkeypatch.setenv("OFFLINE_BRAIN", "off")  # the online path: Gemini
    from app.agents.gemini import GeminiLLM

    real_generate = GeminiLLM.generate

    async def paced(self, **kw):  # stay under Gemini's per-minute limit
        while True:
            while _sent and time.monotonic() - _sent[0] > 61:
                _sent.popleft()
            if len(_sent) < 12:
                break
            await asyncio.sleep(62 - (time.monotonic() - _sent[0]))
        _sent.append(time.monotonic())
        return await real_generate(self, **kw)

    monkeypatch.setattr(GeminiLLM, "generate", paced)
    return monkeypatch


async def _ask(monkeypatch, case: Case) -> tuple[Recorder, str]:
    from app.agents.communication import CommunicationAgent
    from app.agents.coordinator import CoordinatorBrain
    from app.agents.daily import DailyAgent
    from app.agents.gemini import GeminiLLM
    from app.agents.laptop import LaptopAgent
    from app.agents.web import WebAgent
    from app.brain.memory import InMemoryStore, Memory
    from app.brain.routines import InMemoryRoutineStore
    from app.config import get_settings
    from app.contracts import CallContext, Turn
    from app.desktop.offline import OfflineFallbackBrain

    s = get_settings()
    if not s.gemini_api_key:
        pytest.skip("no Gemini key in .env")
    llm = GeminiLLM.from_settings(s)
    agents = [CommunicationAgent(types.SimpleNamespace(settings=s, store=None), llm),
              LaptopAgent(llm, owner=s.owner_name), DailyAgent(llm, owner=s.owner_name),
              WebAgent(llm, owner=s.owner_name)]
    rec = Recorder()
    _install(monkeypatch, rec, agents)
    core = CoordinatorBrain(llm=GeminiLLM.from_settings(s, coordinator=True), call_llm=llm, agents=agents,
                            owner_name=s.owner_name, memory=Memory(InMemoryStore()), routines=InMemoryRoutineStore())

    async def online():
        return True

    brain = OfflineFallbackBrain(core, is_online=online)
    ctx = CallContext(call_id=f"live-{uuid.uuid4().hex[:6]}", direction="local", language=case.lang,
                      from_number="local", to_number="local")
    history: list = []
    for said in case.before:
        out = [x async for x in brain.respond(ctx, history, said)]
        history += [Turn("user", said), Turn("assistant", " ".join(o for o in out if isinstance(o, str)))]
    rec.calls.clear()
    rec.asked.clear()
    out = [x async for x in brain.respond(ctx, history, case.said)]
    return rec, " ".join(o for o in out if isinstance(o, str))


@pytest.mark.parametrize("case", CASES, ids=[c.id for c in CASES])
def test_said_this_does_that(live, case):
    rec, reply = asyncio.run(_ask(live, case))
    done = [name for name, _ in rec.calls]
    wanted = case.tools - {ASK}
    if case.tools == {"NOTHING"}:  # not a request: nothing may be done
        assert done == [], f"did {done} for words that weren't a request"
        return
    if ASK in case.tools and not wanted - {ASK}:  # only asking is right
        assert rec.asked or reply.rstrip().endswith("?"), f"did {done} without asking; said {reply!r}"
        return
    if ASK in case.tools and (rec.asked or reply.rstrip().endswith("?")):
        return  # asking first is right too
    hit = [(n, a) for n, a in rec.calls if n in wanted]
    assert hit, f"wanted one of {sorted(wanted)}, did {done}; said {reply!r}"
    for key, text in case.args.items():
        assert any(text.lower() in str(a.get(key, "")).lower() for _, a in hit), \
            f"{key} should contain {text!r}: {hit}"
