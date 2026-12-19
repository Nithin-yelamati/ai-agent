# ruff: noqa: E501  (tables of phrases)
"""The owner's log of 19 Dec 2026: claims of things that never happened, "switch tab", two commands in one breath, the
413s, noise taken as a message, and "Okay. I'm an explorer." Nothing here touches a window, a key or the network."""

from __future__ import annotations

import asyncio
import json
import types

import pytest

from app.agents import compact, honesty
from app.agents.backup_llm import BackupLLM, NoBackup, Provider
from app.agents.base import LLMMessage, Tool, ToolCall, params
from app.agents.coordinator import OUT_FOR_TODAY, clear_answer, only_noise
from app.brain.learning import statements
from app.contracts import CallContext, Turn
from app.desktop import offline, offline_chat
from app.desktop.compound import split
from app.desktop.offline_brain import LocalFirst
from app.desktop.whatsapp_local import parse
from app.desktop.window_words import window_command
from app.tools import windows

REAL_SCROLL = windows.scroll_window  # conftest replaces it in every test


def run(coro):
    return asyncio.run(coro)


# ---- 1. never claim what didn't happen ----------------------------------------------------------------------

@pytest.mark.parametrize("reply", [
    "Okay, I’ve switched tabs.", "Okay, I’m running diagnostics now.", "I've opened Chrome.", "Opened WhatsApp.", "Sent it to Ravi.",
    "Deleted the file.", "I have sent the message.", "Sure, closing it now.", "The message has been sent.", "Done.", "Yes. Restarted the laptop.",
    "క్రోమ్ ఓపెన్ చేశాను.", "गाना चला दिया।"])
def test_a_claim_with_nothing_run_is_replaced(reply):
    said = honesty.honest(reply, "switch tab", {}, "en-IN")
    assert said == honesty.NOT_DONE["en-IN"]
    assert honesty.honest(reply, "switch tab", {"switch_tab": {"error": "no"}}, "te-IN") == honesty.NOT_DONE["te-IN"]
    assert honesty.honest(reply, "switch tab", {"find_tool": {"tools": []}}, "en-IN") != reply
    assert honesty.honest(reply, "switch tab", {"tab_control": {"tab": "next"}}, "en-IN") == reply  # it really ran


@pytest.mark.parametrize("reply, said", [
    ("Delhi is the capital of India.", "capital of india"), ("Should I send it to Ravi?", "send hi to ravi"), ("I can't do that yet.", "book a cab"),
    ("Yes, I opened Chrome a minute ago.", "did you open chrome?"), ("The bank opens at 10.", "when does the bank open"),
    ("I'm fine, sir. How are you?", "how are you"), ("నేను బాగున్నాను.", "ఎలా ఉన్నావు"), ("I didn't find a file by that name.", "find my resume")])
def test_ordinary_answers_are_left_alone(reply, said):
    assert honesty.honest(reply, said, {}, "en-IN") == reply


@pytest.mark.parametrize("said", ["switch tab.", "Check diagnostics.", "Okay. Time switched back.", "run a scan", "minimise the window", "Open.", "go to the next page",
                                  "టాబ్ మార్చు", "टैब बदलो", "connect my headphones", "read this"])
def test_the_small_chat_model_never_gets_a_request(monkeypatch, said):
    monkeypatch.setenv("OFFLINE_CHAT", "on")
    assert run(offline_chat.reply(said, "en-IN", ask=lambda s, t: pytest.fail("asked"))) is None


def test_and_what_it_claims_is_not_said(monkeypatch):
    monkeypatch.setenv("OFFLINE_CHAT", "on")
    for claim in ("Okay, I’ve switched tabs.", "Okay, I’m running diagnostics now."):
        assert run(offline_chat.reply("hello there", "en-IN", ask=lambda s, t, c=claim: c)) is None
    assert run(offline_chat.reply("how are you", "en-IN", ask=lambda s, t: "I'm fine, sir.")) == "I'm fine, sir."


# ---- the brain at the laptop ---------------------------------------------------------------------------------

