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


# ---- read out reviews / comments / messages as they are -----------------------------------------------------


@pytest.fixture
def screens(monkeypatch):
    pages = iter([
        ["Samsung Galaxy M35", "Rs 14,999", "Customer reviews", "4.2 out of 5", "Ravi: Great battery, 2 days.",
         "Sita: Camera is average."],
        ["Sita: Camera is average.", "Kiran: Fast delivery, good phone.", "See more reviews"],
    ])
    keys = []
    monkeypatch.setattr("app.tools.screen.is_windows", lambda: True)

    async def lines():
        return next(pages)

    monkeypatch.setattr("app.tools.screen._screen_lines", lines)
    monkeypatch.setattr("app.tools.keyboard._send", lambda events: keys.append(events))

    async def no_browser():
        return None

    monkeypatch.setattr("app.tools.screen._browser_page_text", no_browser)  # an app, not a web page: OCR
    return keys


def test_reads_the_reviews_from_where_they_start_over_two_screens(screens):
    from app.tools.screen import read_aloud

    out = asyncio.run(read_aloud("reviews", pages=2))
    assert out["text"].splitlines() == ["Customer reviews", "4.2 out of 5", "Ravi: Great battery, 2 days.",
                                        "Sita: Camera is average.", "Kiran: Fast delivery, good phone.",
                                        "See more reviews"]  # no line read twice
    assert len(screens) == 1 and "Don't summarise" in out["say"]  # one Page Down between the two screens


def test_a_web_page_is_read_from_its_own_text_in_any_language(monkeypatch):
    from app.tools import screen

    monkeypatch.setattr(screen, "is_windows", lambda: True)

    async def page():
        return "Samsung Galaxy M35\nRs 14,999\nకస్టమర్ రివ్యూలు\nరవి: బ్యాటరీ చాలా బాగుంది.\nసీత: కెమెరా పర్వాలేదు."

    async def no_ocr():
        raise AssertionError("OCR not needed for a web page")

    monkeypatch.setattr(screen, "_browser_page_text", page)
    monkeypatch.setattr(screen, "_screen_lines", no_ocr)
    out = asyncio.run(screen.read_aloud("reviews"))
    assert out["text"].splitlines() == ["కస్టమర్ రివ్యూలు", "రవి: బ్యాటరీ చాలా బాగుంది.", "సీత: కెమెరా పర్వాలేదు."]
    assert out["pages_read"] == "the whole page"


def test_says_so_when_the_section_isnt_on_screen(monkeypatch):
    from app.tools import screen

    monkeypatch.setattr(screen, "is_windows", lambda: True)

    async def no_browser():
        return None

    monkeypatch.setattr(screen, "_browser_page_text", no_browser)

    async def lines():
        return ["Inbox", "Compose"]

    monkeypatch.setattr(screen, "_screen_lines", lines)
    out = asyncio.run(screen.read_aloud("comments"))
    assert "couldn't see comments" in out["note"]
