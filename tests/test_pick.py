"""Picking from a list just read out: the many ways people say "the second one"."""

import pytest

from app.tools import _pick


@pytest.mark.parametrize("said,count,want", [
    ("second", 3, 2), ("the second one", 3, 2), ("Open the second one.", 3, 2), ("2", 3, 2), ("2nd", 3, 2),
    ("number 3", 3, 3), ("no. 3", 3, 3), ("the third file", 3, 3), ("play the first one", 3, 1),
    ("one", 3, 1), ("the last one", 3, 3), ("last email", 5, 5), ("option two", 3, 2),
    ("fifth", 3, None),  # only three were read out
    ("0", 3, None), ("that one", 3, None), ("resume", 3, None), ("", 3, None),
])
def test_which_number(said, count, want):
    assert _pick.which_number(said, count) == want


def test_this_one_and_positions():
    for said in ["", "that", "that one", "this one", "it", "Open it."]:
        assert _pick.is_this_one(said), said
    assert not _pick.is_this_one("second") and not _pick.is_this_one("resume")
    assert _pick.position("the last one") == _pick.LAST and _pick.position("fourth") == 4
    assert _pick.position("18c2fA9b") is None  # an id isn't a position
