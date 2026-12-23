#!/usr/bin/env python3
# ruff: noqa: E501  (PowerShell and help text)
"""organize-downloads: tidy a messy Downloads folder into folders by type, with a preview first and an undo.

    python organize.py                      # preview: what would move where (nothing is moved)
    python organize.py --apply              # do exactly what the last preview showed
    python organize.py --undo               # put everything back as it was
    python organize.py --folder "D:/Downloads" --by-month      # another folder; also by month: Images/2026-12

Files go into Documents, PDFs, Images, Videos, Music, Archives, Installers, Code, Spreadsheets, Presentations and Other.
Nothing is ever deleted or overwritten: a file whose name is taken gets "(2)" added. Files still downloading, hidden
files, shortcuts and folders are left where they are. The preview also points out exact duplicates and old installers
you may not need: only pointed out, never removed.

Python 3.9+, standard library only.
"""

from __future__ import annotations

import argparse
import hashlib
import json
import os
import shutil
import sys
import tempfile
import time
from datetime import datetime
from pathlib import Path

KINDS = {
    "PDFs": ".pdf",
    "Documents": ".doc .docx .odt .rtf .txt .md .epub",
    "Spreadsheets": ".xls .xlsx .xlsm .ods .csv",
    "Presentations": ".ppt .pptx .odp .key",
    "Images": ".jpg .jpeg .png .gif .webp .heic .bmp .svg .tif .tiff .ico .raw",
    "Videos": ".mp4 .mkv .mov .avi .webm .m4v .wmv .flv .3gp",
    "Music": ".mp3 .m4a .wav .flac .aac .ogg .opus .wma",
    "Archives": ".zip .rar .7z .tar .gz .tgz .bz2 .xz .iso",
    "Installers": ".exe .msi .msix .appx .apk .dmg .pkg .deb .rpm",
    "Code": ".py .ipynb .js .ts .java .c .cpp .h .cs .go .rs .php .rb .sql .html .css .json .xml .yaml .yml .sh .bat .ps1",
}
KIND_OF = {ext: kind for kind, exts in KINDS.items() for ext in exts.split()}
STILL_DOWNLOADING = {".crdownload", ".part", ".partial", ".download", ".tmp", ".opdownload", ".!ut"}
LEAVE = {".lnk", ".url", ".ini", ".sys", ".dll"}
RECENT_SECONDS = 120  # a file changed this recently may still be downloading
OLD_INSTALLER_DAYS = 30
STATE = ".organize-downloads"  # folder inside the organised one: the preview and the undo record
HASH_LIMIT = 200 * 1024 ** 2  # duplicates are checked for files up to this size
# Windows marks files kept only in the cloud (OneDrive "online-only"): reading one downloads it first.
CLOUD_ONLY = 0x1000 | 0x40000 | 0x400000  # offline, recall on open, recall on data access


def cloud_only(stat: os.stat_result) -> bool:
    return bool(getattr(stat, "st_file_attributes", 0) & CLOUD_ONLY)


def why_not_moved(exc: OSError) -> str:
    """What to tell the user when Windows refuses a move."""
    if getattr(exc, "winerror", None) in (32, 33) or isinstance(exc, PermissionError):
        return "it's open in another program; close it and run this again"
    if getattr(exc, "winerror", None) in (3, 206) or isinstance(exc, FileNotFoundError):
        return "its name is too long for Windows inside a folder; give it a shorter name"
    return f"Windows didn't allow it ({exc.strerror or exc})"


def loose_files(folder: Path) -> int:
    """Files lying loose in the folder (not in sub-folders, not hidden)."""
    try:
        return sum(1 for e in folder.iterdir() if e.is_file() and not e.name.startswith((".", "~$"))
                   and e.name.lower() != "desktop.ini")
    except OSError:
        return 0


def downloads_folder() -> Path:
    """Where Windows keeps Downloads (often moved to another drive); else ~/Downloads."""
    if os.name == "nt":
        try:
            import winreg

            key = r"Software\Microsoft\Windows\CurrentVersion\Explorer\User Shell Folders"
            with winreg.OpenKey(winreg.HKEY_CURRENT_USER, key) as k:
                value = winreg.QueryValueEx(k, "{374DE290-123F-4565-9164-39C4925E467B}")[0]
            return Path(os.path.expandvars(value))
        except OSError:
            pass
    return Path.home() / "Downloads"


