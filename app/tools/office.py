"""Office work from the files on the laptop: a report of today's invoices as an Excel file (Jai Surya).

    "collect today's invoices and make an Excel report"       -> make_report(period="today", kind="invoices")
    "make a report of the bills in my Documents this month"   -> make_report("documents", "this month")
    "a spreadsheet of every PDF in this folder"              -> make_report(folder, "all", kind="any")

The files are read on the laptop (app/tools/read_files.py: PDF, Word, PowerPoint, Excel, text): nothing is sent to
any AI for this. From each one it takes the invoice number, the date and the total it says, when it says them, and
writes one row per file to a new .xlsx file (Excel opens it; a .csv on request) in Documents\\Jarvis reports, with the
totals added up at the bottom. It never changes or moves the files it reads, and files that look private (passwords,
ID cards, bank papers: read_files.private) are left out. Writing the email to the manager is write_email's, and
sending it asks first, as always.
"""

from __future__ import annotations

import asyncio
import csv
import datetime as dt
import re
import time
import zipfile
from dataclasses import dataclass
from pathlib import Path
from xml.sax.saxutils import escape

from app.agents.base import Tool, params

READABLE = frozenset(".pdf .docx .xlsx .pptx .txt .csv .md .html .htm".split())
MAX_FILES = 200
READ_SECONDS = 60.0
PERIODS = ("today", "yesterday", "this week", "this month", "all")

_INVOICE_WORDS = re.compile(r"invoice|bill|receipt|ఇన్వాయిస్|బిల్|रसीद|बिल|इनवॉइस", re.I)
_NUMBER = re.compile(r"(?:invoice|bill|receipt|order)\s*(?:no\.?|number|num|#|id)\s*[:#.\-]?\s*"
                     r"([A-Z0-9][A-Z0-9/\-]{2,24})", re.I)
_TOTAL = re.compile(r"(?:grand\s+total|total\s+amount|amount\s+(?:due|payable|paid)|net\s+(?:amount|payable)|"
                    r"balance\s+due|\btotal\b)\s*(?:\(?(?:inr|rs\.?|usd)\)?)?\s*[:\-=]?\s*(₹|rs\.?|inr|\$|usd)?\s*"
                    r"([0-9][0-9,]*(?:\.[0-9]{1,2})?)", re.I)
_DATE = re.compile(r"\b(\d{1,2}[/\-.]\d{1,2}[/\-.]\d{2,4}|\d{4}-\d{2}-\d{2}|"
                   r"\d{1,2}\s+(?:jan|feb|mar|apr|may|jun|jul|aug|sep|sept|oct|nov|dec)[a-z]*\.?,?\s+\d{4})\b", re.I)


@dataclass
class Row:
    file: str
    changed: str
    number: str = ""
    date: str = ""
    total: float | None = None
    currency: str = ""
    note: str = ""


def since(period: str, now: dt.datetime | None = None) -> float:
    """The time (epoch seconds) files must be changed after: 'today' -> midnight today; 'all' -> 0."""
    now = now or dt.datetime.now()
    midnight = now.replace(hour=0, minute=0, second=0, microsecond=0)
    start = {"today": midnight, "yesterday": midnight - dt.timedelta(days=1),
             "this week": midnight - dt.timedelta(days=now.weekday()),
             "this month": midnight.replace(day=1)}.get(period)
    return start.timestamp() if start else 0.0


def until(period: str, now: dt.datetime | None = None) -> float:
    now = now or dt.datetime.now()
    if period == "yesterday":
        return now.replace(hour=0, minute=0, second=0, microsecond=0).timestamp()
    return float("inf")


def details(text: str) -> tuple[str, str, float | None, str]:
    """(invoice number, date, total, currency) said in an invoice's text; '' / None where it doesn't say."""
    number = m.group(1) if (m := _NUMBER.search(text)) else ""
    date = m.group(1) if (m := _DATE.search(text)) else ""
    totals = list(_TOTAL.finditer(text))
    grand = [t for t in totals if re.match(r"grand|amount|net|balance", t.group(0), re.I)]
    best = (grand or totals or [None])[-1]
    if best is None:
        return number, date, None, ""
    try:
        amount = float(best.group(2).replace(",", ""))
    except ValueError:
        return number, date, None, ""
    sign = (best.group(1) or "").lower().rstrip(".")
    currency = {"₹": "INR", "rs": "INR", "inr": "INR", "$": "USD", "usd": "USD"}.get(sign, "")
    if not currency and re.search(r"₹|\brs\.?\s|\binr\b", text, re.I):
        currency = "INR"
    return number, date, amount, currency