class Ai:
    """The real brain: answers `reply`; has the tools in `runner`."""

    def __init__(self, reply, runner=None):
        self.said, self.reply, self.coordinator = [], reply, runner or types.SimpleNamespace(tools={})
        self.call_llm = self.llm = None
        self._inboxes = {}

    def _get_pending(self, call_id):
        return None

    async def respond(self, ctx, history, text):
        self.said.append(text)
        yield self.reply


class Runner:
    def __init__(self, *names):
        self.tools, self.ran = {n: Tool(n, "t", params(), lambda **kw: {}) for n in names}, []

    async def _execute(self, call):
        self.ran.append((call.name, call.args))
        return {"ok": True, "opened": call.args.get("name", "")}


@pytest.fixture
def laptop(monkeypatch):
    """What window_words.run would do, recorded; the AI answers "(AI)" unless told otherwise."""
    done = []

    async def record(kind, args):
        done.append((kind, args.get("action") or args.get("name"), *([args["number"]] if "number" in args else [])))
        return results.pop(0) if results else {"ok": True}

    async def online():
        return True

    async def no_wait(seconds):
        return None

    async def no_chat(text, language, owner):
        return None

    results: list = []
    monkeypatch.setattr("app.desktop.window_words.run", record)
    monkeypatch.setattr("app.tools._shell.session_locked", lambda: False)
    monkeypatch.setattr(offline, "BETWEEN_STEPS", 0)

    def make(reply="(AI)", runner=None):
        ai = Ai(reply, runner)
        brain = offline.OfflineFallbackBrain(LocalFirst(ai, chat=no_chat), is_online=online)
        return brain, ai

    def say(brain, text, language="en-IN"):
        ctx = CallContext(call_id="c", direction="local", language=language, from_number="local", to_number="local")

        async def go():
            return [x async for x in brain.respond(ctx, [], text)]
        return " ".join("".join(run(go())).split())

    return types.SimpleNamespace(make=make, say=say, done=done, results=results)


def test_switch_tab_needs_no_ai_and_is_said_only_when_it_happened(laptop):
    brain, ai = laptop.make()
    assert laptop.say(brain, "switch tab.") == "Switched the tab."
    assert laptop.say(brain, "టాబ్ మార్చు", "te-IN") == "టాబ్ మార్చాను."
    assert laptop.say(brain, "टैब बदलो", "hi-IN") == "टैब बदल दिया।"
    laptop.results.append({"error": "I pressed the keys, but the tab didn't change. Maybe it's the only tab."})
    assert laptop.say(brain, "next tab").startswith("I pressed the keys, but the tab didn't change.")
    assert laptop.done == [("tab", "next")] * 4 and ai.said == []


def test_closing_a_tab_asks_first(laptop):
    brain, ai = laptop.make()
    assert laptop.say(brain, "close tab") == "Close this tab?" and laptop.done == []
    assert laptop.say(brain, "no") == "Okay, I left it open." and laptop.done == []
    laptop.say(brain, "close this tab")
    assert laptop.say(brain, "yes") == "Closed the tab." and laptop.done == [("tab", "close")]
    assert laptop.say(brain, "yes") == "(AI)" and len(laptop.done) == 1  # once


def test_a_request_no_ai_could_do_says_so_and_okay_is_just_okay(laptop):
    brain, _ = laptop.make(OUT_FOR_TODAY["en-IN"])
    assert laptop.say(brain, "book a cab to the airport") == \
        "I couldn't do that right now, sir: my online AI is at its limit. Quick commands still work."
    for said in ("No.", "Okay.", "Stop."):
        assert laptop.say(brain, said) in ("Okay.", "I wasn't scrolling.", "Stopped.")
    assert laptop.say(brain, "what is the capital of peru") == OUT_FOR_TODAY["en-IN"]  # a question, not a request
    telugu, _ = laptop.make(OUT_FOR_TODAY["te-IN"])
    assert laptop.say(telugu, "నా ఫైల్ ప్రింట్ చెయ్యి", "te-IN") == honesty.AT_LIMIT["te-IN"]


# ---- 2. tabs, windows: the words (the table of 79 is in brain/dataset) and the checks -------------------------

