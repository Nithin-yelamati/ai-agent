# ruff: noqa: E501  (tables of words)
"""The text inside a file, read on this laptop: PDF, Word, PowerPoint, Excel, text and code (Jai Surya).

    read(Path("notes.pdf"))  ->  Document(name="notes.pdf", parts=[("page 1", "..."), ("page 2", "...")])

Nothing is sent anywhere from here. app/agents/deep.py asks the AI about a file, only when the owner asked about it.
private() says which files are never read for that (passwords, ID cards, bank papers); clean() takes secrets out.
"""

from __future__ import annotations

import logging
import re
import zipfile
from dataclasses import dataclass, field
from pathlib import Path
from xml.etree import ElementTree

log = logging.getLogger(__name__)

MAX_BYTES = 60 * 1024 ** 2  # of the file, and of what is unpacked from it
MOST_CHARS = 300_000  # ~75,000 tokens: about 120 full pages in one question
MOST_PAGES, MOST_ROWS = 1500, 3000
AS_IT_IS = {".png": "image/png", ".jpg": "image/jpeg", ".jpeg": "image/jpeg", ".webp": "image/webp"}
AS_IT_IS_BYTES, SCAN_PAGES = 12 * 1024 ** 2, 60  # a photo or a scanned PDF is shown to the AI as it is
TEXT = frozenset(".txt .md .csv .tsv .log .json .xml .html .htm .css .js .ts .tsx .jsx .py .java .c .cpp .h .cs .go .rs .php "
                 ".rb .kt .swift .sql .sh .bat .ps1 .yaml .yml .ini .toml .tex .srt .ipynb".split())
OLD = {".doc": "Word", ".xls": "Excel", ".ppt": "PowerPoint"}

_PRIVATE = re.compile(
    r"pass ?words?|passcode|credential|secret|api ?key|private ?key|recovery ?(?:key|code)|seed ?phrase|aadh?aar|\bpan ?card|passport|voter ?id|"
    r"driving ?licen[cs]e|(?:bank|account|card) ?(?:statements?|details?)|pass ?book|cheque|credit ?card|debit ?card|salary|pay ?slips?|\bitr\b|form ?16|\botp\b|\bupi\b|"
    r"^id_(?:rsa|ed25519)|^\.env", re.I)
_KEYS = frozenset(".pem .key .pfx .p12 .kdbx .env .ovpn .ppk".split())


@dataclass
class Document:
    name: str
    parts: list[tuple[str, str]] = field(default_factory=list)  # ("page 3", its text)
    whole: tuple[str, bytes] | None = None  # a picture or a scan: (its type, the file)
    problem: str = ""


def private(path: Path) -> str:
    """Why this file isn't read for the AI, or ''."""
    name = re.sub(r"[_\-.]+", " ", path.stem)
    if path.suffix.lower() in _KEYS or _PRIVATE.search(name) or _PRIVATE.search(path.name) or path.name.lower().startswith(".env"):
        return (f"{path.name} looks private, and I'd have to send its text to Google's AI to answer. So I don't read it. "
                "I can open it for you.")
    return ""


def clean(text: str) -> str:
    """Without card and Aadhaar numbers, and without lines that hold a password."""
    from app.agents.privacy import mask_text
    from app.brain.memory import _SECRET_DIGITS, _SECRET_VALUE

    lines = (("[a secret, left out]" if _SECRET_VALUE.search(line) or _SECRET_DIGITS.search(line) else line)
             for line in text.splitlines())
    return mask_text("\n".join(lines))


def read(path: Path) -> Document:
    """What is in the file; `problem` says why not."""
    doc, end = Document(path.name), path.suffix.lower()
    size = path.stat().st_size
    if size == 0 or size > MAX_BYTES:
        doc.problem = f"{path.name} is empty." if size == 0 else f"{path.name} is too big for me to read."
        return doc
    try:
        if end == ".pdf":
            _pdf(path, doc)
        elif end in (".docx", ".pptx", ".xlsx"):
            with zipfile.ZipFile(path) as z:
                if sum(i.file_size for i in z.infolist() if i.filename.endswith(".xml")) > MAX_BYTES:
                    doc.problem = f"{path.name} is too big for me to read."
                else:
                    {".docx": _docx, ".pptx": _pptx, ".xlsx": _xlsx}[end](z, doc)
        elif end in AS_IT_IS:
            _show(path, AS_IT_IS[end], doc)
        elif end in OLD:
            doc.problem = f"That's an old {OLD[end]} file. Save it as {end}x and I can read it."
        else:
            raw = path.read_bytes()
            if end not in TEXT and b"\0" in raw[:4096]:
                doc.problem = f"I can't read {end or 'that kind of'} files. I can read PDF, Word, PowerPoint, Excel, text and photos."
            else:
                doc.parts = [("", raw.decode("utf-8-sig", errors="replace"))]
    except Exception as exc:  # a damaged file, or one locked with a password
        locked = "password" in str(exc).lower() or "encrypt" in str(exc).lower()
        doc.problem = f"{path.name} is locked with a password." if locked else f"I couldn't read {path.name}: it may be damaged."
    if not doc.problem and doc.whole is None and not any(t.strip() for _, t in doc.parts):
        doc.problem = f"There's no text in {path.name}."
    return doc


