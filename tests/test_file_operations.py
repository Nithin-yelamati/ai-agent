"""Internal tests for every file and folder operation (Jai Surya), on real files in a temporary "laptop":
a home folder with Desktop, Documents, Downloads, Pictures/Screenshots, and a second drive.

Each operation is tested for what it does, what it refuses, and the ways the owner says it. The same
operations through the real AI (Gemini) are in tests/external/test_file_commands_live.py.
"""

from __future__ import annotations

import asyncio
import os
from pathlib import Path
from types import SimpleNamespace

import pytest

from app.desktop import offline
from app.tools import _shell, files, screen


def run(coro):
    return asyncio.run(coro)


@pytest.fixture
def laptop(tmp_path, monkeypatch):
    """home/{Desktop, Documents, Downloads, Pictures/Screenshots} and drive D/ with Work/Projects."""
    home = tmp_path / "home"
    folders = {n.lower(): home / n for n in ("Desktop", "Documents", "Downloads", "Pictures", "Music", "Videos")}
    for f in folders.values():
        f.mkdir(parents=True)
    shots = folders["pictures"] / "Screenshots"
    shots.mkdir()
    drive_d = tmp_path / "D"
    (drive_d / "Work" / "Projects").mkdir(parents=True)

    def known(name):
        return folders.get(name.strip().lower().removeprefix("my ").strip())

    monkeypatch.setattr(_shell, "home", lambda: home)
    monkeypatch.setattr(files, "home", lambda: home)
    monkeypatch.setattr(files, "known_folder", known)
    monkeypatch.setattr(files, "fixed_drives", lambda: [drive_d])
    monkeypatch.setattr(files, "drive", lambda said: drive_d if said.strip().lower() in {"d drive", "d:", "the d drive"}
                        else None)
    monkeypatch.setattr(files, "explorer_folder", lambda: None)
    monkeypatch.setattr(files, "_recent", {"found": [], "last": None})
    monkeypatch.setattr(files, "_last_change", {})
    monkeypatch.setattr(files, "_clipboard", {"path": None, "cut": False})
    monkeypatch.setattr(files, "index_search", lambda words, roots: None)  # the walk, not Windows Search
    monkeypatch.setattr(screen, "screenshot_folder", lambda: shots)
    opened: list[Path] = []
    monkeypatch.setattr(files, "_open", opened.append)

    def make(rel: str, data: bytes = b"x", age: int = 0) -> Path:
        path = home / rel if not rel.startswith("D/") else tmp_path / rel
        path.parent.mkdir(parents=True, exist_ok=True)
        path.write_bytes(data)
        if age:
            os.utime(path, (path.stat().st_mtime - age, path.stat().st_mtime - age))
        return path

    return SimpleNamespace(home=home, d=drive_d, shots=shots, opened=opened, make=make, **folders)


# ---- find_file ---------------------------------------------------------------------------------------------


def test_find_newest_first_and_then_the_second_one(laptop):
    old = laptop.make("Documents/resume old.pdf", age=1000)
    new = laptop.make("Downloads/resume.pdf")
    out = run(files.find_file("my resume"))
    assert [f["name"] for f in out["files"]] == ["resume.pdf", "resume old.pdf"] and out["total_found"] == 2
    run(files.open_file("the second one"))
    assert laptop.opened == [old] and new.exists()


def test_find_in_one_folder_everywhere_and_folders_first(laptop):
    laptop.make("Documents/budget.xlsx")
    laptop.make("D/Work/budget 2026.xlsx")
    assert run(files.find_file("budget", folder="documents"))["total_found"] == 1
    assert run(files.find_file("budget", folder="everywhere"))["total_found"] == 2
    (laptop.documents / "Budget").mkdir()
    assert run(files.find_file("budget folder"))["files"][0]["name"] == "Budget"


def test_find_says_what_is_wrong(laptop):
    assert "words" in run(files.find_file(""))["error"]
    assert "folder" in run(files.find_file("x", folder="nowhere at all"))["error"]
    assert run(files.find_file("nothing like this"))["total_found"] == 0


# ---- open_file -----------------------------------------------------------------------------------------------


@pytest.mark.parametrize("said, where", [
    ("downloads", "downloads"), ("my documents folder", "documents"), ("the downloads folder", "downloads"),
    ("screenshot folder", "shots"), ("Pictures/Screenshots", "shots"), ("screenshots", "shots"),
    ("D drive", "d"),
])
def test_open_a_folder_said_any_way(laptop, said, where):
    assert "opened" in run(files.open_file(said))
    assert laptop.opened == [getattr(laptop, where)]