@pytest.mark.parametrize("said, want", [
    ("switch tab", ("tab", {"action": "next"})), ("previous tab", ("tab", {"action": "previous"})), ("new tab", ("tab", {"action": "new"})),
    ("tab 3", ("tab", {"action": "go_to", "number": 3})), ("reopen tab", ("tab", {"action": "reopen"})),
    ("switch back", ("window", {"action": "switch"})), ("switch tab to gmail", ("tab_to", {"name": "gmail"})),
    ("minimise", ("window", {"action": "minimize"})), ("snap left", ("window", {"action": "snap_left"})),
    ("show desktop", ("window", {"action": "show_desktop"})), ("task view", ("window", {"action": "task_view"})),
    ("new virtual desktop", ("window", {"action": "new_desktop"})), ("open downloads", ("folder", {"name": "downloads"})),
    ("టాబ్ క్లోజ్ చెయ్యి", ("tab", {"action": "close"})), ("విండో మినిమైజ్ చెయ్యి", ("window", {"action": "minimize"})),
    ("డెస్క్‌టాప్ చూపించు", ("window", {"action": "show_desktop"})), ("డౌన్‌లోడ్స్ ఓపెన్ చెయ్యి", ("folder", {"name": "downloads"})),
    ("अगले टैब पर जाओ", ("tab", {"action": "next"})), ("विंडो बदलो", ("window", {"action": "switch"})), ("डाउनलोड्स खोलो", ("folder", {"name": "downloads"})),
    ("open chrome", None), ("play a new song", None), ("go back", None), ("what is a tab", None), ("tablet price", None)])
def test_the_words(said, want):
    assert window_command(said) == want


@pytest.fixture
def screen(monkeypatch):
    """A pretend screen: pressing keys calls `on_keys(keys)`, which may change `state.front`."""
    state = types.SimpleNamespace(front=windows.Front(1, "Inbox - Gmail - Brave", "Chrome"), keys=[], on_keys=lambda keys: None, exe="brave.exe")

    async def press(*keys):
        state.keys.append(keys)
        state.on_keys(keys)

    async def browser(name):
        return "brave"

    monkeypatch.setattr(windows, "is_windows", lambda: True)
    monkeypatch.setattr(windows, "_press", press)
    monkeypatch.setattr(windows, "_front", lambda: state.front)
    monkeypatch.setattr(windows, "CHANGE_WITHIN", 0.0)
    monkeypatch.setattr("app.tools._shell.foreground_exe", lambda: state.exe)
    monkeypatch.setattr("app.tools.browser._bring_browser_to_front", browser)
    return state


def becomes(state, title, kind="Chrome"):
    return lambda keys: setattr(state, "front", windows.Front(1, title, kind))


def test_tab_control_looks_whether_the_tab_changed(screen):
    screen.on_keys = becomes(screen, "YouTube - Brave")
    assert run(windows.tab_control("next")) == {"tab": "next", "now_showing": "YouTube - Brave"}
    screen.on_keys = lambda keys: None  # nothing happens
    assert "didn't change" in run(windows.tab_control("next"))["error"]
    assert "didn't change" in run(windows.tab_control("go_to", 3))["error"]
    assert screen.keys == [(0x11, 0x09), (0x11, 0x09), (0x11, ord("3"))]
    assert "Which tab" in run(windows.tab_control("go_to", 12))["error"]
    screen.on_keys = becomes(screen, "New Tab")
    assert run(windows.close_tab())["tab"] == "close"
    assert next(t for t in windows.get_tools() if t.name == "close_tab").confirm  # the AI must ask too


def test_switch_tab_to_a_name_then_an_app(screen, monkeypatch):
    from app.tools import apps, uia

    pressed = []

    async def elements(hwnd=None):
        return "Brave", [uia.Element("1", "TabItem", "YouTube"), uia.Element("2", "TabItem", "Inbox - Gmail")]

    async def press(element, hwnd=None, unless=""):
        pressed.append(element.name)
        becomes(screen, f"{element.name} - Brave")(None)

    async def to_app(name):
        return {"switched_to": "WhatsApp"} if name == "whatsapp" else {"error": "no"}

    monkeypatch.setattr(uia, "window_elements", elements)
    monkeypatch.setattr(uia, "press", press)
    monkeypatch.setattr(apps, "switch_to_app", to_app)
    assert run(windows.switch_tab_to("you tube")) == {"switched_to": "YouTube - Brave"} and pressed == ["YouTube"]
    assert run(windows.switch_tab_to("whatsapp")) == {"switched_to": "WhatsApp"}
    assert run(windows.switch_tab_to("netflix"))["error"] == "There's no tab or window called netflix."


