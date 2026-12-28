#!/usr/bin/env python3
"""The ai-phone-caller listing screenshot, from a real --dry-run of the script (Nithin).

    python skills/demo/make_caller_shot.py            # English practice call
    python skills/demo/make_caller_shot.py te-IN      # Telugu (needs a Telugu font: Windows has Nirmala UI)

Runs caller.py --dry-run with the answers below typed in, and draws the terminal with Edge or Chrome
in headless mode (no window opens). Makes skills/screenshots/ai-phone-caller-<language>.png.
"""

from __future__ import annotations

import html
import os
import shutil
import subprocess
import sys
import tempfile
from pathlib import Path

HERE = Path(__file__).resolve().parent
SCRIPT = HERE.parent / "ai-phone-caller" / "scripts" / "caller.py"
BROWSERS = [r"C:\Program Files (x86)\Microsoft\Edge\Application\msedge.exe",
            r"C:\Program Files\Microsoft\Edge\Application\msedge.exe",
            r"C:\Program Files\Google\Chrome\Application\chrome.exe", "msedge", "chrome", "chromium", "google-chrome"]
CALLS = {
    "en-IN": (["Did you take your evening tablets?", "Did you have dinner?"],
              ["Yes, I took them at 7", "", "Not yet, in a bit"]),
    "te-IN": (["అమ్మా, సాయంత్రం మందులు వేసుకున్నారా?", "భోజనం చేశారా?"], ["వేసుకున్నాను", "", "ఇంకా లేదు, కాసేపట్లో"]),
}


def dry_run(language: str) -> tuple[str, str]:
    questions, answers = CALLS[language]
    args = ["call", "--to", "+919876543210", "--language", language]
    for q in questions:
        args += ["--question", q]
    args.append("--dry-run")
    shown = "python caller.py " + " ".join(f'"{a}"' if " " in a else a for a in args)
    out = subprocess.run([sys.executable, str(SCRIPT), *args], input="\n".join(answers) + "\n", text=True,
                         capture_output=True, encoding="utf-8", timeout=30,
                         env={**os.environ, "CALLER_OWNER_NAME": "Nithin", "PYTHONIOENCODING": "utf-8"})
    return shown, out.stdout


def page(command: str, output: str) -> str:
    rows = "".join(f"<div class='{css(line)}'>{html.escape(line) or '&nbsp;'}</div>"
                   for line in output.splitlines())
    return f"""<!DOCTYPE html><html><head><meta charset="utf-8"><style>
body {{ margin: 0; background: #181a21; }}
.bar {{ height: 34px; background: #282b34; display: flex; align-items: center; padding-left: 16px; gap: 10px; }}
.dot {{ width: 12px; height: 12px; border-radius: 50%; }}
.body {{ padding: 22px 28px; color: #dcdfe4;
         font: 17px/1.6 Consolas, 'Nirmala UI', 'Noto Sans Telugu', 'DejaVu Sans Mono',
         monospace; white-space: pre-wrap; }}
.cmd {{ color: #6ec88c; margin-bottom: 10px; }} .ai {{ color: #8fd3ff; }} .them {{ color: #ffd78a; }}
.head {{ color: #9aa3b2; }} .res {{ color: #ffffff; font-weight: bold; }}
</style></head><body>
<div class="bar"><span class="dot" style="background:#ed6a5e"></span><span class="dot" style="background:#f5bf4f">
</span><span class="dot" style="background:#62c554"></span></div>
<div class="body"><div class="cmd">$ {html.escape(command)}</div>{rows}</div></body></html>"""


def css(line: str) -> str:
    return ("ai" if line.startswith("AI:") else "them" if line.startswith("Them:") else
            "head" if line.startswith("[") else "res" if line.startswith(("📞", "•")) else "")


def find_browser() -> str | None:
    for name in BROWSERS:
        if Path(name).is_file():
            return name
        if shutil.which(name):
            return shutil.which(name)
    return None


def main(argv: list[str]) -> int:
    language = argv[0] if argv else "en-IN"
    if language not in CALLS:
        print(__doc__)
        return 2
    browser = find_browser()
    if browser is None:
        print("Edge or Chrome is needed to draw the screenshot.")
        return 1
    command, output = dry_run(language)
    out = HERE.parent / "screenshots" / f"ai-phone-caller-{language}.png"
    with tempfile.TemporaryDirectory() as tmp:
        sheet = Path(tmp) / "call.html"
        sheet.write_text(page(command, output), encoding="utf-8")
        extra = ["--no-sandbox"] if os.name != "nt" and hasattr(os, "geteuid") and os.geteuid() == 0 else []
        subprocess.run([browser, "--headless=new", "--disable-gpu", "--hide-scrollbars", *extra,
                        f"--user-data-dir={tmp}", f"--screenshot={out}", "--window-size=1200,500", sheet.as_uri()],
                       check=True, timeout=60, stdout=subprocess.DEVNULL, stderr=subprocess.DEVNULL)
    print("made", out)
    return 0


if __name__ == "__main__":
    sys.exit(main(sys.argv[1:]))
