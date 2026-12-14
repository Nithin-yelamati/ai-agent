"""Fixed sentences that save the second Gemini request (measured: these five used to take two)."""

import pytest

from app.agents.base import ToolCall
from app.agents.instant import instant_reply


def say(name, result, args=None, language="en-IN"):
    return instant_reply([(ToolCall(id="1", name=name, args=args or {}), result)], language)


def test_todo_note_and_bluetooth():
    assert say("add_todo", {"added_todo": "milk", "id": "t1", "open_todos": 3}) == "Added milk to your to-do list."
    assert say("add_todo", {"already_on_list": "milk", "id": "t1"}) == "milk is already on your to-do list."
    assert say("add_note", {"saved_note": "wifi password is on the fridge", "id": "n1"}) == "Noted."
    assert say("set_bluetooth", {"Bluetooth": "on"}) == "Bluetooth is on."
    assert say("set_bluetooth", {"error": "This laptop has no Bluetooth."}) is None  # the LLM explains


def test_reminders_read_out_when_few():
    assert say("list_reminders", {"reminders": []}) == "You have no reminders."
    one = {"number": 1, "id": "r", "kind": "reminder", "text": "drink water", "when": "today at 18:42"}
    alarm = {"number": 2, "id": "a", "kind": "alarm", "text": "Alarm", "when": "tomorrow at 06:00"}
    assert say("list_reminders", {"reminders": [one]}) == "You have one reminder: drink water, today at 18:42."
    assert say("list_reminders", {"reminders": [one, alarm]}) == (
        "You have 2 reminders: drink water, today at 18:42; an alarm tomorrow at 06:00.")
    assert say("list_reminders", {"reminders": [one] * 4}) is None  # many: the LLM groups them


def test_disk_space_unless_a_drive_is_nearly_full():
    c = {"drive": "C:", "free_gb": 32.3, "total_gb": 237.0, "free_percent": 14}
    d = {"drive": "D:", "free_gb": 8.2, "total_gb": 100.0, "free_percent": 8, "note": "Less than 10% free..."}
    assert say("disk_space", {"drives": [c]}) == "Free space: C: 32.3 GB of 237 GB."
    assert say("disk_space", {"drives": [c, d]}) is None  # the LLM offers to help clear D:


@pytest.mark.parametrize("name, result", [
    ("list_reminders", {"reminders": []}),
    ("disk_space", {"drives": [{"drive": "C:", "free_gb": 32.3, "total_gb": 237.0, "free_percent": 14}]}),
])
def test_answers_are_not_reduced_to_done_in_telugu(name, result):
    assert say(name, result, language="te-IN") is None  # Gemini says the actual answer in Telugu


def test_simple_actions_get_the_short_done_in_telugu():
    assert say("add_todo", {"added_todo": "milk", "id": "t1"}, language="te-IN") == "సరే, అయిపోయింది."
