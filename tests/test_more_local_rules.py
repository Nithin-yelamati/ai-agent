"""Plain commands from real use that went to the AI (3 s) and are now done by the laptop's own rules (0.4 s).

Made from Jarvis's log, 1-24 Dec 2026 (python -m app.desktop.benchmark --examples 20); the volume is never really
changed here: system.set_volume and change_volume are stand-ins.
"""

import asyncio

import pytest

from app.desktop import offline
from app.tools import system


@pytest.fixture
def volume(monkeypatch):
    done = []

    async def set_volume(level, target=""):
        done.append(("set", level, target))
        return {"volume": level}

    async def change_volume(by, target=""):
        done.append(("change", by, target))
        return {"volume": 50}

    monkeypatch.setattr(system, "set_volume", set_volume)
    monkeypatch.setattr(system, "change_volume", change_volume)
    return done


@pytest.mark.parametrize("said, expected", [
    ("increase the volume to 100% in video", ("set", 100, "video")),
    ("Increase the volume in the video that playing to hundred", ("set", 100, "video")),
    ("Can you increase the volume of the video? To 3%?", ("set", 3, "video")),
    ("Jarvis, can you decrease the volume of the video?", ("change", -20, "video")),
    ("turn the volume of the song down", ("change", -20, "video")),
    ("set the volume to five", ("set", 5, "")),
    ("volume up", ("change", 20, "")),  # the laptop's own volume stays the laptop's
])
def test_the_volume_in_the_video(volume, said, expected):
    assert asyncio.run(offline.handle(said, fast_only=True)) is not None
    assert volume == [expected]


@pytest.mark.parametrize("said, english", [
    ("డిక్రీస్ వీడియో వాల్యూమ్ టూ టూ పర్సెంట్", "video volume to 2"),  # English in Telugu letters
    ("ఇంక్రీస్ ది వాల్యూమ్ టూ ఫిఫ్టీ", "volume to 50"),
    ("అగైన్ ప్లే ఫ్రమ్ ది బిగినింగ్", "play it again"),
    ("వీడియోని మళ్ళీ బిగినింగ్ నుంచి ప్లే చేయండి", "play it again"),
    ("మొదటి నుంచి ప్లే చేయండి", "play it again"),
    ("అది వీడియోని స్క్రోల్ అప్ చేయండి", "scroll up"),
    ("ఈ పేజీని స్క్రోల్ డౌన్ చేయండి", "scroll down"),
    ("స్క్రోల్ అప్ చేయండి", "scroll up"),  # as before
])
def test_telugu_said_plainly(said, english):
    assert offline.spoken_fast(said) == english


@pytest.mark.parametrize("said", ["వీడియో ప్లే చేయండి", "ప్లే చేయండి", "బిగినింగ్ ఏంటి", "ఫ్రమ్ ది బిగినింగ్ చెప్పు"])
def test_not_play_it_again(said):
    assert offline.spoken_fast(said) != "play it again"


@pytest.mark.parametrize("said, plain", [
    ("K. Now go back.", "go back"),
    ("Alright, go back", "go back"),
    ("So. Open notepad.", "Open notepad"),
    ("Okay. Now go back.", "go back"),
])
def test_a_false_start_is_left_out(said, plain):
    assert offline.clean(said) == plain


@pytest.mark.parametrize("said", [
    "what is the volume of the universe",  # no number, not a command
    "the video that is playing is nice",
])
def test_not_volume_commands(volume, said):
    assert asyncio.run(offline.handle(said, fast_only=True)) is None
    assert volume == []


def test_where_the_volume_is_said_after_it():
    assert offline.media_volume("increase the volume to 100% in video") == ("video", "increase the volume to 100%")
    assert offline.media_volume("Can you increase the volume of the video? To 3%?")[1] == \
        "Can you increase the volume To 3%?"
    assert offline.media_volume("volume up") == ("", "volume up")
    assert offline.media_volume("open the video") == ("", "open the video")  # no volume word: not a volume command


@pytest.mark.parametrize("said", ["Remove the typed text", "delete what you typed", "Okay. Clear the text box.",
                                  "erase what I typed", "backspace the typed message", "undo what you just typed"])
def test_remove_what_was_typed_without_the_ai(monkeypatch, said):
    from app.tools import keyboard

    done = []

    async def clear():
        done.append(1)
        return {"removed": 5}

    monkeypatch.setattr(keyboard, "clear_typed_text", clear)
    assert asyncio.run(offline.handle(said, fast_only=True)) == "Removed what I typed."
    assert done == [1]


def test_typing_itself_isnt_taken_for_removing():
    rule = [p for p, h in offline.COMMANDS if h is offline._clear_typed]
    for said in ("type hello", "remove the file", "delete the screenshot", "clear the chat"):
        assert not any(p.match(offline.clean(said)) for p in rule), said
