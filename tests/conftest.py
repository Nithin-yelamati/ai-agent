"""Shared test safety: no test may type into a real browser on the laptop running the tests."""

import pytest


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
