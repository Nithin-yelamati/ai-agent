#!/usr/bin/env python3
"""Check each skill the way Agensi's security scan does, then zip it: skills/dist/<name>.zip, folder at the top level.

    python skills/make_zips.py                 # check and zip every skill
    python skills/make_zips.py organize-downloads
    python skills/make_zips.py --check         # only check, make no zips

Leaves out .env files, reminders and logs, and caches. A skill with a problem is not zipped. The check looks for what
the scan fails a skill for: shell=True or os.system, keys in files, links to websites in the text, programs (exe, dll,
msi, jar...), and a SKILL.md header without name, description, summary (up to 300 characters) or version.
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
KEY = re.compile(r"(?:\d{8,10}:AA[\w-]{30,}|AC[0-9a-f]{32}|sk-[A-Za-z0-9]{20,}|AIza[\w-]{30,}|SK[0-9a-f]{32})")
PROGRAMS = {".exe", ".dll", ".msi", ".jar", ".so", ".dylib", ".scr", ".com", ".bin", ".app", ".whl", ".pyd"}
RISKY = [  # (pattern, what the scan calls it)
    (re.compile(r"shell\s*=\s*True"), "shell=True (the scan fails it: pass a list of arguments instead)"),
    (re.compile(r"\bos\.(?:system|popen)\s*\("), "os.system / os.popen (the scan fails it: use a list)"),
    (re.compile(r"chmod\s+777"), "chmod 777"),
    (re.compile(r"(?:curl|wget)[^\n|]*\|\s*(?:sudo\s+)?(?:ba|z)?sh\b"), "a download piped into a shell"),
    (re.compile(r"\b(?:eval|exec)\s*\((?!\s*\))"), "eval / exec of code"),
]
# The services the scripts call, with the user's own keys (and this computer, and the call tunnel).
API_HOSTS = {"api.telegram.org", "api.twilio.com", "generativelanguage.googleapis.com", "api.github.com",
             "127.0.0.1", "localhost"}
API_HOST_ENDINGS = (r"\.trycloudflare\.com", ".trycloudflare.com")
URL = re.compile(r"https?://([^/\s\"'`)]+)|\bwww\.[\w-]+\.\w+|\bgithub\.com\b", re.I)
NAME = re.compile(r"^[a-z0-9]+(?:-[a-z0-9]+)*$")
MAX_ZIP = 50 * 1024 * 1024


def skills() -> list[Path]:
    return sorted(p for p in HERE.iterdir() if (p / "SKILL.md").is_file())


def files(folder: Path) -> list[Path]:
    """The files that go into the zip."""
    keep = []
    for path in sorted(folder.rglob("*")):
        rel = path.relative_to(folder)
        if path.is_dir() or path.name in SKIP_NAMES or SKIP_PARTS & set(rel.parts) or path.suffix == ".pyc":
            continue
        keep.append(path)
    return keep


def header(skill_md: str) -> dict[str, str]:
    """The SKILL.md header's top-level fields, as text (lists come back as their item lines)."""
    if not skill_md.startswith("---\n") or "\n---\n" not in skill_md[4:]:
        return {}
    fields: dict[str, str] = {}
    last = ""
    for line in skill_md[4:].split("\n---\n", 1)[0].splitlines():
        if line.startswith((" ", "\t")) and last:
            fields[last] += "\n" + line.strip()
        elif ":" in line:
            last, value = (part.strip() for part in line.split(":", 1))
            fields[last] = value.strip('"').strip("'")
    return fields


def check(folder: Path) -> list[str]:
    """Every problem found, as 'file:line: what'. An empty list means it should pass the scan."""
    problems = []
    meta = header((folder / "SKILL.md").read_text(encoding="utf-8-sig"))
    name, summary = meta.get("name", ""), meta.get("summary", "")
    if name != folder.name or not NAME.match(name) or len(name) > 60:
        problems.append(f"SKILL.md: name should be {folder.name!r} (lowercase words joined by -, up to 60 letters)")
    if not 20 <= len(meta.get("description", "")) <= 1024:
        problems.append("SKILL.md: description missing or longer than 1024 characters")
    if not summary or len(summary) > 300:
        problems.append(f"SKILL.md: summary missing or over 300 characters ({len(summary)})")
    if not re.match(r"^\d+\.\d+\.\d+$", meta.get("version", "")):
        problems.append("SKILL.md: version should look like 1.0.0")
    total = 0
    for path in files(folder):
        rel = path.relative_to(folder).as_posix()
        total += path.stat().st_size
        if path.suffix.lower() in PROGRAMS:
            problems.append(f"{rel}: programs can't be sold or shared there")
            continue
        text = path.read_text(encoding="utf-8", errors="ignore")
        for n, line in enumerate(text.splitlines(), 1):
            if KEY.search(line):
                problems.append(f"{rel}:{n}: looks like a key")
            if path.suffix == ".py":
                problems += [f"{rel}:{n}: {what}" for pattern, what in RISKY if pattern.search(line)]
            for m in URL.finditer(line):
                host = (m.group(1) or "").lower().split(":", 1)[0]
                if path.suffix == ".py" and (host in API_HOSTS or host.endswith(API_HOST_ENDINGS)):
                    continue
                problems.append(f"{rel}:{n}: a link to a website ({m.group(0)}): send listings to manual review")
    if total > MAX_ZIP:
        problems.append(f"over 50 MB ({total // 1024 // 1024} MB)")
    return problems


def pack(folder: Path) -> Path:
    OUT.mkdir(exist_ok=True)
    target = OUT / f"{folder.name}.zip"
    with zipfile.ZipFile(target, "w", zipfile.ZIP_DEFLATED) as z:
        for path in files(folder):
            z.write(path, Path(folder.name) / path.relative_to(folder))
    return target


def main(argv: list[str]) -> int:
    only_check = "--check" in argv
    wanted = [HERE / name for name in argv if name != "--check"] or skills()
    failed = 0
    for folder in wanted:
        if not (folder / "SKILL.md").is_file():
            print(f"{folder.name}: no SKILL.md")
            return 1
        problems = check(folder)
        if problems:
            failed += 1
            print(f"✗ {folder.name}: {len(problems)} problem(s), not zipped")
            for p in problems:
                print(f"    {p}")
            continue
        if only_check:
            print(f"✓ {folder.name}: passes the check")
            continue
        z = pack(folder)
        with zipfile.ZipFile(z) as done:
            names = done.namelist()
        print(f"✓ {z.relative_to(HERE.parent)}: {len(names)} files, {z.stat().st_size // 1024 + 1} KB")
    return 1 if failed else 0


if __name__ == "__main__":
    if hasattr(sys.stdout, "reconfigure"):
        sys.stdout.reconfigure(encoding="utf-8", errors="replace")
    sys.exit(main(sys.argv[1:]))
