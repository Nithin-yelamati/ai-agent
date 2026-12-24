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
        *_sheet_tools(),
    ]


# ---- totals from a sheet ("total sales by month in this sheet") ------------------------------------------------

_COL = re.compile(r"([A-Z]+)(\d+)")
_MONTHS = ("Jan", "Feb", "Mar", "Apr", "May", "Jun", "Jul", "Aug", "Sep", "Oct", "Nov", "Dec")


def _col_index(letters: str) -> int:
    n = 0
    for ch in letters:
        n = n * 26 + ord(ch) - 64
    return n - 1


def read_table(path: Path) -> list[list[str]]:
    """The first sheet of an .xlsx, or a .csv, as rows of text (empty cells kept in their place)."""
    if path.suffix.lower() == ".csv":
        with open(path, newline="", encoding="utf-8-sig", errors="replace") as f:
            return [row for row in csv.reader(f) if any(c.strip() for c in row)]
    from xml.etree import ElementTree

    def tag(e) -> str:
        return e.tag.rsplit("}", 1)[-1]

    with zipfile.ZipFile(path) as z:
        shared = []
        if "xl/sharedStrings.xml" in z.namelist():
            shared = ["".join(t.text or "" for t in si.iter() if tag(t) == "t")
                      for si in ElementTree.fromstring(z.read("xl/sharedStrings.xml")) if tag(si) == "si"]
        sheets = sorted(n for n in z.namelist() if re.fullmatch(r"xl/worksheets/sheet\d+\.xml", n))
        if not sheets:
            return []
        rows = []
        for row in (r for r in ElementTree.fromstring(z.read(sheets[0])).iter() if tag(r) == "row"):
            cells: dict[int, str] = {}
            for c in (c for c in row if tag(c) == "c"):
                value = "".join(e.text or "" for e in c.iter() if tag(e) in ("v", "t"))
                if c.get("t") == "s" and value.isdigit() and int(value) < len(shared):
                    value = shared[int(value)]
                ref = _COL.match(c.get("r") or "")
                cells[_col_index(ref.group(1)) if ref else len(cells)] = value
            if cells and any(v.strip() for v in cells.values()):
                rows.append([cells.get(i, "") for i in range(max(cells) + 1)])
            if len(rows) >= 20000:
                break
        return rows


def number(text: str) -> float | None:
    t = re.sub(r"[₹$,\s]|rs\.?|inr", "", (text or "").strip(), flags=re.I)
    try:
        return float(t) if t else None
    except ValueError:
        return None


def month_of(text: str) -> str | None:
    """'2026-03-14', '14/03/2026', '14 Mar 2026', or an Excel day number -> 'Mar 2026'."""
    t = (text or "").strip()
    if m := re.match(r"(\d{4})-(\d{1,2})-\d{1,2}", t):
        return f"{_MONTHS[int(m[2]) - 1]} {m[1]}" if 1 <= int(m[2]) <= 12 else None
    if m := re.match(r"\d{1,2}[/\-.](\d{1,2})[/\-.](\d{2,4})", t):
        year = m[2] if len(m[2]) == 4 else "20" + m[2]
        return f"{_MONTHS[int(m[1]) - 1]} {year}" if 1 <= int(m[1]) <= 12 else None
    if m := re.match(r"\d{1,2}\s+([A-Za-z]{3})[a-z]*\.?,?\s+(\d{4})", t):
        return f"{m[1].title()} {m[2]}" if m[1].title() in _MONTHS else None
    if re.fullmatch(r"\d{5}(?:\.\d+)?", t):  # Excel's day number
        day = dt.date(1899, 12, 30) + dt.timedelta(days=int(float(t)))
        return f"{_MONTHS[day.month - 1]} {day.year}"
    return None


def _column(header: list[str], said: str) -> int | None:
    want = (said or "").strip().lower()
    if not want:
        return None
    names = [h.strip().lower() for h in header]
    for i, name in enumerate(names):
        if name == want:
            return i
    return next((i for i, name in enumerate(names) if want in name or (name and name in want)), None)