def _show(path: Path, kind: str, doc: Document) -> None:
    if path.stat().st_size > AS_IT_IS_BYTES:
        doc.problem = f"{path.name} is too big for me to look at."
    else:
        doc.whole = (kind, path.read_bytes())


def _pdf(path: Path, doc: Document) -> None:
    import logging

    from pypdf import PdfReader

    logging.getLogger("pypdf").setLevel(logging.ERROR)
    reader = PdfReader(str(path))
    if reader.is_encrypted and not reader.decrypt(""):
        raise ValueError("password")
    pages = reader.pages[:MOST_PAGES]
    doc.parts = [(f"page {n}", (page.extract_text() or "").strip()) for n, page in enumerate(pages, 1)]
    if sum(len(t) for _, t in doc.parts) < 20 * len(doc.parts):  # a scan: photos of pages
        doc.parts = []
        if len(pages) > SCAN_PAGES:
            doc.problem = f"{path.name} is a scan of {len(pages)} pages; I can look at {SCAN_PAGES} at most."
        else:
            _show(path, "application/pdf", doc)


def _tag(element) -> str:
    return element.tag.rsplit("}", 1)[-1]


def _paragraphs(xml: bytes) -> str:
    """The words of a Word or PowerPoint part, a line for each paragraph."""
    lines = []
    for p in ElementTree.fromstring(xml).iter():
        if _tag(p) == "p":
            lines.append("".join("\t" if _tag(e) == "tab" else e.text or "" for e in p.iter() if _tag(e) in ("t", "tab")))
    return "\n".join(line for line in lines if line.strip())


def _docx(z: zipfile.ZipFile, doc: Document) -> None:
    doc.parts = [("", _paragraphs(z.read("word/document.xml")))]


def _numbered(z: zipfile.ZipFile, pattern: str) -> list[tuple[int, str]]:
    return sorted((int(m[1]), n) for n in z.namelist() if (m := re.fullmatch(pattern, n)))


def _pptx(z: zipfile.ZipFile, doc: Document) -> None:
    doc.parts = [(f"slide {n}", _paragraphs(z.read(name))) for n, name in _numbered(z, r"ppt/slides/slide(\d+)\.xml")]


def _xlsx(z: zipfile.ZipFile, doc: Document) -> None:
    shared = []
    if "xl/sharedStrings.xml" in z.namelist():
        shared = ["".join(t.text or "" for t in si.iter() if _tag(t) == "t")
                  for si in ElementTree.fromstring(z.read("xl/sharedStrings.xml")) if _tag(si) == "si"]
    names = [s.get("name", "") for s in ElementTree.fromstring(z.read("xl/workbook.xml")).iter() if _tag(s) == "sheet"]
    for at, (n, name) in enumerate(_numbered(z, r"xl/worksheets/sheet(\d+)\.xml")):
        rows = []
        for row in (r for r in ElementTree.fromstring(z.read(name)).iter() if _tag(r) == "row"):
            cells = []
            for c in (c for c in row if _tag(c) == "c"):
                value = "".join(e.text or "" for e in c.iter() if _tag(e) in ("v", "t"))
                cells.append(shared[int(value)] if c.get("t") == "s" and value.isdigit() and int(value) < len(shared) else value)
            if any(cells):
                rows.append(" | ".join(cells))
            if len(rows) >= MOST_ROWS:
                break
        doc.parts.append((f"sheet {names[at] if at < len(names) else n}", "\n".join(rows)))


# ---- files by what is inside them ----------------------------------------------------------------------------

