"""Fixes from the owner's log of 18 Dec (12:08-12:15)."""

import asyncio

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