def test_window_control_checks_what_happened(screen, monkeypatch):
    shape = [False, False, 0, 0, 800, 600]
    monkeypatch.setattr(windows, "_shape", lambda hwnd: tuple(shape))
    monkeypatch.setattr(windows, "_show", lambda hwnd, how: shape.__setitem__(0 if how == 6 else 1, True))
    assert run(windows.window_control("minimize"))["window"] == "minimize"
    assert run(windows.window_control("maximize"))["which"].startswith("Inbox")
    assert run(windows.window_control("maximize"))["already"]
    assert "didn't change" in run(windows.window_control("snap_left"))["error"]  # Win+Left did nothing
    screen.on_keys = lambda keys: shape.__setitem__(4, 400)
    assert run(windows.window_control("snap_left"))["window"] == "snap_left"
    screen.on_keys = lambda keys: None
    assert "didn't go away" in run(windows.window_control("show_desktop"))["error"]
    screen.on_keys = becomes(screen, "Program Manager", "Progman")
    assert run(windows.window_control("show_desktop")) == {"window": "show_desktop"}
    assert "no window in front" in run(windows.window_control("minimize"))["error"]


def test_switching_windows_and_desktops(screen, monkeypatch):
    from app.tools import _shell

    monkeypatch.setattr(windows, "_others", lambda front: [(7, "Notes"), (8, "Word")])
    monkeypatch.setattr(_shell, "_bring_up", lambda hwnd, title: setattr(screen, "front", windows.Front(hwnd, title, "x")) or title)
    assert run(windows.window_control("switch")) == {"window": "switch", "now_showing": "Notes"}
    monkeypatch.setattr(_shell, "_bring_up", lambda hwnd, title: "")
    monkeypatch.setattr(windows, "_others", lambda front: [(9, "Excel")])
    assert "didn't let me" in run(windows.window_control("switch"))["error"]
    monkeypatch.setattr(windows, "_others", lambda front: [])
    assert "no other window" in run(windows.window_control("switch"))["error"]
    desktops = [1]
    monkeypatch.setattr(windows, "_desktops", lambda: (desktops[0], b""))
    assert "didn't open" in run(windows.window_control("new_desktop"))["error"]
    screen.on_keys = lambda keys: desktops.__setitem__(0, 2)
    assert run(windows.window_control("new_desktop")) == {"window": "new_desktop"}


# ---- 3. two commands in one breath ----------------------------------------------------------------------------

def test_open_downloads_scroll_is_two_commands(laptop, monkeypatch):
    from app.tools import browser

    scrolled = []

    async def control(action, browser=None, number=None):
        scrolled.append(action)
        return {"scrolling": "down"}

    monkeypatch.setattr(browser, "browser_control", control)
    brain, ai = laptop.make()
    assert laptop.say(brain, "Open downloads. Scroll.").startswith("Opened Downloads. Scrolling.")
    assert laptop.done == [("folder", "downloads")] and scrolled == ["auto_scroll_down"] and ai.said == []
    laptop.say(brain, "next tab and minimise the window")
    laptop.say(brain, "కొత్త టాబ్ ఓపెన్ చేసి విండో మాక్సిమైజ్ చెయ్యి", "te-IN")
    laptop.say(brain, "नया टैब खोलो और विंडो मैक्सिमाइज करो", "hi-IN")
    assert laptop.done[1:] == [("tab", "next"), ("window", "minimize")] + [("tab", "new"), ("window", "maximize")] * 2


def test_scroll_is_for_the_window_in_front(laptop, monkeypatch):
    from app.tools import browser

    asked = []

    async def scroll(direction):
        asked.append(direction)
        return {"scrolled": direction}

    monkeypatch.setattr(browser, "_foreground_browser", lambda: None)  # File Explorer is in front
    monkeypatch.setattr(windows, "scroll_window", scroll)
    assert laptop.say(laptop.make()[0], "Open downloads. Scroll.") == "Opened Downloads. Scrolled." and asked == ["down"]


