"""28 Dec (Jai Surya): faster (more commands with no AI), fewer AI slips, and the laptop seen from the phone.
Everything is faked: no real browser, window, battery, log or Telegram is touched."""

from __future__ import annotations

import asyncio
import threading
import types
from datetime import date, datetime

import pytest

from app.desktop import offline
from app.desktop.offline import COMMANDS, FAST, clean, media_volume, spoken_fast


def rule(text):
    target, said = media_volume(text)
    t = clean(said)
    for pattern, handler in COMMANDS:
        m = pattern.match(t)
        if m:
            return handler, {k: v for k, v in m.groupdict().items() if v}
    return None, {}


# --- 5. faster: commands that waited for the AI ----------------------------------------------------------------

@pytest.mark.parametrize("said, handler, groups", [
    ("open Surya profile", "_profile", {"profile": "Surya"}),
    ("Now open Surya Kuntala profile.", "_profile", {"profile": "Surya Kuntala"}),
    ("open Gmail in Surya profile", "_profile", {"site": "Gmail", "profile": "Surya"}),
    ("open the work profile in chrome", "_profile", {"profile": "work", "browser": "chrome"}),
    ("what profiles do I have", "_profiles", {}),
    ("which chrome profiles are there", "_profiles", {"browser": "chrome"}),
    ("Open your window.", "_jarvis_window", {}), ("open jarvis window", "_jarvis_window", {}),
    ("Check for updates", "_jarvis_updates", {}), ("are you up to date", "_jarvis_updates", {}),
    ("laptop check", "_check_laptop", {}), ("Now laptop check check", "_check_laptop", {}),
])
def test_these_run_with_no_ai(said, handler, groups):
    found, got = rule(said)
    assert found is not None and found.__name__ == handler and found in FAST and got == groups


@pytest.mark.parametrize("said", ["go to my profile", "check for windows updates"])
def test_these_stay_with_the_ai(said):
    found, _ = rule(said)
    assert found is None or found.__name__ not in ("_profile", "_jarvis_updates")


@pytest.mark.parametrize("said, english", [("నౌ ప్లే ది ఫస్ట్ వీడియో", "play the first video"),
                                           ("వాయిస్ కొంచెం తగ్గియండి", "volume down"),
                                           ("వాయిస్ పెంచండి", "volume up")])
def test_telugu_said_this_way_too(said, english):
    assert spoken_fast(said) == english


def test_a_profile_is_opened_and_said(monkeypatch):
    from app.tools import browser

    got = {}

    async def fake(profile, browser="", site=""):
        got.update(profile=profile, browser=browser, site=site)
        return {"opened": "chrome", "profile": "Surya"}

    monkeypatch.setattr(browser, "open_browser_profile", fake)
    handler, _ = rule("open Gmail in Surya profile")
    m = next(p.match(clean("open Gmail in Surya profile")) for p, h in COMMANDS if h is handler)
    assert asyncio.run(handler(m)) == "Opening Gmail in Chrome in the Surya profile."
    assert got == {"profile": "Surya", "browser": "", "site": "Gmail"}


def test_a_site_profile_is_left_to_the_ai(monkeypatch):
    from app.tools import browser

    monkeypatch.setattr(browser, "open_browser_profile",
                        lambda *a, **k: asyncio.sleep(0, {"error": "There's no Chrome profile like 'facebook'."}))
    m = next(p.match(clean("open my facebook profile")) for p, h in COMMANDS if h is offline._profile)
    assert asyncio.run(offline._profile(m)) is None


def test_the_profiles_are_listed(monkeypatch):
    from app.tools import browser

    monkeypatch.setattr(browser, "list_browser_profiles", lambda b="": asyncio.sleep(
        0, {"browser": "chrome", "profiles": ["jaisurya", "Surya"], "using": "Surya"}))
    m = next(p.match(clean("what profiles do I have")) for p, h in COMMANDS if h is offline._profiles)
    assert asyncio.run(offline._profiles(m)) == "Chrome has 2 profiles: jaisurya, Surya. The one I use: Surya."