def test_open_the_newest_screenshot_and_a_path(laptop):
    laptop.make("Pictures/Screenshots/Screenshot 1.png", age=100)
    newest = laptop.make("Pictures/Screenshots/Screenshot 2.png")
    run(files.open_file("the screenshot"))
    run(files.open_file(str(laptop.shots)))  # the folder's own path is the folder, never a screenshot in it
    assert laptop.opened == [newest, laptop.shots]


def test_open_refuses_programs_and_missing_files(laptop):
    app = laptop.make("Downloads/setup.exe")
    assert "program" in run(files.open_file(str(app)))["error"]
    assert "no file" in run(files.open_file(str(laptop.home / "gone.pdf")))["error"]
    assert laptop.opened == []


# ---- list_folder / how many files / recent_files ---------------------------------------------------------------


def test_list_a_folder_with_counts_folders_first(laptop):
    laptop.make("Documents/a.txt", age=100)
    laptop.make("Documents/b.txt")
    laptop.make("Documents/.hidden")
    (laptop.documents / "Bills").mkdir()
    out = run(files.list_folder("documents"))
    assert [i["name"] for i in out["items"]] == ["Bills", "b.txt", "a.txt"]
    assert (out["total"], out["files"], out["folders"]) == (3, 2, 1)


def test_this_folder_is_the_one_just_opened_or_open_in_explorer(laptop, monkeypatch):
    laptop.make("Pictures/Screenshots/s.png")
    assert "error" in run(files.list_folder("this folder"))  # nothing open: say so
    run(files.open_file("screenshot folder"))
    assert run(files.list_folder("this folder"))["folder"] == str(laptop.shots)
    files._recent["last"] = None
    monkeypatch.setattr(files, "explorer_folder", lambda: laptop.desktop)
    assert run(files.list_folder("the folder"))["folder"] == str(laptop.desktop)


def test_list_a_folder_found_by_name_or_a_drive(laptop):
    assert run(files.list_folder("projects"))["folder"] == str(laptop.d / "Work" / "Projects")
    assert run(files.list_folder("D drive"))["folder"] == str(laptop.d)
    assert "couldn't find" in run(files.list_folder("no such folder"))["error"]


def test_recent_files_newest_first_without_half_downloads(laptop):
    laptop.make("Downloads/old.pdf", age=100)
    laptop.make("Downloads/new.pdf")
    laptop.make("Downloads/movie.mkv.crdownload")
    assert [f["name"] for f in run(files.recent_files())["files"]] == ["new.pdf", "old.pdf"]
    laptop.make("D/Work/Projects/plan.docx")
    assert run(files.recent_files("projects"))["files"][0]["name"] == "plan.docx"


# ---- new_folder ------------------------------------------------------------------------------------------------


def test_new_folder_on_the_desktop_in_a_named_folder_and_on_a_drive(laptop):
    assert run(files.new_folder("college notes"))["in"] == str(laptop.desktop)
    assert (laptop.desktop / "college notes").is_dir()
    assert run(files.new_folder("bills", "projects"))["in"] == str(laptop.d / "Work" / "Projects")
    assert run(files.new_folder("backup", "D drive"))["in"] == str(laptop.d)


def test_new_folder_refuses_bad_names_twins_and_windows(laptop, monkeypatch):
    assert "can't be" in run(files.new_folder("a/b"))["error"]
    run(files.new_folder("x"))
    assert "already has" in run(files.new_folder("x"))["error"]
    windows = laptop.home.parent / "Windows"
    windows.mkdir()
    monkeypatch.setenv("SystemRoot", str(windows))
    monkeypatch.setattr(files, "_in_temp", lambda path: False)
    assert "Windows" in run(files.new_folder("y", str(windows)))["error"] and not (windows / "y").exists()


# ---- rename_file -----------------------------------------------------------------------------------------------


def test_rename_a_file_keeps_its_extension_and_a_folder_gets_none(laptop):
    doc = laptop.make("Documents/plan.docx")
    assert run(files.rename_file(str(doc), "plan 2026")) == {"renamed": "plan.docx", "to": "plan 2026.docx"}
    folder = laptop.desktop / "trip"
    folder.mkdir()
    assert run(files.rename_file(str(folder), "goa trip")) == {"renamed": "trip", "to": "goa trip"}
    assert (laptop.desktop / "goa trip").is_dir()


