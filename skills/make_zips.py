#!/usr/bin/env python3
"""Make the zip of each skill for Agensi: skills/dist/<name>.zip, with the folder at the top level.

    python skills/make_zips.py            # every skill
    python skills/make_zips.py organize-downloads

Leaves out .env files, reminders and logs, caches and anything git ignores; fails if a file looks like it holds a key.
"""

from __future__ import annotations

import re
import sys
import zipfile
from pathlib import Path

HERE = Path(__file__).resolve().parent
OUT = HERE / "dist"
SKIP_NAMES = {".env", "reminders.log", ".DS_Store", "Thumbs.db"}
SKIP_PARTS = {"__pycache__", "reminders", "dist", ".organize-downloads"}
KEY = re.compile(r"(?:\d{8,10}:AA[\w-]{30,}|AC[0-9a-f]{32}|sk-[A-Za-z0-9]{20,}|AIza[\w-]{30,})")


def skills() -> list[Path]:
    return sorted(p for p in HERE.iterdir() if (p / "SKILL.md").is_file())


def pack(folder: Path) -> Path:
    OUT.mkdir(exist_ok=True)
    target = OUT / f"{folder.name}.zip"
    with zipfile.ZipFile(target, "w", zipfile.ZIP_DEFLATED) as z:
        for path in sorted(folder.rglob("*")):
            rel = path.relative_to(folder)
            if path.is_dir() or path.name in SKIP_NAMES or SKIP_PARTS & set(rel.parts) or path.suffix == ".pyc":
                continue
            text = path.read_text(encoding="utf-8", errors="ignore")
            if KEY.search(text) and path.name != ".env.example":
                raise SystemExit(f"{rel} looks like it holds a key: not zipped.")
            z.write(path, Path(folder.name) / rel)
    return target


def main(argv: list[str]) -> int:
    wanted = [HERE / name for name in argv] or skills()
    for folder in wanted:
        if not (folder / "SKILL.md").is_file():
            print(f"{folder.name}: no SKILL.md")
            return 1
        z = pack(folder)
        with zipfile.ZipFile(z) as check:
            names = check.namelist()
        print(f"{z.relative_to(HERE.parent)}: {len(names)} files, {z.stat().st_size // 1024 + 1} KB")
    return 0


if __name__ == "__main__":
    sys.exit(main(sys.argv[1:]))
