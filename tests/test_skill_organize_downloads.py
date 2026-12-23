# ruff: noqa: E501  (test tables)
"""The organize-downloads agent skill (skills/organize-downloads): on a temporary folder only."""

import importlib.util
import json
import os
import time
from pathlib import Path

import pytest

SKILL = Path(__file__).resolve().parents[1] / "skills" / "organize-downloads"
OLD = time.time() - 90 * 86400


@pytest.fixture
def org():
    spec = importlib.util.spec_from_file_location("organize_skill", SKILL / "scripts" / "organize.py")
    mod = importlib.util.module_from_spec(spec)
    spec.loader.exec_module(mod)
    return mod


@pytest.fixture
def downloads(tmp_path):
    folder = tmp_path / "Downloads"
    folder.mkdir()
    files = {"notes.pdf": b"pdf1", "notes (copy).pdf": b"pdf1", "photo.JPG": b"jpg", "setup.exe": b"exe", "song.mp3": b"mp3",
             "data.csv": b"a,b", "readme.txt": b"hi", "thing.weird": b"?", "movie.mkv.crdownload": b"half",
             "Shortcut.lnk": b"lnk", ".hidden": b"h"}
    for name, data in files.items():
        (folder / name).write_bytes(data)
        os.utime(folder / name, (OLD, OLD))
    (folder / "Projects").mkdir()
    (folder / "PDFs").mkdir()
    (folder / "PDFs" / "notes.pdf").write_bytes(b"old one")  # a name that is taken already
    return folder


def test_the_skill_file_has_the_standard_header():
    text = (SKILL / "SKILL.md").read_text(encoding="utf-8")
    assert text.startswith("---\nname: organize-downloads\ndescription: ") and "--apply" in text and "--undo" in text


def test_the_preview_moves_nothing_and_says_where_things_go(org, downloads):
    before = sorted(p.name for p in downloads.iterdir())
    p = org.plan(downloads)
    assert sorted(x.name for x in downloads.iterdir()) == before
    where = {m["from"]: m["to"].replace("\\", "/") for m in p["moves"]}
    assert where["photo.JPG"] == "Images/photo.JPG" and where["setup.exe"] == "Installers/setup.exe"
    assert where["thing.weird"] == "Other/thing.weird" and where["data.csv"] == "Spreadsheets/data.csv"
    assert where["notes.pdf"] == "PDFs/notes (2).pdf"  # never over the one already there
    left = {x["file"] for x in p["left"]}
    assert left == {"movie.mkv.crdownload", "Shortcut.lnk"} and ".hidden" not in where and "Projects" not in where
    assert p["duplicates"] == [["notes (copy).pdf", "notes.pdf"]] and p["old_installers"] == ["setup.exe"]
    text = org.describe(p)
    assert "Nothing has moved yet" in text and "Exact duplicates" in text and "--apply" in text


def test_apply_does_the_preview_and_undo_puts_it_all_back(org, downloads):
    org.save_preview(org.plan(downloads))
    out = org.apply(downloads)
    assert out["moved"] == 8 and out["skipped"] == []
    assert (downloads / "PDFs" / "notes (2).pdf").read_bytes() == b"pdf1" and (downloads / "PDFs" / "notes.pdf").read_bytes() == b"old one"
    assert (downloads / "movie.mkv.crdownload").exists() and not (downloads / "photo.JPG").exists()
    assert "error" in org.apply(downloads)  # a preview is done once
    back = org.undo(downloads)
    assert back["put_back"] == 8 and (downloads / "photo.JPG").read_bytes() == b"jpg" and (downloads / "notes.pdf").exists()
    assert not (downloads / "Images").exists() and (downloads / "PDFs" / "notes.pdf").exists()  # its own empty folders go
    assert "error" in org.undo(downloads)


def test_a_file_that_changed_since_the_preview_is_left_alone(org, downloads):
    org.save_preview(org.plan(downloads))
    (downloads / "song.mp3").write_bytes(b"a longer song now")
    (downloads / "readme.txt").unlink()
    out = org.apply(downloads)
    why = {s["file"]: s["why"] for s in out["skipped"]}
    assert why == {"readme.txt": "gone since the preview", "song.mp3": "changed since the preview"}
    assert (downloads / "song.mp3").exists()


def test_an_old_preview_isnt_applied(org, downloads):
    p = org.plan(downloads)
    p["made"] -= 7200
    org.save_preview(p)
    assert "more than an hour old" in org.apply(downloads)["error"] and (downloads / "photo.JPG").exists()


def test_by_month(org, downloads):
    month = time.strftime("%Y-%m", time.localtime(OLD))
    where = {m["from"]: m["to"].replace("\\", "/") for m in org.plan(downloads, by_month=True)["moves"]}
    assert where["photo.JPG"] == f"Images/{month}/photo.JPG"


def test_a_file_still_downloading_by_its_time(org, downloads):
    (downloads / "fresh.pdf").write_bytes(b"new")
    assert {"file": "fresh.pdf", "why": "still downloading"} in org.plan(downloads)["left"]


@pytest.mark.parametrize("make", ["drive", "home", "project", "missing"])
def test_folders_it_refuses(org, tmp_path, monkeypatch, make):
    if make == "drive":
        folder = Path(tmp_path.anchor)
    elif make == "home":
        monkeypatch.setattr(Path, "home", lambda: tmp_path)
        folder = tmp_path
    elif make == "project":
        folder = tmp_path / "app"
        (folder / ".git").mkdir(parents=True)
    else:
        folder = tmp_path / "nope"
    assert org.refuse(folder)


def test_the_command_line(org, downloads, capsys):
    assert org.main(["--folder", str(downloads)]) == 0 and "Preview" in capsys.readouterr().out
    assert org.main(["--folder", str(downloads), "--apply", "--json"]) == 0
    assert json.loads(capsys.readouterr().out)["moved"] == 8
    assert org.main(["--folder", str(downloads), "--undo"]) == 0 and "Put back 8 files" in capsys.readouterr().out
    assert org.main(["--folder", str(downloads / "nope")]) == 1


def test_an_empty_folder_is_tidy(org, tmp_path):
    assert "already tidy" in org.describe(org.plan(tmp_path))
