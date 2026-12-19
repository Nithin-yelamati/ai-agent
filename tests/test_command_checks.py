# ruff: noqa: E501  (tables of words and sentences)
"""The rules around the small offline brain (app/desktop/command_checks.py). Mostly ported from AI Lite's test_brain.py
(same owner): each case is a mistake seen in a real test."""

from __future__ import annotations

import json
from pathlib import Path

import pytest

from app.desktop import command_checks as brain
from app.desktop.spoken_numbers import numbers, values

DATA = Path(__file__).resolve().parents[1] / "brain" / "dataset"


def rows(*names):
    for name in names:
        for line in (DATA / name).read_text(encoding="utf-8").splitlines():
            row = json.loads(line)
            yield row["text"], {"tool": row["tool"], "args": row.get("args", {})}


@pytest.mark.parametrize("text,multi", [
    ("bro outlook kholo aur best phones 2026 search karo ra", True),
    ("open chrome and search for flights", True),
    ("open chrome, then play music", True),
    ("mute and open spotify", True),
    ("check wifi and bluetooth", False),
    ("type Thanks for the update, I will check and reply", False),
    ("remind me to drink water 5 minutes tarvata", False),      # "tarvata" = "in" (time), one step
    ("i need excel, open it", False),
    ("i can't hear, increase volume", False),
    ("క్రోమ్ ఓపెన్ చేసి జీమెయిల్ తెరువు", True),           # Telugu: "open chrome and open gmail"
    ("వాల్యూమ్ 30 పెట్టి పాటలు ప్లే చెయ్యి", True),
    ("స్పాటిఫై ఓపెన్ చెయ్యి మరియు పాట పెట్టు", True),
    ("10 నిమిషాల తర్వాత నీళ్ళు తాగాలి అని గుర్తు చెయ్యి", False),  # "తర్వాత" = "in" (time)
    ("క్రోమ్ ఓపెన్ చెయ్యి", False),
    ("क्रोम खोलो और गाना चलाओ", True),
    ("दस मिनट बाद याद दिलाना", False),
])
def test_multi_step_rule(text, multi):
    assert brain.looks_multi_step(text) is multi


@pytest.mark.parametrize("text,other", [
    ("whatsapp ravi that i'm coming", True),
    ("message Priya that dinner is ready", True),
    ("send a whatsapp to Kiran saying i'm late", True),
    ("text myself buy milk", False),
    ("check my email", False),
    ("open whatsapp", False),
    ("నాన్నకి ఫోన్ చెయ్యి", True),
    ("రవికి నేను వస్తున్నా అని మెసేజ్ పంపు", True),
    ("అక్కకి వాట్సాప్‌లో లేట్ అవుతుంది అని చెప్పు", True),
    ("వాట్సాప్ ఓపెన్ చెయ్యి", False),
    ("मम्मी को फोन करो", True),
    ("रवि को मैसेज भेजो", True),
    ("व्हाट्सएप खोलो", False),
])
def test_message_someone_rule(text, other):
    assert brain.messages_someone(text) is other


@pytest.mark.parametrize("tool,args,text,want", [
    # saving a number that wasn't given -> none
    ("remember", {"fact": "Akka's number"}, "save Akka's number", None),
    ("remember", {"fact": "Ravi number"}, "Ravi ka number yaad rakhna", None),
    ("add_note", {"text": "Ravi number"}, "Ravi number save cheyyi", None),
    ("remember", {"fact": "Amma number"}, "అమ్మ నంబర్ గుర్తు పెట్టుకో", None),
    # a real number, or no number word at all -> unchanged
    ("remember", {"fact": "my bike number is AP 39 1234"}, "remember my bike number is AP 39 1234",
     {"fact": "my bike number is AP 39 1234"}),
    ("remember", {"fact": "I prefer Telugu"}, "remember I prefer Telugu", {"fact": "I prefer Telugu"}),
    ("find_contact", {"name": "Akka"}, "give me Akka's number", {"name": "Akka"}),
    # news / briefing language filled in from the words used
    ("get_news", {}, "Aaj ki khabar sunao", {"language": "hi-IN"}),
    ("get_news", {"topic": "sports"}, "sports news in hindi", {"topic": "sports", "language": "hi-IN"}),
    ("get_news", {}, "telugu lo varthalu cheppu", {"language": "te-IN"}),
    ("get_news", {}, "ఈరోజు వార్తలు వినిపించు", {"language": "te-IN"}),
    ("morning_briefing", {}, "aaj ka briefing hindi mein", {"language": "hi-IN"}),
    ("get_news", {}, "tech news", {}),                                      # English: left alone
    ("get_news", {"language": "en-IN"}, "khabar sunao", {"language": "en-IN"}),  # never overridden
])
def test_rules_fix_the_brains_answer(tool, args, text, want):
    got = brain.fix_call({"tool": tool, "args": args}, text)
    if want is None:
        assert got["tool"] == "none" and "no number" in got["reason"]
    else:
        assert got == {"tool": tool, "args": want}