def refuse(folder: Path) -> str:
    """Why this folder must not be organised, or ''."""
    real = folder.resolve()
    if not real.is_dir():
        return f"There's no folder {folder}."
    if real.parent == real:
        return "That's a whole drive; choose a folder like Downloads."
    if real == Path.home().resolve():
        return "That's the whole home folder; choose a folder like Downloads."
    windows = Path(os.environ.get("SystemRoot", r"C:\Windows")).resolve()
    programs = [Path(os.environ.get(v, "")).resolve() for v in ("ProgramFiles", "ProgramFiles(x86)", "ProgramData") if os.environ.get(v)]
    temp = Path(tempfile.gettempdir()).resolve()
    in_appdata = "appdata" in [x.lower() for x in real.parts] and not (real == temp or temp in real.parents)
    if any(real == p or p in real.parents for p in [windows, *programs]) or in_appdata:
        return "That folder belongs to Windows or a program; moving its files could break things."
    if any((real / marker).exists() for marker in (".git", "package.json", "pyproject.toml", ".sln", "node_modules")):
        return "That looks like a project folder; its files are where they need to be."
    return ""


def _free_name(target: Path, taken: set[str]) -> Path:
    """target, or 'name (2).ext' if that's taken (on the disk or by this plan)."""
    n, candidate = 1, target
    while candidate.exists() or str(candidate).lower() in taken:
        n += 1
        candidate = target.with_name(f"{target.stem} ({n}){target.suffix}")
    return candidate


def _digest(path: Path) -> str:
    h = hashlib.sha256()
    with path.open("rb") as f:
        for block in iter(lambda: f.read(1 << 20), b""):
            h.update(block)
    return h.hexdigest()


def plan(folder: Path, by_month: bool = False, now: float | None = None) -> dict:
    """What would move where, plus what is only pointed out. Moves nothing."""
    now = now or time.time()
    moves, left, by_size, in_cloud = [], [], {}, 0
    taken: set[str] = set()
    # A loose file called "Images" (no extension) would block making the Images folder: use "Images (sorted)" then.
    file_names = {e.name.lower() for e in folder.iterdir() if not e.is_dir()}

    def home(kind: str) -> str:
        return f"{kind} (sorted)" if kind.lower() in file_names else kind

    for entry in sorted(folder.iterdir(), key=lambda p: p.name.lower()):
        if entry.is_dir() or entry.name.startswith((".", "~$")) or entry.name.lower() == "desktop.ini":
            continue
        ext = entry.suffix.lower()
        stat = entry.stat()
        if ext in STILL_DOWNLOADING or now - stat.st_mtime < RECENT_SECONDS:
            left.append({"file": entry.name, "why": "still downloading"})
            continue
        if ext in LEAVE:
            left.append({"file": entry.name, "why": "a shortcut or system file"})
            continue
        kind = KIND_OF.get(ext, "Other")
        place = Path(home(kind), datetime.fromtimestamp(stat.st_mtime).strftime("%Y-%m")) if by_month else Path(home(kind))
        target = _free_name(folder / place / entry.name, taken)
        taken.add(str(target).lower())
        moves.append({"from": entry.name, "to": str(target.relative_to(folder)), "kind": kind, "bytes": stat.st_size,
                      "changed": stat.st_mtime})
        if cloud_only(stat):  # moving it is fine (it stays in the cloud); reading it would download it
            in_cloud += 1
        elif 0 < stat.st_size <= HASH_LIMIT:
            by_size.setdefault(stat.st_size, []).append(entry)
    duplicates, spare = [], 0
    for size, same in ((s, files) for s, files in by_size.items() if len(files) > 1):
        groups: dict[str, list[str]] = {}
        for f in same:
            try:
                groups.setdefault(_digest(f), []).append(f.name)
            except OSError:
                continue
        for names in (n for n in groups.values() if len(n) > 1):
            duplicates.append(names)
            spare += size * (len(names) - 1)
    installers = [m["from"] for m in moves if m["kind"] == "Installers" and now - m["changed"] > OLD_INSTALLER_DAYS * 86400]
    return {"folder": str(folder), "made": now, "moves": moves, "left": left, "duplicates": duplicates,
            "duplicate_bytes": spare, "old_installers": installers, "cloud_only": in_cloud, "loose": loose_files(folder)}


