"""File tools (Jai Surya): find, open, list, move, copy, rename, delete (to the Recycle Bin) and
cut/copy-then-paste the owner's files and folders, on any of the laptop's drives, and make folders.

Searches start in the user's own folders (Desktop, Documents, Downloads, ...), or a drive or 'everywhere'
when asked, skip hidden and build folders, and stop after a time budget so a voice reply never hangs.
Windows, the programs, AppData and Jarvis's own code, data and keys are never changed (see `protected`).
"""

from __future__ import annotations

import asyncio
import logging
import os
import re
import shutil
import subprocess
import sys
import time
from datetime import datetime
from pathlib import Path

from app.agents.base import Tool, params
from app.tools import _pick
from app.tools._shell import KNOWN_FOLDERS, drive, fixed_drives, home, known_folder, powershell

log = logging.getLogger(__name__)

MAX_RESULTS = 10
_recent: dict = {"found": [], "last": None}  # the last find_file list, and the file opened last
_last_change: dict = {}  # the last move / rename, for "undo that": {"kind", "from", "to", "at"}
UNDO_SECONDS = 600
_clipboard: dict = {"path": None, "cut": False}  # "cut this file" / "copy it", then "paste it in documents"
LIST_LIMIT = 30
BAD_NAME = re.compile(r'[<>:"/\\|?*\x00-\x1f]')
# Windows' own Recycle Bin delete, so "delete it" can always be undone from the Recycle Bin.
RECYCLE = ("Add-Type -AssemblyName Microsoft.VisualBasic; $fs = [Microsoft.VisualBasic.FileIO.FileSystem];"
           "if (Test-Path -LiteralPath $env:ARG_PATH -PathType Container) {"
           "$fs::DeleteDirectory($env:ARG_PATH, 'OnlyErrorDialogs', 'SendToRecycleBin') } else {"
           "$fs::DeleteFile($env:ARG_PATH, 'OnlyErrorDialogs', 'SendToRecycleBin') }")
SEARCH_SECONDS = 8.0
SKIP_DIRS = {"node_modules", "__pycache__", "site-packages", "venv", "AppData", "$RECYCLE.BIN"}
# Opening these would run a program: apps go through open_app instead.
RUNNABLE = {".exe", ".bat", ".cmd", ".com", ".ps1", ".vbs", ".vbe", ".js", ".jse", ".wsf", ".msi",
            ".scr", ".pif", ".reg", ".hta", ".cpl",
            ".lnk", ".url", ".appref-ms", ".jar", ".msc", ".psm1", ".application",  # these start programs too
            # ...and these run code when opened, or are how malware gets past Windows' download warning
            ".psd1", ".ps1xml", ".vb", ".ws", ".wsh", ".wsc", ".sct", ".msp", ".mst", ".msix", ".msixbundle",
            ".appx", ".appxbundle", ".appinstaller", ".xbap", ".gadget", ".inf", ".scf", ".chm", ".diagcab",
            ".settingcontent-ms", ".search-ms", ".library-ms", ".xll", ".iqy", ".slk", ".py", ".pyw", ".pyz",
            ".iso", ".img", ".vhd", ".vhdx"}


EVERYWHERE = re.compile(r"^(?:everywhere|anywhere|all( the)? drives|(the )?whole (pc|computer|laptop)|my (pc|computer)|"
                        r"this pc|అన్నిచోట్ల|ఎక్కడైనా|सब जगह|कहीं भी)$", re.IGNORECASE)


# ---- what Jarvis never changes --------------------------------------------------------------------------------

_JARVIS_CODE = Path(__file__).resolve().parents[2]
SYSTEM_FOLDERS = {"$recycle.bin", "system volume information", "windowsapps", "recovery"}


def _under(path: Path, roots: list[Path]) -> bool:
    return any(path == r or r in path.parents for r in roots)


def _in_temp(path: Path) -> bool:
    """Windows' temp folder (inside AppData) holds throwaway files: those the owner may clear."""
    import tempfile

    temp = _real(Path(tempfile.gettempdir()))
    return temp in path.parents


def _off_limits_roots() -> list[Path]:
    """Windows, the installed programs, AppData, and Jarvis's own code and data."""
    roots = [Path(v) for k in ("SystemRoot", "ProgramFiles", "ProgramFiles(x86)", "ProgramW6432", "ProgramData")
             if (v := os.environ.get(k))]
    roots += [home() / "AppData", _JARVIS_CODE, Path(os.environ.get("AGENT_DATA_DIR") or home() / ".ai-agent")]
    return [_real(r) for r in roots]


def _real(path: Path) -> Path:
    try:
        return path.expanduser().resolve()
    except OSError:
        return path


def protected(path: Path) -> str:
    """Why Jarvis won't move, rename, delete or copy `path`, or '' if it may. The owner's whole Documents,
    Desktop... folders, the home folder and drives stay put too; the files and folders inside are theirs."""
    real = _real(path)
    names = [part.lower() for part in real.parts]
    if real.name.lower().startswith(".env") or any(n.startswith(".env") for n in names):
        return f"{real.name} holds keys and passwords; I don't touch it."
    if (_under(real, _off_limits_roots()) and not _in_temp(real)) or SYSTEM_FOLDERS & set(names):
        return f"{real.name or real} is part of Windows, a program or Jarvis itself; changing it could break things."
    if real.parent == real:
        return f"I won't delete, move or rename the whole {real.drive or real} drive."
    if real in {home(), home().parent} or real in {
            _real(f) for n in KNOWN_FOLDERS if (f := known_folder(n))}:
        return f"I won't delete, move or rename your whole {real.name} folder."
    if home() in real.parents and any(p.startswith(".") for p in real.relative_to(home()).parts):
        return f"{real.name} is a hidden settings folder; I leave those alone."
    return ""