@pytest.mark.parametrize("tool,args,text,want", [
    # removing / stopping an alarm or reminder is a different action -> none
    ("set_alarm", {"time": "19:00"}, "నా 7 గంటల అలారం తీసేయ్", None),
    ("set_alarm", {"time": "07:00"}, "cancel my 7 am alarm", None),
    ("set_alarm", {"time": "06:00"}, "6 baje wala alarm hatao", None),
    ("set_reminder", {"time": "17:00", "text": "gym"}, "రిమైండర్ క్యాన్సిల్ చెయ్యి 5 కి", None),
    # the hour must be one that was said, on the right side of noon
    ("set_alarm", {"time": "18:00"}, "repu 7 ki alarm pettu", None),
    ("set_alarm", {"time": "19:00"}, "set an alarm for 7 am", None),
    ("set_alarm", {"time": "08:00"}, "wake me up at 8 at night", None),
    ("set_alarm", {"time": "25:00"}, "alarm at 7", None),
    ("set_alarm", {"time": "soon"}, "alarm at 7", None),
    # right answers pass; "tomorrow" is filled in when it was said
    ("set_alarm", {"time": "07:00"}, "repu 7 ki alarm pettu", {"time": "07:00", "day": "tomorrow"}),
    ("set_alarm", {"time": "06:30"}, "రేపు ఉదయం 6:30 కి అలారం పెట్టు", {"time": "06:30", "day": "tomorrow"}),
    ("set_alarm", {"time": "00:00"}, "alarm for 12 at night", {"time": "00:00"}),
    ("set_alarm", {"time": "06:30"}, "half past six in the morning alarm", {"time": "06:30"}),
    ("list_events", {}, "kal ka schedule batao", {"day": "tomorrow"}),
    ("list_events", {"day": "today"}, "aaj aur kal ka schedule", {"day": "today"}),        # never overridden
    # words inside the reminder itself don't count ("switch off", "2 tablets")
    ("set_reminder", {"text": "switch off the geyser", "time": "19:00"},
     "remind me to switch off the geyser at 7 pm", {"text": "switch off the geyser", "time": "19:00"}),
    ("set_reminder", {"text": "take 2 tablets", "time": "21:00"},
     "remind me to take 2 tablets at 9 pm", {"text": "take 2 tablets", "time": "21:00"}),
    ("set_reminder", {"text": "నీళ్ళు తాగాలి", "in_minutes": 30},
     "అరగంట తర్వాత నీళ్ళు తాగాలి అని గుర్తు చెయ్యి", {"text": "నీళ్ళు తాగాలి", "in_minutes": 30}),
    # "in N minutes" must be an amount that was said
    ("set_reminder", {"text": "నీళ్ళు తాగాలి", "in_minutes": 15},
     "అరగంట తర్వాత నీళ్ళు తాగాలి అని గుర్తు చెయ్యి", None),                     # half an hour -> 30
    ("set_reminder", {"text": "chai", "in_minutes": 60}, "aadha ghanta baad chai yaad dilana", None),
    ("set_reminder", {"text": "call", "in_minutes": 15}, "remind me about the call in 50 minutes", None),
    ("set_reminder", {"text": "oven", "in_minutes": 2}, "remind me about the oven in 2 hours", None),
    ("set_reminder", {"text": "x", "in_minutes": -5}, "remind me in 5 minutes", None),
    ("set_reminder", {"text": "x", "in_minutes": "soon"}, "remind me in 5 minutes", None),
    ("set_reminder", {"text": "x", "in_minutes": 60}, "పావుగంటలో x గుర్తు చెయ్యి", None),       # quarter -> 15
    ("set_reminder", {"text": "chai", "in_minutes": 30}, "aadha ghanta baad chai yaad dilana",
     {"text": "chai", "in_minutes": 30}),
    ("set_reminder", {"text": "x", "in_minutes": 15}, "పావుగంటలో x గుర్తు చెయ్యి", {"text": "x", "in_minutes": 15}),
    ("set_reminder", {"text": "x", "in_minutes": 60}, "గంట తర్వాత x గుర్తు చెయ్యి", {"text": "x", "in_minutes": 60}),
    ("set_reminder", {"text": "x", "in_minutes": 120}, "2 గంటల తర్వాత x గుర్తు చెయ్యి",
     {"text": "x", "in_minutes": 120}),
    ("set_reminder", {"text": "x", "in_minutes": 90}, "remind me about x in an hour and a half",
     {"text": "x", "in_minutes": 90}),
    ("set_reminder", {"text": "x", "in_minutes": 90}, "remind me about x in 1.5 hours", {"text": "x", "in_minutes": 90}),
    ("set_reminder", {"text": "x", "in_minutes": 10}, "remind me about x in ten minutes",
     {"text": "x", "in_minutes": 10}),
    ("set_reminder", {"text": "take 2 tablets", "in_minutes": 20},              # "2" in the reminder text
     "remind me to take 2 tablets in 20 minutes", {"text": "take 2 tablets", "in_minutes": 20}),
])
def test_alarm_and_reminder_rules(tool, args, text, want):
    got = brain.fix_call({"tool": tool, "args": args}, text)
    if want is None:
        assert got["tool"] == "none", got
    else:
        assert got == {"tool": tool, "args": want}


