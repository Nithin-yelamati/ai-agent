#!/usr/bin/env python3
"""The telugu-reminder-call listing screenshot: the --dry-run plan, from a real run's output (Jai Surya).

    python skills/telugu-reminder-call/scripts/remind_call.py call --to +919876543210 \
        --text "అమ్మా, రాత్రి 9 గంటలకు మీ మందులు వేసుకోండి" --language te-IN --at 21:00 --date tomorrow --dry-run > plan.txt
    python skills/demo/make_reminder_shot.py plan.txt

Makes skills/screenshots/telugu-reminder-call-plan.png. Telugu needs proper shaping, which Pillow lacks on most
Windows installs, so the page is drawn by Edge or Chrome in headless mode (no window opens). The lines are the
run's own; only a "(Not ready yet: ...)" setup note is left out, since the listing shows a set-up machine.
"""

from __future__ import annotations

import html
import shutil
import subprocess
import sys
import tempfile
from pathlib import Path

HERE = Path(__file__).resolve().parent
OUT = HERE.parent / "screenshots" / "telugu-reminder-call-plan.png"
COMMAND = ('python remind_call.py call --to +919876543210 --text "అమ్మా, రాత్రి 9 గంటలకు మీ మందులు వేసుకోండి" '
           "--language te-IN --at 21:00 --date tomorrow --dry-run")
BROWSERS = [r"C:\Program Files (x86)\Microsoft\Edge\Application\msedge.exe",
            r"C:\Program Files\Microsoft\Edge\Application\msedge.exe",
            r"C:\Program Files\Google\Chrome\Application\chrome.exe", "msedge", "chrome", "chromium", "google-chrome"]


def plan_lines(raw: str) -> list[str]:
    """The plan as printed, without the setup note."""
    return [line for line in raw.splitlines() if line.strip() and not line.startswith("(Not ready yet")]


def page(lines: list[str]) -> str:
    rows = "".join(f"<div>{html.escape(line)}</div>" for line in lines)
    return f"""<!DOCTYPE html><html><head><meta charset="utf-8"><style>
body {{ margin: 0; background: #181a21; }}
.bar {{ height: 34px; background: #282b34; display: flex; align-items: center; padding-left: 16px; gap: 10px; }}
.dot {{ width: 12px; height: 12px; border-radius: 50%; }}
.body {{ padding: 24px 28px; color: #dcdfe4; font: 18px/1.65 Consolas, 'Nirmala UI', 'Noto Sans Telugu', monospace;
         white-space: pre-wrap; }}
.cmd {{ color: #6ec88c; margin-bottom: 10px; }}
</style></head><body>
<div class="bar"><span class="dot" style="background:#ed6a5e"></span><span class="dot" style="background:#f5bf4f">
</span><span class="dot" style="background:#62c554"></span></div>
<div class="body"><div class="cmd">$ {html.escape(COMMAND)}</div>{rows}</div></body></html>"""


def find_browser() -> str | None:
    for name in BROWSERS:
        if Path(name).is_file() or shutil.which(name):
            return name if Path(name).is_file() else shutil.which(name)
    return None


def main(argv: list[str]) -> int:
    if len(argv) != 1:
        print(__doc__)
        return 2
    browser = find_browser()
    if browser is None:
        print("Edge or Chrome is needed to draw the Telugu text.")
        return 1
    lines = plan_lines(Path(argv[0]).read_text(encoding="utf-8"))
    with tempfile.TemporaryDirectory() as tmp:
        sheet = Path(tmp) / "plan.html"
        sheet.write_text(page(lines), encoding="utf-8")
        OUT.parent.mkdir(exist_ok=True)
        subprocess.run([browser, "--headless=new", "--disable-gpu", "--hide-scrollbars", f"--user-data-dir={tmp}",
                        f"--screenshot={OUT}", "--window-size=1100,330", sheet.as_uri()],
                       check=True, timeout=60, stdout=subprocess.DEVNULL, stderr=subprocess.DEVNULL)
    print("made", OUT)
    return 0


if __name__ == "__main__":
    sys.exit(main(sys.argv[1:]))