def _no_entry(folder: Path) -> str:
    """Why nothing may be put in `folder`: Windows, the programs, AppData, Jarvis's own folders."""
    real = _real(folder)
    if (_under(real, _off_limits_roots()) and not _in_temp(real)) or SYSTEM_FOLDERS & {
            p.lower() for p in real.parts}:
        return f"{real.name} is part of Windows, a program or Jarvis itself; I won't put files there."
    return ""


def search_roots(folder: str = "") -> list[Path]:
    if folder and EVERYWHERE.match(folder.strip()):
        return [home(), *(d for d in fixed_drives() if d not in home().parents)]
    if folder:
        named = _folder(folder)
        return [named] if named else []
    roots = [known_folder(name) for name in KNOWN_FOLDERS]
    onedrive = home() / "OneDrive"
    if onedrive.is_dir():
        roots.append(onedrive)
    seen: list[Path] = []
    for r in roots:
        if r and not any(r == s or s in r.parents for s in seen):
            seen.append(r)
    return seen


# Words people say around a file name ("find my resume", "the file called budget"), never part of it.
FILLER = {"my", "the", "a", "an", "called", "named", "file", "files", "folder", "folders", "directory"}


def _words(text: str) -> list[str]:
    return re.sub(r"[_\-.]+", " ", text.lower()).split()


def _query_words(query: str) -> list[str]:
    """The words a file name must contain; filler words are dropped unless they're all there is."""
    words = _words(query)
    kept = [w for w in words if w not in FILLER]
    return kept or words


def _matches(name: str, words: list[str]) -> bool:
    plain = " ".join(_words(name))
    return all(w in plain for w in words)


# Windows' own search index answers in well under a second (the folder walk below took 8-10 s and only looks in
# the standard folders, so "open my ai-agent folder" in the home folder was never found). The words reach the
# query only through environment variables, quoted for SQL inside PowerShell: never pasted into a command.
INDEX_SCRIPT = r"""
$ErrorActionPreference = 'Stop'
[Console]::OutputEncoding = [Text.Encoding]::UTF8
$c = New-Object -ComObject ADODB.Connection
$c.Open("Provider=Search.CollatorDSO;Extended Properties='Application=Windows';")
$where = ($env:ARG_WORDS -split "`n" | Where-Object { $_ } | ForEach-Object {
    "System.FileName LIKE '%" + ($_ -replace "'", "''") + "%'" }) -join ' AND '
$scope = ($env:ARG_SCOPES -split "`n" | Where-Object { $_ } | ForEach-Object {
    "SCOPE='file:" + ($_ -replace "'", "''") + "'" }) -join ' OR '
$rs = $c.Execute("SELECT TOP 200 System.ItemPathDisplay FROM SystemIndex WHERE ($where) AND ($scope)")
while (-not $rs.EOF) { $rs.Fields.Item(0).Value; $rs.MoveNext() }
"""
INDEX_SECONDS = 6.0


def index_search(words: list[str], roots: list[Path]) -> list[Path] | None:
    """Names containing every word, from the Windows Search index under `roots`; None if the index can't be asked
    (not Windows, the search service off, an error), so the caller walks the folders instead."""
    if sys.platform != "win32" or not words or not roots:
        return None
    safe = [re.sub(r"[%\[\]'\x00-\x1f]", "", w) for w in words]
    if not all(safe):
        return None
    env = {**os.environ, "ARG_WORDS": "\n".join(safe), "ARG_SCOPES": "\n".join(str(r) for r in roots)}
    try:
        out = subprocess.run(["powershell", "-NoProfile", "-NonInteractive", "-Command", INDEX_SCRIPT],
                             capture_output=True, text=True, encoding="utf-8", errors="replace", env=env,
                             timeout=INDEX_SECONDS, creationflags=getattr(subprocess, "CREATE_NO_WINDOW", 0))
    except (OSError, subprocess.TimeoutExpired):
        return None
    if out.returncode != 0:
        log.debug("search index unavailable: %s", out.stderr.strip()[:200])
        return None
    hits = []
    for line in out.stdout.splitlines():
        if not line.strip():
            continue
        path = Path(line.strip())
        root = next((r for r in roots if r == path or r in path.parents), None)
        if root is None:
            continue
        below = path.relative_to(root).parts[:-1]  # the folders between the root and the hit (not the root's own)
        if any(part in SKIP_DIRS or part.startswith((".", "~$")) for part in below) or path.name.startswith("~$"):
            continue
        if _matches(path.name, words) and path.exists():
            hits.append(path)
    return hits


def search(query: str, roots: list[Path], *, deadline: float) -> tuple[list[Path], bool]:
    """Files and folders whose name contains every word of `query`. Returns (hits, finished)."""
    words = _query_words(query)
    hits: list[Path] = []
    stack = list(reversed(roots))
    seen: set[Path] = set()
    while stack:
        if time.monotonic() > deadline:
            return hits, False
        folder = stack.pop()
        if folder in seen:
            continue
        seen.add(folder)
        try:
            entries = list(os.scandir(folder))
        except OSError:
            continue
        for entry in entries:
            if entry.name.startswith((".", "~$")):
                continue
            try:
                is_dir = entry.is_dir(follow_symlinks=False)
            except OSError:
                continue
            if words and _matches(entry.name, words):
                hits.append(Path(entry.path))
            if is_dir and entry.name not in SKIP_DIRS:
                stack.append(Path(entry.path))
    return hits, True


