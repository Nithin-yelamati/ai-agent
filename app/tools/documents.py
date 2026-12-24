"""Save text as a document (Jai Surya): "save it as a PDF", "make a PDF of the letter", "save it as a Word file".

With no text given it saves the last answer from ChatGPT or another AI site (app/tools/ai_sites.py).
PDFs are printed by Chrome or Edge in the background (Playwright, already used for web forms), so
Telugu, Hindi and emoji come out right with no extra packages. Files go to Documents unless another
folder is named, and never overwrite an existing file.
"""

from __future__ import annotations

import asyncio
import html
import re
from pathlib import Path

from app.agents.base import Tool, params
from app.tools import ai_sites, files
from app.tools._shell import home, known_folder

FORMATS = ("pdf", "docx", "txt")
NAME_WORDS = 6
PAGE = """<!doctype html><html><head><meta charset="utf-8"><style>
body {{ font-family: "Segoe UI", "Nirmala UI", "Segoe UI Emoji", sans-serif; font-size: 12pt; line-height: 1.5;
       color: #000; }}
pre {{ white-space: pre-wrap; word-wrap: break-word; font-family: inherit; margin: 0; }}
</style></head><body><pre>{text}</pre></body></html>"""


def name_from(text: str) -> str:
    """'Subject: Leave request for Friday...' -> 'Leave request for Friday'."""
    for line in text.splitlines():
        line = re.sub(r"^(?:subject|title|re)\s*:\s*", "", line.strip(), flags=re.I)
        words = files.BAD_NAME.sub(" ", re.sub(r"[*#_`]+", " ", line)).split()
        if words:
            return " ".join(words[:NAME_WORDS]).rstrip(".,:;!") or "Jarvis document"
    return "Jarvis document"


def write_docx(text: str, dest: Path) -> None:
    """A plain Word file without any extra library: the first line as its heading, each line a paragraph."""
    import zipfile
    from xml.sax.saxutils import escape

    def para(line: str, heading: bool = False) -> str:
        style = '<w:pPr><w:pStyle w:val="Heading1"/></w:pPr>' if heading else ""
        bold = "<w:rPr><w:b/><w:sz w:val=\"32\"/></w:rPr>" if heading else ""
        return f'<w:p>{style}<w:r>{bold}<w:t xml:space="preserve">{escape(line)}</w:t></w:r></w:p>'

    lines = text.splitlines() or [""]
    first = re.sub(r"^#+\s*", "", lines[0])
    body = para(first, heading=len(lines) > 1 and len(first) <= 120) + "".join(
        para(re.sub(r"^#+\s*", "", line)) for line in lines[1:])
    files_in = {
        "[Content_Types].xml": '<?xml version="1.0" encoding="UTF-8"?><Types xmlns="http://schemas.openxmlformats.org/package/2006/content-types"><Default Extension="rels" ContentType="application/vnd.openxmlformats-package.relationships+xml"/><Default Extension="xml" ContentType="application/xml"/><Override PartName="/word/document.xml" ContentType="application/vnd.openxmlformats-officedocument.wordprocessingml.document.main+xml"/></Types>',  # noqa: E501
        "_rels/.rels": '<?xml version="1.0" encoding="UTF-8"?><Relationships xmlns="http://schemas.openxmlformats.org/package/2006/relationships"><Relationship Id="rId1" Type="http://schemas.openxmlformats.org/officeDocument/2006/relationships/officeDocument" Target="word/document.xml"/></Relationships>',  # noqa: E501
        "word/document.xml": '<?xml version="1.0" encoding="UTF-8"?><w:document xmlns:w="http://schemas.openxmlformats.org/wordprocessingml/2006/main"><w:body>' + body + '<w:sectPr><w:pgMar w:top="1134" w:right="1134" w:bottom="1134" w:left="1134"/></w:sectPr></w:body></w:document>',  # noqa: E501
    }
    with zipfile.ZipFile(dest, "w", zipfile.ZIP_DEFLATED) as z:
        for name, data in files_in.items():
            z.writestr(name, data)


def _render_pdf(text: str, dest: Path) -> None:
    from playwright.sync_api import sync_playwright

    with sync_playwright() as pw:
        last_error: Exception | None = None
        for channel in ("chrome", "msedge", None):  # installed Chrome, then Edge, then Playwright's own
            try:
                browser = pw.chromium.launch(channel=channel, headless=True)
                break
            except Exception as exc:
                last_error = exc
        else:
            raise RuntimeError(f"Couldn't start a browser to make the PDF (install Chrome): {last_error}")
        try:
            page = browser.new_page()
            page.set_content(PAGE.format(text=html.escape(text)))
            page.pdf(path=str(dest), format="A4",
                     margin={"top": "2cm", "bottom": "2cm", "left": "2cm", "right": "2cm"})
        finally:
            browser.close()


async def save_document(text: str = "", name: str = "", format: str = "pdf", folder: str = "documents") -> dict:
    text = (text or "").strip() or ai_sites._last["answer"]
    if not text:
        return {"error": "What should I save? Ask an AI first, or tell me the text."}
    kind = (format or "pdf").strip().lower().lstrip(".")
    if kind not in FORMATS:
        return {"error": f"I can save a PDF, a Word file or a text file, not {format!r}."}
    target = known_folder(folder or "documents") or Path(folder).expanduser()
    if not target.is_dir():
        if (folder or "documents").lower() != "documents":
            return {"error": f"There's no folder called {folder}."}
        target = home() / "Documents"
        target.mkdir(parents=True, exist_ok=True)
    base = files.BAD_NAME.sub(" ", name or "").strip().rstrip(". ") or name_from(text)
    base = re.sub(rf"\.{kind}$", "", base, flags=re.I)
    dest = files.free_name(target, f"{base}.{kind}")
    try:
        if kind == "pdf":
            await asyncio.to_thread(_render_pdf, text, dest)
        elif kind == "docx":
            await asyncio.to_thread(write_docx, text, dest)
        else:
            await asyncio.to_thread(dest.write_text, text, "utf-8")
    except ImportError:
        return {"error": "Making PDFs needs Playwright: pip install -r requirements-desktop.txt"}
    except (RuntimeError, OSError) as exc:
        dest.unlink(missing_ok=True)
        return {"error": f"I couldn't save it: {str(exc)[:150]}"}
    files._recent["last"] = dest  # "open it", "move it to the desktop" next
    return {"saved": dest.name, "folder": target.name, "path": str(dest)}


def get_tools() -> list[Tool]:
    return [
        Tool("save_document",
             "Save text as a PDF, a Word file (docx) or .txt, in Documents unless another folder is named: 'save it as "
             "a PDF', 'make a Word file of the letter', a cover letter, a report or an email draft written for the "
             "owner. Leave text empty to save the last ChatGPT / AI answer.",
             params([], text={"type": "string", "description": "empty = the last AI answer"},
                    name={"type": "string", "description": "file name without extension; empty = from the text"},
                    format={"type": "string", "enum": list(FORMATS)},
                    folder={"type": "string", "description": "default 'documents'"}),
             save_document, timeout=60),
    ]
