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


# ---- OneDrive, files in use, before and after -------------------------------------------------------


def test_online_only_onedrive_files_move_but_are_never_read(org, downloads, monkeypatch):
    monkeypatch.setattr(org, "cloud_only", lambda stat: stat.st_size == 4)  # the two "pdf1" files are "in the cloud"
    read = []
    monkeypatch.setattr(org, "_digest", lambda path: read.append(path.name) or "same")
    p = org.plan(downloads)
    assert p["cloud_only"] == 2 and "notes.pdf" not in read and "notes (copy).pdf" not in read
    assert {m["from"] for m in p["moves"]} >= {"notes.pdf", "notes (copy).pdf"}
    assert "2 of them are online-only OneDrive files" in org.describe(p)


def test_duplicates_say_how_much_space_they_take(org, downloads):
    (downloads / "big.zip").write_bytes(b"z" * 3 * 1024 ** 2)
    (downloads / "big (1).zip").write_bytes(b"z" * 3 * 1024 ** 2)
    for name in ("big.zip", "big (1).zip"):
        os.utime(downloads / name, (OLD, OLD))
    p = org.plan(downloads)
    assert p["duplicate_bytes"] == 3 * 1024 ** 2 + 4 and "Exact duplicates, 3 MB you could free" in org.describe(p)


def test_a_file_open_in_another_program_is_skipped_and_the_rest_still_move(org, downloads, monkeypatch, capsys):
    org.save_preview(org.plan(downloads))
    real_move = org.shutil.move

    def move(src, dst):
        if src.endswith("song.mp3"):
            raise PermissionError(13, "The process cannot access the file because it is being used by another process")
        return real_move(src, dst)

    monkeypatch.setattr(org.shutil, "move", move)
    out = org.apply(downloads)
    assert out["moved"] == 7 and out["skipped"] == [{"file": "song.mp3", "why": "it's open in another program; close it and run this again"}]
    assert (downloads / "song.mp3").exists() and out["loose_before"] == 10 and out["loose_after"] == 3


def test_apply_says_before_and_after(org, downloads, capsys):
    assert org.main(["--folder", str(downloads)]) == 0
    capsys.readouterr()
    assert org.main(["--folder", str(downloads), "--apply"]) == 0
    assert "Moved 8 files. Downloads: 10 loose files -> 2 left." in capsys.readouterr().out


def test_undo_skips_a_file_in_use_instead_of_crashing(org, downloads, monkeypatch):
    org.save_preview(org.plan(downloads))
    org.apply(downloads)
    real_move = org.shutil.move

    def move(src, dst):
        if src.endswith("song.mp3"):
            raise PermissionError(13, "in use")
        return real_move(src, dst)

    monkeypatch.setattr(org.shutil, "move", move)
    out = org.undo(downloads)
    assert out["put_back"] == 7 and out["skipped"][0]["why"].startswith("it's open in another program")


def test_a_file_named_like_a_folder_doesnt_stop_the_tidy_up(org, downloads):
    (downloads / "Images").write_bytes(b"no extension")  # a file, where the Images folder would go
    os.utime(downloads / "Images", (OLD, OLD))
    p = org.plan(downloads)
    assert any(m["to"] == os.path.join("Images (sorted)", "photo.JPG") for m in p["moves"])
    org.save_preview(p)
    out = org.apply(downloads)
    assert out["skipped"] == [] and (downloads / "Images (sorted)" / "photo.JPG").exists()
    assert (downloads / "Other" / "Images").read_bytes() == b"no extension"


def test_if_something_stops_it_halfway_what_moved_can_still_be_undone(org, downloads, monkeypatch):
    org.save_preview(org.plan(downloads))
    real_move, count = org.shutil.move, []

    def move(src, dst):
        if len(count) == 3:
            raise KeyboardInterrupt  # the user pressed Ctrl+C, or anything unexpected
        count.append(src)
        return real_move(src, dst)

    monkeypatch.setattr(org.shutil, "move", move)
    with pytest.raises(KeyboardInterrupt):
        org.apply(downloads)
    monkeypatch.setattr(org.shutil, "move", real_move)
    assert org.undo(downloads)["put_back"] == 3


def test_a_name_too_long_for_windows_says_so(org):
    assert "too long" in org.why_not_moved(FileNotFoundError(2, "The system cannot find the path specified"))
    assert "open in another program" in org.why_not_moved(PermissionError(13, "in use"))