def _modified(path: Path) -> float:
    try:
        return path.stat().st_mtime
    except OSError:
        return 0.0


async def find_file(query: str, folder: str = "") -> dict:
    if not _words(query):
        return {"error": "Tell me some words from the file name."}
    roots = search_roots(folder)
    if not roots:
        return {"error": f"I couldn't find a folder called {folder!r}."}
    # the index first, over the whole home folder (or the folder asked for); the walk when it can't help
    index_roots = roots if folder else list(dict.fromkeys([home(), *roots]))
    indexed = await asyncio.to_thread(index_search, _query_words(query), index_roots)
    if indexed:
        hits, finished = indexed, True
    else:
        deadline = time.monotonic() + SEARCH_SECONDS
        hits, finished = await asyncio.to_thread(search, query, roots, deadline=deadline)
    hits.sort(key=_modified, reverse=True)  # newest first: usually the one they mean
    if FOLDER_WORD.search(" " + query):  # "the screenshot folder": the folders first, not the files named so
        hits.sort(key=lambda p: not p.is_dir())
    _recent["found"] = hits[:MAX_RESULTS]  # "open the second one" next
    out: dict = {"files": _listing(hits[:MAX_RESULTS]), "total_found": len(hits)}
    if not finished:
        out["note"] = "Search stopped early; there may be more. Try a folder or more specific words."
    return out


def _listing(paths: list[Path]) -> list[dict]:
    return [{"number": n, "name": p.name, "path": str(p), "folder": p.parent.name, "is_folder": p.is_dir(),
             "modified": datetime.fromtimestamp(_modified(p)).strftime("%Y-%m-%d")}
            for n, p in enumerate(paths, 1)]


async def recent_files(folder: str = "downloads", count: int = 5) -> dict:
    """The newest files in one folder ("my latest download", "what did I save to the desktop today")."""
    root = await _folder_or_error(folder, "downloads")  # a drive, 'this folder', a folder's name too
    if isinstance(root, dict):
        return root

    def newest() -> list[Path]:
        files = [p for p in root.iterdir() if p.is_file() and not p.name.startswith(("~$", "."))
                 and p.suffix.lower() not in {".crdownload", ".part", ".tmp"}]  # not half-downloaded
        return sorted(files, key=_modified, reverse=True)[:max(1, min(int(count), MAX_RESULTS))]

    found = await asyncio.to_thread(newest)
    _recent["found"] = found  # "open the first one" next
    if not found:
        return {"files": [], "note": f"{root.name} has no files."}
    return {"folder": root.name, "files": _listing(found)}


def _open(path: Path) -> None:
    if sys.platform == "win32":
        os.startfile(path)
    else:
        subprocess.Popen(["open" if sys.platform == "darwin" else "xdg-open", str(path)])


def _from_recent(said: str) -> Path | None:
    """'the second one' / '2' -> from the last find_file list; 'it' / 'that one' -> the one just used,
    or the only one found."""
    found = _recent["found"]
    if _pick.is_this_one(said):
        return _recent["last"] or (found[0] if len(found) == 1 else None)
    n = _pick.which_number(said, len(found))
    return found[n - 1] if n else None


_SCREENSHOT = re.compile(r"screen ?shot(?!s)|స్క్రీన్‌?షాట్(?!లు|ల )|स्क्रीनशॉट(?!्स)", re.IGNORECASE)


def _latest_screenshot(said: str) -> Path | None:
    """'the screenshot' / 'that screenshot' / 'my last screenshot': the newest one (18 Dec: 'open the
    screenshot' searched files and gave up)."""
    if not _SCREENSHOT.search(said or "") or FOLDER_WORD.search(said or "") or len((said or "").split()) > 5:
        return None
    last = _recent["last"]
    if last is not None and _SCREENSHOT.search(last.name.replace("assistant-", "screenshot ")) and last.exists():
        return last
    from app.tools.screen import screenshot_folder

    folder = screenshot_folder()
    shots = [p for p in folder.glob("*.png")] if folder.is_dir() else []
    return max(shots, key=lambda p: p.stat().st_mtime) if shots else None


_SCREENSHOT_FOLDER = re.compile(r"(?:screen ?shots?|స్క్రీన్‌?షాట్(?:లు|ల|స్)?|स्क्रीनशॉट(?:्स)?)\s*"
                                r"(?:folder|directory|ఫోల్డర్|फ़ोल्डर|फोल्डर)|^(?:my |the |all (?:my |the )?)?screen ?shots$",
                                re.IGNORECASE)


def _in_known_folder(said: str) -> Path | None:
    """'Pictures/Screenshots' -> D:\\Pictures\\Screenshots: a known folder, then the rest of the path."""
    parts = [p for p in re.split(r"[\\/]+", said) if p]
    if len(parts) < 2 or (base := known_folder(parts[0])) is None:
        return None
    path = base.joinpath(*parts[1:])
    return path if path.exists() else None


THIS_FOLDER = re.compile(r"^(?:(?:in |inside )?(?:this|that|the|current|open|opened|same)(?: open| opened| current)? "
                         r"(?:folder|directory|one)|it|here|there|ఈ ఫోల్డర్|ఆ ఫోల్డర్|ఫోల్డర్|इस फ़ोल्डर|इस फोल्डर|"
                         r"यह फ़ोल्डर|यह फोल्डर|फ़ोल्डर|फोल्डर)(?: (?:in|on) (?:front|the screen))?$", re.IGNORECASE)
