"""An Excel report of invoices, and a resume compared with a job: made-up files in a test folder, read on the laptop."""

import asyncio
import datetime as dt
import os
import time
import zipfile
from pathlib import Path

import pytest

from app.tools import career, office


def run(coro):
    return asyncio.run(coro)


@pytest.fixture
def folder(tmp_path, monkeypatch):
    inbox = tmp_path / "Downloads"
    inbox.mkdir()
    reports = tmp_path / "reports"
    reports.mkdir()
    monkeypatch.setattr(office, "reports_folder", lambda: reports)
    (inbox / "invoice-ACME.txt").write_text(
        "ACME Traders\nInvoice No: INV-2026/118\nDate: 24/12/2026\nSubtotal 1,000.00\nGST 180.00\n"
        "Grand Total: ₹ 1,180.00\n", encoding="utf-8")
    (inbox / "bill_power.txt").write_text("Electricity bill\nBill number 778812\nAmount due Rs. 2,450.50\n",
                                          encoding="utf-8")
    (inbox / "notes.txt").write_text("Meeting notes, nothing to pay here.", encoding="utf-8")
    (inbox / "receipt-old.txt").write_text("Receipt #99\nTotal 50\n", encoding="utf-8")
    old = time.time() - 3 * 86400
    os.utime(inbox / "receipt-old.txt", (old, old))
    (inbox / "password-list.txt").write_text("invoice total 999", encoding="utf-8")  # looks private: left out
    return inbox, reports


def test_details_from_an_invoice():
    assert office.details("Invoice No: INV-7\nDate 3 Dec 2026\nSubtotal 100\nGrand Total ₹ 118.00") == \
        ("INV-7", "3 Dec 2026", 118.0, "INR")
    assert office.details("Total: $ 20")[2:] == (20.0, "USD")
    assert office.details("nothing here") == ("", "", None, "")


def test_todays_invoices_into_an_excel_file(folder, monkeypatch):
    inbox, reports = folder
    from app.tools import files

    async def found(name, default=""):
        return inbox

    monkeypatch.setattr(files, "_folder_or_error", found)
    out = run(office.make_report())
    assert out["rows"] == 2 and out["total"] == 3630.5 and out["currencies"] == ["INR"]
    assert sorted(out["files"]) == ["bill_power.txt", "invoice-ACME.txt"]  # not the notes, the old one, the private one
    path = Path(out["saved_to"])
    assert path.parent == reports and path.suffix == ".xlsx"
    with zipfile.ZipFile(path) as z:
        sheet = z.read("xl/worksheets/sheet1.xml").decode("utf-8")
    assert "INV-2026/118" in sheet and "<v>1180.0</v>" in sheet and "<f>SUM(E2:E3)</f>" in sheet
    from app.tools import read_files  # Jarvis itself can read the report back
    assert "INV-2026/118" in " ".join(t for _, t in read_files.read(path).parts)

    out = run(office.make_report(period="this month", save_as="csv"))
    text = Path(out["saved_to"]).read_text(encoding="utf-8-sig")
    # The old receipt is 3 days old: in the first days of a month (or of a year) that is last month.
    old_in_month = os.stat(inbox / "receipt-old.txt").st_mtime >= office.since("this month")
    rows, total = (3, "3680.5") if old_in_month else (2, "3630.5")
    assert out["rows"] == rows and f"Total,,,,{total}" in text.replace("\r", "")

    out = run(office.make_report(kind="any"))
    assert out["rows"] == 3 and out["without_a_total"] == ["notes.txt"]
    assert "Which files" in run(office.make_report(period="last year"))["error"]


def test_nothing_found(folder, monkeypatch):
    inbox, _ = folder
    from app.tools import files

    async def found(name, default=""):
        return inbox

    monkeypatch.setattr(files, "_folder_or_error", found)
    assert "no invoices" in run(office.make_report(period="yesterday"))["error"]