# --- 4. fewer AI slips -------------------------------------------------------------------------------------------

def test_closing_what_was_just_closed_is_said_not_asked(monkeypatch):
    from app.agents import recent
    from app.agents.base import ALREADY_DONE, Tool, ToolCall, ToolLoopAgent, params

    recent.reset()
    recent.note("close_app", {"name": "Spotify"}, {"closed": "Spotify"})
    agent = ToolLoopAgent.__new__(ToolLoopAgent)
    agent.name, agent._pending, agent.confirm_ttl = "coordinator", {}, 300
    agent.tools = {"close_app": Tool("close_app", "t", params(), lambda **k: {}, confirm="Close {name}?")}
    spotify = ToolCall(id="1", name="close_app", args={"name": "Spotify"})
    out = agent._ask_first([], [spotify], [spotify], 3)
    assert out.summary == ALREADY_DONE["close_app"].format(name="Spotify") and out.needs_confirmation is None
    chrome = ToolCall(id="2", name="close_app", args={"name": "Chrome"})
    both = agent._ask_first([], [spotify, chrome], [spotify, chrome], 3)
    assert both.summary == "Spotify is already closed. Close Chrome?" and both.needs_confirmation is not None


def test_reopened_since_it_may_be_closed_again():
    from app.agents import recent

    recent.reset()
    recent.note("close_app", {"name": "Spotify"}, {"closed": "Spotify"})
    assert recent.just_did("close_app", {"name": "spotify"})
    recent.note("open_app", {"name": "Spotify"}, {"opened": "Spotify"})
    assert not recent.just_did("close_app", {"name": "Spotify"})


def test_long_ago_it_may_be_closed_again(monkeypatch):
    from app.agents import recent

    recent.reset()
    now = [1000.0]
    monkeypatch.setattr(recent, "clock", lambda: now[0])
    recent.note("close_app", {"name": "Spotify"}, {"closed": "Spotify"})
    now[0] += recent.JUST_DONE + 1
    assert not recent.just_did("close_app", {"name": "Spotify"})


@pytest.mark.parametrize("heard, said, kept", [
    ("Close the Chrome. Opening Chrome in the survey file. Close the Chrome.", ["Opening Chrome in the Surya profile."],
     "Close the Chrome. Close the Chrome."),
    ("Hello, Spotify. Unsafe work may be lost.", ["Close Spotify?", "Unsaved work may be lost."], "Hello, Spotify."),
    ("Sorry. I didn't catch that. Yes.", ["Sorry, I didn't catch that.", "Yes or no?"], "Sorry. Yes."),
    ("Open Chrome in the Surya profile.", ["Opening Chrome in the Surya profile."],
     "Open Chrome in the Surya profile."),
    ("Nithin home", ["Nithin home or Nithin office chat?"], "Nithin home"),
    ("Send hello to daddy", ["Sending hello to Daddy."], "Send hello to daddy"),
    ("volume set to 60", ["Volume set to 40."], "volume set to 60"),
])
def test_our_own_voice_misheard_is_dropped_the_owners_words_kept(heard, said, kept):
    from app.desktop.assistant import without_own_voice

    assert without_own_voice(heard, said) == kept


@pytest.mark.parametrize("reply, said, language, wrong", [
    ("మీరు ఏ ప్రొఫైల్ కావాలో చెప్పండి, sir.", "Should I use dash with a capital d", "en-IN", True),
    ("Opening Chrome, sir.", "open chrome", "en-IN", False),
    ("మీరు ఏ ప్రొఫైల్ కావాలో చెప్పండి", "ఏ ప్రొఫైల్", "en-IN", False),  # asked in Telugu: fine
    ("మీరు ఏ ప్రొఫైల్ కావాలో చెప్పండి", "which profile", "te-IN", False),
    ("Opening YouTube in Chrome (యూట్యూబ్)", "open youtube", "en-IN", False),
])
def test_a_reply_in_the_wrong_language_is_seen(reply, said, language, wrong):
    from app.agents.coordinator import wrong_script

    assert wrong_script(reply, said, language) is wrong