def _gb(n: float) -> str:
    if n >= 1024 ** 3:
        return f"{n / 1024 ** 3:.1f} GB"
    return f"{n / 1024 ** 2:.0f} MB" if n >= 1024 ** 2 else "under 1 MB"


def describe(p: dict, limit: int = 4) -> str:
    """The preview, as the user reads it."""
    if not p["moves"]:
        return f"{p['folder']} is already tidy: nothing to move." + ("" if not p["left"] else f" ({len(p['left'])} left as they are.)")
    by_kind: dict[str, list[dict]] = {}
    for m in p["moves"]:
        by_kind.setdefault(m["kind"], []).append(m)
    lines = [f"Preview for {p['folder']}: {len(p['moves'])} files would move into {len(by_kind)} folders. Nothing has moved yet.", ""]
    for kind, items in sorted(by_kind.items(), key=lambda kv: -len(kv[1])):
        names = ", ".join(m["from"] for m in items[:limit]) + (f" and {len(items) - limit} more" if len(items) > limit else "")
        lines.append(f"  {kind} ({len(items)}, {_gb(sum(m['bytes'] for m in items))}): {names}")
    if p["left"]:
        lines += ["", f"Left where they are: {len(p['left'])} ({', '.join(sorted({x['why'] for x in p['left']}))})."]
    if p.get("cloud_only"):
        lines += ["", f"{p['cloud_only']} of them are online-only OneDrive files: they move without downloading, and "
                      "weren't checked for duplicates."]
    if p["duplicates"]:
        lines += ["", f"Exact duplicates, {_gb(p.get('duplicate_bytes', 0))} you could free "
                      "(delete the extra copies yourself if you like; I don't delete anything):"]
        lines += [f"  {' = '.join(names)}" for names in p["duplicates"][:5]]
    if p["old_installers"]:
        lines += ["", f"Installers older than {OLD_INSTALLER_DAYS} days, usually not needed once installed: "
                  + ", ".join(p["old_installers"][:5]) + (" ..." if len(p["old_installers"]) > 5 else "")]
    lines += ["", "To do it: organize.py --apply    To undo later: organize.py --undo"]
    return "\n".join(lines)


def _state(folder: Path) -> Path:
    path = folder / STATE
    path.mkdir(exist_ok=True)
    if os.name == "nt":  # hidden, so it doesn't look like one more folder to tidy
        try:
            import ctypes

            ctypes.windll.kernel32.SetFileAttributesW(str(path), 0x02)
        except (AttributeError, OSError):
            pass
    return path


def save_preview(p: dict) -> None:
    (_state(Path(p["folder"])) / "preview.json").write_text(json.dumps(p, indent=1), encoding="utf-8")