# The folder showing in File Explorer: the window in front if it's Explorer, else the last one used.
EXPLORER_FOLDER = ("$front = $env:ARG_FRONT; $sh = New-Object -ComObject Shell.Application; $best = $null;"
                   "foreach ($w in @($sh.Windows())) { try { if ($w.FullName -notlike '*explorer.exe') { continue };"
                   "$p = $w.Document.Folder.Self.Path; if (-not $p) { continue };"
                   "if ([string]$w.HWND -eq $front) { $best = $p; break }; if (-not $best) { $best = $p } } catch {} };"
                   "if ($best) { $best }")


def explorer_folder() -> Path | None:
    """The folder open in File Explorer (the one in front first)."""
    if sys.platform != "win32":
        return None
    import ctypes

    front = str(ctypes.windll.user32.GetForegroundWindow() or "")
    try:
        out = subprocess.run(["powershell", "-NoProfile", "-NonInteractive", "-Command", EXPLORER_FOLDER],
                             capture_output=True, text=True, timeout=8, env={**os.environ, "ARG_FRONT": front},
                             creationflags=getattr(subprocess, "CREATE_NO_WINDOW", 0))
    except (OSError, subprocess.TimeoutExpired):
        return None
    line = out.stdout.strip().splitlines()[-1:] if out.stdout else []
    path = Path(line[0]) if line else None
    return path if path is not None and path.is_dir() else None


def this_folder(said: str) -> Path | None:
    """'this folder', 'the folder', 'it' (18 Dec: 'how many files are there in the folder?' got 7 searches
    and no answer): the folder Jarvis just opened or listed, else the one open in File Explorer."""
    if not THIS_FOLDER.match((said or "").strip().rstrip("?.!")):
        return None
    last = _recent["last"]
    if last is not None and last.is_dir():
        return last
    return explorer_folder()


def _target(path: str) -> Path:
    """What the owner means: a folder's name, a real path (always as it is: 18 Dec, the path of the Screenshots
    folder opened the newest screenshot), 'the screenshot folder', 'the screenshot', 'the second one'."""
    said = (path or "").strip()
    bare = FOLDER_WORD.sub("", said).strip()  # 'the downloads folder' -> 'the downloads'
    bare = re.sub(r"^(?:the|my) ", "", bare, flags=re.IGNORECASE)
    if (named := known_folder(said) or known_folder(bare) or drive(said) or drive(bare)) is not None:
        return named
    as_path = Path(said).expanduser()
    if said and (as_path.is_absolute() or os.sep in said or "/" in said) and as_path.exists():
        return as_path
    if (inside := _in_known_folder(said)) is not None:  # 'Pictures/Screenshots', 'documents\\bills'
        return inside
    if (this := this_folder(said)) is not None:  # 'this folder', 'the folder' (the one open)
        return this
    if _SCREENSHOT_FOLDER.search(said):
        from app.tools.screen import screenshot_folder

        return screenshot_folder()
    return _latest_screenshot(said) or _from_recent(said) or as_path


NO_APP_FOR_FILE = 1155  # WinError: no app is set to open this kind of file


def _why_not_opened(target: Path, exc: OSError) -> str:
    if getattr(exc, "winerror", None) == NO_APP_FOR_FILE:
        kind = f"{target.suffix} files" if target.suffix else "files like this"
        return f"no app on this laptop opens {kind}."
    return str(exc.strerror or exc)


async def open_file(path: str) -> dict:
    target = _target(path)
    if not target.exists():
        found = _recent["found"]
        if found and (_pick.is_this_one(path) or _pick.position(path) is not None):  # unclear: ask
            return {"error": "Which one? Ask the owner.", "found": [f"{n}. {p.name}" for n, p in
                                                                    enumerate(found, 1)]}
        return {"error": f"There's no file at {path}. Use find_file first."}
    if target.is_file() and target.suffix.lower() in RUNNABLE:
        return {"error": f"{target.name} is a program or script; I only open documents and folders."}
    try:
        await asyncio.to_thread(_open, target)
    except OSError as exc:
        log.warning("couldn't open %s", target, exc_info=True)
        return {"error": f"I couldn't open {target.name}: {_why_not_opened(target, exc)}"}
    _recent["last"] = target
    return {"opened": target.name}


async def move_file(path: str, to_folder: str) -> dict:
    source = Path(path).expanduser()  # a real path: the owner was asked about exactly this one
    if not source.exists():
        return {"error": f"There's no file at {path}."}
    if why := protected(source):
        return {"error": why}
    dest_dir = await _folder_or_error(to_folder)
    if isinstance(dest_dir, dict):
        return dest_dir
    if dest_dir == source or source in dest_dir.parents:
        return {"error": f"I can't move {source.name} into itself."}
    dest = dest_dir / source.name
    if dest.exists():
        return {"error": f"{dest_dir.name} already has a {source.name}; I didn't overwrite it."}
    try:
        await asyncio.to_thread(shutil.move, str(source), str(dest))
    except PermissionError:  # usually: it's open in Word, Excel, a player...
        return {"error": f"I couldn't move {source.name}: it's open in an app, or Windows won't allow it. "
                         "Close it and try again."}
    except OSError as exc:  # disk full, drive gone...
        log.warning("couldn't move %s to %s", source, dest_dir, exc_info=True)
        return {"error": f"I couldn't move {source.name}: {exc.strerror or exc}"}
    _remember_change("moved", source, dest)
    return {"moved": source.name, "to": str(dest_dir)}


