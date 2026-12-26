"""What the 20-24 Dec log showed (Jai Surya): "Restart Jarvis" taken for half-heard words while "Restart the
laptop?" waited; "unmute it" muting the laptop with the volume at 0; a "yes" to "Delete your WhatsApp message?"
refused. Fake tools and a fake speaker only."""

from __future__ import annotations

import asyncio
import types

import pytest

from app.agents import base
from app.agents.coordinator import only_noise
from app.desktop import offline_brain
from app.desktop.offline_commands import understand
from app.tools import jarvis_self, system
from tests.test_offline_brain import Runner, brain, say

# --- restart Jarvis ---------------------------------------------------------------------------------------------

@pytest.mark.parametrize("said", ["Restart Jarvis.", "restart yourself", "OK, restart Jarvis now",
                                  "can you reload yourself?", "Jarvis, restart yourself please"])
def test_restart_jarvis_is_said(said):
    assert offline_brain._RESTART_ME.fullmatch(said.strip())


@pytest.mark.parametrize("said", ["Restart the laptop.", "restart", "restart chrome", "restart jarvis and chrome"])
def test_restart_the_laptop_is_not_restart_jarvis(said):
    assert not offline_brain._RESTART_ME.fullmatch(said.strip())


def test_restart_jarvis_is_never_half_heard_words_while_a_question_waits():
    assert not only_noise("Restart Jarvis.")
    assert only_noise("Fitness wants that.")


def test_restart_jarvis_drops_the_waiting_question_and_restarts_jarvis():
    r = Runner("restart_jarvis", answer={"restarting": True})
    b = brain(r)
    dropped = []
    b.primary.drop_pending = dropped.append
    b.primary._get_pending = lambda cid: {"question": "Restart the laptop?"}  # the laptop question still waits
    out = say(b, "Restart Jarvis.")
    assert r.ran == [("restart_jarvis", {})] and dropped == ["c1"]
    assert "Restarting myself" in out[0]


def test_drop_pending_forgets_the_question_for_the_coordinator_too():
    from app.agents.coordinator import CoordinatorBrain

    me = CoordinatorBrain.__new__(CoordinatorBrain)
    me._pending = {"c1": ({"confirmation_id": "abc"}, 0.0)}
    me._coordinator = types.SimpleNamespace(_pending={"abc": object()})
    me.drop_pending("c1")
    assert me._pending == {} and me._coordinator._pending == {}
    me.drop_pending("c1")  # nothing waits: nothing happens


def test_restart_jarvis_starts_a_new_copy_then_quits(monkeypatch):
    started, quit_ = [], []
    monkeypatch.setitem(jarvis_self.QUIT_HOOK, "quit", lambda: quit_.append(1))
    monkeypatch.setitem(jarvis_self.RESTART_HOOK, "start", lambda: started.append(1))

    async def go():
        out = await jarvis_self.restart_jarvis()
        await asyncio.sleep(0)
        return out

    loop = asyncio.new_event_loop()
    try:
        calls = []
        monkeypatch.setattr(loop, "call_later", lambda delay, fn: calls.append((delay, fn)))
        assert loop.run_until_complete(go()) == {"restarting": True}
    finally:
        loop.close()
    assert started == [1] and calls and calls[0][0] == 3
    calls[0][1]()
    assert quit_ == [1]


def test_restart_jarvis_outside_jarvis_mode_says_so(monkeypatch):
    monkeypatch.setitem(jarvis_self.QUIT_HOOK, "quit", None)
    monkeypatch.setitem(jarvis_self.RESTART_HOOK, "start", None)
    assert "error" in asyncio.run(jarvis_self.restart_jarvis())


def test_the_restarted_copy_waits_for_the_old_one_to_let_go():
    from app.desktop.__main__ import _acquire

    class Lock:
        tries = 0

        def acquire(self):
            self.tries += 1
            return self.tries >= 3

    lock, slept = Lock(), []
    assert _acquire(lock, 60, sleep=slept.append) and lock.tries == 3 and slept == [0.5, 0.5]
    lock = Lock()
    assert not _acquire(lock, 0, sleep=slept.append) and lock.tries == 1  # not restarted: no waiting


