"""What the 26 Dec log showed (Jai Surya): eleven Chrome profiles read out, "Jai Surya" not matching "jaisurya", the
profile said in the sentence ignored, "run morning" stuck at the profile question, "open WhatsApp" going to the web,
the Daddy chat not found for a delete, "close both" taken for "close brave", "close YouTube" closing Chrome.
Everything here is faked: no real window, browser, WhatsApp or profile is touched."""

from __future__ import annotations

import asyncio
import types

import pytest

from app.agents import base
from app.desktop.offline_commands import understand
from app.tools import apps, browser, profiles


def _p(name, used, account="", folder=None):
    return {"folder": folder or name, "name": name, "account": account, "email": "", "used": used}


ELEVEN = [_p("vbithyd.ac.in", 1), _p("Work", 2), _p("Asha", 3, "Asha Kunchala", "a1"), _p("jaisurya", 11),
          _p("Surya", 10), _p("kanishk", 8), _p("Asha", 4, "Asha Kunchala", "a2"), _p("dash", 9, "dash Dash", "d1"),
          _p("Kunchala pavani", 5), _p("dash", 6, "dash dash", "d2"), _p("surya vignanits.ac.in", 7)]


# --- the profile question ---------------------------------------------------------------------------------------

def test_only_the_four_most_recent_profiles_are_offered_once_each():
    assert [p["name"] for p in profiles.to_offer(ELEVEN)] == ["jaisurya", "Surya", "dash", "kanishk"]


def test_the_question_is_short_and_says_there_are_more(monkeypatch):
    monkeypatch.setattr(profiles, "profiles", lambda key: ELEVEN)
    out = browser._which_profile("chrome", {"opened": "https://mail.google.com/"})
    assert out["ask_owner"] == ("Which Chrome profile should I open mail.google.com in: jaisurya, Surya, dash or "
                                "kanishk, or another one?")
    assert len(out["profiles"]) == 11  # the AI still has all of them


def test_used_time_is_read_from_chrome():
    state = {"profile": {"info_cache": {"Default": {"name": "Surya", "active_time": 1766770000.5},
                                        "Profile 1": {"name": "Work", "active_time": "bad"}}}}
    assert [p["used"] for p in profiles.read_profiles(state)] == [1766770000.5, 0.0]


@pytest.mark.parametrize("said, name", [("Jai Surya", "jaisurya"), ("jaisurya", "jaisurya"), ("Surya", "Surya"),
                                        ("use Jai Surya", "jaisurya"), ("Kunchala pavani", "Kunchala pavani")])
def test_a_name_said_in_parts_finds_the_profile(said, name):
    assert [p["name"] for p in profiles.match(ELEVEN, said)] == [name]


@pytest.mark.parametrize("said", ["Open Gmail in Surya profile.", "open youtube in my work profile",
                                  "జైసూర్య ప్రొఫైల్ లో gmail ఓపెన్ చెయ్యి"])
def test_a_named_profile_is_left_to_the_ai(said):
    assert understand(said) == {"tool": "none", "args": {}, "reason": "a browser profile is named"}


# --- a workflow step opens the profile chosen last time ---------------------------------------------------------

@pytest.fixture
def opened(monkeypatch):
    got = []
    monkeypatch.setattr("app.tools._shell.is_windows", lambda: True)
    monkeypatch.setattr(browser, "default_browser", lambda: "chrome")
    monkeypatch.setattr(browser, "_profiles_to_ask", lambda name: ["jaisurya", "Surya"])
    monkeypatch.setattr(browser, "_open_in",
                        lambda url, name=None, folder=None, remembered=True: got.append((name, remembered)) or name)
    return got


def test_a_workflow_step_uses_the_last_profile_instead_of_asking(monkeypatch, opened):
    monkeypatch.setattr(profiles, "remembered", lambda key: "Profile 3")
    token = browser.NO_QUESTIONS.set(True)
    try:
        out = asyncio.run(browser.open_website("Gmail"))
    finally:
        browser.NO_QUESTIONS.reset(token)
    assert out["browser"] == "chrome" and opened == [("chrome", True)]  # True: the remembered profile is used


def test_without_a_last_profile_even_a_workflow_asks(monkeypatch, opened):
    monkeypatch.setattr(profiles, "remembered", lambda key: None)
    monkeypatch.setattr(profiles, "profiles", lambda key: ELEVEN)
    token = browser.NO_QUESTIONS.set(True)
    try:
        assert "ask_owner" in asyncio.run(browser.open_website("Gmail")) and opened == []
    finally:
        browser.NO_QUESTIONS.reset(token)


def test_asked_by_voice_it_still_asks(monkeypatch, opened):
    monkeypatch.setattr(profiles, "remembered", lambda key: "Profile 3")
    monkeypatch.setattr(profiles, "profiles", lambda key: ELEVEN)
    assert "ask_owner" in asyncio.run(browser.open_website("Gmail")) and opened == []


# --- WhatsApp: the app unless "web" is said; the delete finds the chat by the contact's number ------------------

