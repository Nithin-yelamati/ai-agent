"""Browser profiles: reading Chrome's Local State and matching what the owner says."""

import json

import pytest

from app.tools import profiles

STATE = {"profile": {"last_used": "Profile 12", "info_cache": {
    "Profile 12": {"name": "dash", "gaia_name": "Dash One", "user_name": "dash.one@gmail.com"},
    "Profile 16": {"name": "dash", "gaia_name": "Dash Two", "user_name": "dash.two@gmail.com"},
    "Profile 17": {"name": "surya vignanits.ac.in", "gaia_name": "Surya K", "user_name": "surya@vignanits.ac.in"},
    "Profile 3": {"name": "Work", "gaia_name": "", "user_name": ""},
    "Default": {"name": "Person 1"},
}}}


def test_read_profiles_in_order():
    found = profiles.read_profiles(STATE)
    assert [p["folder"] for p in found] == ["Default", "Profile 3", "Profile 12", "Profile 16", "Profile 17"]
    assert found[1] == {"folder": "Profile 3", "name": "Work", "account": "", "email": ""}
    assert profiles.read_profiles({}) == []


@pytest.mark.parametrize("said,folders", [
    ("Work", ["Profile 3"]), ("my work profile", ["Profile 3"]), ("use the Work one", ["Profile 3"]),
    ("vignan", ["Profile 17"]), ("surya", ["Profile 17"]), ("dash", ["Profile 12", "Profile 16"]),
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
    assert len(profiles.profiles("chrome")) == 5
    assert profiles.remembered("chrome") is None
    profiles.remember("chrome", "Profile 3")
    assert profiles.remembered("chrome") == "Profile 3"
    profiles.remember("chrome", "Profile 99")  # deleted since: forget it
    assert profiles.remembered("chrome") is None
