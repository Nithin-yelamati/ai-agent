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
    from app.tools import files

    monkeypatch.setattr(files, "explorer_folder", lambda: None)  # never the File Explorer window on the screen
    monkeypatch.setattr(browser, "default_browser", lambda: None)  # never this laptop's real setting
    monkeypatch.setattr(browser, "open_browsers", lambda: [])  # nor its real windows
    monkeypatch.setattr(browser, "_profiles_to_ask", lambda name: [])  # nor its real profiles
    monkeypatch.setattr(browser, "_last_browser", {"name": None})
    monkeypatch.setattr(browser, "_last_youtube", {"query": "", "browser": None, "result": 0})


@pytest.fixture(autouse=True)
def no_real_ui_automation(monkeypatch):
    """UI Automation reads and presses the buttons of the real window in front: tests get no window
    at all unless they give a fake one (patch uia.window_elements / uia.act themselves)."""
    from app.tools import uia

    async def no_window(hwnd=None):
        return {"error": "There's no window in front."}

    async def gone(element, do="press", hwnd=None, unless=""):
        return uia.Result("gone")

    async def no_click(element):
        raise AssertionError("a test tried a real mouse click")

    monkeypatch.setattr(uia, "window_elements", no_window)
    monkeypatch.setattr(uia, "act", gone)
    monkeypatch.setattr(uia, "click", no_click)


@pytest.fixture(autouse=True)
def laptop_unlocked(monkeypatch):
    """Tests see an unlocked laptop, even when the real one is locked while they run (a test can patch
    _shell.session_locked itself)."""
    from app.tools import _shell

    monkeypatch.setattr(_shell, "session_locked", lambda: False)


@pytest.fixture(autouse=True)
def no_real_volume_or_power(monkeypatch):
    """19 Dec: a test said "volume up" a hundred times and the owner's real speaker got louder. No test changes the
    volume or the brightness, locks, sleeps or shuts down, and no real key or mouse button is ever pressed: Windows' own
    functions for that do nothing here, whatever calls them (a test can put its own recorder higher up)."""
    import ctypes
    import types

    if hasattr(ctypes, "windll"):
        for name in ("keybd_event", "mouse_event", "SendInput", "LockWorkStation", "SetCursorPos"):
            monkeypatch.setattr(ctypes.windll.user32, name, lambda *a: 1)

    from app.desktop import app_volume
    from app.tools import system

    async def no_shell(*a, **k):
        return types.SimpleNamespace(stdout="", stderr="", returncode=1)

    monkeypatch.setattr(system, "_press", lambda vk, times: None)
    monkeypatch.setattr(app_volume, "_com", lambda: None)  # none of the owner's apps is seen playing
    monkeypatch.setattr(system, "powershell", no_shell)
    monkeypatch.setattr(system, "run", no_shell)
    monkeypatch.setattr(system, "_lock", lambda: True)
    monkeypatch.setattr(system, "_suspend", lambda: None)


@pytest.fixture(autouse=True)
def nothing_done_lately(monkeypatch):
    """"It" and "the same" never mean something of the test before."""
    from app.agents import recent
    from app.desktop import plainly
    from app.tools import files

    monkeypatch.setattr(files, "_recent", {"found": [], "last": None})
    recent.reset()
    plainly._level.update(what="", at=float("-inf"), by=0, before=None)
    plainly._values.clear()


@pytest.fixture(autouse=True)
def fresh_send_limits():
    """Each test starts with no sends counted against the hourly limits."""
    from app.agents import cache, limits

    limits.reset()
    cache.clear()  # and no weather or news kept from another test
    yield
    limits.reset()
    cache.clear()