def test_the_new_copy_is_started_with_the_same_options(monkeypatch):
    got = {}
    monkeypatch.setattr("sys.argv", ["x", "--background", "--after-restart"])
    monkeypatch.setattr("subprocess.Popen", lambda args, **kw: got.update(args=args, kw=kw))
    jarvis_self.start_again()
    assert got["args"][1:] == ["-m", "app.desktop", "--background", "--after-restart"]


# --- unmute ------------------------------------------------------------------------------------------------------

class Speaker:
    def __init__(self, muted, level):
        self.muted, self.level, self.calls = muted, level, []

    def GetMute(self):  # noqa: N802
        return self.muted

    def SetMute(self, value, _):  # noqa: N802
        self.calls.append(("mute", value))
        self.muted = bool(value)

    def GetMasterVolumeLevelScalar(self):  # noqa: N802
        return self.level / 100

    def SetMasterVolumeLevelScalar(self, value, _):  # noqa: N802
        self.calls.append(("level", value))
        self.level = round(value * 100)


@pytest.fixture
def speaker(monkeypatch):
    holder = {}

    def use(muted, level):
        holder["s"] = Speaker(muted, level)
        device = types.SimpleNamespace(EndpointVolume=holder["s"])
        monkeypatch.setattr("app.desktop.app_volume._com", lambda: types.SimpleNamespace(GetSpeakers=lambda: device))
        monkeypatch.setattr(system, "is_windows", lambda: True)
        monkeypatch.setattr(system, "_press", lambda *a: pytest.fail("pressed a real key"))
        return holder["s"]
    return use


def test_unmute_when_the_sound_is_on_but_at_zero_turns_it_up_and_never_mutes(speaker):
    s = speaker(False, 0)
    out = asyncio.run(system.toggle_mute(False))
    assert out["muted"] is False and out["volume"] == system.UNMUTE_TO and out["raised"]
    assert ("mute", 1) not in s.calls and not s.muted


def test_unmute_when_muted_unmutes_and_keeps_the_level(speaker):
    s = speaker(True, 60)
    out = asyncio.run(system.toggle_mute(False))
    assert out == {"toggled_mute": True, "muted": False, "volume": 60, "raised": False} and s.calls == [("mute", 0)]


def test_mute_when_already_muted_changes_nothing(speaker):
    s = speaker(True, 60)
    assert asyncio.run(system.toggle_mute(True))["muted"] is True and s.calls == []


def test_no_word_switches_as_before(speaker):
    s = speaker(False, 50)
    assert asyncio.run(system.toggle_mute())["muted"] is True and s.calls == [("mute", 1)]


@pytest.mark.parametrize("said, args", [
    ("Unmute it.", {"mute": False}), ("turn the sound back on", {"mute": False}), ("Mute.", {}),
    ("mute the laptop", {}),
])
def test_unmute_is_understood_as_unmute(said, args):
    assert understand(said) == {"tool": "toggle_mute", "args": args}


def test_what_jarvis_says_after_unmute():
    from app.agents.base import ToolCall
    from app.agents.instant import instant_reply

    call = ToolCall(id="1", name="toggle_mute", args={})
    assert instant_reply([(call, {"toggled_mute": True, "muted": False, "volume": 30, "raised": True})],
                         "en-IN") == "Sound is on, volume 30."
    assert instant_reply([(call, {"toggled_mute": True, "muted": True, "volume": 30})], "en-IN") == "Muted."
    assert instant_reply([(call, {"toggled_mute": True})], "en-IN") == "Done."


# --- a yes to Jarvis's own question ------------------------------------------------------------------------------