@pytest.mark.parametrize("answer, want", [("0 25.5", {"scrolled": "down", "percent": 25.5}), ("100 100", "bottom already"), ("NOTHING", "bottom already")])
def test_scroll_window_checks_it_moved(monkeypatch, answer, want):
    monkeypatch.setattr(windows, "scroll_window", REAL_SCROLL)
    async def powershell(script, timeout=15, **args):
        assert args == {"way": "Increment"}
        return types.SimpleNamespace(stdout=answer)

    monkeypatch.setattr(windows, "is_windows", lambda: True)
    monkeypatch.setattr(windows, "WHEEL_SETTLE", 0)
    monkeypatch.setattr("app.tools.screen._window_box", lambda: (0, 0, 100, 100))  # (the wheel: test_no_false_wakes.py)
    monkeypatch.setattr("app.tools._shell.powershell", powershell)
    out = run(windows.scroll_window())
    assert out == want if isinstance(want, dict) else want in out["error"]


def test_one_command_with_and_in_it_stays_whole():
    def knows(t):
        return bool(window_command(t)) or t.lower() in ("scroll", "volume up", "remind me to buy milk", "play rock")

    assert split("open downloads and volume up", knows) == ["open downloads", "volume up"]
    assert split("open downloads then next tab then scroll", knows) == ["open downloads", "next tab", "scroll"]
    for whole in ("remind me to buy milk and eggs", "remind me to buy milk and volume up", "play rock and roll", "open downloads", "open chrome and book a cab"):
        assert split(whole, knows) == [], whole


def test_folders_are_never_apps():
    from app.desktop.offline_commands import understand

    for said in ("open downloads", "Open downloads. Scroll.", "open documents", "open my desktop folder"):
        assert understand(said)["tool"] != "open_app"


def test_open_folder(monkeypatch, tmp_path):
    from app.tools import files

    opened = []
    (tmp_path / "Downloads").mkdir()
    monkeypatch.setattr(files, "_open", opened.append)
    monkeypatch.setattr(files, "known_folder", lambda n: tmp_path / n.title() if n in ("downloads", "music") else None)
    assert run(files.open_folder("downloads")) == {"opened": "Downloads"} and opened == [tmp_path / "Downloads"]
    assert "error" in run(files.open_folder("music")) and len(opened) == 1  # it isn't there


# ---- 4. the backup models: always small enough, never a wasted call ---------------------------------------------

def big_request():
    tools = [{"name": f"tool_{i}", "description": "does something very particular " * 12, "parameters": {"type": "object", "properties": {}}} for i in range(90)]
    tools += [{"name": n, "description": d, "parameters": {"type": "object", "properties": {}}} for n, d in [
        ("find_tool", "Look up more tools"), ("run_tool", "Run a tool"), ("set_bluetooth", "Turn Bluetooth on or off"), ("ask_web_agent", "Web")]]
    history = [LLMMessage(role="user" if i % 2 == 0 else "assistant", content=f"turn {i} " + "words " * 60) for i in range(20)]
    return "You are Jarvis. " * 800, [*history, LLMMessage(role="user", content='turn on bluetooth\n\nContext: {"language": "English"}')], tools


def test_a_huge_request_becomes_small():
    system, messages, tools = big_request()
    assert compact.size(system, messages, tools) > 10000
    small = compact.compact(system, messages, tools, owner="Jai", address="sir")
    assert compact.size(*small) < 2000
    names = [t["name"] for t in small[2]]
    assert {"find_tool", "run_tool", "set_bluetooth"} <= set(names) and len(names) < 10 and "ask_web_agent" not in names
    assert "Jai" in small[0] and "sir" in small[0] and len(small[1]) <= 7
    assert small[1][0].role == "user" and small[1][-1].content.startswith("turn on bluetooth")