PAPERS = frozenset(".pdf .docx .pptx .xlsx .txt .md".split())  # looked at before code and web pages
LOOKED_IN = PAPERS | frozenset(".csv .py .java .c .cpp .sql .ipynb .html .js".split())
LOOK_SECONDS, LOOK_FILES, LOOK_PAGES, KEEP = 8.0, 1500, 3, 4000
# path -> (changed, its first words). On the disk only sealed for this Windows account (JsonStore), like Jarvis's notes.
_kept: dict[str, tuple[float, str]] = {}
_filling = {"on": False, "loaded": False}
_PLAIN = frozenset("the a an of for with about that which my me find file files document documents pdf in on is are was has have "
                   "containing says say sentence where word words text called and to it this".split())


def _store():
    from app.tools._shell import JsonStore

    return JsonStore("file_words.json", {})


def _first_words(path: Path, changed: float) -> str:
    kept = _kept.get(str(path))
    if kept and kept[0] == changed:
        return kept[1]
    text = ""
    try:
        if path.suffix.lower() == ".pdf":
            import logging

            from pypdf import PdfReader

            logging.getLogger("pypdf").setLevel(logging.ERROR)
            for page in PdfReader(str(path)).pages[:LOOK_PAGES]:
                text += " " + (page.extract_text() or "")
        else:
            doc = read(path)
            text = " ".join(t for _, t in doc.parts) if not doc.problem else ""
    except Exception:  # damaged or locked: remembered as empty, so it isn't tried every time
        text = ""
    text = clean(" ".join(text.split())[:KEEP])
    _kept[str(path)] = (changed, text)
    return text


def _fill(candidates: list[tuple[float, Path]]) -> None:
    """The rest of the files, quietly in the background, so the next search is quick."""
    import time

    try:
        for changed, path in candidates:
            if str(path) not in _kept or _kept[str(path)][0] != changed:
                _first_words(path, changed)
                time.sleep(0.02)  # never in the way of the owner's work
        here = {str(p) for _, p in candidates}
        _store().save({k: list(v) for k, v in list(_kept.items()) if k in here})
    except Exception:
        log.debug("background file-preview indexing failed", exc_info=True)
    finally:
        _filling["on"] = False


def _candidates(roots: list[Path]) -> list[tuple[float, Path]]:
    """(changed, file): papers first, the newest first."""
    import os

    from app.tools.files import SKIP_DIRS

    out, seen = [], set()
    for root in roots:
        for folder, inside, names in os.walk(root):
            inside[:] = [d for d in inside if not d.startswith((".", "$")) and d not in SKIP_DIRS | {"dist", "build", "lib"}]
            for name in names:
                path = Path(folder, name)
                if path.suffix.lower() not in LOOKED_IN or name.startswith((".", "~$")) or str(path) in seen or private(path):
                    continue
                try:
                    stat = path.stat()
                except OSError:
                    continue
                if 0 < stat.st_size < 30 * 1024 ** 2:
                    seen.add(str(path))
                    out.append((stat.st_mtime, path))
    out.sort(key=lambda c: (c[1].suffix.lower() not in PAPERS, -c[0]))
    return out[:LOOK_FILES]


def look_inside(asked: str, roots: list[Path], seconds: float = LOOK_SECONDS, fill: bool = True) -> tuple[list[dict], bool]:
    """([{path, score, where}], looked everywhere?): the files that hold these words, the best first."""
    import threading
    import time

    words = [w for w in dict.fromkeys(re.findall(r"\w+", asked.lower())) if w not in _PLAIN and len(w) > 1]
    if not words:
        return [], True
    if not _filling["loaded"]:
        _filling["loaded"] = True
        try:
            _kept.update({k: (float(v[0]), str(v[1])) for k, v in _store().load().items()})
        except Exception:
            log.debug("file-preview cache was unreadable; starting fresh", exc_info=True)
    candidates, end = _candidates(roots), time.monotonic() + seconds
    found, left = [], []
    phrase = " ".join(re.findall(r"\w+", asked.lower()))
    for changed, path in candidates:
        if time.monotonic() > end and (str(path) not in _kept or _kept[str(path)][0] != changed):
            left.append((changed, path))
            continue
        text = _first_words(path, changed)
        low = f"{path.stem} {text}".lower()
        counts = [len(re.findall(rf"\b{re.escape(w)}", low)) for w in words]
        if all(counts) or (len(words) > 3 and sum(map(bool, counts)) >= 0.75 * len(words)):
            at = text.lower().find(next(w for w, n in zip(words, counts, strict=True) if n))
            score = sum(min(n, 10) for n in counts) + 50 * (len(words) > 2 and phrase in low)
            score += 8 * sum(w in path.stem.lower() for w in words) + 10 * (path.suffix.lower() in PAPERS)
            found.append({"path": path, "where": text[max(0, at - 40):at + 80] if at >= 0 else "", "score": score})
    if fill and left and not _filling["on"]:
        _filling["on"] = True
        threading.Thread(target=_fill, args=(candidates,), name="file-words", daemon=True).start()
    found.sort(key=lambda f: -f["score"])
    return found, not left


