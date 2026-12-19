# ruff: noqa: E501  (tables of phrases)
"""The System Doctor (app/tools/doctor.py): what it offers, what it does after a yes, and how it's asked in three languages.
Windows' answers are made up; nothing on the laptop is changed."""

from __future__ import annotations

import asyncio
import os
import re
import types

import pytest

from app.contracts import CallContext, Turn
from app.desktop import offline
from app.desktop.laptop_words import local
from app.desktop.offline_brain import LocalFirst
from app.tools import diagnostics as d
from app.tools import doctor
from app.tools.doctor import FAILED, FIXES, OK, REFUSED, TEXT, Problem
from tests.test_diagnostics import windows  # noqa: F401  (a fixture)
from tests.test_part1_bugs import Ai

REAL_OLD_TEMP = doctor.old_temp  # conftest replaces it in every test


def run(coro):
    return asyncio.run(coro)


# ---- how it's asked -----------------------------------------------------------------------------------------------

@pytest.mark.parametrize("said, want", [
    ("నా ల్యాప్‌టాప్ చెక్ చెయ్యి", ("check", "all")), ("ల్యాప్‌టాప్‌లో ఏమైనా ప్రాబ్లమ్ ఉందా?", ("check", "all")), ("డయాగ్నోస్టిక్స్ రన్ చెయ్యి", ("check", "all")),
    ("ఆడియో చెక్ చేయండి", ("check", "audio")), ("మైక్ లో ప్రాబ్లం ఉందా", ("check", "audio")), ("ఇంటర్నెట్ చెక్ చెయ్యి", ("check", "internet")), ("వైరస్ ఉందా?", ("check", "security")),
    ("వైరస్ స్కాన్ చెయ్యి", ("scan", "")), ("యాప్స్ లో ఏమైనా సమస్య ఉందా", ("check", "apps")), ("ప్రాబ్లమ్స్ ఫిక్స్ చెయ్యి", ("fix", "all")), ("ల్యాప్‌టాప్ రిపేర్ చెయ్యి", ("fix", "all")),
    ("मेरा लैपटॉप चेक करो", ("check", "all")), ("लैपटॉप में कोई प्रॉब्लम है क्या?", ("check", "all")), ("माइक चेक करो", ("check", "audio")), ("वायरस है क्या", ("check", "security")),
    ("वायरस स्कैन करो", ("scan", "")), ("इंटरनेट में दिक्कत है", ("check", "internet")), ("प्रॉब्लम ठीक करो", ("fix", "all")), ("naa laptop check cheyyi", ("check", "all")),
    ("mera laptop check karo", ("check", "all")), ("laptop lo problem unda", ("check", "all")), ("fix the problems", ("fix", "all")), ("repair my laptop", ("fix", "all")),
    ("యాప్ లో ప్రాబ్లమ్ ఉందా", ("check", "apps")), ("ఎర్రర్ ఉందా నా కంప్యూటర్ లో", ("check", "all")), ("ऐप में दिक्कत है क्या", ("check", "apps")),
    ("fix it", ("fix", "it")), ("దాన్ని ఫిక్స్ చెయ్యి", ("fix", "it"))])
def test_asked_in_three_languages(said, want):
    assert local(said) == want


@pytest.mark.parametrize("said", [
    "నా ఈమెయిల్ చెక్ చెయ్యి", "వాతావరణం ఎలా ఉంది", "मेरा मेल चेक करो", "मौसम कैसा है", "సౌండ్ పెంచు", "వాల్యూమ్ తగ్గించు", "इंटरनेट खोलो", "ల్యాప్‌టాప్ లాక్ చేయి", "लैपटॉप बंद करो",
    "check my laptop", "fix a meeting with Ravi at 5", "fix my appointment", "ఫైల్ ఓపెన్ చెయ్యి", "open the files", "బ్యాటరీ చెక్ చెయ్యి", "వాట్సాప్ చెక్ చెయ్యి"])
def test_other_requests_are_not_the_doctors(said):
    assert local(said) is None  # (English checks are laptop_words' own patterns)


# ---- what it says ---------------------------------------------------------------------------------------------------

