# ruff: noqa: E501  (tables of words)
"""The text inside a file, read on this laptop: PDF, Word, PowerPoint, Excel, text and code (Jai Surya).

    read(Path("notes.pdf"))  ->  Document(name="notes.pdf", parts=[("page 1", "..."), ("page 2", "...")])

Nothing is sent anywhere from here. app/agents/deep.py asks the AI about a file, only when the owner asked about it.
private() says which files are never read for that (passwords, ID cards, bank papers); clean() takes secrets out.
"""

from __future__ import annotations

import re
import zipfile
from dataclasses import dataclass, field
from pathlib import Path
from xml.etree import ElementTree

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
