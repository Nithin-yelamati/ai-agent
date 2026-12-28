"""The laptop's folders from Telegram, a ping when a file is saved, and big files through Tailscale (28 Dec).
Temporary folders and fake Telegram / Tailscale only: nothing is sent, served or read from the real laptop."""

from __future__ import annotations

import asyncio
import os
import time
import types
from pathlib import Path

import pytest

from app.desktop import phone_sync, tailnet_files
from app.tools import telegram, telegram_files


@pytest.fixture
def owner(monkeypatch, tmp_path):
    monkeypatch.setattr(telegram, "token", lambda: "T")
    monkeypatch.setattr(telegram, "chat_id", lambda: "42")
    monkeypatch.setenv("AGENT_DATA_DIR", str(tmp_path / "data"))
    calls = []

    async def call(method, tok, **data):
        calls.append((method, data))
        return {"ok": True, "result": {}}

    monkeypatch.setattr(telegram, "_call", call)
    return calls


# --- what is shown --------------------------------------------------------------------------------------------------

@pytest.mark.parametrize("name, shown", [
    ("Resume.pdf", True), (".env", False), (".env.local", False), ("id_rsa", False), ("server.pem", False),
    ("client_secret_123.json", False), ("token.json", False), ("passwords.kdbx", False), ("Login Data", False),
    ("notes.txt", True)])
def test_secret_files_are_never_shown(tmp_path, name, shown):
    (tmp_path / name).write_text("x")
    assert telegram_files.may_show(tmp_path / name) is shown


def test_windows_programs_appdata_and_jarvis_data_are_hidden(monkeypatch, tmp_path):
    from app.tools import files

    windows, home = tmp_path / "Windows", tmp_path / "home"
    for p in (windows / "System32", home / "AppData" / "Local", home / ".ai-agent", home / "Desktop", home / ".ssh"):
        p.mkdir(parents=True)
    monkeypatch.setenv("SystemRoot", str(windows))
    monkeypatch.setattr(files, "home", lambda: home)
    monkeypatch.setattr(files, "_in_temp", lambda path: False)  # this test's folders sit in Windows' temp folder
    monkeypatch.delenv("AGENT_DATA_DIR", raising=False)
    assert not telegram_files.may_show(windows / "System32")
    assert not telegram_files.may_show(home / "AppData" / "Local")
    assert not telegram_files.may_show(home / ".ai-agent")
    assert not telegram_files.may_show(home / ".ssh")
    assert telegram_files.may_show(home / "Desktop")


def test_project_folders_only_when_named(monkeypatch, tmp_path):
    monkeypatch.delenv("FILES_PROJECTS", raising=False)
    assert telegram_files.project_folders() == []
    monkeypatch.setenv("FILES_PROJECTS", f"{tmp_path};{tmp_path / 'missing'}")
    assert telegram_files.project_folders() == [tmp_path]


# --- browsing with buttons -------------------------------------------------------------------------------------------

def _tree(tmp_path):
    root = tmp_path / "Docs"
    (root / "College").mkdir(parents=True)
    (root / ".git").mkdir()
    (root / "node_modules").mkdir()
    for i in range(10):
        (root / f"file{i:02}.pdf").write_bytes(b"x" * 2048)
    (root / ".env").write_text("KEY=secret")
    return root


def test_a_folder_page_by_page_with_folders_first(tmp_path):
    root = _tree(tmp_path)
    text, kb = telegram_files.folder_view(root, 0)
    rows = kb["inline_keyboard"]
    labels = [b["text"] for r in rows[:-1] for b in r]
    assert "1 folder, 10 files · page 1 of 2" in text
    assert labels[0] == "📁 College" and labels[1] == "📕 file00.pdf · 2 KB" and len(labels) == telegram_files.PAGE
    assert not any(".env" in x or ".git" in x or "node_modules" in x for x in labels)
    nav = [b["text"] for b in rows[-1]]
    assert nav == ["More ➡", "⬆ Up", "🏠 Start"]
    text2, kb2 = telegram_files.folder_view(root, 1)
    assert "page 2 of 2" in text2 and [b["text"] for b in kb2["inline_keyboard"][-1]][0] == "⬅ Back"


