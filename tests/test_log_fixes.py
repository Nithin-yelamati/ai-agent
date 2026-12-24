"""Fixes from the owner's log of 18 Dec (12:08-12:15)."""

import asyncio
import sys
import types

import pytest

from app.agents import base
from app.agents.base import Task, Tool, ToolLoopAgent, params
from app.tools.uia import Element, Result
from tests.test_agents import ScriptedLLM, call, say


def test_a_misheard_phrase_is_not_saved_to_memory():
    saved = []

    async def remember(fact: str) -> dict:
        saved.append(fact)
        return {"saved": fact}

    tool = Tool("remember", "Remember a fact.", params(["fact"], fact={"type": "string"}), remember)
    llm = ScriptedLLM(call(("remember", {"fact": "Hajar20"})), say("Sorry, what did you mean?"))
    agent = ToolLoopAgent(name="t", description="d", instructions="i", llm=llm, tools=[tool])

    async def go(text):
        token = base.SAID.set(text)
        try:
            return await agent.run(Task(instruction=text))
        finally:
            base.SAID.reset(token)

    asyncio.run(go("Hajar20."))
    assert saved == []  # "Hajar20." asked for nothing to be remembered
    llm2 = ScriptedLLM(call(("remember", {"fact": "my wifi password is on the fridge"})), say("Saved."))
    agent.llm = llm2
    asyncio.run(go("remember that my wifi password is on the fridge"))
    assert saved == ["my wifi password is on the fridge"]


@pytest.mark.parametrize("said", ["గుర్తుంచుకో నా బైక్ నంబర్ 1234", "yaad rakhna meri meeting 5 baje hai",
                                   "note that the gate code is 4321", "don't forget I parked at level 2"])
def test_remember_words_in_three_languages(said):
    token = base.SAID.set(said)
    try:
        assert base.said_for("remember") is None
    finally:
        base.SAID.reset(token)


@pytest.mark.parametrize("reply, claims", [
    ("సరే సర్, వాల్యూమ్ తగ్గించాను.", True),  # said with no tool run (18 Dec log)
    ("वॉल्यूम घटा दिया।", True), ("I turned it down, sir.", True), ("I've lowered the volume.", True),
    ("Sure, what should I do?", False), ("చెప్పండి సర్, ఏం చేయాలి?", False), ("कृपया पूरा वजन बताएं।", False),
])
def test_claims_in_telugu_hindi_and_english(reply, claims):
    from app.agents.coordinator import claims_action

    assert claims_action(reply) is claims


def test_follow_up_with_an_action_word_is_for_jarvis():
    from app.desktop.assistant import addressed_to_jarvis

    assert addressed_to_jarvis("ఇప్పుడు త వాల్యూమ్ set టు వన్ హండ్రెడ్ यह गिनचो 50% की.")  # was dropped
    assert not addressed_to_jarvis("పిఆర్ వచ్చినా నువ్వు పెట్టిన ఇచ్చింది ఫస్ట్ పిఆర్ నేను ఫెయిల్ అయ్యాను అందుకే")


def test_open_the_jarvis_log(monkeypatch, tmp_path):
    from app.desktop import background, offline

    log = tmp_path / "jarvis.log"
    log.write_text("x")
    opened = []
    monkeypatch.setattr(background, "log_path", lambda: log)
    monkeypatch.setattr(background, "_open_file", lambda p: opened.append(p))
    for said in ("Open Jarvis log", "open the jarvis log file", "show me your logs"):
        assert asyncio.run(offline.handle(said)) == "Opening the Jarvis log."
    assert opened == [log, log, log]


# ---- "play the second video on the page" ------------------------------------------------------------------

YOUTUBE_HOME = [
    Element("1", "Hyperlink", "Home", 0, 100, 60, 30),
    Element("2", "Hyperlink", "Irandu Vaanam - Official Trailer | Vishnu Vishal | Mamitha Baiju", 204, 656, 497, 40),
    Element("3", "Hyperlink", "Avengers Doomsday HIDDEN SECRETS & CLUES You Missed! (Spoilers) 21 minutes",
            790, 656, 491, 40),
    Element("4", "Hyperlink", "Battleworld Central", 790, 740, 200, 20),  # a channel, not a video
    Element("5", "Hyperlink", "Kesariya 4 minutes", 204, 990, 497, 40),
    Element("6", "Hyperlink", "Avengers Doomsday HIDDEN SECRETS & CLUES You Missed! (Spoilers) 21 minutes",
            790, 400, 491, 280),  # its thumbnail: the same title, once
]


def test_shown_videos_in_reading_order():
    from app.tools.browser import shown_videos

    names = [v.name for v in shown_videos(YOUTUBE_HOME)]
    assert names == ["Irandu Vaanam - Official Trailer | Vishnu Vishal | Mamitha Baiju",  # row 1, left
                     "Avengers Doomsday HIDDEN SECRETS & CLUES You Missed! (Spoilers) 21 minutes",  # row 1, right
                     "Kesariya 4 minutes"]  # row 2; the channel link and the repeated title are left out


def test_play_the_second_video(monkeypatch):
    from app.tools import browser

    pressed = []
    monkeypatch.setattr("app.tools._shell.is_windows", lambda: True)
    monkeypatch.setattr(browser, "_foreground_browser", lambda: "brave")

    async def elements(hwnd=None):
        return "YouTube - Brave", [e for e in YOUTUBE_HOME if e.id != "6"]

    async def press(e, hwnd=None, unless=""):
        pressed.append(e.name)
        return Result("invoke", e.name)

    monkeypatch.setattr("app.tools.uia.window_elements", elements)
    monkeypatch.setattr("app.tools.uia.press", press)
    out = asyncio.run(browser.play_shown_video(2))
    assert out["playing"].startswith("Avengers Doomsday") and pressed == [out["playing"]]
    assert "only see 3 videos" in asyncio.run(browser.play_shown_video(7))["error"]


@pytest.mark.parametrize("said", ["Please save the file that's showing on the screen, Jarvis dot log.",
                                  "save the file on the screen", "save this file", "save the document in the window"])
def test_save_the_file_on_screen_is_ctrl_s(monkeypatch, said):
    from app.desktop import offline
    from app.tools import keyboard

    pressed = []

    async def press_shortcut(name):
        pressed.append(name)
        return {"pressed": name}

    monkeypatch.setattr(keyboard, "press_shortcut", press_shortcut)
    assert asyncio.run(offline.handle(said)) == "Done." and pressed == ["save"]  # not a file search


def test_save_a_note_is_not_ctrl_s():
    from app.desktop import offline

    assert not offline.understands("save my notes about the trip")


# ---- 12:45-12:52: "video volume" changed the laptop; "mute yourself", "quit Jarvis", "open your log" ----------


def test_video_volume_changes_only_the_media_app(monkeypatch):
    from app.desktop import app_volume
    from app.tools import system

    monkeypatch.setattr(system, "is_windows", lambda: True)
    pressed = []
    monkeypatch.setattr(system, "_press", lambda key, n: pressed.append((key, n)))
    monkeypatch.setattr(app_volume, "change_media", lambda by: {"apps": ["brave"], "volume": 60, "at_max": False})
    assert asyncio.run(system.change_volume(20, target="video")) == {"changed_by": 20, "volume": 60, "app": "brave"}
    monkeypatch.setattr(app_volume, "change_media", lambda by: None)
    out = asyncio.run(system.change_volume(20, target="video"))
    assert "No video or music app is open" in out["error"] and pressed == []  # never the laptop's volume
    monkeypatch.setattr(app_volume, "change_playing", lambda by: {"apps": ["brave"], "volume": 50, "at_max": False})
    asyncio.run(system.change_volume(20, target="laptop"))
    assert pressed  # "laptop volume": the laptop, even with a video playing