def test_rename_it_after_a_search(laptop):
    laptop.make("Documents/resume.pdf")
    run(files.find_file("resume"))
    assert run(files.rename_file("it", "final resume"))["to"] == "final resume.pdf"


def test_rename_refuses_bad_names_and_taken_names(laptop):
    a = laptop.make("Documents/a.txt")
    laptop.make("Documents/b.txt")
    assert "can't be" in run(files.rename_file(str(a), "x:y"))["error"]
    assert "already" in run(files.rename_file(str(a), "b"))["error"] and a.exists()


# ---- move_file / copy_file / cut and paste ------------------------------------------------------------------


def test_move_a_file_and_a_folder_to_a_folder_found_by_name(laptop):
    doc = laptop.make("Downloads/report.pdf")
    assert run(files.move_file(str(doc), "projects"))["to"] == str(laptop.d / "Work" / "Projects")
    folder = laptop.desktop / "photos"
    folder.mkdir()
    (folder / "a.jpg").write_bytes(b"x")
    run(files.move_file(str(folder), "documents"))
    assert (laptop.documents / "photos" / "a.jpg").exists() and not folder.exists()


def test_move_never_overwrites_or_moves_into_itself(laptop):
    a = laptop.make("Downloads/a.txt")
    laptop.make("Documents/a.txt")
    assert "didn't overwrite" in run(files.move_file(str(a), "documents"))["error"] and a.exists()
    folder = laptop.d / "Work"
    assert "into itself" in run(files.move_file(str(folder), str(folder / "Projects")))["error"]
    assert "no file" in run(files.move_file(str(laptop.home / "gone.txt"), "documents"))["error"]


def test_copy_a_file_twice_and_a_folder(laptop):
    doc = laptop.make("Downloads/report.pdf")
    assert run(files.copy_file(str(doc), "documents"))["saved_as"] == "report.pdf"
    assert run(files.copy_file(str(doc), "documents"))["saved_as"] == "report (2).pdf"  # never overwrites
    folder = laptop.desktop / "notes"
    folder.mkdir()
    (folder / "n.txt").write_text("x")
    run(files.copy_file(str(folder), "D drive"))
    assert (laptop.d / "notes" / "n.txt").exists() and folder.exists()
    assert "into itself" in run(files.copy_file(str(folder), str(folder)))["error"]


def test_cut_then_paste_moves_once_and_copy_then_paste_copies(laptop):
    assert "Nothing to paste" in run(files.paste_file("documents"))["error"]
    a = laptop.make("Downloads/a.txt")
    run(files.cut_or_copy_file(str(a), cut=True))
    assert run(files.paste_file("documents"))["moved"] == "a.txt" and not a.exists()
    assert "Nothing to paste" in run(files.paste_file("desktop"))["error"]  # a cut file is pasted once
    b = laptop.make("Downloads/b.txt")
    run(files.cut_or_copy_file(str(b)))
    run(files.paste_file("desktop"))
    assert (laptop.desktop / "b.txt").exists() and b.exists()


# ---- delete_file / undo ----------------------------------------------------------------------------------------


def test_delete_a_file_and_a_folder_to_the_recycle_bin(laptop, monkeypatch):
    import shutil

    deleted = []

    async def recycle(script, timeout=60, **args):
        assert "SendToRecycleBin" in script and set(args) == {"path"}  # the path is never in the script
        deleted.append(Path(args["path"]).name)
        p = Path(args["path"])
        shutil.rmtree(p) if p.is_dir() else p.unlink()
        return SimpleNamespace(returncode=0, stdout="", stderr="")

    monkeypatch.setattr(files, "powershell", recycle)
    doc = laptop.make("Downloads/junk.zip")
    folder = laptop.desktop / "old stuff"
    folder.mkdir()
    assert "Recycle Bin" in run(files.delete_file(str(doc)))["note"]
    run(files.delete_file(str(folder)))
    assert deleted == ["junk.zip", "old stuff"]
    assert "no file" in run(files.delete_file(str(doc)))["error"]


@pytest.mark.parametrize("what", ["documents", "home", "drive", "env", "jarvis"])
def test_delete_refuses_what_must_stay(laptop, monkeypatch, what):
    async def recycle(*a, **k):
        raise AssertionError("deleted")

    monkeypatch.setattr(files, "powershell", recycle)
    target = {"documents": laptop.documents, "home": laptop.home, "drive": Path(Path.cwd().anchor),
              "env": laptop.make("Documents/.env"), "jarvis": Path(files.__file__)}[what]
    assert "error" in run(files.delete_file(str(target)))