def test_buttons_carry_short_ids_not_paths(tmp_path):
    root = _tree(tmp_path)
    _, kb = telegram_files.folder_view(root, 0)
    datas = [b["callback_data"] for r in kb["inline_keyboard"] for b in r]
    assert all(len(d) <= 64 for d in datas) and not any(str(tmp_path) in d for d in datas)
    short = datas[0].split(":")[1]
    assert telegram_files.recall(short) == root / "College"


def test_the_start_view_lists_the_known_folders_and_drives(monkeypatch, tmp_path):
    from app.tools import files

    (tmp_path / "Desktop").mkdir()
    monkeypatch.setattr(files, "known_folder", lambda n: tmp_path / "Desktop" if n == "desktop" else None)
    monkeypatch.setattr(files, "fixed_drives", lambda: [Path("C:\\"), Path("D:\\")])
    monkeypatch.delenv("FILES_PROJECTS", raising=False)
    text, kb = telegram_files.start_view()
    assert [r[0]["text"] for r in kb["inline_keyboard"]] == ["🖥 Desktop", "💽 C:", "💽 D:"]


def test_find_lists_matches_as_buttons(monkeypatch, tmp_path):
    from app.tools import files

    resume = tmp_path / "Resume_Dec.pdf"
    resume.write_text("x")
    monkeypatch.setattr(files, "find_file", lambda q, folder="": asyncio.sleep(0, {"files": [
        {"path": str(resume)}, {"path": str(tmp_path / ".env")}]}))
    text, kb = asyncio.run(telegram_files.find_view("resume"))
    assert text.startswith('🔎 "resume": 1 found')
    assert kb["inline_keyboard"][0][0]["text"].startswith("📕 Resume_Dec.pdf")
    assert asyncio.run(telegram_files.find_view("  "))[1] is None


@pytest.mark.parametrize("text, kind", [("/files", "start"), ("/folders", "start"), ("/find resume", "find"),
                                        ("/files@JarvisBot", "start"), ("hello", None), ("/status", None)])
def test_which_texts_are_answered_with_buttons(monkeypatch, text, kind):
    monkeypatch.setattr(telegram_files, "start_view", lambda: ("start", {}))
    monkeypatch.setattr(telegram_files, "find_view", lambda words: asyncio.sleep(0, ("find", None)))
    got = asyncio.run(telegram_files.on_text(text))
    assert (got[0] if got else None) == kind


def test_a_tapped_folder_opens_in_the_same_message(owner, tmp_path):
    root = _tree(tmp_path)
    short = telegram_files.remember(root)
    query = {"id": "q1", "data": f"o:{short}:0", "from": {"id": 42},
             "message": {"message_id": 7, "chat": {"id": 42}}}
    asyncio.run(telegram_files.on_button(query))
    methods = [m for m, _ in owner]
    assert methods == ["editMessageText", "answerCallbackQuery"]
    assert owner[0][1]["message_id"] == 7 and "inline_keyboard" in owner[0][1]["reply_markup"]


def test_someone_else_tapping_gets_nothing(owner, tmp_path):
    query = {"id": "q1", "data": "r", "from": {"id": 99}, "message": {"message_id": 7, "chat": {"id": 99}}}
    assert asyncio.run(telegram_files.on_button(query)) is None and owner == []


def test_a_tapped_file_is_sent(owner, monkeypatch, tmp_path):
    root = _tree(tmp_path)
    sent = []
    monkeypatch.setattr(telegram_files, "send_file", lambda path, caption="": sent.append(path) or asyncio.sleep(
        0, {"sent": path.name}))
    short = telegram_files.remember(root / "file03.pdf")
    query = {"id": "q", "data": f"s:{short}", "from": {"id": 42}, "message": {"message_id": 1, "chat": {"id": 42}}}
    asyncio.run(telegram_files.on_button(query))
    assert sent == [root / "file03.pdf"] and owner[-1][0] == "answerCallbackQuery"


def test_a_big_file_comes_as_a_tailscale_link(owner, monkeypatch, tmp_path):
    big = tmp_path / "trip.mp4"
    big.write_bytes(b"x")
    monkeypatch.setattr(telegram, "MAX_FILE_BYTES", 0)  # everything is "too big"
    monkeypatch.setitem(tailnet_files.STATE, "address", "100.100.1.2")
    texts = []
    monkeypatch.setattr(telegram, "send_text", lambda t: texts.append(t) or asyncio.sleep(0, {"sent_to_phone": True}))
    assert asyncio.run(telegram_files.send_file(big)) == {"sent_link": "trip.mp4"}
    assert "http://100.100.1.2:8767/f/" in texts[0] and texts[0].rstrip().endswith("/trip.mp4")