def apply(folder: Path) -> dict:
    """Do the saved preview's moves; a file that changed since the preview is left alone."""
    preview_file = folder / STATE / "preview.json"
    if not preview_file.is_file():
        return {"error": "Make a preview first: organize.py (without --apply)."}
    p = json.loads(preview_file.read_text(encoding="utf-8"))
    if time.time() - p["made"] > 3600:
        return {"error": "That preview is more than an hour old; make a new one first."}
    done, skipped, before = [], [], loose_files(folder)
    try:
        for m in p["moves"]:
            src, dst = folder / m["from"], folder / m["to"]
            try:
                st = src.stat()
            except OSError:
                skipped.append({"file": m["from"], "why": "gone since the preview"})
                continue
            if st.st_size != m["bytes"] or abs(st.st_mtime - m["changed"]) > 2:
                skipped.append({"file": m["from"], "why": "changed since the preview"})
                continue
            if dst.exists():
                skipped.append({"file": m["from"], "why": f"{m['to']} exists now"})
                continue
            try:
                dst.parent.mkdir(parents=True, exist_ok=True)
                shutil.move(str(src), str(dst))
            except OSError as exc:
                skipped.append({"file": m["from"], "why": why_not_moved(exc)})
                continue
            done.append({"from": m["from"], "to": m["to"]})
    finally:  # even if something unexpected stops it halfway, what did move can be undone
        stamp = datetime.now().strftime("%Y%m%d-%H%M%S")
        if done:
            (_state(folder) / f"undo-{stamp}.json").write_text(
                json.dumps({"folder": str(folder), "moved": done}, indent=1, ensure_ascii=False), encoding="utf-8")
        preview_file.unlink(missing_ok=True)  # one preview, done once
    return {"moved": len(done), "skipped": skipped, "loose_before": before, "loose_after": loose_files(folder)}


def undo(folder: Path) -> dict:
    """Put back the files of the last --apply (only those still where it put them)."""
    records = sorted((folder / STATE).glob("undo-*.json")) if (folder / STATE).is_dir() else []
    if not records:
        return {"error": "There's nothing to undo here."}
    record = records[-1]
    data = json.loads(record.read_text(encoding="utf-8"))
    back, skipped = 0, []
    for m in reversed(data["moved"]):
        src, dst = folder / m["to"], folder / m["from"]
        if not src.exists():
            skipped.append({"file": m["to"], "why": "not there any more"})
        elif dst.exists():
            skipped.append({"file": m["from"], "why": "a file with its old name is back"})
        else:
            try:
                shutil.move(str(src), str(dst))
            except OSError as exc:
                skipped.append({"file": m["to"], "why": why_not_moved(exc)})
                continue
            back += 1
    for d in sorted({(folder / m["to"]).parent for m in data["moved"]}, key=lambda d: -len(d.parts)):
        for empty in (d, d.parent):  # the folders it made, if they are empty now
            if empty != folder and empty.is_dir() and not any(empty.iterdir()):
                empty.rmdir()
    record.rename(record.with_suffix(".undone"))
    return {"put_back": back, "skipped": skipped}


def main(argv: list[str] | None = None) -> int:
    p = argparse.ArgumentParser(description="Tidy a Downloads folder by file type, with a preview first and an undo.")
    p.add_argument("--folder", help="the folder to tidy (default: your Downloads folder)")
    p.add_argument("--apply", action="store_true", help="do what the last preview showed")
    p.add_argument("--undo", action="store_true", help="put the last tidy-up back")
    p.add_argument("--by-month", action="store_true", help="also sort into months: Images/2026-12")
    p.add_argument("--json", action="store_true", help="print JSON for an agent")
    args = p.parse_args(argv)
    for stream in (sys.stdout, sys.stderr):
        try:
            stream.reconfigure(errors="replace")
        except (AttributeError, ValueError):
            pass
    folder = Path(os.path.expandvars(os.path.expanduser(args.folder))) if args.folder else downloads_folder()
    if why := refuse(folder):
        print(f"organize: {why}", file=sys.stderr)
        return 1
    if args.undo:
        out = undo(folder)
        text = out.get("error") or f"Put back {out['put_back']} files." + (
            "\nLeft alone: " + "; ".join(f"{s['file']} ({s['why']})" for s in out["skipped"][:5]) if out["skipped"] else "")
    elif args.apply:
        out = apply(folder)
        text = out.get("error") or (f"Moved {out['moved']} files. {folder.name}: {out['loose_before']} loose files -> "
                                    f"{out['loose_after']} left. Undo with: organize.py --undo"
                                    + ("\nLeft alone: " + "; ".join(f"{s['file']} ({s['why']})" for s in out["skipped"][:5])
                                       if out["skipped"] else ""))
    else:
        out = plan(folder, args.by_month)
        save_preview(out)
        text = describe(out)
    print(json.dumps(out, indent=1, default=str) if args.json else text)
    return 1 if "error" in out else 0


if __name__ == "__main__":
    sys.exit(main())