def summarize(rows: list[list[str]], total: str = "", group_by: str = "") -> dict:
    if len(rows) < 2:
        return {"error": "That sheet has no rows under its headings."}
    header, data = rows[0], rows[1:]
    numeric = [i for i in range(len(header)) if sum(number(r[i]) is not None for r in data if i < len(r))
               >= 0.8 * len(data)]
    col = _column(header, total)
    if col is None:
        if total:
            return {"error": f"There's no column like {total!r}. The columns are: {', '.join(h for h in header if h)}."}
        if not numeric:
            return {"error": "No column in it is all numbers, so there's nothing to add up."}
        col = numeric[-1]  # usually the amount
    by_month = (group_by or "").strip().lower() in ("month", "months", "monthly", "by month")
    key = None
    if by_month:
        key = next((i for i in range(len(header)) if sum(month_of(r[i]) is not None for r in data if i < len(r))
                    >= 0.8 * len(data)), None)
        if key is None:
            return {"error": "I can't find a column of dates to group by month."}
    elif group_by:
        key = _column(header, group_by)
        if key is None:
            columns = ", ".join(h for h in header if h)
            return {"error": f"There's no column like {group_by!r}. The columns are: {columns}."}
    groups: dict[str, list[float]] = {}
    skipped = 0
    for r in data:
        value = number(r[col]) if col < len(r) else None
        if value is None:
            skipped += 1
            continue
        name = "all"
        if key is not None:
            cell = r[key] if key < len(r) else ""
            name = (month_of(cell) if by_month else cell.strip()) or "(empty)"
        groups.setdefault(name, []).append(value)
    if not groups:
        return {"error": f"There are no numbers in {header[col]!r}."}
    if by_month:
        def when(m: str) -> tuple[str, int]:
            month, _, year = m.partition(" ")
            return year, _MONTHS.index(month) if month in _MONTHS else 99

        order = sorted(groups, key=when)
    else:
        order = sorted(groups, key=lambda g: -sum(groups[g]))
    out = {"column": header[col], "total": round(sum(sum(v) for v in groups.values()), 2),
           "rows": sum(len(v) for v in groups.values())}
    if key is not None:
        out["by"] = "month" if by_month else header[key]
        out["groups"] = [{"name": g, "total": round(sum(groups[g]), 2), "rows": len(groups[g])} for g in order][:24]
    if skipped:
        out["rows_without_a_number"] = skipped
    return out


def find_sheet(named: str) -> Path | None:
    from app.tools import files
    from app.tools._shell import known_folder

    if named:
        path = Path(named).expanduser()
        if path.is_file():
            return path
    last = files._recent.get("last")
    if (not named or named.lower() in ("this", "this sheet", "it", "that")) and isinstance(last, Path) \
            and last.suffix.lower() in (".xlsx", ".csv"):
        return last
    words = [w for w in re.split(r"\W+", (named or "").lower()) if w and w not in ("the", "my", "sheet", "file")]
    found = []
    for where in ("documents", "downloads", "desktop"):
        folder = known_folder(where)
        if folder is None:
            continue
        for path in [*folder.glob("*"), *folder.glob("*/*")][:5000]:
            if path.suffix.lower() in (".xlsx", ".csv") and all(w in path.stem.lower() for w in words):
                try:
                    found.append((path.stat().st_mtime, path))
                except OSError:
                    continue
    return max(found)[1] if found else None


async def summarize_sheet(file: str = "", total: str = "", group_by: str = "", save: bool = False) -> dict:
    path = await asyncio.to_thread(find_sheet, file)
    if path is None:
        return {"error": "Which sheet? Name the Excel or CSV file (it should be in Documents, Downloads or Desktop)."}
    from app.tools import read_files

    if why := read_files.private(path):
        return {"error": why}
    try:
        rows = await asyncio.to_thread(read_table, path)
    except (OSError, zipfile.BadZipFile, ValueError) as exc:
        return {"error": f"I couldn't read {path.name}: {str(exc)[:100]}"}
    out = {"file": path.name, **summarize(rows, total, group_by)}
    if save and "groups" in out:
        table = [[out["by"].title(), f"Total {out['column']}", "Rows"],
                 *[[g["name"], g["total"], g["rows"]] for g in out["groups"]],
                 ["Total", f"=SUM(B2:B{len(out['groups']) + 1})", out["rows"]]]
        dest = reports_folder() / f"summary-{path.stem}-{dt.datetime.now():%Y-%m-%d-%H%M%S}.xlsx"
        await asyncio.to_thread(write_xlsx, dest, table)
        out["saved_to"] = str(dest)
    return out


def _sheet_tools() -> list[Tool]:
    return [
        Tool("summarize_sheet",
             "Add up a column of an Excel or CSV file, by month or by another column ('total sales by month in "
             "sales.xlsx', 'how much did each customer pay in this sheet', 'total of the amount column'). Read on the "
             "laptop. save=true also makes an Excel file of the totals.",
             params(file={"type": "string", "description": "the file's name or path; 'this' for the one just opened"},
                    total={"type": "string", "description": "the column to add up; default the amount-like one"},
                    group_by={"type": "string", "description": "'month', or a column name; empty = one total"},
                    save={"type": "boolean"}),
             summarize_sheet, timeout=60),
    ]