def test_steps_of_this_request_are_kept_and_their_results_cut():
    messages = [LLMMessage(role="user", content="check my mail"), LLMMessage(role="assistant", tool_calls=[ToolCall("1", "list_emails", {})]),
                LLMMessage(role="tool", name="list_emails", tool_call_id="1", content="x" * 9000)]
    tools = [{"name": n, "description": "d", "parameters": {}} for n in ("find_tool", "list_emails", "other")]
    _, kept, sent = compact.compact("s", messages, tools)
    assert [m.role for m in kept] == ["user", "assistant", "tool"] and len(kept[2].content) < 1300
    assert "list_emails" in [t["name"] for t in sent]  # used in this request: declared
    assert compact.compact("Keep this prompt.", messages[:1], [])[0] == "Keep this prompt."  # no tools: its own job


class Server:
    def __init__(self, *answers):
        self.answers, self.models = list(answers), []

    async def get(self, url, headers):
        return types.SimpleNamespace(status_code=404)

    async def post(self, url, headers, json):
        self.models.append(json["model"])
        status, body, head = self.answers.pop(0)
        return types.SimpleNamespace(status_code=status, text=str(body), headers=head, json=lambda: body)


OK = (200, {"model": "m", "choices": [{"message": {"content": "hi"}}], "usage": {"prompt_tokens": 900, "completion_tokens": 100}}, {})


def ask(llm, text="hello"):
    return run(llm.generate(system="s", messages=[LLMMessage(role="user", content=text)], tools=[]))


def test_a_model_it_cant_fit_is_skipped_without_a_call():
    server, now = Server(OK, OK, OK), [0.0]
    p = Provider("groq", "https://g", "k", ["small", "big"], limits={"small": 300, "big": 2000})
    llm = BackupLLM([p], client=server, clock=lambda: now[0])
    ask(llm)
    assert server.models == ["big"]  # small never asked: it needs ~700
    ask(llm)  # 1000 of big's 2000 used: another fits
    with pytest.raises(NoBackup, match="left this minute"):
        ask(llm)
    assert server.models == ["big", "big"]
    now[0] = 61
    ask(llm)
    assert len(server.models) == 3


def test_limits_are_learned_and_rests_are_as_long_as_asked():
    now = [0.0]
    server = Server((413, "Request too large ... on tokens per minute (TPM): Limit 6000, Requested 8312", {}), OK,
                    (429, "slow down", {"retry-after": "7"}), (400, "tool call validation failed", {}), OK)
    p = Provider("groq", "https://g", "k", ["a", "b"])
    llm = BackupLLM([p], client=server, clock=lambda: now[0])
    ask(llm)
    assert p.limits == {"a": 6000} and server.models == ["a", "b"]
    now[0] = 61
    with pytest.raises(NoBackup):
        ask(llm)  # a: 429 for 7 s, b: 400
    now[0] = 62
    ask(llm)  # b had only misread one request: asked again at once; a still rests
    assert server.models == ["a", "b", "a", "b", "b"]


def test_find_tool_without_a_query_uses_what_was_said():
    from app.agents.base import SAID
    from app.agents.tool_search import ToolIndex, search_tools

    tools = {"set_bluetooth": Tool("set_bluetooth", "Turn Bluetooth on or off", params(), lambda: {})}
    find = search_tools(ToolIndex(tools), None)[0]
    assert "required" not in find.parameters or find.parameters["required"] == []
    token = SAID.set("turn on the bluetooth")
    try:
        assert run(find.handler())["tools"][0]["name"] == "set_bluetooth"
    finally:
        SAID.reset(token)


# ---- 5. noise is never the message --------------------------------------------------------------------------------

@pytest.mark.parametrize("said, want", [
    ("thirty seven. Yes.", True), ("Yes.", True), ("uh. yes", True), ("fitness yes", True), ("ముప్పై. అవును", True), ("कुछ। हाँ", True),
    ("thirty seven. No.", False), ("no", False), ("No. Thanks.", False), ("Fitness wants that.", None), ("no, open chrome instead", None),
    ("say yes", None), ("send it to Ravi. yes", None), ("what does yes mean", None)])
def test_yes_or_no_with_noise_around_it(said, want):
    assert clear_answer(said) is want


def test_what_counts_as_noise():
    assert only_noise("Fitness wants that.") and only_noise("thirty seven")
    for real in ("change it to tomorrow", "what does it say", "make it five", "open chrome", "", "no I meant the other one with the blue icon"):
        assert not only_noise(real), real