def test_a_yes_to_delete_whatsapp_message_is_not_refused_for_its_words():
    said, answering = base.SAID.set("Yes."), base.ANSWERING.set(True)
    try:
        assert base.said_for("delete_whatsapp_message") is None
    finally:
        base.SAID.reset(said)
        base.ANSWERING.reset(answering)


def test_a_new_request_without_delete_is_still_refused():
    said = base.SAID.set("what's the weather")
    try:
        assert base.said_for("delete_whatsapp_message")
    finally:
        base.SAID.reset(said)


# --- the morning workflow: Gmail typed into Jarvis's own window; the weather never told -------------------------

from app.tools.browser import _foreground_browser as real_foreground_browser  # noqa: E402 (conftest patches it)


@pytest.mark.parametrize("exe, title, browser", [
    ("msedge.exe", "Jarvis", None),  # Jarvis's own window: no browser
    ("msedge.exe", "Inbox - Gmail - Microsoft Edge", "edge"),
    ("brave.exe", "Jarvis - Brave", "brave"),  # a page about Jarvis in a real browser
    ("notepad.exe", "Jarvis", None),
])
def test_jarvis_own_window_is_not_a_browser(monkeypatch, exe, title, browser):
    monkeypatch.setattr("app.tools._shell.foreground_exe", lambda: exe)
    monkeypatch.setattr("app.tools._shell.foreground_title", lambda: title)
    assert real_foreground_browser() == browser


def test_a_workflow_tells_what_its_steps_found(tmp_path, monkeypatch):
    from app.brain import workflows

    monkeypatch.setenv("AGENT_DATA_DIR", str(tmp_path))
    store = workflows.WorkflowStore()
    flow = workflows.Workflow("morning", ["open Gmail", "show weather"], id="w1")
    replies = iter([(True, "Opening Gmail in Brave."), (True, "Weather in Hyderabad: 24°C, clear sky.")])

    async def step(_):
        return next(replies)

    out = asyncio.run(workflows.run(store, flow, step))
    assert out["say"] == "Opening Gmail in Brave. Weather in Hyderabad: 24°C, clear sky. Done: morning, 2 steps."


def test_the_weather_step_is_said_in_words():
    from app.agents.coordinator import step_words

    said = step_words("get_weather", {"place": "Hyderabad", "now": "24°C, clear sky", "today": "clear, 16 to 29°C",
                                      "chance_of_rain": "0%"})
    assert said == "Weather in Hyderabad: 24°C, clear sky, today clear, 16 to 29°C, 0% chance of rain."
    assert step_words("open_app", {"opened": "x"}) == "Done."


def test_run_workflow_is_said_as_the_steps_said_it():
    from app.agents.base import ToolCall
    from app.agents.instant import instant_reply

    call = ToolCall(id="1", name="run_workflow", args={"name": "morning"})
    assert instant_reply([(call, {"say": "Weather in Hyderabad: 24°C. Done: morning, 2 steps."})], "en-IN") \
        == "Weather in Hyderabad: 24°C. Done: morning, 2 steps."


# --- the default browser for everything, another only when named ------------------------------------------------

@pytest.fixture
def opened(monkeypatch):
    from app.tools import browser

    got = []
    monkeypatch.setattr("app.tools._shell.is_windows", lambda: True)
    monkeypatch.setattr(browser, "_open_in",
                        lambda url, name=None, folder=None, remembered=True: got.append(("new", name)) or name)
    monkeypatch.setattr(browser, "_type_into_tab", lambda url, name: got.append(("tab", name)) or True)
    return got


def test_with_no_browser_open_the_default_one_starts_though_brave_was_used_last(monkeypatch, opened):
    from app.tools import browser

    monkeypatch.setattr(browser, "default_browser", lambda: "edge")
    monkeypatch.setitem(browser._last_browser, "name", "brave")  # used earlier, closed now
    assert asyncio.run(browser.open_website("Gmail"))["browser"] == "edge" and opened == [("new", "edge")]