def collect(folder: Path, period: str = "today", kind: str = "invoices", now: dt.datetime | None = None) -> list[Row]:
    from app.tools import read_files

    start, end = since(period, now), until(period, now)
    found = []
    for path in folder.iterdir():
        try:
            st = path.stat()
        except OSError:
            continue
        if path.is_file() and path.suffix.lower() in READABLE and start <= st.st_mtime < end:
            found.append((st.st_mtime, path))
    rows: list[Row] = []
    deadline = time.monotonic() + READ_SECONDS
    for changed, path in sorted(found)[:MAX_FILES]:
        if read_files.private(path):
            continue
        row = Row(path.name, dt.datetime.fromtimestamp(changed).strftime("%Y-%m-%d %H:%M"))
        if time.monotonic() > deadline:
            row.note = "not read: it was taking too long"
            rows.append(row)
            continue
        doc = read_files.read(path)
        text = read_files.clean("\n".join(t for _, t in doc.parts))
        if kind == "invoices" and not (_INVOICE_WORDS.search(path.name) or _INVOICE_WORDS.search(text[:3000])):
            continue
        if doc.problem:
            row.note = doc.problem
        else:
            row.number, row.date, row.total, row.currency = details(text)
            if row.total is None:
                row.note = "no total found"
        rows.append(row)
    return rows


HEADER = ["File", "Changed", "Invoice number", "Date on it", "Total", "Currency", "Note"]


def _cell(ref: str, value) -> str:
    if isinstance(value, int | float) and not isinstance(value, bool):
        return f'<c r="{ref}"><v>{value}</v></c>'
    return f'<c r="{ref}" t="inlineStr"><is><t xml:space="preserve">{escape(str(value))}</t></is></c>'


def write_xlsx(path: Path, rows: list[list]) -> None:
    """A plain Excel file (one sheet, no styles) without any extra library; the last row may hold a SUM."""
    cols = "ABCDEFGHIJ"
    sheet = []
    for r, values in enumerate(rows, 1):
        cells = []
        for c, value in enumerate(values):
            ref = f"{cols[c]}{r}"
            if isinstance(value, str) and value.startswith("="):
                cells.append(f'<c r="{ref}"><f>{escape(value[1:])}</f></c>')
            elif value not in (None, ""):
                cells.append(_cell(ref, value))
        sheet.append(f'<row r="{r}">{"".join(cells)}</row>')
    files = {
        "[Content_Types].xml": '<?xml version="1.0" encoding="UTF-8"?><Types xmlns="http://schemas.openxmlformats.org/package/2006/content-types"><Default Extension="rels" ContentType="application/vnd.openxmlformats-package.relationships+xml"/><Default Extension="xml" ContentType="application/xml"/><Override PartName="/xl/workbook.xml" ContentType="application/vnd.openxmlformats-officedocument.spreadsheetml.sheet.main+xml"/><Override PartName="/xl/worksheets/sheet1.xml" ContentType="application/vnd.openxmlformats-officedocument.spreadsheetml.worksheet+xml"/></Types>',  # noqa: E501
        "_rels/.rels": '<?xml version="1.0" encoding="UTF-8"?><Relationships xmlns="http://schemas.openxmlformats.org/package/2006/relationships"><Relationship Id="rId1" Type="http://schemas.openxmlformats.org/officeDocument/2006/relationships/officeDocument" Target="xl/workbook.xml"/></Relationships>',  # noqa: E501
        "xl/workbook.xml": '<?xml version="1.0" encoding="UTF-8"?><workbook xmlns="http://schemas.openxmlformats.org/spreadsheetml/2006/main" xmlns:r="http://schemas.openxmlformats.org/officeDocument/2006/relationships"><sheets><sheet name="Report" sheetId="1" r:id="rId1"/></sheets></workbook>',  # noqa: E501
        "xl/_rels/workbook.xml.rels": '<?xml version="1.0" encoding="UTF-8"?><Relationships xmlns="http://schemas.openxmlformats.org/package/2006/relationships"><Relationship Id="rId1" Type="http://schemas.openxmlformats.org/officeDocument/2006/relationships/worksheet" Target="worksheets/sheet1.xml"/></Relationships>',  # noqa: E501
        "xl/worksheets/sheet1.xml": '<?xml version="1.0" encoding="UTF-8"?><worksheet xmlns="http://schemas.openxmlformats.org/spreadsheetml/2006/main"><sheetData>' + "".join(sheet) + "</sheetData></worksheet>",  # noqa: E501
    }
    tmp = path.with_suffix(".tmp")
    with zipfile.ZipFile(tmp, "w", zipfile.ZIP_DEFLATED) as z:
        for name, body in files.items():
            z.writestr(name, body)
    tmp.replace(path)


