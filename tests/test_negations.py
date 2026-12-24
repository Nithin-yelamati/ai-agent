"""'Don't open Notepad' is never done by the laptop's own rules (held_out_2.jsonl, 24 Dec: these were all done)."""

import json
from pathlib import Path

import pytest

from app.desktop.offline_commands import understand

DATA = Path(__file__).parents[1] / "brain" / "dataset"


@pytest.mark.parametrize("said", [
    "don't open notepad", "do not lock the laptop", "never close chrome", "no need to take a screenshot",
    "నోట్‌ప్యాడ్ ఓపెన్ చేయకు", "క్రోమ్ మూసేయకండి", "వైఫై ఆఫ్ చేయొద్దు వద్దు", "क्रोम बंद मत करो", "वाईफाई बंद नहीं करना",
    "chrome close cheyyaku", "notepad mat kholo", "wifi off cheyyakandi", "i closed chrome by mistake",
])
def test_not_done(said):
    assert understand(said)["tool"] == "none", said


@pytest.mark.parametrize("said, tool", [
    ("don't let me forget to pay the rent in 30 minutes", "set_reminder"),  # a reminder, not a no
    ("don't shut down", "cancel_shutdown"), ("please do not shut down the laptop", "cancel_shutdown"),
    ("note that the spare key is under the mat", "add_note"),  # English "mat" isn't Hindi "don't"
    ("open notepad", "open_app"),
])
def test_still_understood(said, tool):
    assert understand(said)["tool"] == tool, said


def test_the_held_out_set_has_no_wrong_actions():
    rows = [json.loads(line) for line in (DATA / "held_out_2.jsonl").read_text(encoding="utf-8").splitlines()]
    assert len(rows) >= 150
    wrong = [r["text"] for r in rows if understand(r["text"])["tool"] not in (r["tool"], "none")]
    assert wrong == []
