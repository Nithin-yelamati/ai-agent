"""Saving the AI's answer (or any text) as a PDF or text file, and copying the AI's answer."""

import asyncio

import pytest

from app.tools import _shell, ai_sites, documents, files, keyboard


def run(coro):
    return asyncio.run(coro)


@pytest.fixture
def home(monkeypatch, tmp_path):
    monkeypatch.setattr(_shell, "home", lambda: tmp_path)
    monkeypatch.setattr(documents, "home", lambda: tmp_path)
    monkeypatch.setattr(files, "_recent", {"found": [], "last": None})
    monkeypatch.setattr(ai_sites, "_last", {"site": None, "answer": ""})
    (tmp_path / "Documents").mkdir()
    return tmp_path


def test_name_from_the_text():
    assert documents.name_from("Subject: Leave request for Friday, 12 Dec\n\nDear sir") == \
        "Leave request for Friday, 12 Dec"
    assert documents.name_from("\n**Dear Manager,**\nI am writing") == "Dear Manager"
    assert documents.name_from("one two three four five six seven") == "one two three four five six"
    assert documents.name_from("a/b: c") == "a b c"
    assert documents.name_from("   ") == "Jarvis document"


def test_save_the_last_ai_answer_as_text(home):
    ai_sites._last.update(site="chatgpt", answer="Subject: Leave for Friday\n\nDear sir, నమస్తే.")
    out = run(documents.save_document(format="txt"))
    assert out["saved"] == "Leave for Friday.txt" and out["folder"] == "Documents"
    assert (home / "Documents/Leave for Friday.txt").read_text("utf-8").endswith("నమస్తే.")
    assert files._recent["last"] == home / "Documents/Leave for Friday.txt"  # "open it" next
    assert run(documents.save_document(format="txt"))["saved"] == "Leave for Friday (2).txt"


def test_save_a_pdf(home, monkeypatch):
    made = []
    monkeypatch.setattr(documents, "_render_pdf", lambda text, dest: (made.append((text, dest.name)),
                                                                      dest.write_bytes(b"%PDF")))
    out = run(documents.save_document("Hello", name="My letter.pdf"))
    assert out["saved"] == "My letter.pdf" and made == [("Hello", "My letter.pdf")]


def test_a_pdf_that_fails_leaves_nothing(home, monkeypatch):
    def broken(text, dest):
        dest.write_bytes(b"half")
        raise RuntimeError("Couldn't start a browser")

    monkeypatch.setattr(documents, "_render_pdf", broken)
    assert "couldn't save" in run(documents.save_document("Hello"))["error"]
    assert list((home / "Documents").iterdir()) == []


def test_save_document_problems(home):
    assert "What should I save" in run(documents.save_document())["error"]
    assert "not 'rtf'" in run(documents.save_document("x", format="rtf"))["error"]  # docx is a format now
    assert "no folder" in run(documents.save_document("x", folder="Nowhere"))["error"]


def test_copy_ai_answer(home, monkeypatch):
    assert "no AI answer" in run(ai_sites.copy_ai_answer())["error"]
    copied = []

    async def copy(text):
        copied.append(text)
        return {"copied_characters": len(text)}

    monkeypatch.setattr(keyboard, "copy_to_clipboard", copy)
    ai_sites._last.update(site="gemini", answer="Dear sir")
    out = run(ai_sites.copy_ai_answer())
    assert copied == ["Dear sir"] and out["copied"] == "gemini's answer" and out["characters"] == 8


def test_ask_ai_website_remembers_the_answer(home, monkeypatch):
    async def open_page(url):
        return "page"

    async def ask(page, question, site):
        return {"answer": "A letter", "truncated": False}

    monkeypatch.setattr(ai_sites.forms.BROWSER, "open", open_page)
    monkeypatch.setattr(ai_sites, "ask_on_page", ask)
    run(ai_sites.ask_ai_website("write a letter"))
    assert ai_sites._last == {"site": "chatgpt", "answer": "A letter"}