def test_without_tailscale_a_big_file_says_where_it_is(owner, monkeypatch, tmp_path):
    big = tmp_path / "trip.mp4"
    big.write_bytes(b"x")
    monkeypatch.setattr(telegram, "MAX_FILE_BYTES", 0)
    monkeypatch.setitem(tailnet_files.STATE, "address", None)
    texts = []
    monkeypatch.setattr(telegram, "send_text", lambda t: texts.append(t) or asyncio.sleep(0, {"sent_to_phone": True}))
    asyncio.run(telegram_files.send_file(big))
    assert "Turn on Tailscale" in texts[0] and str(big) in texts[0]


def test_a_secret_file_is_never_sent(owner, tmp_path):
    secret = tmp_path / ".env"
    secret.write_text("KEY=x")
    assert "error" in asyncio.run(telegram_files.send_file(secret))


# --- big files through Tailscale -------------------------------------------------------------------------------------

def test_the_link_server_runs_only_on_the_tailscale_address():
    run = lambda *a, **k: types.SimpleNamespace(stdout="100.64.1.2\n")  # noqa: E731
    assert tailnet_files.tailscale_address(run) == "100.64.1.2"
    run = lambda *a, **k: types.SimpleNamespace(stdout="192.168.1.5\n")  # noqa: E731
    assert tailnet_files.tailscale_address(run) is None
    assert tailnet_files.tailscale_address(lambda *a, **k: (_ for _ in ()).throw(OSError)) is None


def test_a_link_works_for_its_file_until_it_expires(monkeypatch, tmp_path):
    from fastapi.testclient import TestClient

    monkeypatch.setenv("AGENT_DATA_DIR", str(tmp_path / "data"))
    video = tmp_path / "trip.mp4"
    video.write_bytes(b"0123456789")
    monkeypatch.setitem(tailnet_files.STATE, "address", "100.100.1.2")
    link = tailnet_files.link_for(video, now=1000.0)
    key = link.split("/f/")[1].split("/")[0]
    monkeypatch.setattr(tailnet_files.time, "time", lambda: 1000.0 + 60)
    client = TestClient(tailnet_files.app())
    got = client.get(f"/f/{key}/trip.mp4")
    assert got.status_code == 200 and got.content == b"0123456789"
    part = client.get(f"/f/{key}/trip.mp4", headers={"Range": "bytes=2-5"})
    assert part.status_code == 206 and part.content == b"2345"  # a video plays while it loads
    assert client.get("/f/not-a-key/trip.mp4").status_code == 404
    monkeypatch.setattr(tailnet_files.time, "time", lambda: 1000.0 + tailnet_files.LINK_DAYS * 86400 + 1)
    assert client.get(f"/f/{key}/trip.mp4").status_code == 404


def test_no_link_without_tailscale(tmp_path, monkeypatch):
    monkeypatch.setitem(tailnet_files.STATE, "address", None)
    assert tailnet_files.link_for(tmp_path / "x.mp4") is None


# --- a ping when a file is saved -------------------------------------------------------------------------------------

def test_a_new_file_is_sent_once_it_stops_growing_and_saves_come_together(tmp_path):
    desk = tmp_path / "Desktop"
    desk.mkdir()
    (desk / "old.txt").write_text("was there at the start")
    now = [0.0]
    watch = phone_sync.SaveWatch([("Desktop", desk)], clock=lambda: now[0])
    (desk / "Resume.pdf").write_text("v1")
    assert watch.look() == []  # seen once: may still be growing
    now[0] += 10
    (desk / "photo.jpg").write_text("p")
    assert watch.look() == []  # Resume is ready, but saves within GROUP come together
    now[0] += 10
    assert watch.look() == []
    now[0] += phone_sync.GROUP
    got = watch.look()
    assert sorted(p.name for _, p in got) == ["Resume.pdf", "photo.jpg"]
    assert all(label == "Desktop" for label, _ in got)


