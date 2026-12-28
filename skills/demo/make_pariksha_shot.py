#!/usr/bin/env python3
"""The pariksha-pr-review listing screenshot, from a real run on a small demo repo (Nithin).

    python skills/demo/make_pariksha_shot.py

Makes a throwaway git repo with a risky change (a refund handler with a shell call and a hard-coded
key), runs `pariksha.py collect`, adds the findings an agent would write for it, runs `render`, and
draws both side by side with Edge or Chrome in headless mode. Makes
skills/screenshots/pariksha-pr-review.png.
"""

from __future__ import annotations

import html
import json
import os
import re
import shutil
import subprocess
import sys
import tempfile
from pathlib import Path

HERE = Path(__file__).resolve().parent
SCRIPT = HERE.parent / "pariksha-pr-review" / "scripts" / "pariksha.py"
OUT = HERE.parent / "screenshots" / "pariksha-pr-review.png"
BROWSERS = [r"C:\Program Files (x86)\Microsoft\Edge\Application\msedge.exe",
            r"C:\Program Files\Microsoft\Edge\Application\msedge.exe",
            r"C:\Program Files\Google\Chrome\Application\chrome.exe", "msedge", "chrome", "chromium", "google-chrome"]
BEFORE = "def refund(order_id, amount):\n    return issue_refund(order_id, amount)\n"
AFTER = '''import subprocess

API_KEY = "rk_live_7f3a9c2e1b8d4f6a"


def refund(order_id, amount):
    subprocess.run(f"refund-tool {order_id} {amount}", shell=True)
    return issue_refund(order_id, amount)
'''
FINDINGS = {
    "summary": "Refunds now go through an external refund-tool command, with the payment key in the code.",
    "verdict": "Fix first: the shell call lets anyone who controls order_id run commands, and the key must be revoked.",
    "findings": [
        {"file": "payments/refund.py", "line": 7, "severity": "high", "agent": "security",
         "title": "Shell injection through order_id",
         "explanation": "order_id goes into a shell command line, so `1; rm -rf ~` runs as a command.",
         "suggestion": "subprocess.run([\"refund-tool\", str(order_id), str(amount)], check=True)"},
        {"file": "payments/refund.py", "line": 3, "severity": "high", "agent": "security",
         "title": "Live payment key committed to the repo",
         "explanation": "Anyone with read access can issue refunds. Revoke it now; moving it isn't enough.",
         "suggestion": "Read it from an environment variable and rotate the key."},
        {"file": "payments/refund.py", "line": 6, "severity": "medium", "agent": "bugs",
         "title": "Negative or zero amount is not rejected",
         "explanation": "A negative refund would charge the customer instead.",
         "suggestion": "if amount <= 0: raise ValueError(\"amount must be positive\")"},
    ],
}


def git(cwd: Path, *args: str) -> None:
    subprocess.run(["git", *args], cwd=cwd, check=True, capture_output=True)


def run(cwd: Path, *args: str) -> str:
    out = subprocess.run([sys.executable, str(SCRIPT), *args], cwd=cwd, capture_output=True, text=True,
                         encoding="utf-8", env={**os.environ, "PYTHONIOENCODING": "utf-8"}, timeout=60)
    return out.stdout


def md_to_html(md: str) -> str:
    """Just enough markdown for the Pariksha report."""
    out, table = [], []
    for line in md.splitlines():
        if line.startswith("|"):
            cells = [c.strip() for c in line.strip("|").split("|")]
            if not set("".join(cells)) <= set("-"):
                table.append(cells)
            continue
        if table:
            head, *rows = table
            out.append("<table><tr>" + "".join(f"<th>{c}</th>" for c in head) + "</tr>"
                       + "".join("<tr>" + "".join(f"<td>{c}</td>" for c in r) + "</tr>" for r in rows) + "</table>")
            table = []
        m = re.match(r"<details><summary>(.+)</summary>", line)
        if m:
            out.append(f"<h3>{html.escape(m.group(1))}</h3>")
            continue
        if line.startswith(("</details", "<sub")) or not line.strip():
            continue
        text = html.escape(line)
        text = re.sub(r"\*\*(.+?)\*\*", r"<b>\1</b>", text)
        text = re.sub(r"`(.+?)`", r"<code>\1</code>", text)
        if line.startswith("## "):
            out.append(f"<h2>{text[3:]}</h2>")
        elif line.startswith("### "):
            out.append(f"<h3>{text[4:]}</h3>")
        elif line.startswith("- "):
            out.append(f"<li>{text[2:]}</li>")
        else:
            out.append(f"<p>{text}</p>")
    return "\n".join(out)