def test_media_apps_are_found_playing_or_not(monkeypatch):
    import types

    from app.desktop import app_volume

    class Vol:
        level = 0.5

        def GetMasterVolume(self):
            return self.level

        def SetMasterVolume(self, v, ctx):
            self.level = v

    brave = types.SimpleNamespace(Process=types.SimpleNamespace(name=lambda: "brave.exe"), ProcessId=5, State=0,
                                  SimpleAudioVolume=Vol())  # State 0: Windows says "not playing"
    discord = types.SimpleNamespace(Process=types.SimpleNamespace(name=lambda: "Discord.exe"), ProcessId=6, State=1,
                                    SimpleAudioVolume=Vol())
    monkeypatch.setattr(app_volume, "other_sessions", lambda only_playing=True: [brave, discord])
    assert app_volume.set_media(80) == {"apps": ["brave"], "volume": 80, "at_max": False}
    assert discord.SimpleAudioVolume.level == 0.5  # not a video / music app


@pytest.mark.parametrize("said, call", [
    ("Turn up the video volume to 10%.", ("set", 10, "video")),
    ("increase the youtube volume", ("change", 20, "video")),
    ("వీడియో వాల్యూమ్ని పెంచండి", ("change", 20, "video")),
    ("ఇప్పుడు వీడియో వాల్యూమ్ని పెంచండి", ("change", 20, "video")),
    ("वीडियो की आवाज़ कम करो", ("change", -20, "video")),
    ("set volume to 40", ("set", 40, "")),
])
def test_video_volume_said_in_three_languages(monkeypatch, said, call):
    from app.desktop import offline
    from app.tools import system

    calls = []

    async def set_volume(level, target=""):
        calls.append(("set", level, target))
        return {"volume": level}

    async def change_volume(by, target=""):
        calls.append(("change", by, target))
        return {"changed_by": by}

    monkeypatch.setattr(system, "set_volume", set_volume)
    monkeypatch.setattr(system, "change_volume", change_volume)
    english = offline.spoken_fast(said)
    asyncio.run(offline.handle(english or said, fast_only=True))
    assert calls == [call]


def test_stop_listening_and_quit_by_voice(monkeypatch):
    from app.desktop import offline
    from app.tools import jarvis_self

    asyncio.run(jarvis_self.stop_listening(20))
    assert offline.take_pause_request() == 20
    quits = []

    async def go():
        jarvis_self.QUIT_HOOK["quit"] = lambda: quits.append(1)
        out = await jarvis_self.quit_jarvis()
        await asyncio.sleep(3.2)
        return out

    try:
        assert asyncio.run(go()) == {"quitting": True} and quits == [1]
    finally:
        jarvis_self.QUIT_HOOK["quit"] = None
    tool = next(t for t in jarvis_self.get_tools() if t.name == "quit_jarvis")
    assert tool.confirm  # asked first: it can't be started again by voice


def test_open_your_log_tool(monkeypatch, tmp_path):
    from app.desktop import background
    from app.tools import jarvis_self

    log = tmp_path / "jarvis.log"
    log.write_text("x")
    opened = []
    monkeypatch.setattr(background, "log_path", lambda: log)
    monkeypatch.setattr(background, "_open_file", lambda p: opened.append(p))
    assert asyncio.run(jarvis_self.open_jarvis_log()) == {"opened": str(log)} and opened == [log]


# ---- 12:57-13:00: screenshots went to C:\Users\<me>\Screenshots (Pictures is on D:), "open the screenshot" ----


def test_known_folders_come_from_windows(monkeypatch, tmp_path):
    from app.tools import _shell

    moved = tmp_path / "D" / "Pictures"
    moved.mkdir(parents=True)
    monkeypatch.setattr(_shell, "_windows_folder", lambda key: moved if key == "pictures" else None)
    assert _shell.known_folder("pictures") == moved  # moved to another drive: still found
    assert _shell.known_folder("my pictures") == moved


def test_open_the_screenshot_opens_the_newest(monkeypatch, tmp_path):
    import os
    import time

    from app.tools import files, screen

    shots = tmp_path / "Screenshots"
    shots.mkdir()
    old, new = shots / "assistant-1.png", shots / "assistant-2.png"
    old.write_bytes(b"x")
    new.write_bytes(b"x")
    os.utime(old, (time.time() - 60, time.time() - 60))
    monkeypatch.setattr(screen, "screenshot_folder", lambda: shots)
    monkeypatch.setattr(files, "_recent", {"found": [], "last": None})
    for said in ("the screenshot", "my last screenshot", "స్క్రీన్‌షాట్", "स्क्रीनशॉट"):
        assert files._target(said) == new, said


def test_screenshot_reply_says_where():
    from app.agents.base import ToolCall
    from app.agents.instant import instant_reply

    r = {"saved": "assistant-1.png", "folder": "D:\\\\Pictures\\\\Screenshots", "path": "x", "of": "screen"}
    assert instant_reply([(ToolCall("1", "take_screenshot", {}), r)]) == "Screenshot saved in Pictures, Screenshots."


# ---- 18 Dec: "rename / make / move / delete files and folders, anywhere on my PC" -------------------------------


def run(coro):
    return asyncio.run(coro)


def _owner_home(tmp_path, monkeypatch):
    from app.tools import _shell, files

    home = tmp_path / "home"
    for name in ("Desktop", "Documents", "Downloads"):
        (home / name).mkdir(parents=True)
    monkeypatch.setattr(_shell, "home", lambda: home)
    monkeypatch.setattr(files, "home", lambda: home)
    monkeypatch.setattr(files, "_recent", {"found": [], "last": None})
    return files, home


@pytest.mark.skipif(sys.platform != "win32", reason="drive letters are only on Windows")
def test_drives_said_in_three_languages(monkeypatch):
    from pathlib import Path

    from app.tools import _shell

    monkeypatch.setattr(Path, "is_dir", lambda self: str(self).upper().startswith(("C:", "D:")))
    for said in ("D drive", "d:", "the D drive", "డి డ్రైవ్", "डी ड्राइव में", "D:\\"):
        assert str(_shell.drive(said)).upper().startswith("D:"), said
    for said in ("drive", "documents", "d", "z drive", "a song"):
        assert _shell.drive(said) is None, said


