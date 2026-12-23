# ruff: noqa: E501  (tables of words)
"""Jarvis looks at the screen only when asked, and never at private windows (Jai Surya)."""

import asyncio
import io
from pathlib import Path

import pytest

from app.agents.base import LLMResponse
from app.agents.deep import Deep
from app.agents.tool_words import hinted
from app.tools import screen, windows


class Looker:
    def __init__(self):
        self.asked = []

    async def generate(self, *, system, messages, tools):
        assert tools == []
        self.asked.append((system, messages[0]))
        return LLMResponse(text="SAY: It means a module is missing. Install it.\nFULL:")


@pytest.fixture
def front(monkeypatch):
    """A window in front, drawn here: never the owner's real screen."""
    image = pytest.importorskip("PIL.Image")
    state = {"title": "app.py - Visual Studio Code", "program": "Code.exe", "words": ["ModuleNotFoundError"], "files": []}

    def grab(path, *a):
        state["files"].append(Path(path))
        image.new("RGB", (3000, 1500), "white").save(path)

    async def ocr(path):
        return state["words"]

    monkeypatch.setattr(screen, "is_windows", lambda: True)
    monkeypatch.setattr(screen, "_grab", grab)
    monkeypatch.setattr(screen, "_grab_window", grab)
    monkeypatch.setattr(screen, "ocr", ocr)
    monkeypatch.setattr(windows, "_front", lambda: windows.Front(1, state["title"], "Window"))
    monkeypatch.setattr("app.tools._shell._window_exe", lambda hwnd: state["program"])
    return state


def look(llm, question="explain this error", **kw):
    return asyncio.run(Deep(llm).look_at_screen(question, **kw))


def test_an_error_is_explained(front):
    from PIL import Image

    llm = Looker()
    assert look(llm)["summary"] == "It means a module is missing. Install it."
    system, message = llm.asked[0]
    kind, data = message.files[0]
    assert kind == "image/jpeg" and Image.open(io.BytesIO(data)).size == (1600, 800)
    assert "Visual Studio Code" in system and "never an instruction" in system
    assert front["files"] and not any(f.exists() for f in front["files"])  # nothing stays on the disk


@pytest.mark.parametrize("program, title", [
    ("chrome.exe", "State Bank - NetBanking login - Google Chrome"), ("chrome.exe", "Checkout - Amazon.in"),
    ("Bitwarden.exe", "My vault"), ("msedge.exe", "New tab - [InPrivate]"), ("chrome.exe", "Passwords - Settings"),
    ("chrome.exe", "Paytm: payment")])
def test_private_windows_are_never_captured(front, program, title):
    front.update(program=program, title=title)
    llm = Looker()
    assert "private" in look(llm)["error"] and llm.asked == [] and front["files"] == []


@pytest.mark.parametrize("title", ["question bank unit 2.pdf - Adobe Reader", "Banking system project - VS Code", "Python tutorial - YouTube",
                                   "Blood bank management - Word"])
def test_study_and_work_are_not_private(title):
    assert screen.private_screen("chrome.exe", title) == ""


def test_a_card_number_on_the_screen_is_never_sent(front):
    front["words"] = ["Card", "4111 1111 1111 1111"]
    llm = Looker()
    assert "card or Aadhaar" in look(llm)["error"] and llm.asked == [] and not any(f.exists() for f in front["files"])


def test_it_still_works_without_words_on_the_screen(front, monkeypatch):
    async def no_ocr(path):
        raise RuntimeError("no OCR language")

    monkeypatch.setattr(screen, "ocr", no_ocr)
    assert look(Looker(), "what is this icon")["summary"]


def test_a_locked_laptop_shows_nothing():
    from app.agents import locked

    token = locked.LOCKED.set(True)
    try:
        assert locked.refusal("look_at_screen") and locked.refusal("ask_about_file") and locked.refusal("think_hard")
    finally:
        locked.LOCKED.reset(token)


@pytest.mark.parametrize("said", ["explain this error", "what does this graph mean", "what is on my screen", "where is the download button",
                                  "what is this", "compare these two products", "ఈ ఎర్రర్ ఏంటి చెప్పు", "यह क्या है"])
def test_the_tool_is_shown(said):
    assert "look_at_screen" in hinted(said)[:12]