def _existing(path: str) -> Path | dict:
    """The file the owner means ('it', 'the second one', a path), or an error to say."""
    target = _target(path)
    if target.exists():
        if why := protected(target):
            return {"error": why}
        return target
    if _recent["found"] and (_pick.is_this_one(path) or _pick.position(path) is not None):
        return {"error": "Which one? Ask the owner.",
                "found": [f"{n}. {p.name}" for n, p in enumerate(_recent["found"], 1)]}
    return {"error": f"There's no file at {path}. Use find_file first."}


def _folder(name: str) -> Path | None:
    """'documents', 'D drive', a path, 'the second one' (a folder just listed) -> that folder."""
    name = (name or "").strip()
    folder = known_folder(name) or drive(name) or Path(name).expanduser()
    if folder.is_dir() and (folder.is_absolute() or os.sep in name or "/" in name):
        return folder
    folder = _in_known_folder(name) or this_folder(name)
    if folder is None and _SCREENSHOT_FOLDER.search(name):
        from app.tools.screen import screenshot_folder

        folder = screenshot_folder()
    if folder is not None and folder.is_dir():
        return folder
    recent = _from_recent(name) if name else None
    return recent if recent is not None and recent.is_dir() else None


FOLDER_WORD = re.compile(r"\s*(?:folder|directory|ఫోల్డర్|फ़ोल्डर|फोल्डर)\s*$", re.IGNORECASE)
FOLDER_SEARCH_SECONDS = 4.0
FOLDER_SEARCH_DEPTH = 4


def _is_dir(entry: os.DirEntry) -> bool:
    try:
        return entry.is_dir(follow_symlinks=False)
    except OSError:
        return False


def folders_named(name: str, *, deadline: float) -> list[Path]:
    """Folders called `name` ('projects', 'college notes') in the owner's folders, then on every drive, at most
    FOLDER_SEARCH_DEPTH down: the exact name if any has it, else names with every word."""
    words = _query_words(name)
    if not words:
        return []
    exact: list[Path] = []
    close: list[Path] = []
    roots = [*search_roots(), *fixed_drives()]
    stack = [(r, 0) for r in reversed(roots)]
    seen: set[Path] = set()
    while stack and time.monotonic() < deadline:
        folder, depth = stack.pop()
        if folder in seen or _no_entry(folder):
            continue
        seen.add(folder)
        try:
            entries = [e for e in os.scandir(folder) if _is_dir(e)]
        except OSError:
            continue
        for entry in entries:
            if time.monotonic() > deadline:
                break
            if entry.name.startswith((".", "$")) or entry.name in SKIP_DIRS:
                continue
            path = Path(entry.path)
            if entry.name.lower() == name.lower():
                exact.append(path)
            elif _matches(entry.name, words):
                close.append(path)
            if depth + 1 < FOLDER_SEARCH_DEPTH:
                stack.append((path, depth + 1))
    hits = exact or close
    return list(dict.fromkeys(hits))


async def _folder_or_error(name: str, default: str = "") -> Path | dict:
    """The folder the owner named, found by name anywhere if needed ('move it to Projects'), or what to say."""
    name = (name or default).strip()
    folder = _folder(name) or _folder(FOLDER_WORD.sub("", name))
    if folder is None:
        bare = FOLDER_WORD.sub("", name).strip()
        hits = await asyncio.to_thread(folders_named, bare, deadline=time.monotonic() + FOLDER_SEARCH_SECONDS)
        if len(hits) == 1:
            folder = hits[0]
        elif hits:
            _recent["found"] = hits[:MAX_RESULTS]
            return {"error": f"There are {len(hits)} folders called {bare}. Which one? Ask the owner.",
                    "found": [f"{n}. {p}" for n, p in enumerate(hits[:MAX_RESULTS], 1)]}
        else:
            return {"error": f"I couldn't find a folder called {name!r}: there's no folder by that name on the laptop."}
    if why := _no_entry(folder):
        return {"error": why}
    return folder


BIG_SCAN_FILES = 50_000  # stop after this many files: a whole drive would take too long
BIG_SCAN_SECONDS = 20.0


def _biggest(folder: Path, count: int) -> tuple[list[tuple[int, Path]], int, bool]:
    """The `count` biggest files under folder (largest first), the total size, and whether it stopped early."""
    import heapq
    import os
    import time

    started, seen, total, heap, partial = time.monotonic(), 0, 0, [], False
    for root, dirs, names in os.walk(folder):
        dirs[:] = [d for d in dirs if not d.startswith((".", "$")) and d not in {"node_modules", "AppData"}]
        for name in names:
            try:
                size = os.stat(os.path.join(root, name), follow_symlinks=False).st_size
            except OSError:
                continue
            seen += 1
            total += size
            item = (size, os.path.join(root, name))
            if len(heap) < count:
                heapq.heappush(heap, item)
            elif size > heap[0][0]:
                heapq.heapreplace(heap, item)
            if seen >= BIG_SCAN_FILES or time.monotonic() - started > BIG_SCAN_SECONDS:
                partial = True
                break
        if partial:
            break
    return [(size, Path(p)) for size, p in sorted(heap, reverse=True)], total, partial


def _size(n: int) -> str:
    return f"{n / 1024 ** 3:.1f} GB" if n >= 1024 ** 3 else f"{max(1, round(n / 1024 ** 2))} MB"