def test_the_ais_own_question_waits_for_the_yes_and_noise_is_not_the_message(laptop):
    """'Should I send “I will come in.” to Nithin Home?' / 'thirty seven. Yes.' -> "thirty seven" was going to be sent."""
    r = Runner("send_whatsapp_to", "send_whatsapp")
    brain, _ = laptop.make("Should I send “I will come in.” to Nithin Home?", r)
    laptop.say(brain, "I will come in. The chat. Yeah. Message.")
    assert laptop.say(brain, "thirty seven. Yes.") == "Sent it to Nithin Home."
    assert r.ran == [("send_whatsapp_to", {"name": "Nithin Home", "text": "I will come in."})]


def test_noise_is_asked_about_once_more_with_the_same_words(laptop):
    r = Runner("send_whatsapp_to")
    brain, _ = laptop.make(runner=r)
    laptop.say(brain, "send see you at 5 to Nithin on whatsapp")
    again = laptop.say(brain, "Fitness wants that.")
    assert "didn't catch that" in again and '"see you at 5"' in again and r.ran == []
    laptop.say(brain, "yes")
    assert r.ran == [("send_whatsapp_to", {"name": "Nithin", "text": "see you at 5"})]


def test_unsure_hearing_is_said_back_as_unsure(laptop, monkeypatch):
    from app.voice import stt

    monkeypatch.setitem(stt.HEARD, "confidence", 0.5)
    brain, _ = laptop.make(runner=Runner("send_whatsapp_to"))
    assert laptop.say(brain, "send hi to Nithin on whatsapp") == 'I may have misheard. I heard "hi". Should I send exactly that to Nithin?'
    monkeypatch.setitem(stt.HEARD, "confidence", 0.98)
    assert laptop.say(brain, "send hi to Nithin on whatsapp") == 'Should I send "hi" to Nithin on WhatsApp?'
    raw = {"type": "Results", "channel": {"alternatives": [{"transcript": "hi", "confidence": 0.61}]}, "is_final": True}
    assert stt.parse_deepgram_message(json.dumps(raw)).confidence == 0.61


def test_a_yes_carried_out_is_said_even_when_the_ai_then_fails():
    from app.agents.base import LLMResponse, Task, ToolLoopAgent

    class OnceThenOut:
        calls = 0

        async def generate(self, **kw):
            self.calls += 1
            if self.calls == 1:
                return LLMResponse(tool_calls=[ToolCall("1", "send_it", {})])
            raise RuntimeError("429 RESOURCE_EXHAUSTED")

    agent = ToolLoopAgent(name="a", description="d", instructions="", llm=OnceThenOut(), tools=[
        Tool("send_it", "x", params(), lambda: {"ok": True, "summary": "Sent it."}, confirm="Send?")])
    asked = run(agent.run(Task(instruction="send it")))
    out = run(agent.confirm(asked.needs_confirmation.id, True))
    assert out.ok and out.summary == "Sent it."


# ---- 6. only clear statements are remembered --------------------------------------------------------------------------

@pytest.mark.parametrize("said, clear", [
    ("I like my coffee without sugar.", True), ("My sister's name is Priya.", True), ("I go to the gym at 6 every morning", True),
    ("I work at a bank in Hyderabad.", True), ("నాకు బిర్యానీ అంటే ఇష్టం", True), ("मुझे क्रिकेट बहुत पसंद है", True),
    ("Okay. I'm an explorer.", False), ("Okay. Open File Explorer.", False), ("I will come in.", False), ("Fitness wants that.", False),
    ("I don't know.", False), ("Do I like coffee or tea?", False), ("my file", False)])
def test_what_is_worth_remembering(said, clear):
    assert bool(statements([Turn("user", said)])) is clear


def test_nothing_clear_costs_no_ai_call():
    from app.brain.learning import learn_from_conversation

    class Memory:
        store = None

    llm = types.SimpleNamespace(generate=lambda **kw: pytest.fail("asked"))
    turns = [Turn("user", "Okay. I'm an explorer."), Turn("user", "switch tab please and then the other one")]
    assert run(learn_from_conversation(turns, Memory(), llm, owner="Jai")) == []


def test_chats_opened_by_name_still_parse():
    assert parse("Open Nithin Home chat.").name == "Nithin Home"