@pytest.fixture(autouse=True)
def no_watchers(monkeypatch):
    """Tests that start Jarvis don't watch the real battery and Downloads folder (test_watchers turns them on)."""
    monkeypatch.setenv("WATCHERS", "off")
    monkeypatch.setenv("DUCK", "off")  # and don't lower the laptop's real apps while Jarvis "listens"
    monkeypatch.setenv("PAUSE_VIDEOS", "off")
    monkeypatch.setenv("TALK_KEY", "off")  # no real global shortcut from tests
    monkeypatch.setenv("STOP_KEY", "off")
    monkeypatch.setenv("RESOURCES", "off")  # no measuring task from tests
    monkeypatch.setenv("WIDGET", "off")  # no real window from tests
    monkeypatch.setenv("PANEL", "off")  # no Jarvis window server from tests (test_panel uses a test client)
    monkeypatch.setattr("app.desktop.secrets_store.load", lambda name: None)  # never the real Credential Manager
    monkeypatch.setattr("app.desktop.secrets_store.save", lambda name, value: False)
    monkeypatch.setattr("app.tools._shell._windows_folder", lambda key: None)  # never the laptop's real folders
    monkeypatch.setattr("app.tools.files.fixed_drives", lambda: [])  # a folder by name: never walk the real drives
    for where in ("app.tools.apps", "app.tools.whatsapp"):  # never bring a real window to the front
        monkeypatch.setattr(f"{where}.bring_to_front", lambda process="", title="": "")
    from app.tools import keyboard, windows

    monkeypatch.setattr(keyboard, "_send", lambda events: None)  # (tests of the keys put their own recorder here)
    monkeypatch.setattr(windows, "_front", lambda: windows.Front(1, "A window", "Window"))
    from app.desktop import workplace
    from app.tools import whatsapp

    monkeypatch.setattr(workplace, "_front", lambda: None)  # never the owner's real windows
    monkeypatch.setattr(workplace, "_bring_back", lambda window: True)
    monkeypatch.setattr(workplace, "SETTLE", 0)
    async def seen(text, browser=""):
        return True

    monkeypatch.setattr(whatsapp, "_seen_in_chat", seen)  # (test_sent_is_seen.py tests the real one)
    async def no_clipboard(path):
        return True

    monkeypatch.setattr("app.tools.files._to_windows_clipboard", no_clipboard)  # never the owner's clipboard
    monkeypatch.setattr("app.tools.share.to_clipboard", no_clipboard)
    monkeypatch.setattr(whatsapp, "NAMES", {})
    monkeypatch.setattr(whatsapp, "opened", {"chat": ""})
    monkeypatch.setattr(keyboard, "_typed", {"hwnd": 0, "text": ""})
    monkeypatch.setattr(windows, "_show", lambda hwnd, how: None)
    monkeypatch.setattr(windows, "_others", lambda front: [])
    monkeypatch.setattr(windows, "CHANGE_WITHIN", 0.0)

    async def nothing(direction="down"):
        return {"error": "There's nothing to scroll in this window."}

    monkeypatch.setattr(windows, "scroll_window", nothing)
    import types

    async def no_shell(script, timeout=15, **args):
        return types.SimpleNamespace(stdout="", stderr="", returncode=1)

    monkeypatch.setattr("app.tools.apps.powershell", no_shell)  # never switch to, close or list the owner's real apps
    monkeypatch.setattr("app.tools._shell._bring_up", lambda window, name: "")
    monkeypatch.setattr(windows, "_wheel", lambda box, across, notches: None)  # never the owner's real mouse
    monkeypatch.setattr(windows, "_picture", lambda box, across: b"same")
    from app.tools import doctor

    async def no_powershell(script, timeout=60, **args):
        return ""

    monkeypatch.setattr("app.desktop.audio.speaker_works", lambda: True)
    monkeypatch.setattr("app.desktop.audio.speaker_state", lambda: "ok")
    monkeypatch.setattr("app.desktop.sound_repair.ask_on_screen", lambda text="": False)  # never a real box
    monkeypatch.setattr(doctor, "SPEAKER_SETTLE", 0)
    monkeypatch.setattr(doctor, "_powershell", no_powershell)  # no test changes this laptop
    monkeypatch.setattr(doctor, "_set_level", lambda key, level: None)
    monkeypatch.setattr(doctor, "old_temp", lambda delete=False, folder=None, now=None: 0)
    monkeypatch.setattr(doctor, "FOUND", {"at": 0.0, "problems": []})
    monkeypatch.setattr(doctor, "WAITING", {"at": 0.0, "asked": "", "fixes": []})
    monkeypatch.setattr("app.tools.diagnostics._scanner", lambda: None)  # never a real virus scan
    monkeypatch.setenv("OFFLINE_CHAT", "off")  # never the laptop's chat model, nor its 800 MB download
    monkeypatch.setattr("app.voice.free_voice._choice", {"fast": None})  # "use the fast voice" said in another test
    monkeypatch.setenv("KOKORO_VOICE", "off")  # never load or fetch the Kokoro voice (115 MB)
    monkeypatch.setenv("PIPER_DOWNLOAD", "off")  # never fetch the offline voices (~128 MB) in a test
    monkeypatch.setenv("FAST_LLM", "off")
    monkeypatch.setenv("BACKUP_LLM", "off")  # never a real online provider (test_backup_llm uses a fake one)

    async def no_page_text(limit=60000):
        return {"error": "No browser is open."}

    monkeypatch.setattr("app.tools.uia.page_text", no_page_text)  # never the real browser's page
    monkeypatch.setattr("app.desktop.app_volume.other_sessions", lambda only_playing=True: [])
    monkeypatch.setattr("app.desktop.app_volume.current_ducker", None)
    monkeypatch.setattr("app.desktop.media_pause.current", None)


@pytest.fixture(autouse=True)
def no_search_index(monkeypatch):
    """find_file tests search their own temp folders, not the laptop's Windows Search index (test_files_index
    tests the index part itself)."""
    monkeypatch.setattr("app.tools.files.index_search", lambda words, roots: None)


@pytest.fixture(autouse=True)
def nothing_said_before():
    """What one test's owner said, or the window they worked in, never reaches the next test."""
    from app.agents.base import ANSWERING, SAID, SENDS
    from app.agents.coordinator import WORKING_IN
    from app.tools.doctor import LANGUAGE

    for var, value in ((SAID, ""), (ANSWERING, False), (SENDS, None), (WORKING_IN, ""), (LANGUAGE, "en-IN")):
        var.set(value)
    yield


@pytest.fixture(autouse=True)
def no_call_retries(monkeypatch):
    """A test that finishes an unanswered call doesn't leave a retry waiting 5 minutes behind it.
    The retry tests switch it back on themselves."""
    monkeypatch.setenv("CALL_RETRY_MINUTES", "0")