def test_saving_the_same_file_again_soon_sends_it_once(tmp_path):
    desk = tmp_path / "Desktop"
    desk.mkdir()
    now = [0.0]
    watch = phone_sync.SaveWatch([("Desktop", desk)], clock=lambda: now[0])
    doc = desk / "notes.docx"

    def tick(seconds):
        now[0] += seconds
        return watch.look()

    doc.write_text("v1")
    tick(1)
    tick(10)
    assert [p.name for _, p in tick(phone_sync.GROUP)] == ["notes.docx"]
    doc.write_text("version two")
    os.utime(doc, (time.time() + 5, time.time() + 5))
    tick(10)
    tick(10)
    assert tick(phone_sync.GROUP) == []  # within SAME_FILE_AGAIN: not again


@pytest.mark.parametrize("name, temp", [("~$report.docx", True), ("movie.mp4.crdownload", True), ("a.tmp", True),
                                        ("desktop.ini", True), (".hidden", True), ("report.docx", False)])
def test_temporary_files_are_skipped(name, temp):
    assert phone_sync.temporary(name) is temp


def test_build_folders_and_secrets_are_not_watched(tmp_path):
    (tmp_path / "proj" / "node_modules").mkdir(parents=True)
    (tmp_path / "proj" / "node_modules" / "x.js").write_text("x")
    (tmp_path / "proj" / ".env").write_text("K=v")
    (tmp_path / "proj" / "main.py").write_text("x")
    assert [Path(p).name for p in phone_sync.scan(tmp_path)] == ["main.py"]


def test_a_few_files_come_as_files_many_as_a_list(monkeypatch, tmp_path):
    sent, texts = [], []
    monkeypatch.setattr(telegram_files, "send_file", lambda p, caption="": sent.append(caption) or asyncio.sleep(
        0, {"sent": p.name}))
    monkeypatch.setattr(telegram, "send_text", lambda t: texts.append(t) or asyncio.sleep(0, {"sent_to_phone": True}))
    f = tmp_path / "a.pdf"
    f.write_bytes(b"x" * 1024)
    asyncio.run(phone_sync.send([("Desktop", f)]))
    assert sent == ["📥 Saved in Desktop: a.pdf · 1 KB"]
    many = [("Pictures", tmp_path / f"IMG_{i}.jpg") for i in range(20)]
    asyncio.run(phone_sync.send(many))
    assert texts[0].startswith("📥 20 files saved on the laptop:") and "…and 5 more" in texts[0]


def test_the_watched_folders_can_be_chosen(monkeypatch, tmp_path):
    from app.tools import files

    (tmp_path / "Desk").mkdir()
    (tmp_path / "Photos").mkdir()
    monkeypatch.setattr(files, "known_folder", lambda n: tmp_path / "Desk" if n == "desktop" else None)
    monkeypatch.setenv("PHONE_SYNC_FOLDERS", f"desktop;{tmp_path / 'Photos'};nowhere")
    assert [label for label, _ in phone_sync.folders()] == ["Desk", "Photos"]


def test_off_in_tests_and_when_asked(monkeypatch):
    assert not phone_sync.enabled() and not tailnet_files.enabled()  # conftest: never from tests
    asyncio.run(phone_sync.watch())  # returns at once
    asyncio.run(tailnet_files.serve())


# --- the hooks in the Telegram bot ---------------------------------------------------------------------------------

def test_files_and_buttons_go_to_the_file_module(monkeypatch):
    from app.tools import telegram_voice

    seen = []
    monkeypatch.setattr(telegram_files, "on_button", lambda q: seen.append(q) or asyncio.sleep(0, "r"))
    out = asyncio.run(telegram_voice.handle_update({"callback_query": {"data": "r"}}, None, settings=None))
    assert out == "r" and seen == [{"data": "r"}]


def test_files_command_replies_with_buttons(owner, monkeypatch):
    from app.tools import telegram_voice

    replies = []
    monkeypatch.setattr(telegram_files, "start_view", lambda: ("📁 Your laptop's folders.", {"inline_keyboard": []}))
    monkeypatch.setattr(telegram_files, "reply",
                        lambda text, markup: replies.append((text, markup)) or asyncio.sleep(0))

    async def never(text, language):
        raise AssertionError("the AI must not be asked")

    message = {"chat": {"id": 42}, "text": "/files"}
    assert asyncio.run(telegram_voice.answer_text_message(message, never)) == "📁 Your laptop's folders."
    assert replies == [("📁 Your laptop's folders.", {"inline_keyboard": []})]


def test_help_lists_the_new_commands():
    from app.tools import telegram_commands

    text = asyncio.run(telegram_commands.help_text())
    assert "/files:" in text and "/find:" in text