@pytest.mark.parametrize("tool, args, text, ok", [
    ("set_reminder", {"text": "నలభైకి పెట్టు"}, "వొల్యూం నలభైకి పెట్టు", False),       # volume heard as a reminder
    ("change_volume", {"by": -20}, "ब्राइटनेस थोड़ा कम करो", False),                   # brightness heard as volume
    ("set_brightness", {"level": 40}, "volume 40 karo", False),
    ("set_volume", {"level": 40}, "వొల్యూం నలభైకి పెట్టు", True),
    ("change_volume", {"by": 10}, "आवाज़ थोड़ा बढ़ाओ", True),
    ("set_brightness", {"level": 30}, "set brightness to 30", True),
    ("set_reminder", {"text": "turn down the volume", "time": "21:00"},
     "remind me to turn down the volume at 9 pm", True),                            # a reminder ABOUT volume
])
def test_volume_brightness_and_reminders_not_mixed_up(tool, args, text, ok):
    got = brain.fix_call({"tool": tool, "args": args}, text)
    assert (got["tool"] == tool) is ok, got


@pytest.mark.parametrize("time, ok", [("18:00", False), ("06:00", True)])
def test_hindi_morning_word(time, ok):
    got = brain.fix_call({"tool": "set_alarm", "args": {"time": time}}, "सुबह छह बजे का अलार्म सेट कर दो")
    assert (got["tool"] == "set_alarm") is ok


# ---- 8 / 9: the tool must fit what was said; a level must be the number said (Dec 2026 real-world tests) ----


@pytest.mark.parametrize("call, text", [
    ({"tool": "list_reminders", "args": {}}, "బాగున్నావా జార్విస్"),
    ({"tool": "open_app", "args": {"name": "Browser"}}, "బాగున్నావా జార్విస్"),
    ({"tool": "get_news", "args": {"topic": "world cup"}}, "who won the last world cup"),
    ({"tool": "get_weather", "args": {}}, "సూర్యుడు ఎంత దూరంలో ఉన్నాడు"),
])
def test_greetings_and_questions_are_not_commands(call, text):
    assert brain.fix_call(call, text)["tool"] == "none"


