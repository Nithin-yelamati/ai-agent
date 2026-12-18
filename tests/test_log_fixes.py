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