def test_everything_can_be_said_in_three_languages():
    for key, texts in TEXT.items():
        need = [set(re.findall(r"{(\w+)}", t)) for t in texts]
        assert len(texts) == 3 and all(texts) and need[1] | need[2] <= need[0] | {"n"}, key
        assert re.search("[\u0c00-\u0c7f]", texts[1]) and re.search("[\u0900-\u097f]", texts[2]), key
    assert set(FIXES) <= set(TEXT)
    for fix in {id(f): f for f in FIXES.values()}.values():
        assert len(fix.do) == len(fix.done) == 3 and all((*fix.do, *fix.done))


def test_problems_and_the_question_in_telugu_and_hindi(windows):  # noqa: F811
    windows.levels["speaker"] = {"name": "S", "muted": True, "level": 50}
    windows.answers[d._SECURITY]["signatures"] = 9
    doctor.LANGUAGE.set("te-IN")
    te = run(d.check_laptop())
    assert "2 సమస్యలు ఉన్నాయి" in te["summary"] and "సౌండ్ మ్యూట్‌లో ఉంది" in te["summary"] and te["summary"].endswith("చేయమంటారా?")
    assert not re.search(r"[a-z]{4,}", te["summary"])  # nothing left in English
    doctor.LANGUAGE.set("hi-IN")
    assert run(d.check_laptop("audio"))["summary"] == "एक दिक्कत मिली: आवाज़ म्यूट है. मैं यह कर सकता हूँ: आवाज़ चालू करना. कर दूँ?"
    doctor.LANGUAGE.set("en-IN")
    out = run(d.check_laptop("audio"))
    assert out["summary"] == "I found one problem: the sound is muted: say 'unmute'. I can unmute the sound. Shall I?"
    assert out["ok"] is False and out["fixes_available"] == ["unmute the sound"] and out["problems"] == ["the sound is muted: say 'unmute'"]


def test_real_fixes_first_and_a_page_only_when_there_is_none():
    both = [Problem("device", name="Camera"), Problem("muted"), Problem("firewall")]
    assert doctor.ask(both) == "Windows will ask for your permission. I can unmute the sound and turn the firewall on. Shall I?"
    assert doctor.ask(both[:1]) == "I can open Device Manager. Shall I?"
    assert doctor.ask([Problem("disk_errors", n=5)]) == "" and not doctor.WAITING["fixes"]
    assert doctor.ask([Problem("full", letter="C", gb="4", temp=0.0)]) == ""  # nothing old to clear
    assert "clear 3.2 GB of old temporary files" in doctor.ask([Problem("full", letter="C", gb="4", temp=3.2)])


# ---- doing it --------------------------------------------------------------------------------------------------------

def fake(monkeypatch, **results):
    from dataclasses import replace

    done = []
    for key, result in results.items():
        async def go(words, key=key, result=result):
            done.append(key)
            if isinstance(result, Exception):
                raise result
            return result
        monkeypatch.setitem(FIXES, key, replace(FIXES[key], run=go))
    return done


def test_what_worked_failed_and_was_refused_is_said_apart(monkeypatch):
    done = fake(monkeypatch, muted=OK, signatures=FAILED, firewall=REFUSED, internet=RuntimeError("x"))
    out = run(doctor.fix([("muted", {}), ("signatures", {}), ("firewall", {}), ("internet", {})]))
    assert done == ["muted", "signatures", "firewall", "internet"]
    assert out["summary"] == ("Done: the sound is on. This didn't work: update the virus definitions; refresh the internet connection. "
                              "Permission wasn't given, so I didn't: turn the firewall on.")
    assert out["fixed"] == ["the sound is on"] and len(out["not_fixed"]) == 3


def test_the_sound_fix_looks_again(monkeypatch, windows):  # noqa: F811
    asked = []
    monkeypatch.setattr(doctor, "_set_level", lambda key, level: asked.append((key, level)))
    assert run(FIXES["quiet"].run({})) == FAILED  # Windows still shows 60
    windows.levels["speaker"] = {"name": "S", "muted": False, "level": 40}
    assert run(FIXES["quiet"].run({})) == OK and asked == [("speaker", 40)] * 2
    windows.levels["microphone"] = {"name": "M", "muted": True, "level": 90}
    assert run(FIXES["mic_muted"].run({})) == FAILED


