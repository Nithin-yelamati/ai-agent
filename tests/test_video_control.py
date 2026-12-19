"""Video in front: rewind, forward, from the start, previous video (keys recorded, nothing sent)."""

import asyncio

import pytest

from app.desktop import offline
from app.tools import browser


@pytest.fixture
def keys(monkeypatch):
    sent = []
    state = {"front": "chrome.exe", "browser_open": True}
    monkeypatch.setattr("app.tools._shell.is_windows", lambda: True)
    monkeypatch.setattr("app.tools.keyboard._send", lambda events: sent.append(events))
    monkeypatch.setattr("app.tools._shell.foreground_exe", lambda: state["front"])
    monkeypatch.setattr(browser, "_foreground_browser",  # conftest says "no browser in front" by default
                        lambda: "chrome" if state["front"] == "chrome.exe" else None)

    async def bring(name):
        if state["browser_open"]:
            state["front"] = "chrome.exe"
            return "chrome"
        return None

    monkeypatch.setattr(browser, "_bring_browser_to_front", bring)
    return sent, state


def presses(events, vk):
    return sum(1 for e in events if e[0] == vk and not e[2])  # key-down events: (vk, scan, flags)


def run(coro):
    return asyncio.run(coro)


def test_rewind_and_forward_press_the_arrows(keys):
    sent, _ = keys
    assert run(browser.video_control("rewind", 30)) == {"done": "rewind", "seconds": 30}
    assert presses(sent[-1], browser.VK_LEFT) == 6  # 5 s a press on YouTube
    assert run(browser.video_control("forward")) == {"done": "forward", "seconds": 10}
    assert presses(sent[-1], browser.VK_RIGHT) == 2


def test_restart_presses_home_and_previous_video_goes_back_a_page(keys):
    sent, _ = keys
    assert run(browser.video_control("restart")) == {"done": "restart"}
    assert presses(sent[-1], browser.VK_HOME) == 1
    assert run(browser.video_control("previous_video")) == {"done": "previous_video"}
    assert presses(sent[-1], browser.VK_LEFT) == 1 and presses(sent[-1], browser.VK_MENU) == 1  # Alt+Left


def test_keys_never_go_to_an_editor_in_front(keys):
    sent, state = keys
    state["front"] = "Code.exe"
    run(browser.video_control("rewind"))
    assert state["front"] == "chrome.exe"  # the browser came to the front first
    state["front"], state["browser_open"] = "Code.exe", False
    sent.clear()
    assert run(browser.video_control("rewind")) == {"error": "No video player or browser is open."}
    assert sent == []  # nothing typed into VS Code


def test_vlc_in_front_gets_the_keys(keys):
    sent, state = keys
    state["front"] = "vlc.exe"
    run(browser.video_control("forward", 5))
    assert state["front"] == "vlc.exe" and presses(sent[-1], browser.VK_RIGHT) == 1


@pytest.mark.parametrize("said, reply", [
    ("Can you go back to the previous video?", "Previous one."),
    ("rewind 30 seconds", "Back 30 seconds."),
    ("go back 10 seconds", "Back 10 seconds."),
    ("skip ahead", "Forward 10 seconds."),
    ("play it again", "From the start."),
    ("start from the beginning", "From the start."),
])
def test_spoken_video_commands_run_at_once_without_ai(keys, said, reply):
    assert run(offline.handle(said, fast_only=True)) == reply


@pytest.mark.parametrize("said, english", [
    ("రివైండ్ చెయ్యి", "rewind"), ("మళ్ళీ ప్లే చెయ్యి", "play it again"), ("ముందుకు తిప్పు", "skip ahead"),
    ("फिर से चलाओ", "play it again"), ("थोड़ा पीछे करो", "rewind"), ("आगे करो", "skip ahead"),
])
def test_telugu_and_hindi_video_commands(said, english):
    assert offline.spoken_fast(said) == english


def test_plain_go_back_is_still_the_page_back():
    c = offline.clean("go back")
    assert next(h for p, h in offline.COMMANDS if p.match(c)).__name__ == "_browser_key"


@pytest.mark.parametrize("said, handler", [
    ("brightness thoda kam karo", "_dimmer"),  # Gemini once turned the VOLUME down for this
    ("brightness konchem penchu", "_brighter"),
    ("brightness zyada karo", "_brighter"),
])
def test_brightness_in_hinglish_and_tenglish_is_a_fast_command(said, handler):
    c = offline.clean(said)
    assert next(h for p, h in offline.COMMANDS if p.match(c)).__name__ == handler


@pytest.mark.parametrize("said, english", [
    ("వీడియో మొదటి నుంచి ప్లే చెయ్యి", "play it again"),  # Gemini searched YouTube for this
    ("బ్రైట్‌నెస్ తగ్గించు", "dimmer"), ("బ్రైట్‌నెస్ కొంచెం పెంచు", "brighter"),
    ("ब्राइटनेस थोड़ा कम करो", "dimmer"), ("वीडियो फिर से चलाओ", "play it again"),
])
def test_telugu_and_hindi_fast_phrases(said, english):
    assert offline.spoken_fast(said) == english


def test_dont_save_in_telugu_and_hindi_letters():
    from app.tools.dialogs import button_said

    assert button_said("డోంట్ సేవ్ నొక్కు") == "dont_save" and button_said("डोंट सेव दबाओ") == "dont_save"


def test_read_the_comments_is_reading_not_just_opening():
    assert not offline.understands("read the comments on this video")  # goes to read_aloud through the AI
    assert offline.understands("show the comments")
