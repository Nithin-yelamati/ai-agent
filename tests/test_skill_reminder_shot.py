"""The telugu-reminder-call listing screenshot (skills/demo/make_reminder_shot.py): the run's own lines."""

from __future__ import annotations

import importlib.util
from pathlib import Path

ROOT = Path(__file__).resolve().parents[1]
spec = importlib.util.spec_from_file_location("make_reminder_shot", ROOT / "skills" / "demo" / "make_reminder_shot.py")
shot = importlib.util.module_from_spec(spec)
spec.loader.exec_module(shot)

RUN = """At Sun 27 Dec 21:00: call +91••••••3210 (+919876543210) in te-IN.
It will say: నమస్కారం, ఇది ఒక రిమైండర్. / అమ్మా <b>
If nobody answers: 1 more try, 5 min apart.
(Not ready yet: Twilio isn't set up yet (TWILIO_ACCOUNT_SID): run  python remind_call.py setup)
"""


def test_only_the_setup_note_is_left_out():
    lines = shot.plan_lines(RUN)
    assert len(lines) == 3 and lines[0].startswith("At Sun") and not any("Not ready" in x for x in lines)


def test_the_page_shows_the_lines_safely():
    page = shot.page(shot.plan_lines(RUN))
    assert "నమస్కారం" in page and "&lt;b&gt;" in page and "<b>" not in page.split("<body>")[1].replace(
        '<div class="body">', "")
    assert "--dry-run" in page


def test_no_file_shows_how(capsys):
    assert shot.main([]) == 2 and "make_reminder_shot.py plan.txt" in capsys.readouterr().out