def test_windows_programs_jarvis_and_keys_are_never_changed(tmp_path, monkeypatch):
    from pathlib import Path

    files, home = _owner_home(tmp_path, monkeypatch)
    windows = tmp_path / "Windows"
    (windows / "System32").mkdir(parents=True)
    monkeypatch.setenv("SystemRoot", str(windows))
    monkeypatch.setattr(files, "_in_temp", lambda path: False)  # this test's "Windows" sits in the temp folder
    (home / "Documents" / ".env").write_text("KEY=x")
    (home / ".ssh").mkdir()
    (home / "Documents" / "notes.txt").write_text("x")
    assert "Windows" in files.protected(windows / "System32")
    assert "keys" in files.protected(home / "Documents" / ".env")
    assert "hidden" in files.protected(home / ".ssh")
    assert "Jarvis" in files.protected(Path(files.__file__))  # its own code
    assert "whole Documents" in files.protected(home / "Documents")
    assert "drive" in files.protected(Path(Path.cwd().anchor))
    assert files.protected(home / "Documents" / "notes.txt") == ""  # the owner's own files are theirs
    for out in (run(files.delete_file(str(windows / "System32"))),
                run(files.rename_file(str(home / "Documents" / ".env"), "x")),
                run(files.move_file(str(home / "Documents"), "desktop")),
                run(files.copy_file(str(home / "Documents" / "notes.txt"), str(windows)))):
        assert "error" in out
    assert (windows / "System32").is_dir() and (home / "Documents" / ".env").exists()


def test_folders_rename_move_copy_and_new_folder_inside_a_folder_found_by_name(tmp_path, monkeypatch):
    files, home = _owner_home(tmp_path, monkeypatch)
    other = tmp_path / "D"  # another drive
    (other / "Work" / "Projects").mkdir(parents=True)
    monkeypatch.setattr(files, "fixed_drives", lambda: [other])
    trip = home / "Desktop" / "trip photos"
    trip.mkdir()
    (trip / "a.jpg").write_text("x")
    # rename a folder: no extension added
    assert run(files.rename_file(str(trip), "goa 2026")) == {"renamed": "trip photos", "to": "goa 2026"}
    goa = home / "Desktop" / "goa 2026"
    # move it into 'Projects', found by name on the other drive
    assert run(files.move_file(str(goa), "Projects folder"))["to"] == str(other / "Work" / "Projects")
    assert (other / "Work" / "Projects" / "goa 2026" / "a.jpg").exists()
    # copy it back to documents, make a folder in Projects
    assert run(files.copy_file(str(other / "Work" / "Projects" / "goa 2026"), "documents"))["saved_as"] == "goa 2026"
    assert run(files.new_folder("bills", "projects"))["in"] == str(other / "Work" / "Projects")
    # never into itself
    assert "into itself" in run(files.move_file(str(other / "Work"), str(other / "Work" / "Projects")))["error"]
    assert "no folder" in run(files.move_file(str(home / "Documents" / "goa 2026"), "nowhere"))["error"]


def test_two_folders_with_the_name_are_asked_about(tmp_path, monkeypatch):
    files, home = _owner_home(tmp_path, monkeypatch)
    (home / "Documents" / "Notes").mkdir()
    (home / "Desktop" / "Notes").mkdir()
    (home / "Downloads" / "x.txt").write_text("x")
    out = run(files.move_file(str(home / "Downloads" / "x.txt"), "notes"))
    assert "Which one" in out["error"] and len(out["found"]) == 2
    # then 'the second one' is a folder just listed
    second = files._recent["found"][1]
    assert run(files.move_file(str(home / "Downloads" / "x.txt"), "the second one"))["to"] == str(second)


def test_find_file_everywhere_searches_every_drive(tmp_path, monkeypatch):
    files, home = _owner_home(tmp_path, monkeypatch)
    other = tmp_path / "D"
    other.mkdir()
    monkeypatch.setattr(files, "fixed_drives", lambda: [other])
    assert files.search_roots("everywhere") == [home, other]
    assert files.search_roots("అన్నిచోట్ల") == [home, other]


# ---- 18 Dec 13:01-13:08: "press Enter" / post / comment, WhatsApp stuck behind, a woman's voice -----------------


@pytest.mark.parametrize("said, button", [
    ("press enter", "Enter"), ("hit enter jarvis", "Enter"), ("enter dabao", "Enter"),
    ("click post", "Post"), ("post the comment", "Post"), ("press the comment button", "Comment"),
    ("ఎంటర్ ప్లేస్ చేయండి Jarvis", "Enter"), ("ఎంటర్ నొక్కు", "Enter"), ("Enter press చేయండి", "Enter"),
    ("एंटर दबाओ", "Enter"), ("కామెంట్ పోస్ట్ చేయండి", "Post"), ("पोस्ट कर दो", "Post"),
    ("సెండ్ బటన్ నొక్కండి", "Send"), ("कमेंट बटन दबाओ", "Comment"),
])
def test_press_enter_post_and_comment_by_voice(monkeypatch, said, button):
    from app.desktop import offline
    from app.tools import screen

    pressed = []

    async def send_now(b):
        pressed.append(b)
        return {"pressed": b}

    monkeypatch.setattr(screen, "send_now", send_now)
    monkeypatch.setattr("app.tools._shell.session_locked", lambda: False)
    out = asyncio.run(offline.handle(said, fast_only=True))
    if out is None:
        out = asyncio.run(offline.handle(offline.spoken_fast(said) or "", fast_only=True))
    assert pressed == [button] and out in offline._FAST_OK


@pytest.mark.parametrize("said", ["send it", "పంపియ్యండి", "comment on this video", "post a comment saying nice",
                                  "enter the password", "సెండ్ చేయండి"])
def test_words_that_answer_a_question_or_need_more_are_left_to_the_ai(monkeypatch, said):
    from app.desktop import offline
    from app.tools import screen

    async def send_now(b):
        raise AssertionError("pressed")

    monkeypatch.setattr(screen, "send_now", send_now)
    assert asyncio.run(offline.handle(said, fast_only=True)) is None
    assert offline.spoken_fast(said) is None


def test_nothing_is_pressed_on_a_locked_laptop(monkeypatch):
    from app.desktop import offline
    from app.tools import screen

    monkeypatch.setattr(screen, "send_now", lambda b: (_ for _ in ()).throw(AssertionError("pressed")))
    monkeypatch.setattr("app.tools._shell.session_locked", lambda: True)
    assert "locked" in asyncio.run(offline.handle("press enter", fast_only=True))


def test_whatsapp_stuck_behind_is_brought_to_the_front(monkeypatch):
    from app.tools import whatsapp

    monkeypatch.setattr(whatsapp, "LOAD_SECONDS", 0)
    monkeypatch.setattr(whatsapp, "COLD_START_EXTRA", 0)
    monkeypatch.setattr(whatsapp, "POLL_SECONDS", 0.01)
    monkeypatch.setattr(whatsapp, "NUDGE_EVERY", 0.02)
    monkeypatch.setattr(whatsapp, "WAIT_FOR_FRONT", 2)
    front = {"exe": "Code.exe"}
    nudges = []

    def bring(process="", title=""):
        nudges.append(process)
        front["exe"] = "WhatsApp.Root.exe"  # Windows let it up
        return "WhatsApp"

    monkeypatch.setattr(whatsapp, "bring_to_front", bring)
    monkeypatch.setattr(whatsapp, "foreground_app", lambda: front["exe"])
    assert asyncio.run(whatsapp._wait_until_in_front()) is True and nudges == ["whatsapp"]


def test_switch_to_app_brings_the_window_up_from_this_program(monkeypatch):
    from app.tools import apps

    monkeypatch.setattr(apps, "is_windows", lambda: True)
    monkeypatch.setattr(apps, "bring_to_front", lambda process="", title="": "WhatsApp")

    async def no_powershell(*a, **k):
        raise AssertionError("AppActivate from PowerShell was not needed")

    monkeypatch.setattr(apps, "powershell", no_powershell)
    assert asyncio.run(apps.switch_to_app("WhatsApp")) == {"switched_to": "WhatsApp"}