def test_periods():
    now = dt.datetime(2026, 12, 24, 15, 0)  # a Thursday
    assert office.since("today", now) == dt.datetime(2026, 12, 24).timestamp()
    assert office.since("this week", now) == dt.datetime(2026, 12, 21).timestamp()
    assert office.since("this month", now) == dt.datetime(2026, 12, 1).timestamp()
    assert office.since("all", now) == 0 and office.until("yesterday", now) == dt.datetime(2026, 12, 24).timestamp()


JOB = ("We are hiring a Python developer with 2+ years of experience. You will build REST APIs with FastAPI, "
       "use PostgreSQL and Docker, deploy on AWS, and write unit tests. Knowledge of React is a plus. "
       "Good communication skills.")


def test_a_resume_against_a_job(tmp_path):
    resume = tmp_path / "Jai_Resume.txt"
    resume.write_text("Skills: Python, Django, FastAPI, MySQL, Git, machine learning, pandas. Built REST APIs. "
                      "Strong communication skills and teamwork.", encoding="utf-8")
    out = run(career.match_resume_to_job(JOB, str(resume)))
    assert out["resume"] == "Jai_Resume.txt"
    assert set(out["matched"]) == {"Python", "FastAPI", "REST APIs", "SQL", "Communication"}
    assert set(out["missing"]) == {"Docker", "AWS", "Testing", "React"}
    assert out["match_percent"] == 56 and out["job_asks_years"] == 2
    assert "Machine learning" in out["resume_skills_not_asked"]


def test_resume_problems(tmp_path, monkeypatch):
    assert "description" in run(career.match_resume_to_job("Python developer"))["error"]
    monkeypatch.setattr(career, "find_resume", lambda named="": None)
    assert "couldn't find your resume" in run(career.match_resume_to_job(JOB))["error"]


def test_the_newest_resume_is_found(tmp_path, monkeypatch):
    from app.tools import _shell

    docs = tmp_path / "Documents"
    (docs / "jobs").mkdir(parents=True)
    (docs / "old CV.pdf").write_bytes(b"%PDF-1.4")
    (docs / "jobs" / "resume_2026.docx").write_bytes(b"PK")
    (docs / "notes.txt").write_text("x", encoding="utf-8")
    old = time.time() - 86400
    os.utime(docs / "old CV.pdf", (old, old))
    monkeypatch.setattr(_shell, "known_folder", lambda name: docs if name == "documents" else None)
    assert career.find_resume().name == "resume_2026.docx"


def test_skill_words_dont_misfire():
    assert career.skills_in("JavaScript and Java") == ["Java", "JavaScript"]
    assert "Go" not in career.skills_in("you will go to the office") and "C" not in career.skills_in("a b c d")
    assert career.skills_in("therapist with patience") == []


def test_said_at_once_without_a_second_ai_call():
    from app.agents.base import ToolCall
    from app.agents.instant import instant_reply

    def said(tool, result, language="en-IN"):
        return instant_reply([(ToolCall("1", tool, {}), result)], language)

    assert said("make_report", {"file": "invoices-1.xlsx", "rows": 2, "total": 3630.5}) == \
        "Done: 2 files in invoices-1.xlsx, 3,630.50 in all."
    assert said("make_report", {"error": "no invoices"}) is None
    assert said("ai_usage_today", {"said": "Gemini 3 requests."}) == "Gemini 3 requests."
    assert said("memory_choice", {"memory_on": False, "keep_days": 0}).startswith("My memory is off")
    assert said("export_memory", {"saved_to": "x", "facts": 1, "contacts": 2}) == \
        "Saved 1 fact and 2 contacts to a file on the laptop."
    assert said("make_report", {"file": "a.xlsx", "rows": 1, "total": 5}, "te-IN") is None  # Telugu: the AI words it


