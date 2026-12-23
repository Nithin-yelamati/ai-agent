#!/usr/bin/env python3
"""Make a messy sample Downloads folder for demo videos and screenshots, so no real files are shown.

    python skills/demo/make_demo_downloads.py              # makes %TEMP%\\demo\\Downloads (or /tmp/demo/Downloads)
    python skills/demo/make_demo_downloads.py D:\\demo      # makes D:\\demo\\Downloads

Every file is made up (a few MB in all). Running it again starts the folder fresh.
"""

from __future__ import annotations

import os
import shutil
import sys
import tempfile
import time
from pathlib import Path

FILES = [
    "Offer letter.pdf", "Resume_2026.pdf", "Semester 7 notes.pdf", "Bus ticket.pdf", "Electricity bill Nov.pdf",
    "IMG_2041.JPG", "IMG_2042.JPG", "IMG_2043.JPG", "screenshot 3.png", "Family photo.jpeg", "wallpaper.webp",
    "dataset.7z", "Python course.zip", "project-backup.zip",
    "VSCodeSetup.exe", "zoom_installer.exe",
    "assignment.docx", "notes.txt", "marks.xlsx", "budget.csv", "Seminar.pptx",
    "main.py", "index.html", "Song.mp3", "Trip video.mp4", "unknown.bin",
]
SAME_AS = {"Semester 7 notes (1).pdf": "Semester 7 notes.pdf", "IMG_2041 (1).JPG": "IMG_2041.JPG"}
STILL_DOWNLOADING = "Movie.mp4.crdownload"
SIZES = {"Semester 7 notes.pdf": 3, "IMG_2041.JPG": 2, "Trip video.mp4": 8}  # MB, so the numbers look real
MARK = ".sample-downloads"  # only a folder with this mark (made here) is ever cleared
OLD = time.time() - 60 * 86400  # two months ago, so the installers count as old


def make(root: Path) -> Path:
    folder = root / "Downloads"
    if folder.exists():
        if not (folder / MARK).is_file():
            raise SystemExit(f"{folder} already exists and wasn't made by this script: choose another place.")
        shutil.rmtree(folder)
    folder.mkdir(parents=True)
    (folder / MARK).write_text("Sample files for demos. Safe to delete.\n", encoding="utf-8")
    for n, name in enumerate(FILES):
        line = f"sample file {n}: {name}\n".encode()
        (folder / name).write_bytes(line * (SIZES.get(name, 0) * 1024 ** 2 // len(line) + 50))
    for copy, original in SAME_AS.items():
        shutil.copyfile(folder / original, folder / copy)
    for path in folder.iterdir():
        os.utime(path, (OLD, OLD))
    (folder / STILL_DOWNLOADING).write_bytes(b"half a movie")  # changed just now: left alone
    return folder


if __name__ == "__main__":
    root = Path(sys.argv[1]) if len(sys.argv) > 1 else Path(tempfile.gettempdir()) / "demo"
    print(f"Made {make(root)} with {len(FILES) + len(SAME_AS) + 1} sample files.")