async def largest_files(folder: str = "downloads", count: int = 10) -> dict:
    """Read-only: what takes the space in a folder, so the owner can decide what to delete."""
    where = _folder(folder or "downloads")
    if where is None:
        return {"error": f"There's no folder called {folder}."}
    count = min(max(int(count or 10), 1), 25)
    biggest, total, partial = await asyncio.to_thread(_biggest, where, count)
    if not biggest:
        return {"folder": where.name, "files": [], "note": "It's empty."}
    _recent["found"] = [p for _, p in biggest]  # "delete the first one", "open the second one"
    out = {"folder": where.name, "total": _size(total),
           "files": [{"number": n, "name": p.name, "size": _size(size), "in": p.parent.name}
                     for n, (size, p) in enumerate(biggest, 1)]}
    if partial:
        out["note"] = "It's a big folder, so I looked at part of it."
    return out


RECYCLE_SIZE = r"""
$bin = (New-Object -ComObject Shell.Application).NameSpace(10)
$items = @($bin.Items())
$bytes = 0
foreach ($i in $items) { try { $bytes += [int64]$i.ExtendedProperty('System.Size') } catch {} }
"$($items.Count) $bytes"
"""
EMPTY_RECYCLE = "Clear-RecycleBin -Force -ErrorAction Stop; 'ok'"


async def recycle_bin() -> dict:
    from app.tools._shell import NOT_WINDOWS, is_windows, powershell

    if not is_windows():
        return NOT_WINDOWS
    out = await powershell(RECYCLE_SIZE, timeout=30)
    try:
        count, size = (int(x) for x in out.stdout.split()[-2:])
    except ValueError:
        return {"error": "Windows didn't say what's in the Recycle Bin."}
    return {"items": count, "size": _size(size) if size else "0 MB"}


async def empty_recycle_bin() -> dict:
    """Delete everything in the Recycle Bin for good (the tool asks the owner first)."""
    from app.tools._shell import NOT_WINDOWS, is_windows, powershell

    if not is_windows():
        return NOT_WINDOWS
    before = await recycle_bin()
    if before.get("items") == 0:
        return {"emptied": False, "note": "The Recycle Bin is already empty."}
    out = await powershell(EMPTY_RECYCLE, timeout=90)
    if out.returncode != 0 or "ok" not in out.stdout:
        return {"error": "Windows didn't empty the Recycle Bin (a file may be in use). Try again later."}
    return {"emptied": True, "freed": before.get("size", "")}


def free_name(folder: Path, name: str) -> Path:
    """folder/name, or 'name (2).ext', 'name (3).ext'... if that's taken: never overwrite."""
    dest = folder / name
    stem, suffix = Path(name).stem, Path(name).suffix
    n = 2
    while dest.exists():
        dest = folder / f"{stem} ({n}){suffix}"
        n += 1
    return dest


def _couldnt(verb: str, path: Path, exc: OSError) -> dict:
    if isinstance(exc, PermissionError):
        return {"error": f"I couldn't {verb} {path.name}: it's open in an app, or Windows won't allow it. "
                         "Close it and try again."}
    log.warning("couldn't %s %s", verb, path, exc_info=True)
    return {"error": f"I couldn't {verb} {path.name}: {exc.strerror or exc}"}


async def list_folder(folder: str = "downloads", count: int = LIST_LIMIT) -> dict:
    """What's in a folder ("what's in my documents"), folders first, then the newest files."""
    root = await _folder_or_error(folder, "downloads")
    if isinstance(root, dict):
        return root
    if not root.is_dir():
        return {"error": f"I couldn't find a folder called {folder!r}."}

    def entries() -> list[Path]:
        items = [p for p in root.iterdir() if not p.name.startswith((".", "~$"))]
        folders = sorted((p for p in items if p.is_dir()), key=lambda p: p.name.lower())
        files = sorted((p for p in items if p.is_file()), key=_modified, reverse=True)
        return folders + files

    try:
        items = await asyncio.to_thread(entries)
    except OSError as exc:
        return _couldnt("open", root, exc)
    shown = items[:max(1, min(int(count or LIST_LIMIT), LIST_LIMIT))]
    _recent["found"] = shown  # "open the third one" next
    folders = sum(1 for p in items if p.is_dir())
    return {"folder": str(root), "total": len(items), "files": len(items) - folders, "folders": folders,
            "items": _listing(shown)}


async def copy_file(path: str, to_folder: str) -> dict:
    source = _existing(path)
    if isinstance(source, dict):
        return source
    dest_dir = await _folder_or_error(to_folder)
    if isinstance(dest_dir, dict):
        return dest_dir
    if source.is_dir() and (dest_dir == source or source in dest_dir.parents):
        return {"error": f"I can't copy {source.name} into itself."}
    dest = free_name(dest_dir, source.name)
    try:
        if source.is_dir():
            await asyncio.to_thread(shutil.copytree, source, dest)
        else:
            await asyncio.to_thread(shutil.copy2, source, dest)
    except OSError as exc:
        return _couldnt("copy", source, exc)
    _recent["last"] = dest
    return {"copied": source.name, "to": str(dest_dir), "saved_as": dest.name}


