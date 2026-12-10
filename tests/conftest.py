"""Shared test safety: no test may type into a real browser, or touch the real data, on the laptop running them."""

import pytest


@pytest.fixture(autouse=True)
def own_data_folder(monkeypatch, tmp_path):
    """Every test gets an empty data folder: none may read or change the owner's real notes, reminders,
    or saved choices (a test can still set AGENT_DATA_DIR itself)."""
    monkeypatch.setenv("AGENT_DATA_DIR", str(tmp_path / "agent-data"))


@pytest.fixture(autouse=True)
def no_real_open_apps(monkeypatch):
    """open_app brings an already-open app to the front: tests never look at (or switch) real windows.
    A test can patch apps._already_open back to test it."""
    from app.tools import apps

    async def nothing_open(name):
        return None

    monkeypatch.setattr(apps, "_already_open", nothing_open)
    monkeypatch.setattr(apps, "_last_app", {"name": None})
    from app.tools import notes

    monkeypatch.setattr(notes, "_last_todo", {"id": None})
    monkeypatch.setattr(notes, "_notes_seen", {"found": [], "last": None})
    from app.tools import reminders

    monkeypatch.setattr(reminders, "_last_set", {"id": None})
    from app.tools import google

    monkeypatch.setattr(google, "_events", {"listed": [], "last": None})


@pytest.fixture(autouse=True)
def no_real_browser_in_front(monkeypatch):
    """Browser tools type into the tab in front when a browser is the window in front. Tests see no
    browser in front (a test can patch _foreground_browser itself) and start with nothing remembered."""
    try:
        from app.tools import browser
    except ImportError:  # pragma: no cover
        return
    monkeypatch.setattr(browser, "_foreground_browser", lambda: None)
    monkeypatch.setattr(browser, "_last_browser", {"name": None})
    monkeypatch.setattr(browser, "_last_youtube", {"query": "", "browser": None, "result": 0})