def test_a_named_browser_is_used(monkeypatch, opened):
    from app.tools import browser

    monkeypatch.setattr(browser, "default_browser", lambda: "edge")
    assert asyncio.run(browser.open_website("Gmail", browser="Brave"))["browser"] == "brave"
    assert opened == [("new", "brave")]


def test_the_default_browser_in_front_keeps_its_tab(monkeypatch, opened):
    from app.tools import browser

    monkeypatch.setattr(browser, "default_browser", lambda: "edge")
    monkeypatch.setattr(browser, "_foreground_browser", lambda: "edge")
    asyncio.run(browser.open_website("YouTube"))
    assert opened == [("tab", "edge")]


from app.tools.browser import default_browser as real_default_browser  # noqa: E402 (conftest stubs it)


@pytest.mark.parametrize("prog_id, name", [("MSEdgeHTM", "edge"), ("BraveHTML", "brave"), ("ChromeHTML", "chrome"),
                                           ("FirefoxURL-308046B0AF4A39CB", "firefox"), ("OperaStable", None)])
def test_windows_default_browser_is_read_from_its_prog_id(monkeypatch, prog_id, name):
    import contextlib
    import sys

    fake = types.SimpleNamespace(HKEY_CURRENT_USER=0, OpenKey=lambda *a: contextlib.nullcontext(),
                                 QueryValueEx=lambda key, value: (prog_id, 1))
    monkeypatch.setitem(sys.modules, "winreg", fake)  # never this laptop's registry
    assert real_default_browser() == name


# --- an open browser is worked in; one that has to be started asks which profile ---------------------------------

def test_an_open_browser_is_used_though_another_is_the_default(monkeypatch, opened):
    from app.tools import browser

    monkeypatch.setattr(browser, "default_browser", lambda: "edge")
    monkeypatch.setattr(browser, "open_browsers", lambda: ["brave"])
    monkeypatch.setattr(browser, "_profiles_to_ask", lambda name: ["Personal", "Work"])  # never asked: Brave is open
    assert asyncio.run(browser.open_website("Gmail"))["browser"] == "brave" and opened == [("new", "brave")]


def test_the_default_wins_when_several_browsers_are_open(monkeypatch, opened):
    from app.tools import browser

    monkeypatch.setattr(browser, "default_browser", lambda: "edge")
    monkeypatch.setattr(browser, "open_browsers", lambda: ["brave", "edge"])
    assert asyncio.run(browser.open_website("Gmail"))["browser"] == "edge"


def test_an_open_browser_keeps_the_profile_it_has(monkeypatch):
    from app.tools import browser

    got = {}
    monkeypatch.setattr("app.tools._shell.is_windows", lambda: True)
    monkeypatch.setattr(browser, "open_browsers", lambda: ["brave"])
    monkeypatch.setattr(browser, "_open_in", lambda url, name, folder, remembered: got.update(r=remembered) or name)
    asyncio.run(browser.open_website("Gmail"))
    assert got["r"] is False  # no --profile-directory: the open window is used


def test_no_browser_open_asks_which_profile_and_names_them(monkeypatch, opened):
    from app.tools import browser

    monkeypatch.setattr(browser, "default_browser", lambda: "edge")
    monkeypatch.setattr(browser, "_profiles_to_ask", lambda name: ["Personal", "Work"])
    monkeypatch.setattr(browser.profiles, "profiles", lambda name: [{"name": "Personal"}, {"name": "Work"}])
    monkeypatch.setattr(browser, "_profile_names", lambda found: [p["name"] for p in found])
    out = asyncio.run(browser.open_website("Gmail"))
    assert out["ask_owner"] == "Which Edge profile should I open mail.google.com in: Personal or Work?"
    assert out["profiles"] == ["Personal", "Work"] and "open_browser_profile" in out["error"] and opened == []


def test_one_profile_only_just_opens(monkeypatch, opened):
    from app.tools import browser

    monkeypatch.setattr(browser, "default_browser", lambda: "edge")
    monkeypatch.setattr(browser, "_profiles_to_ask", lambda name: ["Personal"])
    assert asyncio.run(browser.open_website("Gmail"))["browser"] == "edge" and opened == [("new", "edge")]