async def rename_file(path: str, new_name: str) -> dict:
    source = _existing(path)
    if isinstance(source, dict):
        return source
    name = (new_name or "").strip().rstrip(". ")
    if not name or BAD_NAME.search(name) or name in {".", ".."}:
        return {"error": f"{new_name!r} can't be a file name (no / \\ : * ? \" < > |)."}
    if source.is_file() and not Path(name).suffix:
        name += source.suffix  # "rename it to budget 2025" keeps .xlsx
    dest = source.with_name(name)
    if dest.exists() and dest != source:
        return {"error": f"There's already a {name} in {source.parent.name}; I didn't overwrite it."}
    try:
        await asyncio.to_thread(source.rename, dest)
    except OSError as exc:
        return _couldnt("rename", source, exc)
    _recent["last"] = dest
    _recent["found"] = [dest if p == source else p for p in _recent["found"]]
    _remember_change("renamed", source, dest)
    return {"renamed": source.name, "to": dest.name}


def _remember_change(kind: str, source: Path, dest: Path) -> None:
    import time

    _last_change.clear()
    _last_change.update(kind=kind, **{"from": source, "to": dest, "at": time.monotonic()})


async def undo_file_change() -> dict:
    """Put back the last file moved or renamed (within UNDO_SECONDS), if nothing has taken its place."""
    import time

    if not _last_change or time.monotonic() - _last_change["at"] > UNDO_SECONDS:
        return {"error": "There's no recent move or rename of mine to undo (I can undo one for 10 minutes)."}
    source, dest = _last_change["from"], _last_change["to"]
    if _last_change["kind"] == "made":  # a folder just made: take it away again, if nothing was put in it
        try:
            await asyncio.to_thread(dest.rmdir)
        except OSError:
            return {"error": f"{dest.name} isn't empty any more (or is gone), so I left it."}
        _last_change.clear()
        return {"undone": "made", "name": dest.name, "back_in": dest.parent.name}
    if not dest.exists():
        return {"error": f"{dest.name} isn't where I put it any more, so I left things as they are."}
    if source.exists():
        return {"error": f"Something called {source.name} is already back in {source.parent.name}; I didn't "
                         "overwrite it."}
    try:
        await asyncio.to_thread(shutil.move, str(dest), str(source))
    except OSError as exc:
        return _couldnt("move back", dest, exc)
    kind = _last_change["kind"]
    _last_change.clear()
    _recent["last"] = source
    return {"undone": kind, "name": source.name, "back_in": source.parent.name}


async def open_folder(name: str) -> dict:
    """One of the owner's folders (Downloads, Documents...) or a folder by name, in File Explorer."""
    folder = await _folder_or_error(name, "downloads")
    if isinstance(folder, dict):
        return folder
    if not folder.is_dir():
        return {"error": f"There's no {folder.name} folder ({folder})."}
    try:
        await asyncio.to_thread(_open, folder)
    except OSError as exc:
        return {"error": f"I couldn't open {folder.name}: {_why_not_opened(folder, exc)}"}
    _recent["last"] = folder
    return {"opened": folder.name}


async def new_folder(name: str, in_folder: str = "desktop") -> dict:
    name = (name or "").strip().rstrip(". ")
    if not name or BAD_NAME.search(name):
        return {"error": f"{name!r} can't be a folder name."}
    parent = await _folder_or_error(in_folder, "desktop")
    if isinstance(parent, dict):
        return parent
    dest = parent / name
    if dest.exists():
        return {"error": f"{parent.name} already has a {name}."}
    try:
        await asyncio.to_thread(dest.mkdir)
    except OSError as exc:
        return _couldnt("make", dest, exc)
    _recent["last"] = dest
    _remember_change("made", dest, dest)
    return {"made_folder": name, "in": str(parent)}


async def delete_file(path: str) -> dict:
    source = Path(path).expanduser()  # a real path: the owner was asked about exactly this one
    if not source.exists():
        return {"error": f"There's no file at {path}."}
    if why := protected(source):
        return {"error": why}
    out = await powershell(RECYCLE, timeout=60, path=str(source))
    if out.returncode != 0 or source.exists():
        return {"error": f"I couldn't delete {source.name}: it may be open in an app."}
    if _recent["last"] == source:
        _recent["last"] = None
    return {"deleted": source.name, "note": "It's in the Recycle Bin if you need it back."}


async def _to_windows_clipboard(path: Path) -> bool:
    """So "paste" in any app gets this file (19 Dec: it pasted the old screenshot)."""
    if sys.platform != "win32":
        return False
    out = await powershell("Set-Clipboard -LiteralPath $env:ARG_PATH", path=str(path))
    return out.returncode == 0


async def cut_or_copy_file(path: str, cut: bool = False) -> dict:
    """'Cut this file' / 'copy the report': remembered for paste_file."""
    source = _existing(path)
    if isinstance(source, dict):
        return source
    _clipboard.update(path=source, cut=bool(cut))
    if not cut and await _to_windows_clipboard(source):
        return {"copied": source.name, "note": "It's on the clipboard: press_shortcut paste puts it in "
                                               "the app in front; paste_file puts it in a folder."}
    return {"cut" if cut else "copied": source.name, "note": "Say where to paste it."}


async def paste_file(to_folder: str) -> dict:
    source, cut = _clipboard["path"], _clipboard["cut"]
    if source is None:
        return {"error": "Nothing to paste: say which file to cut or copy first."}
    if not Path(source).exists():
        _clipboard["path"] = None
        return {"error": f"{Path(source).name} isn't there any more."}
    if not cut:
        return await copy_file(str(source), to_folder)
    if why := protected(Path(source)):
        return {"error": why}
    dest_dir = await _folder_or_error(to_folder)
    if isinstance(dest_dir, dict):
        return dest_dir
    if dest_dir == Path(source).parent:
        return {"error": f"{Path(source).name} is already in {dest_dir.name}."}
    dest = free_name(dest_dir, Path(source).name)
    try:
        await asyncio.to_thread(shutil.move, str(source), str(dest))
    except OSError as exc:
        return _couldnt("move", Path(source), exc)
    _clipboard["path"] = None  # a cut file is pasted once, like in Explorer
    _recent["last"] = dest
    return {"moved": dest.name, "to": str(dest_dir)}