def reports_folder() -> Path:
    from app.tools._shell import data_dir, known_folder

    docs = known_folder("documents")
    folder = docs / "Jarvis reports" if docs is not None else data_dir() / "reports"
    folder.mkdir(parents=True, exist_ok=True)
    return folder


def save(rows: list[Row], save_as: str = "xlsx", name: str = "report") -> tuple[Path, float]:
    table = [[r.file, r.changed, r.number, r.date, r.total if r.total is not None else "", r.currency, r.note]
             for r in rows]
    total = round(sum(r.total for r in rows if r.total is not None), 2)
    stamp = dt.datetime.now().strftime("%Y-%m-%d-%H%M%S")
    path = reports_folder() / f"{name}-{stamp}.{'csv' if save_as == 'csv' else 'xlsx'}"
    if save_as == "csv":
        with open(path, "w", newline="", encoding="utf-8-sig") as f:  # the BOM: Excel shows Telugu and ₹ right
            w = csv.writer(f)
            w.writerow(HEADER)
            w.writerows(table)
            w.writerow(["Total", "", "", "", total, "", ""])
    else:
        last = len(table) + 1
        write_xlsx(path, [HEADER, *table, ["Total", "", "", "", f"=SUM(E2:E{last})" if table else 0, "", ""]])
    return path, total


async def make_report(folder: str = "downloads", period: str = "today", kind: str = "invoices",
                      save_as: str = "xlsx") -> dict:
    from app.tools import files

    period = (period or "today").strip().lower()
    if period not in PERIODS:
        return {"error": f"Which files? Say {', '.join(PERIODS[:-1])} or all."}
    kind = "any" if (kind or "").strip().lower() in ("any", "all", "every file", "files") else "invoices"
    where = await files._folder_or_error(folder, "downloads")
    if isinstance(where, dict):
        return where
    rows = await asyncio.to_thread(collect, where, period, kind)
    if not rows:
        what = "invoices or bills" if kind == "invoices" else "files I can read"
        return {"error": f"There are no {what} in {where.name} from {period}.", "folder": str(where)}
    path, total = await asyncio.to_thread(save, rows, "csv" if save_as == "csv" else "xlsx",
                                          "invoices" if kind == "invoices" else "report")
    unread = [r.file for r in rows if r.total is None]
    out = {"saved_to": str(path), "file": path.name, "rows": len(rows), "total": total,
           "currencies": sorted({r.currency for r in rows if r.currency}),
           "files": [r.file for r in rows][:10]}
    if unread:
        out["without_a_total"] = unread[:10]
    return out


def get_tools() -> list[Tool]:
    return [
        Tool("make_report",
             "Make an Excel report from the invoices, bills or other files in a folder: one row per file with the "
             "invoice number, date and total it says, and the totals added up ('collect today's invoices into an "
             "Excel report', 'a spreadsheet of this month's bills in Documents'). Read on the laptop only; the files "
             "aren't changed. Then write_email can draft the email with it (sending asks first).",
             params(folder={"type": "string", "description": "a folder name or path; default Downloads"},
                    period={"type": "string", "enum": list(PERIODS),
                            "description": "which files, by when they changed"},
                    kind={"type": "string", "enum": ["invoices", "any"],
                          "description": "invoices: only invoices / bills / receipts (default); any: every file"},
                    save_as={"type": "string", "enum": ["xlsx", "csv"]}),
             make_report, timeout=90),
    ]