@pytest.mark.parametrize("call, text", [
    ({"tool": "get_weather", "args": {}}, "ఇవాళ వాన పడుతుందా"),
    ({"tool": "get_weather", "args": {"city": "Vijayawada"}}, "విజయవాడలో వాతావరణం ఎలా ఉంది"),
    ({"tool": "get_news", "args": {}}, "aaj ki news batao"),
    ({"tool": "open_app", "args": {"name": "Chrome"}}, "chrome ఓపెన్ చెయ్యి"),
])
def test_real_commands_still_pass(call, text):
    assert brain.fix_call(call, text)["tool"] == call["tool"]


@pytest.mark.parametrize("text, level, expected", [
    ("volume నలభైకి పెట్టు", 100, 40),   # the brain said 100 for "forty"
    ("volume chalis pe set karo", 80, 40),
    ("वॉल्यूम पचास करो", 50, 50),
    ("set volume to 30", 30, 30),
    ("brightness full", 70, 100),
])
def test_the_level_said_wins(text, level, expected):
    tool = "set_brightness" if "bright" in text else "set_volume"
    out = brain.fix_call({"tool": tool, "args": {"level": level}}, text)
    assert out["tool"] == tool and out["args"]["level"] == expected


def test_no_clear_level_gives_up():
    assert brain.fix_call({"tool": "set_volume", "args": {"level": 60}}, "volume పెట్టు")["tool"] == "none"
    assert brain.fix_call({"tool": "set_volume", "args": {"level": 60}}, "volume 30 or 40")["tool"] == "none"


def test_every_tool_needs_its_words_and_a_few_hard_times():
    assert brain.BRAIN_TOOLS == set(brain.SAID_FOR)
    assert brain.fix_call({"tool": "get_time", "args": {}}, "బాగున్నావా జార్విస్")["tool"] == "none"
    assert brain.fix_call({"tool": "format_disk", "args": {}}, "format the disk")["tool"] == "none"
    for time, text, ok in [
        ("06:00", "सुबह छह बजे का alarm set कर दो", True), ("07:00", "सुबह छह बजे का alarm set कर दो", False),
        ("18:45", "quarter to seven in the evening alarm", True), ("17:45", "quarter to seven evening alarm", False),
        ("06:00", "ఉదయం ఆరింటికి అలారం పెట్టు", True), ("07:00", "ఉదయం ఆరింటికి అలారం పెట్టు", False),
    ]:
        assert (brain.fix_call({"tool": "set_alarm", "args": {"time": time}}, text)["tool"] == "set_alarm") is ok, text
    later = {"tool": "set_alarm", "args": {"time": "06:00"}}
    assert brain.fix_call(later, "day after tomorrow 6 am alarm")["tool"] == "none"  # not tomorrow
    assert brain.fix_call({"tool": "change_volume", "args": {"by": 20}}, "volume up by 10")["tool"] == "none"


def test_numbers_as_they_are_said():
    assert [v for v, _, _ in numbers("volume forty five at 6:30")] == [45, 6, 30]
    assert values("వాల్యూమ్ నలభైకి పెట్టు") == {40} and values("पैंतालीस मिनट") == {45}
    assert values("do it now, what day is sat") == set()  # "do", "sat": other words first


def test_rules_never_change_a_right_answer():
    """What the data teaches comes through the rules unchanged (nearly: a few trained phrasings name nothing)."""
    wrong, seen = [], 0
    for text, call in rows("train.jsonl", "test.jsonl"):
        if call["tool"] == "none":
            continue
        seen += 1
        assert not brain.why_not_the_brain(text), text
        if brain.fix_call(call, text) != call:
            wrong.append((text, call))
    assert seen > 3500 and len(wrong) < seen * 0.001, wrong[:10]