async def find_in_files(words: str, folder: str = "") -> dict:
    """The files about something, whatever they are called."""
    import asyncio

    from app.tools import files

    roots = files.search_roots(folder)
    if not roots:
        return {"error": f"There's no folder called {folder}."}
    found, done = await asyncio.to_thread(look_inside, words, roots)
    if not found:
        return {"files": [], "note": f"No file says anything about {words}" + ("." if done else " so far. I'm still reading the rest: ask again in a minute.")}
    best = found[:5]
    files._recent["found"] = [f["path"] for f in best]  # "open the second one", "send it to Ravi"
    return {"files": [{"number": n, "name": f["path"].name, "folder": f["path"].parent.name, "says": clean(f["where"])}
                      for n, f in enumerate(best, 1)], "total_found": len(found), **({} if done else {"still_reading": "ask again in a minute for the rest"})}


def get_tools() -> list:
    from app.agents.base import Tool, params

    return [Tool("find_in_files",
                 "Find files by what is inside them, when the name isn't known: 'find the PDF about machine learning', 'which file "
                 "has the sentence ...', 'find my kidney disease project'. Looks on the laptop only. For words of the file's name use find_file.",
                 params(["words"], words={"type": "string", "description": "the topic, or the words inside"},
                        folder={"type": "string", "description": "only if they named one"}),
                 find_in_files, timeout=40)]


# ---- the part that is asked about ---------------------------------------------------------------------------

_PAGES = re.compile(r"\b(?:pages?|slides?)\s+(\d+)(?:\s*(?:to|-|–|and)\s*(\d+))?", re.I)
_CHAPTER = re.compile(r"\b(chapter|unit|module|lesson)\s+(\w+)", re.I)
_WORDS = {w: str(n) for n, w in enumerate("one two three four five six seven eight nine ten eleven twelve".split(), 1)}
_ROMAN = dict(zip("1 2 3 4 5 6 7 8 9 10 11 12".split(), "I II III IV V VI VII VIII IX X XI XII".split(), strict=True))


def _chapter(doc: Document, kind: str, number: str) -> list[tuple[str, str]]:
    number = _WORDS.get(number.lower(), number)
    if not number.isdigit():
        return []

    def starts(n: str) -> list[int]:
        heading = re.compile(rf"^\s*{kind}\s*[-:]?\s*(?:{n}|{_ROMAN.get(n, n)})\b", re.I | re.M)
        return [i for i, (_, text) in enumerate(doc.parts) if heading.search(text)]

    begin, after = starts(number), starts(str(int(number) + 1))
    if not begin:
        return []
    first = begin[1] if len(begin) > 1 and begin[0] < 0.1 * len(doc.parts) else begin[0]  # the first may be the contents page
    end = next((i for i in after if i > first), len(doc.parts))
    return doc.parts[first:end]


def about(doc: Document, question: str) -> tuple[str, str]:
    """(the text to ask about, what was left out): the pages or chapter named, else all of it, up to MOST_CHARS."""
    parts = []
    if len(doc.parts) > 1 and (m := _PAGES.search(question)):
        first, last = int(m[1]), int(m[2] or m[1])
        parts = doc.parts[first - 1:max(first, last)] if first >= 1 else []
    elif len(doc.parts) > 1 and (m := _CHAPTER.search(question)):
        parts = _chapter(doc, m[1], m[2])
    chosen, out, size = parts or doc.parts, [], 0
    for label, text in chosen:
        piece = (f"[{label}]\n" if label else "") + clean(text)
        if size + len(piece) > MOST_CHARS:
            if not out:
                out.append(piece[:MOST_CHARS])
            return "\n\n".join(out), f"only the first {len(out)} of {len(chosen)} parts fit" if len(chosen) > 1 else \
                "only the beginning fits"
        out.append(piece)
        size += len(piece)
    return "\n\n".join(out), ""