def page(terminal: str, report: str) -> str:
    return f"""<!DOCTYPE html><html><head><meta charset="utf-8"><style>
body {{ margin: 0; display: flex; min-height: 100vh; background: #0f1117;
        font-family: 'Segoe UI', 'DejaVu Sans', sans-serif; }}
.term {{ width: 46%; background: #181a21; color: #dcdfe4; padding: 22px 24px; box-sizing: border-box;
         font: 14px/1.55 Consolas, 'DejaVu Sans Mono', monospace; white-space: pre-wrap; }}
.cmd {{ color: #6ec88c; }}
.report {{ width: 54%; background: #ffffff; color: #1f2328; padding: 20px 30px; box-sizing: border-box;
           font-size: 15px; }}
h2 {{ margin: 4px 0 12px; font-size: 22px; }} h3 {{ margin: 14px 0 6px; font-size: 17px; }}
p {{ margin: 4px 0; line-height: 1.45; }} li {{ margin: 4px 0 4px 18px; }}
code {{ background: #eff1f3; padding: 1px 5px; border-radius: 4px; font-size: 13px; }}
table {{ border-collapse: collapse; margin: 10px 0; }} th, td {{ border: 1px solid #d0d7de; padding: 5px 14px; }}
th {{ background: #f6f8fa; }}
</style></head><body><div class="term">{terminal}</div><div class="report">{report}</div></body></html>"""


def find_browser() -> str | None:
    for name in BROWSERS:
        if Path(name).is_file():
            return name
        if shutil.which(name):
            return shutil.which(name)
    return None


def main() -> int:
    browser = find_browser()
    if browser is None:
        print("Edge or Chrome is needed to draw the screenshot.")
        return 1
    with tempfile.TemporaryDirectory() as tmp:
        repo = Path(tmp) / "shop"
        (repo / "payments").mkdir(parents=True)
        git(repo, "init", "-q", "-b", "main")
        git(repo, "config", "user.email", "demo@example.test")
        git(repo, "config", "user.name", "demo")
        (repo / "payments" / "refund.py").write_text(BEFORE, encoding="utf-8")
        git(repo, "add", ".")
        git(repo, "commit", "-q", "-m", "refunds")
        git(repo, "checkout", "-q", "-b", "refund-tool")
        (repo / "payments" / "refund.py").write_text(AFTER, encoding="utf-8")
        git(repo, "commit", "-q", "-am", "use refund-tool")
        collected = run(repo, "collect", "--base", "main")
        (repo / "findings.json").write_text(json.dumps(FINDINGS), encoding="utf-8")
        verified = run(repo, "verify", "findings.json")
        report = run(repo, "render", "findings.json")
        terminal = (f"<span class='cmd'>$ python pariksha.py collect --base main</span>\n{html.escape(collected)}\n"
                    f"<span class='cmd'>$ python pariksha.py verify findings.json</span>\n{html.escape(verified)}\n"
                    f"<span class='cmd'>$ python pariksha.py render findings.json</span>\n(report on the right)")
        sheet = Path(tmp) / "shot.html"
        sheet.write_text(page(terminal, md_to_html(report)), encoding="utf-8")
        extra = ["--no-sandbox"] if os.name != "nt" and hasattr(os, "geteuid") and os.geteuid() == 0 else []
        OUT.parent.mkdir(exist_ok=True)
        subprocess.run([browser, "--headless=new", "--disable-gpu", "--hide-scrollbars", *extra,
                        f"--user-data-dir={tmp}/profile", f"--screenshot={OUT}", "--window-size=1400,560",
                        sheet.as_uri()], check=True, timeout=60, stdout=subprocess.DEVNULL, stderr=subprocess.DEVNULL)
    print("made", OUT)
    return 0


if __name__ == "__main__":
    sys.exit(main())