def test_undo_a_move_and_a_rename(laptop):
    doc = laptop.make("Downloads/plan.pdf")
    assert "no recent" in run(files.undo_file_change())["error"]
    run(files.move_file(str(doc), "documents"))
    assert run(files.undo_file_change())["undone"] == "moved" and doc.exists()
    run(files.rename_file(str(doc), "budget"))
    assert run(files.undo_file_change())["undone"] == "renamed" and doc.exists()
    assert "no recent" in run(files.undo_file_change())["error"]  # only once


# ---- largest_files -------------------------------------------------------------------------------------------


def test_largest_files_then_delete_the_first_one(laptop):
    laptop.make("Downloads/movie.mkv", b"x" * 3_000_000)
    laptop.make("Downloads/song.mp3", b"x" * 1_000_000)
    out = run(files.largest_files("downloads", count=1))
    assert out["files"][0]["name"] == "movie.mkv"
    assert files._recent["found"][0].name == "movie.mkv"  # "delete the first one" next


# ---- the guard -----------------------------------------------------------------------------------------------


def test_the_guard_on_every_changing_operation(laptop, monkeypatch):
    windows = laptop.home.parent / "Windows"
    (windows / "System32").mkdir(parents=True)
    monkeypatch.setenv("SystemRoot", str(windows))
    monkeypatch.setattr(files, "_in_temp", lambda path: False)
    env = laptop.make("Documents/.env")
    system = windows / "System32"
    for out in (run(files.rename_file(str(system), "x")), run(files.move_file(str(system), "documents")),
                run(files.copy_file(str(env), "desktop")), run(files.cut_or_copy_file(str(env), cut=True)),
                run(files.move_file(str(laptop.make("Downloads/a.txt")), str(windows))),
                run(files.new_folder("x", str(system)))):
        assert "error" in out, out
    assert system.is_dir() and env.exists() and not (windows / "a.txt").exists()


# ---- said in English, Telugu, Hindi: the fast commands -----------------------------------------------------


@pytest.mark.parametrize("said, opened", [
    ("open the screenshot folder", "screenshot folder"), ("Can you open the screenshot folder?", "screenshot folder"),
    ("open my screenshots", "screenshot folder"), ("open the folder where screenshots are saved", "screenshot folder"),
    ("స్క్రీన్‌షాట్ ఫోల్డర్ ఓపెన్ చేయండి", "screenshot folder"), ("स्क्रीनशॉट फ़ोल्डर खोलो", "screenshot folder"),
    ("open the screenshot", "the screenshot"), ("open my last screenshot", "the screenshot"),
    ("స్క్రీన్‌షాట్ ఓపెన్ చేయండి", "the screenshot"), ("आखिरी स्क्रीनशॉट खोलो", "the screenshot"),
])
def test_screenshot_commands_in_three_languages(monkeypatch, said, opened):
    calls = []

    async def open_file(path):
        calls.append(path)
        return {"opened": "x"}

    monkeypatch.setattr(files, "open_file", open_file)
    out = run(offline.handle(offline.clean(said), fast_only=True)) or run(
        offline.handle(offline.spoken_fast(said) or "", fast_only=True))
    assert calls == [opened] and out


@pytest.mark.parametrize("said, folder", [
    ("how many files are in this folder", "this folder"), ("How many files are there in the folder?", "this folder"),
    ("how many files are in my downloads", "downloads"),
    ("how many files are in the screen folder", "screenshot folder"),
    ("ఈ ఫోల్డర్లో ఎన్ని ఫైల్స్ ఉన్నాయి", "this folder"), ("इस फ़ोल्डर में कितनी फ़ाइलें हैं", "this folder"),
])
def test_how_many_files_in_three_languages(monkeypatch, said, folder):
    calls = []

    async def list_folder(where):
        calls.append(where)
        return {"folder": "/x/Stuff", "total": 3, "files": 2, "folders": 1, "items": []}

    monkeypatch.setattr(files, "list_folder", list_folder)
    out = run(offline.handle(offline.clean(said), fast_only=True)) or run(
        offline.handle(offline.spoken_fast(said) or "", fast_only=True))
    assert calls == [folder] and out == "Stuff has 2 files and 1 folder."


@pytest.mark.parametrize("said", ["delete my resume", "rename it to plan", "move it to documents", "find my resume",
                                  "take a screenshot", "make a folder called x"])
def test_changes_and_searches_are_left_to_the_ai(said):
    """These need the AI (which file? asked first?): the fast path never does them."""
    assert run(offline.handle(offline.clean(said), fast_only=True)) is None