@pytest.mark.parametrize("said, app", [("open WhatsApp and open daddy chat", True), ("open whatsapp web", False),
                                       ("open whatsapp in chrome", False)])
def test_whatsapp_opens_the_app_unless_the_web_is_asked_for(monkeypatch, opened, said, app):
    monkeypatch.setattr(apps, "open_app", lambda name: asyncio.sleep(0, {"opened": name}))
    monkeypatch.setattr(profiles, "profiles", lambda key: ELEVEN)
    token = base.SAID.set(said)
    try:
        out = asyncio.run(browser.open_website("web.whatsapp.com"))
    finally:
        base.SAID.reset(token)
    assert (out == {"opened": "WhatsApp"}) is app


def test_the_delete_opens_the_chat_by_number_when_the_name_isnt_in_whatsapp(monkeypatch):
    from app.tools import whatsapp, whatsapp_delete

    links = []
    monkeypatch.setattr(whatsapp, "whatsapp_chat",
                        lambda *a, **k: asyncio.sleep(0, {"error": "There's no WhatsApp chat called 'Daddy'."}))
    monkeypatch.setitem(whatsapp_delete.NUMBER_FOR, "find",
                        lambda name: asyncio.sleep(0, "9876543210" if name == "Daddy" else None))
    monkeypatch.setattr(whatsapp, "_open", links.append)
    monkeypatch.setattr(whatsapp, "_wait_until_in_front", lambda load=None: asyncio.sleep(0, True))
    monkeypatch.setattr(whatsapp_delete, "CHAT_SETTLE", 0)
    monkeypatch.setattr(whatsapp_delete, "_words", lambda b: asyncio.sleep(0, {"error": "stop here"}))
    monkeypatch.setattr("app.tools._shell.is_windows", lambda: True)
    out = asyncio.run(whatsapp_delete.delete_whatsapp_message("Daddy"))
    assert links == ["whatsapp://send?phone=919876543210"] and out == {"error": "stop here"}


def test_no_such_contact_keeps_whatsapps_own_answer(monkeypatch):
    from app.tools import whatsapp, whatsapp_delete

    monkeypatch.setattr(whatsapp, "whatsapp_chat", lambda *a, **k: asyncio.sleep(0, {"error": "no chat"}))
    monkeypatch.setitem(whatsapp_delete.NUMBER_FOR, "find", lambda name: asyncio.sleep(0, None))
    monkeypatch.setattr(whatsapp, "_open", lambda link: pytest.fail("opened a chat"))
    monkeypatch.setattr("app.tools._shell.is_windows", lambda: True)
    assert asyncio.run(whatsapp_delete.delete_whatsapp_message("Nobody")) == {"error": "no chat"}


def test_the_coordinator_gives_only_an_exact_contacts_number():
    from app.agents.coordinator import CoordinatorBrain

    brain = CoordinatorBrain.__new__(CoordinatorBrain)
    brain.user_id = "u"
    contacts = [types.SimpleNamespace(phone="+919876543210", names=lambda: ["Daddy", "Nanna"]),
                types.SimpleNamespace(phone="+911111111111", names=lambda: ["Daddy's office"])]
    brain.memory = types.SimpleNamespace(find_contacts=lambda u, n: asyncio.sleep(0, contacts))
    assert asyncio.run(brain._one_number("daddy")) == "+919876543210"
    assert asyncio.run(brain._one_number("Dad")) is None


# --- "close both" and "close YouTube" ---------------------------------------------------------------------------

def test_close_both_is_never_guessed_as_an_app():
    from app.desktop.offline import _POINTS_BACK

    assert _POINTS_BACK.search("Now close both") and _POINTS_BACK.search("close all of them")
    assert not _POINTS_BACK.search("close brave")


def test_close_youtube_closes_its_tab_not_chrome(monkeypatch):
    from app.tools import windows

    done = []
    monkeypatch.setattr(apps, "is_windows", lambda: True)
    monkeypatch.setattr(windows, "switch_tab_to", lambda name: asyncio.sleep(0, {"switched_to": "YouTube - Chrome"}))
    monkeypatch.setattr(browser, "_foreground_browser", lambda: "chrome")
    monkeypatch.setattr(windows, "close_tab", lambda: done.append("tab") or asyncio.sleep(0, {"done": "close"}))
    monkeypatch.setattr(apps, "run", lambda *a, **k: pytest.fail("taskkill must not run for a website"))
    assert asyncio.run(apps.close_app("YouTube")) == {"closed": "the YouTube tab"} and done == ["tab"]


def test_close_a_site_with_no_tab_says_so_the_usual_way(monkeypatch):
    from app.tools import windows

    monkeypatch.setattr(apps, "is_windows", lambda: True)
    monkeypatch.setattr(windows, "switch_tab_to", lambda name: asyncio.sleep(0, {"error": "no tab"}))
    monkeypatch.setattr(apps, "_running", lambda image: asyncio.sleep(0, False))
    monkeypatch.setattr(apps, "_process_by_description", lambda key: asyncio.sleep(0, None))
    assert asyncio.run(apps.close_app("YouTube")) == {"error": "YouTube isn't running."}