def test_the_wrong_language_reply_is_put_into_english():
    from app.agents.coordinator import CoordinatorBrain

    asked = []

    async def generate(system, tools, messages):
        asked.append(messages[0].content)
        return types.SimpleNamespace(text="Tell me which profile you want, sir.")

    brain = CoordinatorBrain.__new__(CoordinatorBrain)
    coordinator = types.SimpleNamespace(llm=types.SimpleNamespace(generate=generate))
    assert asyncio.run(brain._in_english(coordinator, "మీరు ఏ ప్రొఫైల్ కావాలో చెప్పండి, sir.")) == \
        "Tell me which profile you want, sir."
    assert asked == ["మీరు ఏ ప్రొఫైల్ కావాలో చెప్పండి, sir."]


# --- 7. the laptop from the phone --------------------------------------------------------------------------------

@pytest.fixture
def companion(monkeypatch):
    from app.desktop import day_report, phone_companion
    from app.tools import system, telegram_commands

    before = dict(telegram_commands.COMMANDS)
    monkeypatch.setattr(phone_companion, "_front", lambda: "Inbox - Gmail - Google Chrome (chrome)")
    monkeypatch.setattr(phone_companion, "_busy", lambda: "processor 12%, memory 60% used")
    monkeypatch.setattr(system, "battery_status", lambda: asyncio.sleep(
        0, {"battery": True, "percent": 41, "plugged_in": False, "charging": False, "time_left": "2 h 5 min"}))
    turn = day_report.Turn(at=datetime.combine(date.today(), datetime.min.time()).replace(hour=22, minute=6),
                           said="open Gmail", replies=["Opening Gmail in Chrome."])
    day = day_report.Day(day=date.today(), turns=[turn], errors={}, gemini_limits=0, restarts=0)
    monkeypatch.setattr(day_report, "read_day", lambda when: day)
    yield phone_companion
    telegram_commands.COMMANDS.clear()
    telegram_commands.COMMANDS.update(before)


def test_laptop_says_whats_happening(companion):
    assert asyncio.run(companion.laptop()) == (
        "💻 On the laptop now\nIn front: Inbox - Gmail - Google Chrome (chrome)\n"
        "Battery 41% (on battery, 2 h 5 min left), processor 12%, memory 60% used\n"
        'Last request, 22:06: "open Gmail" → Opening Gmail in Chrome.')


def test_last_lists_what_was_done(companion, monkeypatch):
    from app.agents import activity

    today = date.today().isoformat()
    monkeypatch.setattr(activity, "recent_activity", lambda hours=24: asyncio.sleep(0, {"activity": [
        {"when": f"{today} 22:13", "tool": "close_app", "worked": True, "details": {"name": "Chrome"}},
        {"when": "2026-12-26 22:12", "tool": "open_website", "worked": False, "details": {"site": "Gmail"},
         "problem": "No Chrome window is open"}]}))
    assert asyncio.run(companion.last()) == ("🕑 The last 2 things I did:\n✅ 22:13 close app (Chrome)\n"
                                             "❌ 26 Dec 22:12 open website (Gmail): No Chrome window is open")


def test_stop_stops_jarvis_on_the_laptop(companion):
    event = threading.Event()
    companion.register(event)
    from app.tools import telegram_commands

    assert asyncio.run(telegram_commands.run("/stop")).startswith("⏹ Stopped") and event.is_set()
    assert {"laptop", "last", "today", "stop"} <= set(telegram_commands.COMMANDS)
    assert "/laptop: what's happening on the laptop now" in asyncio.run(telegram_commands.run("/help"))


def test_stop_without_jarvis_running_says_so(companion):
    companion.register(None)
    assert "isn't running" in asyncio.run(companion.stop())