SALES = [["Date", "Customer", "Amount"], ["2026-01-05", "Ravi", "1,200"], ["14/01/2026", "Sita", "800"],
         ["3 Feb 2026", "Ravi", "₹ 500"], ["2026-02-20", "Kiran", "2,000.50"], ["2026-03-01", "Sita", "n/a"]]


def test_totals_by_month_and_by_customer(tmp_path):
    sheet = tmp_path / "sales.xlsx"
    office.write_xlsx(sheet, SALES)  # Jarvis's own Excel writer, read back by its reader
    rows = office.read_table(sheet)
    assert rows[1] == ["2026-01-05", "Ravi", "1,200"]
    by_month = office.summarize(rows, group_by="month")
    assert by_month["column"] == "Amount" and by_month["total"] == 4500.5
    assert [(g["name"], g["total"]) for g in by_month["groups"]] == [("Jan 2026", 2000.0), ("Feb 2026", 2500.5)]
    assert by_month["rows_without_a_number"] == 1  # "n/a" is left out and said
    by_customer = office.summarize(rows, "amount", "customer")
    assert [g["name"] for g in by_customer["groups"]] == ["Kiran", "Ravi", "Sita"]  # the biggest first
    assert "There's no column like 'price'" in office.summarize(rows, "price")["error"]


def test_a_csv_and_saving_the_totals(tmp_path, monkeypatch):
    sheet = tmp_path / "sales.csv"
    sheet.write_text("\n".join(",".join(f'"{c}"' for c in r) for r in SALES), encoding="utf-8")
    monkeypatch.setattr(office, "reports_folder", lambda: tmp_path)
    out = run(office.summarize_sheet(str(sheet), group_by="customer", save=True))
    assert out["file"] == "sales.csv" and out["total"] == 4500.5 and out["saved_to"].endswith(".xlsx")
    assert office.month_of("46000") == "Dec 2025"  # Excel's own day numbers
    assert "Which sheet" in run(office.summarize_sheet("no such sheet anywhere 123"))["error"]


def test_word_files(tmp_path, monkeypatch):
    from app.tools import documents, read_files

    monkeypatch.setattr(documents, "known_folder", lambda name: tmp_path)
    out = run(documents.save_document("Cover letter for the Python developer role\nDear hiring team,\nI am applying.",
                                      format="docx"))
    assert out["saved"] == "Cover letter for the Python developer.docx"
    text = " ".join(t for _, t in read_files.read(tmp_path / out["saved"]).parts)
    assert "Dear hiring team" in text and "I am applying" in text
    assert "Word file" in run(documents.save_document("x", format="rtf"))["error"]


def test_jobs_ranked_with_duplicates_merged_and_applied_marked():
    jobs = [{"title": "Python Developer", "company": "Acme Pvt Ltd", "description": "Python, FastAPI, Docker, AWS"},
            {"title": "python developer", "company": "ACME", "description": "same job, posted again"},
            {"title": "Java Developer", "company": "Beta", "description": "Java, Spring, SQL"},
            {"title": "Data Analyst", "company": "Gamma", "description": "Python, SQL, Excel, Power BI"},
            {"title": ""}, "not a job"]
    resume = "Python, SQL, pandas, FastAPI, Git, Excel"
    out = career.rank(jobs, resume, applied=["Java Developer at Beta (naukri)"])
    assert out["duplicates_merged"] == 1
    titles = [j["title"] for j in out["jobs"]]
    assert titles == ["Data Analyst", "Python Developer", "Java Developer"]  # the best match first, applied last
    assert out["jobs"][1]["listed_times"] == 2 and out["jobs"][2]["already_applied"] is True
    assert "Docker" in out["jobs"][1]["missing"]


def test_jobs_without_a_resume(monkeypatch):
    monkeypatch.setattr(career, "find_resume", lambda named="": None)
    out = run(career.rank_jobs([{"title": "Tester", "company": "X"}]))
    assert out["jobs"][0]["match_percent"] is None and "No resume found" in out["note"]