def test_jarvis_speaks_with_a_mans_voice_in_every_language(monkeypatch):
    import sys
    import types

    from app.tools.telegram_voice import EdgeVoice
    from app.voice import languages, windows_voice

    used = []

    class Communicate:
        def __init__(self, text, voice):
            used.append(voice)

        async def stream(self):
            if len(used) == 1:
                return  # the first try sends nothing
            yield {"type": "audio", "data": b"mp3"}

    monkeypatch.setitem(sys.modules, "edge_tts", types.SimpleNamespace(Communicate=Communicate))

    async def speak(language):
        return [c async for c in EdgeVoice().stream("hello", language)]

    for language, man in (("te-IN", "Mohan"), ("en-IN", "Prabhat"), ("hi-IN", "Madhur")):
        used.clear()
        assert asyncio.run(speak(language)) == [b"mp3"] and all(man in v for v in used) and len(used) == 2
    for name in ("Kajal", "Shruti", "Neerja", "Swara", "Zira"):
        assert name not in repr([lang.twilio_voice for lang in languages.LANGUAGES.values()]), name
    assert "Gender -eq 'Male'" in windows_voice.SPEAK.split("$v = $voices | Where-Object { $_.VoiceInfo.Culture")[0]


# ---- 18 Dec 13:47: "open the screenshot folder" opened a screenshot, three times ----------------------------------


def test_the_screenshot_folder_opens_the_folder_not_a_screenshot(tmp_path, monkeypatch):
    from app.tools import screen

    files, home = _owner_home(tmp_path, monkeypatch)
    shots = home / "Pictures" / "Screenshots"
    shots.mkdir(parents=True)
    (shots / "Screenshot 1.png").write_bytes(b"png")
    monkeypatch.setattr(screen, "screenshot_folder", lambda: shots)
    opened = []
    monkeypatch.setattr(files, "_open", opened.append)
    for said in (str(shots), "screenshot folder", "the screenshots folder", "screenshots", "స్క్రీన్‌షాట్ ఫోల్డర్",
                 "स्क्रीनशॉट फ़ोल्डर"):
        assert files._target(said) == shots, said
    assert files._target("the screenshot") == shots / "Screenshot 1.png"  # one screenshot: the newest
    run(files.open_file(str(shots)))  # the path find_file gave: as it is
    assert opened == [shots]


def test_find_file_puts_folders_first_when_a_folder_is_asked_for(tmp_path, monkeypatch):
    files, home = _owner_home(tmp_path, monkeypatch)
    (home / "Desktop" / "Screenshot 2.png").write_bytes(b"png")  # newer than the folder
    folder = home / "Documents" / "Screenshots"
    folder.mkdir()
    import os
    os.utime(folder, (1, 1))
    out = run(files.find_file("screenshot folder"))
    assert out["files"][0]["name"] == "Screenshots" and out["total_found"] == 2


# ---- 18 Dec 13:57-14:00: the screenshot folder again, 'open the screenshot' took one, 'how many files' ---------


def _shots(tmp_path, monkeypatch):
    from app.tools import screen

    files, home = _owner_home(tmp_path, monkeypatch)
    pictures = home / "Pictures"
    shots = pictures / "Screenshots"
    shots.mkdir(parents=True)
    for n in range(3):
        (shots / f"Screenshot {n}.png").write_bytes(b"png")
    (shots / "old").mkdir()
    monkeypatch.setattr(screen, "screenshot_folder", lambda: shots)
    monkeypatch.setattr("app.tools.files.known_folder",
                        lambda name: {"pictures": pictures}.get(name.strip().lower().removeprefix("my ")))
    monkeypatch.setattr(files, "explorer_folder", lambda: None)
    return files, shots


def test_a_short_path_or_plural_is_the_folder(tmp_path, monkeypatch):
    files, shots = _shots(tmp_path, monkeypatch)
    for said in ("Pictures/Screenshots", "pictures\\Screenshots", "Screenshots", "my screenshots",
                 "the screenshot folder"):
        assert files._target(said) == shots, said
    assert files._target("the screenshot").parent == shots and files._target("the screenshot").is_file()


@pytest.mark.parametrize("said, opened", [
    ("Can you open the screenshot folder?", "screenshot folder"), ("open my screenshots", "screenshot folder"),
    ("open the folder where screenshots are saved", "screenshot folder"),
    ("స్క్రీన్‌షాట్ ఫోల్డర్ ఓపెన్ చేయండి", "screenshot folder"), ("स्क्रीनशॉट फ़ोल्डर खोलो", "screenshot folder"),
    ("Open the screenshot.", "the screenshot"), ("open my last screenshot", "the screenshot"),
    ("స్క్రీన్‌షాట్ ఓపెన్ చేయండి", "the screenshot"),
])
def test_screenshots_open_without_the_ai(monkeypatch, said, opened):
    from app.desktop import offline
    from app.tools import files

    calls = []

    async def open_file(path):
        calls.append(path)
        return {"opened": "x.png"}

    monkeypatch.setattr(files, "open_file", open_file)
    out = asyncio.run(offline.handle(offline.clean(said), fast_only=True))
    if out is None:
        out = asyncio.run(offline.handle(offline.spoken_fast(said), fast_only=True))
    assert calls == [opened] and out


def test_how_many_files_in_this_folder(tmp_path, monkeypatch):
    from app.desktop import offline

    files, shots = _shots(tmp_path, monkeypatch)
    files._recent.update(last=shots)  # just opened it
    for said in ("How many files are there in the folder?", "how many files are in this folder",
                 "How many files are there in the screen folder?", "ఈ ఫోల్డర్లో ఎన్ని ఫైల్స్ ఉన్నాయి",
                 "इस फ़ोल्डर में कितनी फ़ाइलें हैं"):
        out = asyncio.run(offline.handle(offline.clean(said), fast_only=True))
        if out is None:
            out = asyncio.run(offline.handle(offline.spoken_fast(said), fast_only=True))
        assert out == "Screenshots has 3 files and 1 folder.", said
    # nothing opened and no File Explorer window: ask which
    files._recent.update(last=None)
    assert "Which folder" in asyncio.run(offline.handle("how many files are in this folder", fast_only=True))
    # the folder showing in File Explorer
    monkeypatch.setattr(files, "explorer_folder", lambda: shots)
    assert "3 files" in asyncio.run(offline.handle("how many files are in this folder", fast_only=True))


def test_file_questions_after_an_answer_are_not_room_talk():
    from app.desktop.assistant import addressed_to_jarvis

    assert addressed_to_jarvis("How many files are there in the screen folder?")
    assert addressed_to_jarvis("ఆ ఫోల్డర్ లో ఉన్న పాత ఫైల్స్ అన్నీ డిలీట్ చేయండి")


def test_the_ai_can_count_a_folder_itself():
    from app.agents.coordinator import FAST_TOOLS

    assert {"list_folder", "recent_files"} <= FAST_TOOLS


# ---- 18 Dec 14:37-14:43: video commands in Telugu, levels said in words, 'OK sir' and nothing done ------------


def _fast(said):
    from app.desktop import offline

    out = asyncio.run(offline.handle(offline.clean(said), fast_only=True))
    english = None
    if out is None and (english := offline.spoken_fast(said)):
        out = asyncio.run(offline.handle(english, fast_only=True))
    return english, out