def test_administrator_fixes_ask_windows_and_check(monkeypatch):
    answers, scripts = [], []

    async def shell(script, timeout=60, **args):
        scripts.append(script)
        return answers.pop(0)
    monkeypatch.setattr(doctor, "_powershell", shell)
    answers[:] = ["refused"]
    assert run(FIXES["firewall"].run({})) == REFUSED
    answers[:] = ["ran", "1"]
    assert run(FIXES["firewall"].run({})) == FAILED
    answers[:] = ["ran", "0"]
    assert run(FIXES["firewall"].run({})) == OK and "-Verb RunAs" in scripts[0]
    answers[:] = ["ran", "Running"]
    assert run(FIXES["audio_service"].run({})) == OK


def test_old_temporary_files(tmp_path):
    (tmp_path / "in").mkdir()
    old, new = tmp_path / "in" / "old.tmp", tmp_path / "new.tmp"
    old.write_bytes(b"x" * 100)
    new.write_bytes(b"y" * 10)
    later = old.stat().st_mtime + 8 * 86400
    os.utime(new, (later, later))  # used a moment ago
    assert REAL_OLD_TEMP(folder=tmp_path, now=later) == 100 and old.exists()  # only counted
    assert REAL_OLD_TEMP(True, tmp_path, later) == 100 and not old.exists() and new.exists()


# ---- the conversation ---------------------------------------------------------------------------------------------------

@pytest.fixture
def talk(monkeypatch, windows):  # noqa: F811
    async def online():
        return False  # no internet, no AI

    async def none(*a):
        return None

    ai = Ai("(AI)")
    brain = offline.OfflineFallbackBrain(LocalFirst(ai, chat=none), is_online=online)
    history = []

    def say(text, language="en-IN"):
        ctx = CallContext(call_id="c", direction="local", language=language, from_number="local", to_number="local")

        async def go():
            return "".join([x async for x in brain.respond(ctx, list(history), text)])
        reply = run(go())
        history.extend([Turn("user", text), Turn("assistant", reply)])
        return reply
    return types.SimpleNamespace(say=say, ai=ai, windows=windows)


def test_check_yes_fixed_with_no_internet(talk, monkeypatch):
    done = fake(monkeypatch, muted=OK)
    talk.windows.levels["speaker"] = {"name": "S", "muted": True, "level": 50}
    assert talk.say("check my laptop").startswith("Checking. This takes a few seconds. I found one problem: the sound is muted")
    assert done == []  # nothing before the yes
    assert talk.say("S.") == "Fixing it now. Done: the sound is on." and done == ["muted"]
    talk.say("yes")
    assert done == ["muted"]  # a later yes does nothing again


def test_no_changes_nothing_and_fix_it_asks_again(talk, monkeypatch):
    done = fake(monkeypatch, muted=OK)
    talk.windows.levels["speaker"] = {"name": "S", "muted": True, "level": 50}
    talk.say("నా ల్యాప్‌టాప్ చెక్ చెయ్యి", "te-IN")
    assert talk.say("వద్దు", "te-IN") == "సరే, ఏమీ మార్చలేదు." and done == []
    assert talk.say("ప్రాబ్లమ్స్ ఫిక్స్ చెయ్యి", "te-IN").endswith("సౌండ్ ఆన్ చేయడం. చేయమంటారా?")
    assert talk.say("అవును", "te-IN") == "ఇప్పుడే సరిచేస్తున్నాను. అయింది: సౌండ్ ఆన్ అయింది." and done == ["muted"]


def test_fix_it_with_nothing_checked_is_about_something_else(talk):
    assert "I found" not in talk.say("fix it") and "looks fine" not in talk.say("fix it")
    assert "looks fine" in talk.say("fix my laptop")  # checked first


def test_the_ais_tool_needs_a_check_and_a_yes():
    tool = next(t for t in d.get_tools() if t.name == "fix_laptop")
    assert tool.confirm and "check_laptop first" in run(doctor.fix_laptop())["error"]
    from app.agents.base import ToolCall
    from app.agents.instant import instant_reply

    call = ToolCall("1", "check_laptop", {})
    assert instant_reply([(call, {"summary": "మీ ల్యాప్‌టాప్ బాగుంది."})], "te-IN") == "మీ ల్యాప్‌టాప్ బాగుంది."