def get_tools() -> list[Tool]:
    folder_hint = ("optional: 'downloads', 'documents', 'desktop', 'pictures', 'music', 'videos', a drive "
                   "('D drive'), a folder's name ('Projects': found anywhere on the laptop), or a path")
    return [
        Tool("find_file",
             "Search the owner's folders for files or folders by name, e.g. query 'resume pdf' or "
             "'project report'. Returns up to 10 matches, newest first, with their full paths.",
             params(["query"],
                    query={"type": "string", "description": "a few words from the file name"},
                    folder={"type": "string", "description": folder_hint + "; 'everywhere' searches every drive"}),
             find_file, timeout=20),
        Tool("recent_files",
             "The newest files in a folder, newest first: 'my latest download', 'what did I just save on "
             "the desktop'. Then open_file takes 'the first one', 'the second one'.",
             params([], folder={"type": "string", "description": "default 'downloads'"},
                    count={"type": "integer", "description": "how many, default 5"}),
             recent_files),
        Tool("open_file",
             "Open a file or folder with its usual app, e.g. a PDF, photo, document, or 'downloads'. "
             "Use a full path from find_file. 'the screenshot' = the newest screenshot; 'screenshot folder' = the "
             "folder screenshots are saved in.",
             params(["path"], path={"type": "string"}), open_file),
        Tool("move_file",
             "Move a file or folder into another folder, e.g. into 'documents'. Use a full path from find_file.",
             params(["path", "to_folder"], path={"type": "string"},
                    to_folder={"type": "string", "description": folder_hint}),
             move_file, confirm="Move {path} to {to_folder}?"),
        Tool("recycle_bin", "How many files are in the Recycle Bin and how much space they take. Read-only.",
             params(), recycle_bin, timeout=40),
        Tool("empty_recycle_bin", "Empty the Recycle Bin for good, to free disk space. The owner is asked first; "
             "it can't be undone.", params(), empty_recycle_bin, timeout=100,
             confirm="Empty the Recycle Bin? Those files will be gone for good."),
        Tool("largest_files",
             "The biggest files in a folder and its sub-folders, largest first, with the folder's total size "
             "('what's taking space in Downloads?', 'my disk is full'). Read-only; then the owner can say "
             "'delete the first one'.",
             params([], folder={"type": "string", "description": folder_hint},
                    count={"type": "integer", "description": "how many, at most 25 (10)"}),
             largest_files, timeout=40),
        Tool("open_folder", "Open a folder in File Explorer: Downloads, Documents, Desktop, Pictures, or any folder by "
             "name ('open downloads', 'open the invoices folder'). Not an app.",
             params(["name"], name={"type": "string", "description": "the folder's name as said"}), open_folder),
        Tool("list_folder",
             "List what's in a folder (sub-folders first, then the newest files) and how many files and folders "
             "it has: 'what's in my documents', 'how many files are in this folder'. folder 'this folder' = the "
             "one just opened or open in File Explorer. Then open_file, copy_file... take 'the third one'.",
             params([], folder={"type": "string", "description": folder_hint},
                    count={"type": "integer", "description": f"how many, at most {LIST_LIMIT}"}),
             list_folder),
        Tool("copy_file",
             "Copy a file or folder into another folder (a copy stays where it was). Never overwrites: a "
             "second copy gets ' (2)'. path can be a full path, 'it' or 'the second one'.",
             params(["path", "to_folder"], path={"type": "string"},
                    to_folder={"type": "string", "description": folder_hint}),
             copy_file, timeout=120),
        Tool("undo_file_change", "Undo the last move, rename or new folder the assistant did ('undo that', 'put it "
             "back'), within 10 minutes. Never deletes a file or overwrites anything (a new folder goes only if still "
             "empty).", params(), undo_file_change),
        Tool("rename_file",
             "Rename a file or folder. Without an extension in new_name the old one is kept "
             "('rename it to budget 2025' keeps .xlsx).",
             params(["path", "new_name"], path={"type": "string"}, new_name={"type": "string"}),
             rename_file, confirm="Rename {path} to {new_name}?"),
        Tool("new_folder", "Make a new folder, on the desktop unless another folder is named.",
             params(["name"], name={"type": "string"},
                    in_folder={"type": "string", "description": folder_hint}),
             new_folder),
        Tool("delete_file",
             "Delete a file or folder to the Recycle Bin (it can be restored). Use a full path from find_file.",
             params(["path"], path={"type": "string"}), delete_file,
             confirm="Delete {path}? It goes to the Recycle Bin."),
        Tool("cut_or_copy_file",
             "'Cut this file' (cut=true) or 'copy the report' (cut=false): remembers it so paste_file can put "
             "it in another folder. For text in an app use press_shortcut instead.",
             params(["path"], path={"type": "string"}, cut={"type": "boolean"}), cut_or_copy_file),
        Tool("paste_file",
             "Paste the file cut or copied with cut_or_copy_file into a folder ('paste it in documents'). "
             "A cut file moves; a copied one is copied.",
             params(["to_folder"], to_folder={"type": "string", "description": folder_hint}),
             paste_file, timeout=120),
    ]