@pytest.fixture
def video_stubs(monkeypatch):
    from app.desktop import media_pause
    from app.tools import browser, system

    calls = []

    def rec(name, out):
        async def f(*a, **k):
            calls.append((name, a, k))
            return out
        return f

    monkeypatch.setattr(browser, "play_shown_video", rec("play_shown_video", {"playing": "Golmaal 5 trailer"}))
    monkeypatch.setattr(browser, "video_control", rec("video_control", {"done": "x"}))
    monkeypatch.setattr(browser, "browser_control", rec("browser_control", {"done": "x"}))
    monkeypatch.setattr(system, "set_volume", rec("set_volume", {"volume": 50}))
    monkeypatch.setattr(system, "change_volume", rec("change_volume", {"changed_by": 20}))
    monkeypatch.setattr(system, "toggle_mute", rec("toggle_mute", {"toggled_mute": True}))
    monkeypatch.setattr(media_pause, "play_now", lambda: calls.append(("play_now", (), {})) or True)
    monkeypatch.setattr(media_pause, "pause_now", lambda: calls.append(("pause_now", (), {})) or True)
    monkeypatch.setattr("app.tools._shell.session_locked", lambda: False)
    return calls


@pytest.mark.parametrize("said, call", [
    ("ప్లేది ఫస్ట్ వీడియో", ("play_shown_video", (1,), {})),
    ("Now play first video.", ("play_shown_video", (1,), {})),
    ("play the second video", ("play_shown_video", (2,), {})),
    ("दूसरा वीडियो चलाओ", ("play_shown_video", (2,), {})),
    ("Unmute the video.", ("video_control", ("unmute",), {})),
    ("అన్మ్యూట్ ది వీడియో వాల్యూమ్", ("video_control", ("unmute",), {})),
    ("వీడియోని అన్మ్యూట్ చేయండి", ("video_control", ("unmute",), {})),
    ("వీడియో మ్యూట్ చేయండి", ("video_control", ("mute",), {})),
    ("वीडियो अनम्यूट करो", ("video_control", ("unmute",), {})),
    ("వీడియో వాల్యూమ్ని ఫిఫ్టీ పర్సెంట్కి తగ్గియండి", ("set_volume", (50,), {"target": "video"})),
    ("YouTube వీడియో సౌండ్ని ఫిఫ్టీ పర్సెంట్కి తగ్గియండి", ("set_volume", (50,), {"target": "video"})),
    ("వీడి వీడియో వాల్యూమ్ తగ్గియండి ఫిఫ్టీ పర్సెంట్కి తగ్గియండి", ("set_volume", (50,), {"target": "video"})),
    ("వాల్యూమ్ నలభైకి పెట్టు", ("set_volume", (40,), {"target": ""})),
    ("वीडियो की आवाज़ पचास पर कर दो", ("set_volume", (50,), {"target": "video"})),
    ("वॉल्यूम 30 परसेंट कर दो", ("set_volume", (30,), {"target": ""})),
    ("వీడియో వాల్యూమ్ని పెంచండి", ("change_volume", (20,), {"target": "video"})),
    ("వీడియోని ప్లే చేయండి", ("play_now", (), {})),
    ("ఇప్పుడు యూట్యూబ్లో ఉన్న వీడియోని ప్లే చేయండి", ("play_now", (), {})),
    ("ప్లే చేయండి", ("play_now", (), {})),  # was 'pause'
    ("పాజ్ చేయండి", ("pause_now", (), {})),
    ("వీడియో ఆపండి", ("pause_now", (), {})),
    ("वीडियो चलाओ", ("play_now", (), {})),
    ("వీడియోలు రిఫ్రెష్ చేయండి", ("browser_control", ("reload",), {})),
    ("వెనక్కి పోండి", ("browser_control", ("go_back",), {})),
    ("Repeat from the beginning.", ("video_control", ("restart",), {})),
])
def test_video_commands_said_any_way_run_at_once(video_stubs, said, call):
    english, out = _fast(said)
    assert video_stubs == [call] and out, (english, out)


def test_mute_alone_is_still_the_laptop(video_stubs):
    _fast("mute")
    assert video_stubs == [("toggle_mute", (True,), {})]  # mutes, never switches (24 Dec: "unmute it" muted it)
    video_stubs.clear()
    _fast("unmute")
    assert video_stubs == [("toggle_mute", (False,), {})]


