"""Dialog buttons by voice: 'click yes', 'అవును నొక్కు', 'कैंसल दबाओ' (UI Automation recorded, nothing pressed)."""

import asyncio

import pytest

from app.desktop import offline
from app.tools import dialogs
from app.tools.uia import Element, Result


@pytest.mark.parametrize("said, button", [
    ("click yes", "yes"), ("press continue", "continue"), ("click on the dont save button", "dont_save"),
    ("select cancel", "cancel"), ("click the save button", "save"), ("press next", "next"), ("tap allow", "allow"),
    ("అవును నొక్కు", "yes"), ("కాన్సిల్ నొక్కు", "cancel"), ("ok click cheyyi", "ok"), ("yes nokku", "yes"),
    ("हाँ दबाओ", "yes"), ("कैंसल दबाओ", "cancel"), ("ठीक है दबाओ", "ok"), ("cancel dabao", "cancel"),
])
def test_buttons_said_in_three_languages(said, button):
    assert dialogs.button_said(said) == button


@pytest.mark.parametrize("said", ["yes", "no", "cancel", "ok", "continue the video", "save my note", "click"])
def test_no_verb_no_button(said):
    assert dialogs.button_said(said) is None  # a bare "yes" stays an answer to Jarvis's own question


def dialog(*names, title="Notepad"):
    elements = [Element(f"e{i}", "Button", n, 100 * i, 300, 80, 30) for i, n in enumerate(names)]
    return title, elements


@pytest.fixture
def window(monkeypatch):
    state = {"elements": dialog("&Save", "Do&n't Save", "Cancel"), "pressed": []}
    monkeypatch.setattr("app.tools.dialogs.is_windows", lambda: True)

    async def window_elements(hwnd=None):
        return state["elements"]

    async def press(element, hwnd=None, unless=""):
        state["pressed"].append(element.name)
        return Result("pressed", element.name)

    monkeypatch.setattr("app.tools.uia.window_elements", window_elements)
    monkeypatch.setattr("app.tools.uia.press", press)
    return state


def test_presses_the_named_button_in_the_window_in_front(window):
    out = asyncio.run(dialogs.press_dialog_button("dont_save"))
    assert window["pressed"] == ["Do&n't Save"] and out["window"] == "Notepad"


def test_spoken_command_runs_at_once_without_ai(window):
    assert asyncio.run(offline.handle("click don't save", fast_only=True)) == "Pressed Do&n't Save."
    window["elements"] = dialog("Yes", "No")
    assert asyncio.run(offline.handle("అవును నొక్కు", fast_only=True)) == "Pressed Yes."
    assert window["pressed"][-1] == "Yes"


def test_no_such_button_falls_back_to_the_words_on_screen(window, monkeypatch):
    window["elements"] = dialog("Retry", "Close")
    seen = []

    async def click_text(text, number=0, prefer_button=False):
        seen.append(text)
        return {"error": "I can't see 'Continue' on the screen."}

    monkeypatch.setattr("app.tools.screen._click_text", click_text)
    out = asyncio.run(dialogs.press_dialog_button("continue"))
    assert seen == ["Continue"] and "can't see" in out["error"] and window["pressed"] == []


def test_unknown_button_is_refused():
    out = asyncio.run(dialogs.press_dialog_button("format the disk"))
    assert "don't know" in out.get("error", "") or out.get("error") == "This only works on Windows for now."
