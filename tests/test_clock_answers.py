"""Plain time/date questions are answered from the clock, in the language asked, without Gemini."""

import datetime

from app.agents.clock_answers import clock_answer, kind

NOW = datetime.datetime(2026, 12, 5, 16, 47)  # Saturday


def test_time_in_each_language():
    assert clock_answer("What's the time?", "en-IN", NOW, "sir") == "It's 4:47 PM, sir."
    assert clock_answer("Time ఎంత?", "te-IN", NOW, "sir") == "ఇప్పుడు సమయం 4:47 PM, sir."
    assert clock_answer("Jarvis, ఇప్పుడు టైం ఎంత అయింది?", "te-IN", NOW, "sir") == "ఇప్పుడు సమయం 4:47 PM, sir."
    assert clock_answer("कितने बजे हैं?", "hi-IN", NOW, "sir") == "अभी 4:47 PM बजे हैं, sir।"
    assert clock_answer("hey jarvis what time is it now", "en-IN", NOW) == "It's 4:47 PM."


def test_date_in_each_language():
    assert clock_answer("what's today's date", "en-IN", NOW, "sir") == "Today is Saturday, 5 December 2026, sir."
    assert clock_answer("ఈరోజు తేదీ ఎంత?", "te-IN", NOW, "sir") == "ఈరోజు శనివారం, 5 December 2026, sir."
    assert clock_answer("आज क्या तारीख है?", "hi-IN", NOW) == "आज शनिवार है, 5 December 2026।"


def test_other_requests_go_to_the_coordinator():
    for text in ["what time is my meeting", "remind me at what time the train leaves", "set a timer",
                 "open youtube", "time ఎంత పడుతుంది హైదరాబాద్ కి", "what's the date of diwali", "ok"]:
        assert kind(text) is None, text


def test_unknown_language_falls_back_to_english():
    assert clock_answer("time", "ta-IN", NOW, "sir") == "It's 4:47 PM, sir."
