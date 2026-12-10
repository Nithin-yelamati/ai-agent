"""Save text as a document (Jai Surya): "save it as a PDF", "make a PDF of the letter".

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

FORMATS = ("pdf", "txt")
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
        return {"error": f"I can save a PDF or a text file, not {format!r}."}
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
             "Save text as a PDF (or .txt) file, in Documents unless another folder is named: 'save it as a "
             "PDF', 'make a PDF of the letter'. Leave text empty to save the last ChatGPT / AI answer.",
             params([], text={"type": "string", "description": "empty = the last AI answer"},
                    name={"type": "string", "description": "file name without extension; empty = from the text"},
                    format={"type": "string", "enum": list(FORMATS)},
                    folder={"type": "string", "description": "default 'documents'"}),
             save_document, timeout=60),
    ]
