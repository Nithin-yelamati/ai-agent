"""Browser profiles: reading Chrome's Local State and matching what the owner says."""

import json

import pytest

from app.tools import profiles

STATE = {"profile": {"last_used": "Profile 12", "info_cache": {
    "Profile 12": {"name": "dash", "gaia_name": "Dash One", "user_name": "dash.one@gmail.com"},
    "Profile 16": {"name": "dash", "gaia_name": "Dash Two", "user_name": "dash.two@gmail.com"},
    "Profile 17": {"name": "surya vignanits.ac.in", "gaia_name": "Surya K", "user_name": "surya@vignanits.ac.in"},
    "Profile 3": {"name": "Work", "gaia_name": "", "user_name": ""},
    "Profile 6": {"name": "Surya", "gaia_name": "Surya Kunchala", "user_name": "suryak0505@gmail.com"},
    "Default": {"name": "Person 1"},
}}}


def test_read_profiles_in_order():
    found = profiles.read_profiles(STATE)
    assert [p["folder"] for p in found] == [
        "Default", "Profile 3", "Profile 6", "Profile 12", "Profile 16", "Profile 17"]
    assert found[1] == {"folder": "Profile 3", "name": "Work", "account": "", "email": "", "used": 0.0}
    assert profiles.read_profiles({}) == []


@pytest.mark.parametrize("said,folders", [
    ("Work", ["Profile 3"]), ("my work profile", ["Profile 3"]), ("use the Work one", ["Profile 3"]),
    ("vignan", ["Profile 17"]), ("surya", ["Profile 6"]), ("surya k", ["Profile 6", "Profile 17"]),
    ("dash", ["Profile 12", "Profile 16"]), ("Surya Kunchala", ["Profile 6"]),
    # a Google account said aloud: the words run together start the email
    ("surya k 0505", ["Profile 6"]), ("suryak0505 google account", ["Profile 6"]),
    ("suryak0505@gmail.com", ["Profile 6"]), ("surya k 0606", []),
    ("dash two", ["Profile 16"]), ("college", []), ("", []),
])
def test_match(said, folders):
    assert [p["folder"] for p in profiles.match(profiles.read_profiles(STATE), said)] == folders


def test_describe_tells_same_names_apart():
    one, two = profiles.match(profiles.read_profiles(STATE), "dash")
    assert profiles.describe(one, same_name=True) == "dash (Dash One)" and profiles.describe(one) == "dash"


def test_profiles_from_disk_and_remembered(tmp_path, monkeypatch):
    monkeypatch.setenv("LOCALAPPDATA", str(tmp_path))
    monkeypatch.setenv("AGENT_DATA_DIR", str(tmp_path / "data"))
    assert profiles.profiles("chrome") == [] and profiles.profiles("firefox") == []
    data = tmp_path / "Google/Chrome/User Data"
    data.mkdir(parents=True)
    (data / "Local State").write_text(json.dumps(STATE), encoding="utf-8")
    assert len(profiles.profiles("chrome")) == 6
    assert profiles.remembered("chrome") is None
    profiles.remember("chrome", "Profile 3")
    assert profiles.remembered("chrome") == "Profile 3"
    profiles.remember("chrome", "Profile 99")  # deleted since: forget it
    assert profiles.remembered("chrome") is None


@pytest.fixture
def chrome_profiles(tmp_path, monkeypatch):
    from app.tools import browser

    monkeypatch.setenv("LOCALAPPDATA", str(tmp_path))
    data = tmp_path / "Google/Chrome/User Data"
    data.mkdir(parents=True)
    (data / "Local State").write_text(json.dumps(STATE), encoding="utf-8")
    started = []
    monkeypatch.setattr("app.tools.apps.find_app", lambda name: rf"C:\Apps\{name}.exe")
    monkeypatch.setattr(browser.os, "startfile", lambda target, arguments="": started.append((target, arguments)),
                        raising=False)
    return started


def test_open_chrome_in_a_profile_and_remember_it(chrome_profiles):
    import asyncio

    from app.tools import browser

    out = asyncio.run(browser.open_browser_profile("my work profile"))
    assert out == {"opened": "chrome", "profile": "Work", "remembered": True}
    assert chrome_profiles[-1] == (r"C:\Apps\chrome.exe", '--profile-directory="Profile 3"')
    # later: "open YouTube in Chrome" uses the Work profile too
    asyncio.run(browser.open_website("youtube", browser="chrome"))
    assert chrome_profiles[-1][1] == '--profile-directory="Profile 3" https://www.youtube.com'
    assert asyncio.run(browser.list_browser_profiles())["using"] == "Work"


def test_two_profiles_with_one_name_ask_which(chrome_profiles):
    import asyncio

    from app.tools import browser

    out = asyncio.run(browser.open_browser_profile("dash"))
    assert out["matches"] == ["dash (Dash One)", "dash (Dash Two)"] and chrome_profiles == []
    assert asyncio.run(browser.open_browser_profile("Dash Two", site="gmail"))["site"] == "https://mail.google.com"
    assert chrome_profiles[-1][1] == '--profile-directory="Profile 16" https://mail.google.com'
    names = asyncio.run(browser.list_browser_profiles())["profiles"]
    assert "dash (Dash One)" in names and "Work" in names
    assert "no Chrome profile like" in asyncio.run(browser.open_browser_profile("college"))["error"]
    assert "Chrome, Brave and Edge" in asyncio.run(browser.open_browser_profile("x", browser="firefox"))["error"]


def test_open_chrome_uses_the_remembered_profile(chrome_profiles, monkeypatch):
    import asyncio

    from app.tools import apps

    monkeypatch.setattr(apps, "is_windows", lambda: True)
    exe = {"chrome": "chrome", "google chrome": "chrome", "notepad": "notepad"}
    monkeypatch.setattr(apps, "find_app", lambda name: rf"C:\Apps\{exe[name.lower()]}.exe")
    launched = []
    monkeypatch.setattr(apps, "_launch", lambda target: launched.append((target, "")))
    monkeypatch.setattr(apps, "_launch_with", lambda target, arguments: launched.append((target, arguments)))
    asyncio.run(apps.open_app("Chrome"))
    assert launched[-1] == (r"C:\Apps\chrome.exe", "")  # nothing chosen yet: Chrome as usual
    profiles.remember("chrome", "Profile 3")
    asyncio.run(apps.open_app("Google Chrome"))
    assert launched[-1] == (r"C:\Apps\chrome.exe", '--profile-directory="Profile 3"')
    asyncio.run(apps.open_app("Notepad"))
    assert launched[-1] == (r"C:\Apps\notepad.exe", "")  # other apps never get browser arguments