def test_a_video_at_full_volume_turns_the_laptop_up(monkeypatch):
    from app.agents.base import ToolCall
    from app.agents.instant import instant_reply
    from app.tools import system

    pressed = []
    monkeypatch.setattr(system, "is_windows", lambda: True)
    monkeypatch.setattr(system, "_press", lambda key, n: pressed.append((key, n)))

    async def full(change, *args):
        return {"apps": ["brave"], "volume": 100, "at_max": True}

    monkeypatch.setattr(system, "_playing_app", full)
    out = asyncio.run(system.change_volume(20, target="video"))
    assert out["laptop_up"] and pressed == [(system.VK_VOLUME_UP, 20 // system.VOLUME_STEP)]
    assert "full volume" in instant_reply([(ToolCall("1", "change_volume", {"by": 20}), out)])


def test_media_volume_says_when_it_is_already_full(monkeypatch):
    from app.desktop import app_volume

    class Vol:
        def __init__(self, v):
            self.v = v

        def GetMasterVolume(self):
            return self.v

        def SetMasterVolume(self, v, _):
            self.v = v

    session = types.SimpleNamespace(SimpleAudioVolume=Vol(1.0))
    monkeypatch.setattr(app_volume, "media_sessions", lambda: [session])
    monkeypatch.setattr(app_volume, "_name", lambda s: "brave")
    monkeypatch.setattr(app_volume, "current_ducker", None)
    assert app_volume.change_media(20)["at_max"] is True
    assert app_volume.change_media(-20)["at_max"] is False and session.SimpleAudioVolume.v == pytest.approx(0.8)


def test_unmute_the_video_unmutes_the_browser_and_youtubes_button(monkeypatch):
    from app.desktop import app_volume
    from app.tools import browser, uia

    muted = []
    monkeypatch.setattr(app_volume, "mute_media", lambda mute: muted.append(mute) or ["brave"])
    monkeypatch.setattr(browser, "_foreground_browser", lambda: "brave")
    monkeypatch.setattr("app.tools._shell.is_windows", lambda: True)
    pressed = []
    els = [Element("e1", "Button", "Unmute (m)"), Element("e2", "Button", "Settings")]

    async def window_elements():
        return "YouTube", els

    async def press(e, *a, **k):
        pressed.append(e.name)
        return Result("pressed")

    monkeypatch.setattr(uia, "window_elements", window_elements)
    monkeypatch.setattr(uia, "press", press)
    assert asyncio.run(browser.video_control("unmute")) == {"done": "unmute"}
    assert muted == [False] and pressed == ["Unmute (m)"]
    pressed.clear()
    asyncio.run(browser.video_control("mute"))  # no "Mute (m)" button showing: the browser's sound only
    assert muted == [False, True] and pressed == []


def test_play_a_shown_video_looks_again_when_youtube_redraws(monkeypatch):
    from app.tools import browser, uia

    video = Element("e1", "Hyperlink", "Golmaal 5 | Official Trailer 3 million views 2 days ago", x=10, y=10, w=300,
                    h=40)
    looks, presses = [], iter(["gone", "pressed"])

    async def window_elements():
        looks.append(1)
        return "YouTube", [video]

    async def press(e, *a, **k):
        return Result(next(presses))

    monkeypatch.setattr("app.tools._shell.is_windows", lambda: True)
    monkeypatch.setattr(uia, "window_elements", window_elements)
    monkeypatch.setattr(uia, "press", press)
    monkeypatch.setattr(browser, "_foreground_browser", lambda: "chrome")
    assert asyncio.run(browser.play_shown_video(1))["playing"].startswith("Golmaal") and len(looks) == 2


@pytest.mark.parametrize("reply, said, nudged", [
    ("సరే, సర్.", "ప్లేది ఫస్ట్ వీడియో", True),
    ("సరే, సర్.", "వీడియో వాల్యూమ్ని ఫిఫ్టీ పర్సెంట్కి తగ్గియండి", True),
    ("Okay, sir.", "play the video", True),
    ("Okay, sir.", "thanks jarvis", False),
    ("OK sir", "ok", False),
])
def test_a_bare_ok_to_a_request_is_asked_again(reply, said, nudged):
    from app.agents.coordinator import bare_ok_to_a_request

    assert bare_ok_to_a_request(reply, said) is nudged


def test_words_that_arent_a_request_dont_repeat_the_last_action():
    from app.agents.coordinator import COORDINATOR_INSTRUCTIONS

    assert "never repeat the last action" in COORDINATOR_INSTRUCTIONS


# ---- 18 Dec, the live test of every action: answers made up instead of the tool ---------------------------------


@pytest.mark.parametrize("reply", ["I have saved your phone number and location.", "I have deleted the folder x.",
                                   "I've cleared the done items.", "I have forgotten your address."])
def test_i_have_done_it_without_a_tool_is_a_claim(reply):
    from app.agents.coordinator import claims_action

    assert claims_action(reply)


def test_the_coordinator_has_the_tools_it_made_answers_up_for():
    from app.agents.coordinator import FAST_TOOLS

    assert {"system_usage", "recent_activity", "suggest_routines", "largest_files", "download_status",
            "list_watches", "cancel_watch", "save_my_details", "get_my_details", "forget_my_detail",
            "clear_done_todos", "undo_file_change", "youtube_choices"} <= FAST_TOOLS


def test_undo_a_new_folder_only_while_it_is_empty(tmp_path, monkeypatch):
    files, home = _owner_home(tmp_path, monkeypatch)
    monkeypatch.setattr(files, "_last_change", {})
    run(files.new_folder("x"))
    assert run(files.undo_file_change())["undone"] == "made" and not (home / "Desktop" / "x").exists()
    run(files.new_folder("y"))
    (home / "Desktop" / "y" / "note.txt").write_text("keep me")
    assert "isn't empty" in run(files.undo_file_change())["error"]
    assert (home / "Desktop" / "y" / "note.txt").exists()


def test_show_me_a_long_request_is_not_an_app_switch(monkeypatch):
    from app.desktop import offline
    from app.tools import apps

    async def no_window(name):
        return {"error": f"There's no open window for {name}."}

    monkeypatch.setattr(apps, "switch_to_app", no_window)
    assert not any(p.match("show me some lofi videos on youtube to choose from") for p, h in offline.COMMANDS
                   if h is offline._switch)
    assert asyncio.run(offline.handle("show me the reviews")) is None  # not an app: the AI's to answer
    assert "no open window" in asyncio.run(offline.handle("switch to photoshop"))  # asked for: say so


# ---- 18 Dec: 'not suitable for conversation': two filler sentences, 'done' for everything, 'sir' every time ----


@pytest.mark.parametrize("reply, language, recent, spoken", [
    ("సరే, sir, చేస్తున్నాను.", "te-IN", [], "సరే, చేస్తున్నాను, సర్."),  # their script, once
    ("సరే, sir, చేస్తున్నాను.", "te-IN", ["Done, sir."], "సరే, చేస్తున్నాను."),  # said a moment ago: not again
    ("సర్, ఫ్లాష్‌లైట్ ఆన్ చేయడానికి టూల్ లేదు.", "te-IN", [], "ఫ్లాష్‌లైట్ ఆన్ చేయడానికి టూల్ లేదు, సర్."),
    ("Sir, I opened it. Anything else?", "en-IN", [], "I opened it, sir. Anything else?"),
    ("Okay sir, done sir.", "en-IN", [], "Okay, done, sir."),
    ("डाडी को भेज दूँ, sir?", "hi-IN", [], "डाडी को भेज दूँ, सर?"),
    ("Sir Isaac Newton was a physicist.", "en-IN", [], "Sir Isaac Newton was a physicist."),
    ("Opening YouTube in Brave.", "en-IN", [], "Opening YouTube in Brave."),
])
def test_sir_now_and_then_in_the_replys_own_script(reply, language, recent, spoken):
    from app.agents.coordinator import tidy_reply

    assert tidy_reply(reply, language, "sir", recent) == spoken
    assert tidy_reply(reply, language, "", recent) == reply  # no address set: untouched


def test_a_slow_request_gets_one_short_line_and_not_always_the_same():
    from app.agents.coordinator import WORKING_LINES, working_line

    for language, lines in WORKING_LINES.items():
        assert all(len(line.split()) <= 4 and line.count(".") + line.count("।") <= 1 for line in lines)
        assert {working_line(language) for _ in range(60)} == set(lines)


@pytest.mark.parametrize("english, language, said", [
    ("Turned it up.", "te-IN", "పెంచాను."), ("Turned it down.", "hi-IN", "कम कर दिया।"),
    ("Volume set to 50.", "te-IN", "వాల్యూమ్ 50 కి పెట్టాను."), ("Volume set to 30.", "hi-IN", "आवाज़ 30 पर कर दी।"),
    ("Unmuted the video.", "te-IN", "వీడియో అన్‌మ్యూట్ చేశాను."), ("Pressed Enter.", "hi-IN", "एंटर दबा दिया।"),
    ("Playing Golmaal 5 trailer.", "te-IN", "Golmaal 5 trailer ప్లే చేస్తున్నాను."),
    ("Screenshots has 230 files.", "te-IN", "Screenshots లో 230 ఫైల్స్ ఉన్నాయి."),
    ("Turned it up.", "en-IN", "Turned it up."),
])
def test_fast_commands_say_what_they_did_in_the_owners_language(english, language, said):
    from app.desktop.offline import said_in

    assert said_in(english, language) == said


# ---- 18 Dec 15:49: Gemini's free requests for the day used up; English heard as Telugu --------------------------


def _out_for_today(retry_seconds=78047):
    from google.genai import errors as genai_errors

    return genai_errors.ClientError(429, {"error": {
        "code": 429, "status": "RESOURCE_EXHAUSTED",
        "message": "Quota exceeded for metric: generate_content_free_tier_requests, limit: 500, model: x, "
                   "description: Generate content requests per day limit exceeded on Free Tier. "
                   f"Please retry in {retry_seconds}s.",
        "details": [{"@type": "type.googleapis.com/google.rpc.QuotaFailure",
                     "violations": [{"quotaId": "GenerateRequestsPerDayPerProjectPerModel-FreeTier"}]},
                    {"@type": "type.googleapis.com/google.rpc.RetryInfo", "retryDelay": f"{retry_seconds}s"}]}})


def test_todays_limit_stops_asking_gemini_and_rests_the_main_model_until_it_resets(monkeypatch):
    from google.genai import types

    from app.agents import gemini
    from app.agents.base import LLMMessage
    from tests.test_gemini import generate, reply, with_fallbacks

    now = [1000.0]
    monkeypatch.setattr("app.agents.gemini.time.monotonic", lambda: now[0])
    monkeypatch.setitem(gemini._OUT, "until", 0.0)
    assert gemini.per_day(_out_for_today()) and gemini._retry_after(_out_for_today()) == 78047
    # the main model is out for the day, a fallback still answers: the main one isn't asked again for hours
    llm = with_fallbacks([_out_for_today()], reply(types.Part(text="from fb1")), reply(types.Part(text="fb1 again")))
    assert generate(llm, [LLMMessage(role="user", content="x")]).text == "from fb1"
    now[0] += 3600
    assert generate(llm, [LLMMessage(role="user", content="y")]).text == "fb1 again"
    assert [r["model"] for r in llm.client.models.requests] == ["m", "fb1", "fb1"]
    # every model out: OutForToday, and then nothing is sent for 10 minutes
    llm = with_fallbacks([_out_for_today(), _out_for_today(), _out_for_today()])
    with pytest.raises(gemini.OutForToday):
        generate(llm, [LLMMessage(role="user", content="x")])
    sent = len(llm.client.models.requests)
    with pytest.raises(gemini.OutForToday):
        generate(llm, [LLMMessage(role="user", content="y")])
    assert len(llm.client.models.requests) == sent and gemini.out_for_now() > 0


def test_a_backup_key_answers_when_the_first_has_used_todays_requests_and_the_first_comes_back(monkeypatch):
    from google.genai import types

    from app.agents import gemini
    from app.agents.base import LLMMessage
    from app.config import Settings
    from tests.test_gemini import FakeClient, FlakyModels, generate, reply

    now = [1000.0]
    monkeypatch.setattr("app.agents.gemini.time.monotonic", lambda: now[0])
    monkeypatch.setitem(gemini._OUT, "until", 0.0)
    monkeypatch.setattr(gemini, "_KEY_OUT", {})
    first, second = FakeClient(), FakeClient()
    first.models = FlakyModels([_out_for_today(3600), _out_for_today(3600)], reply(types.Part(text="first again")))
    second.models = FlakyModels([], reply(types.Part(text="from key 2")), reply(types.Part(text="key 2 again")))
    llm = gemini.GeminiLLM(model="m", client=first, backup_clients=[second], fallback_models=["fb1"])
    llm.retry_delay = 0
    # key 1: main model and fallback both out for today -> key 2 answers the same request
    assert generate(llm, [LLMMessage(role="user", content="x")]).text == "from key 2"
    assert [r["model"] for r in first.models.requests] == ["m", "fb1"]
    assert generate(llm, [LLMMessage(role="user", content="y")]).text == "key 2 again"
    assert len(first.models.requests) == 2 and not gemini.out_for_now()  # key 1 isn't asked again meanwhile
    # after key 1 resets, it is used again
    now[0] += 3601
    assert generate(llm, [LLMMessage(role="user", content="z")]).text == "first again"
    # every key out: OutForToday, and nothing is sent for 10 minutes
    gemini._KEY_OUT.clear()
    a, b = FakeClient(), FakeClient()
    a.models = FlakyModels([_out_for_today(), _out_for_today()])
    b.models = FlakyModels([_out_for_today(), _out_for_today()])
    llm = gemini.GeminiLLM(model="m", client=a, backup_clients=[b], fallback_models=["fb1"])
    with pytest.raises(gemini.OutForToday):
        generate(llm, [LLMMessage(role="user", content="x")])
    assert len(a.models.requests) == len(b.models.requests) == 2 and gemini.out_for_now() > 0
    # the setting: GEMINI_BACKUP_KEYS and GEMINI_API_KEY_2 both count, the main key isn't repeated
    settings = Settings(gemini_api_key="k1", gemini_backup_keys="k2, k1 ,k3")
    built = gemini.GeminiLLM.from_settings(settings)
    assert len(built.clients) == 3


def test_todays_limit_is_said_plainly_and_the_laptops_brain_goes_first(monkeypatch):
    from app.agents import coordinator, gemini
    from app.desktop.offline import _ai_down_messages
    from app.desktop.offline_brain import LocalFirst

    error = f"llm_error: {gemini.OutForToday()}"
    assert coordinator._is_daily_limit(error) and coordinator._is_rate_limit(error)
    assert "today's free limit" in coordinator.OUT_FOR_TODAY["en-IN"]
    assert coordinator.OUT_FOR_TODAY["te-IN"] in _ai_down_messages()  # the laptop rescues a simple command
    first = LocalFirst(primary=None, clock=lambda: 0.0)
    monkeypatch.setitem(gemini._OUT, "until", 0.0)
    assert not first.gemini_struggling()
    monkeypatch.setitem(gemini._OUT, "until", gemini.time.monotonic() + 600)
    assert first.gemini_struggling()


@pytest.mark.parametrize("said, code", [
    ("switch to Telugu", "te-IN"), ("Switch to English.", "en-IN"), ("speak in Hindi", "hi-IN"),
    ("talk to me in english please", "en-IN"), ("Jarvis, switch to telugu", "te-IN"),
    ("change the language to Hindi", "hi-IN"), ("Telugu mode", "te-IN"), ("తెలుగులో మాట్లాడు", "te-IN"),
    ("ఇంగ్లీష్ లో మాట్లాడండి", "en-IN"), ("ఇంగ్లీష్ కి మారు", "en-IN"), ("हिंदी में बात करो", "hi-IN"),
    ("इंग्लिश में बोलो", "en-IN"), ("english mein baat karo", "en-IN"), ("telugu lo matladu", "te-IN"),
    ("అన్మ్యూట్ ది వీడియో వాల్యూమ్", None), ("translate this to telugu", None), ("play telugu songs", None),
    ("what is telugu for hello", None),
])
def test_switch_language_phrases(said, code):
    from app.voice.languages import language_switch

    assert language_switch(said) == code


def test_the_language_stays_until_the_owner_says_to_switch():
    from tests.test_desktop import EchoBrain, make, say

    async def scenario():
        brain, chosen = EchoBrain(), []
        a, stt, tts, out, *_ = make(brain=brain, beeps=False, auto_languages=["en-IN", "te-IN", "hi-IN"],
                                    switch_by_word=True, on_language_chosen=chosen.append)
        await a.on_wake()
        await say(stt, "అన్మ్యూట్ ది వీడియో వాల్యూమ్")  # English, written in Telugu letters
        await a.wait_idle()
        assert a.ctx.language == "en-IN" and tts.languages[-1] == "en-IN"  # still English
        await say(stt, "switch to Telugu")
        await a.wait_idle()
        assert a.ctx.language == "te-IN" and tts.spoken[-1].startswith("సరే, ఇక నుంచి తెలుగులో")
        assert brain.calls[-1][1] != "switch to Telugu"  # answered without the AI
        assert chosen == ["te-IN"] and a.opts.stt_language == "multi"  # remembered; mixed speech heard
        await say(stt, "open notepad")  # English words, still answered in Telugu
        await a.wait_idle()
        assert a.ctx.language == "te-IN"
        await say(stt, "speak in English")
        await a.wait_idle()
        assert a.ctx.language == "en-IN" and a.opts.stt_language == "en-IN" and chosen == ["te-IN", "en-IN"]
        a.announce("Your download is done.", "te-IN")  # an announcement doesn't switch it either
        await a.wait_idle()
        assert a.ctx.language == "en-IN"
        await a.close()

    asyncio.run(scenario())


def test_whatsapp_already_open_isnt_waited_on_and_the_coordinator_sends_without_the_daily_agent(monkeypatch):
    """18 Dec: every WhatsApp message waited 4 s after switching to an open WhatsApp, and went coordinator ->
    daily agent -> tool -> daily agent -> coordinator (two more AI calls)."""
    from app.agents.coordinator import FAST_TOOLS
    from app.agents.limits import KINDS
    from app.agents.outside_text import OUTSIDE_TEXT_TOOLS
    from app.tools import apps, whatsapp

    waits = []
    monkeypatch.setattr(whatsapp, "_wait_until_in_front", lambda load=None: _done(waits.append(load) or True))

    async def switched(name):
        return {"switched_to": "WhatsApp"}

    monkeypatch.setattr(apps, "switch_to_app", switched)
    assert asyncio.run(whatsapp._open_whatsapp("")) is None and waits == [whatsapp.ALREADY_OPEN_SETTLE]

    async def not_running(name):
        return {"error": "not open"}

    async def opened(name):
        return {"opened": "WhatsApp"}

    monkeypatch.setattr(apps, "switch_to_app", not_running)
    monkeypatch.setattr(apps, "open_app", opened)
    asyncio.run(whatsapp._open_whatsapp(""))
    assert waits[-1] is None  # a cold start still gets the full wait
    assert {"send_whatsapp_to", "send_whatsapp", "read_whatsapp", "open_whatsapp_chat"} <= FAST_TOOLS
    tools = {t.name: t for t in whatsapp.get_tools()}
    assert tools["send_whatsapp_to"].confirm and tools["send_whatsapp"].confirm  # still asked before sending
    assert "read_whatsapp" in tools["open_whatsapp_chat"].description  # a name isn't a number
    assert "send_whatsapp_to" in KINDS and "read_whatsapp" in OUTSIDE_TEXT_TOOLS  # by tool name, whoever calls it


async def _done(value):
    return value


def test_the_ai_failing_after_the_tools_ran_says_what_was_done_not_the_limit():
    """18 Dec 21:26: the WhatsApp chat was opened, then the last AI call hit Groq's limit and the owner heard
    'used up today's free limit'."""
    from app.agents.base import LLMResponse, Task, Tool, ToolCall, ToolLoopAgent, params

    class OnceThenOut:
        def __init__(self, call):
            self.call, self.calls = call, 0

        async def generate(self, *, system, messages, tools):
            self.calls += 1
            if self.calls == 1:
                return LLMResponse(tool_calls=[self.call])
            raise RuntimeError("429 RESOURCE_EXHAUSTED: today's free requests per day are used up")

    specialist = Tool("ask_daily_agent", "x", params(),
                      lambda **kw: {"ok": True, "summary": "Opened the Nithin Home chat.", "data": {}})
    agent = ToolLoopAgent(name="coordinator", description="d", instructions="", llm=OnceThenOut(
        ToolCall(id="1", name="ask_daily_agent", args={})), tools=[specialist])
    out = asyncio.run(agent.run(Task(instruction="open Nithin Home chat")))
    assert out.ok and out.summary == "Opened the Nithin Home chat." and not out.error
    # nothing ran: the limit is said as before
    agent = ToolLoopAgent(name="coordinator", description="d", instructions="", llm=OnceThenOut(None),
                          tools=[specialist])
    agent.llm.calls = 1
    out = asyncio.run(agent.run(Task(instruction="hi")))
    assert not out.ok and out.error.startswith("llm_error")
    # a tool that failed isn't reported as done
    broken = Tool("ask_daily_agent", "x", params(), lambda **kw: {"error": "WhatsApp isn't open"})
    agent = ToolLoopAgent(name="coordinator", description="d", instructions="", llm=OnceThenOut(
        ToolCall(id="1", name="ask_daily_agent", args={})), tools=[broken])
    assert asyncio.run(agent.run(Task(instruction="open chat"))).error.startswith("llm_error")


def test_out_for_today_is_remembered_across_a_restart_for_the_same_key_only(monkeypatch):
    from google.genai import types

    from app.agents import gemini
    from app.agents.base import LLMMessage
    from tests.test_gemini import FakeClient, FlakyModels, generate, reply

    monkeypatch.setitem(gemini._OUT, "until", 0.0)
    monkeypatch.setattr(gemini, "_KEY_OUT", {})
    client = FakeClient()
    client.models = FlakyModels([_out_for_today(), _out_for_today()], reply(types.Part(text="x")))
    llm = gemini.GeminiLLM(model="m", client=client, fallback_models=["fb1"])
    llm._fingerprint = gemini._fingerprint("key-1")
    llm.retry_delay = 0
    with pytest.raises(gemini.OutForToday):
        generate(llm, [LLMMessage(role="user", content="x")])
    assert gemini.out_for_now() > 70000  # until Google's reset (~21.7 h), not 10 minutes
    # restart: forgotten in memory, read back from the file
    gemini._OUT["until"] = 0.0
    gemini._load_out(gemini._fingerprint("key-1"))
    assert gemini.out_for_now() > 70000
    gemini._OUT["until"] = 0.0
    gemini._load_out(gemini._fingerprint("a-new-key"))  # a new key in .env starts fresh
    assert gemini.out_for_now() == 0
    gemini._out_file().write_text("not json", encoding="utf-8")
    gemini._load_out(gemini._fingerprint("key-1"))
    assert gemini.out_for_now() == 0


def test_learning_at_the_limit_logs_one_line(caplog):
    from app.brain import learning

    class Brain:
        memory = None

        class llm:  # noqa: N801
            @staticmethod
            async def generate(**kw):
                raise RuntimeError("429 RESOURCE_EXHAUSTED: used up")

    turns = [learning.Turn(role="user", text="my sister is Priya")] if hasattr(learning, "Turn") else []
    with caplog.at_level("WARNING"):
        assert asyncio.run(learning.learn_safely(turns, Brain(), "Jai")) == []
    assert not any(r.exc_info for r in caplog.records)


@pytest.mark.parametrize("said", ["open whatsapp", "Open WhatsApp.", "open what's up", "open what's", "open water",
                                  "Now open whats app"])
def test_open_whatsapp_is_instant_however_it_is_heard(monkeypatch, said):
    from app.desktop import offline

    opened = []

    async def open_app(name, new_window=False):
        opened.append(name)
        return {"opened": name}

    monkeypatch.setattr(offline.apps, "open_app", open_app)
    assert asyncio.run(offline.handle(said, fast_only=True)) == "Opening WhatsApp." and opened == ["WhatsApp"]


def test_whatsapp_in_telugu_and_hindi_and_whats_up_stays_a_greeting():
    from app.desktop import offline

    assert offline.spoken_fast("వాట్సాప్ ఓపెన్ చేయండి") == "open whatsapp"
    assert offline.spoken_fast("व्हाट्सएप खोलो") == "open whatsapp"
    for said in ("what's up", "open whatsapp chat with Nithin", "open whatsapp web"):
        assert not any(p.match(said) and h is offline._whatsapp for p, h in offline.COMMANDS), said