def test_the_profile_question_is_said_without_the_ai():
    r = Runner("open_website", answer={"error": "x", "ask_owner": "Which Edge profile should I open: A or B?"})
    assert say(brain(r), "open gmail") == ["Which Edge profile should I open: A or B?"]


def test_the_newer_windows_11_choice_wins(monkeypatch):
    import contextlib
    import sys

    places = {"UserChoiceLatest\\ProgId": "ChromeHTML", "UserChoice": "MSEdgeHTM"}

    def open_key(root, path):
        if not any(path.endswith(p) for p in places):
            raise OSError
        return contextlib.nullcontext(next(v for p, v in places.items() if path.endswith(p)))

    fake = types.SimpleNamespace(HKEY_CURRENT_USER=0, OpenKey=open_key, QueryValueEx=lambda key, value: (key, 1))
    monkeypatch.setitem(sys.modules, "winreg", fake)
    assert real_default_browser() == "chrome"
    del places["UserChoiceLatest\\ProgId"]  # older Windows: only UserChoice
    assert real_default_browser() == "edge"


# --- 24 Dec late: Settings never closed; "only close Spotify" closed VS Code too ----------------------------------

@pytest.mark.parametrize("said, tool", [
    ("Close the settings window.", "close_app"), ("close the spotify window", "close_app"),
    ("switch to the settings window", "switch_to_app"), ("go to spotify window", "switch_to_app"),
])
def test_close_a_window_is_close_not_switch(said, tool):
    assert understand(said)["tool"] == tool


@pytest.mark.parametrize("said", ["No. It doesn't close the settings service.", "it didn't close spotify",
                                  "settings isn't closing"])
def test_saying_what_went_wrong_is_no_command(said):
    assert understand(said)["tool"] == "none"


def _calls(*names):
    from app.agents.base import ToolCall

    return [ToolCall(id=str(i), name="close_app", args={"name": n}) for i, n in enumerate(names)]


def test_only_runs_the_one_named():
    from app.agents.coordinator import only_these

    both = _calls("Spotify", "VS Code")
    assert [c.args["name"] for c in only_these(both, "Then only close the Spotify.")] == ["Spotify"]
    assert [c.args["name"] for c in only_these(both, "just vs code")] == ["VS Code"]
    assert only_these(both, "yes close both") == both  # no "only": all of them
    assert only_these(both, "only the first one") == []  # "only", nothing named: ask, never all
    assert only_these(_calls("Spotify"), "only spotify") == _calls("Spotify")


def test_settings_is_closed_by_its_window_and_checked(monkeypatch):
    from app.tools import apps

    open_ = {"hwnd": 42}
    closed = []
    monkeypatch.setattr(apps, "is_windows", lambda: True)
    monkeypatch.setattr(apps, "_framed_window", lambda title: open_["hwnd"] if title == "Settings" else None)
    monkeypatch.setattr(apps, "_close_window", lambda hwnd: closed.append(hwnd) or open_.update(hwnd=None))
    monkeypatch.setattr(apps, "run", lambda *a, **k: pytest.fail("taskkill must not be used for Settings"))
    assert asyncio.run(apps.close_app("Settings")) == {"closed": "Settings"} and closed == [42]
    assert asyncio.run(apps.close_app("Settings")) == {"error": "Settings isn't open."}


def test_settings_that_stays_open_is_never_called_closed(monkeypatch):
    from app.tools import apps

    monkeypatch.setattr(apps, "is_windows", lambda: True)
    monkeypatch.setattr(apps, "_framed_window", lambda title: 42)  # it stays
    monkeypatch.setattr(apps, "_close_window", lambda hwnd: None)
    real_sleep = asyncio.sleep
    monkeypatch.setattr(apps.asyncio, "sleep", lambda s: real_sleep(0))
    assert asyncio.run(apps.close_app("Settings")) == {"error": "Settings didn't close."}
