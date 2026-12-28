"""28 Dec: the screen shows the work until it's done, and Jarvis hears the owner's own words better. All faked."""

from __future__ import annotations

import asyncio
import time

import pytest

from app.agents import narrate, progress, recent
from app.contracts import CallContext, Turn
from app.desktop import follow_up, learned, misheard, wakeword, whatsapp_local, widget
from app.desktop.offline import OfflineFallbackBrain
from app.tools import profiles
from app.voice import kokoro_voice


@pytest.fixture(autouse=True)
def nobody_listens(monkeypatch):
    monkeypatch.setattr(progress, "LISTENERS", [])


# ---- the screen --------------------------------------------------------------------------------

def test_every_step_reaches_the_screen_also_the_unsaid_ones():
    seen, said = [], []
    stop = progress.listen(lambda kind, text: seen.append((kind, text)))
    n = narrate.Narrator("te-IN", lambda text, lang: said.append(text))
    n("play_youtube", {"query": "lofi"})
    n("browser_control", {"action": "back"})
    assert seen == [("step", "Finding lofi on YouTube."), ("step", "Browser control…")] and said == []
    stop()
    n("open_app", {"name": "Chrome"})
    assert len(seen) == 2


def test_a_broken_screen_never_breaks_the_work():
    def broken(kind, text):
        raise RuntimeError("no display")

    progress.listen(broken)
    progress.emit("step", "x")


@pytest.mark.parametrize("state, busy, seconds, label", [
    ("idle", 0, 50, "Ready"),
    ("responding", 0, 1, "Working on it…"),
    ("responding", 0, 5.4, "Working on it… · 5 s"),
    ("idle", 1, 12, "Still working in the background · 12 s"),  # it hid itself here: "it said it will but didn't"
    ("idle", 2, 12, "Still working in the background · 12 s (2 jobs)"),
    ("listening", 1, 12, "Listening…"),
])
def test_what_the_top_line_says(state, busy, seconds, label):
    assert widget.state_label(state, busy, seconds)[0] == label


def test_widget_lines_for_steps():
    assert widget.describe("step", "Opening Chrome.") == ("doing", "Opening Chrome.")
    assert widget.describe("busy", "1") == ("busy", "1")


def test_the_widget_stays_until_the_background_work_is_done(monkeypatch):
    pytest.importorskip("tkinter")
    monkeypatch.setattr(widget, "POSITION", (-3000, -3000))
    monkeypatch.setattr(widget, "HIDE_AFTER_MS", 150)
    monkeypatch.setattr(widget, "watch_tool_logs", lambda w: None)
    win = widget.Widget(auto_hide=True).start()
    if not win.available:
        pytest.skip("no display")

    def shown() -> str:
        box = {}
        win._root.after(0, lambda: box.update(state=win._root.state()))
        until = time.monotonic() + 2
        while "state" not in box and time.monotonic() < until:
            time.sleep(0.02)
        return box.get("state", "?")

    for event in (("state", "responding"), ("busy", "1"), ("state", "idle")):
        win.status(*event)
    time.sleep(0.8)
    assert shown() == "normal"
    win.status("busy", "0")
    time.sleep(0.8)
    assert shown() == "withdrawn"
    win._root.after(0, win._root.quit)


# ---- "what are you doing?" -----------------------------------------------------------------------

@pytest.mark.parametrize("said, asks", [
    ("What are you doing?", True), ("Jarvis, is it done yet?", True), ("are you still there", True),
    ("How long will it take?", True), ("ఏం చేస్తున్నావ్", True), ("हो गया क्या?", True),
    ("what are you doing tomorrow", False), ("is it raining", False), ("and open Chrome", False), ("done", False),
])
def test_asking_how_it_goes(said, asks):
    assert narrate.asks_how_it_goes(said) is asks


def test_the_report_names_the_step_and_the_seconds():
    now = [0.0]
    n = narrate.Narrator("en-IN", lambda text, lang: None, clock=lambda: now[0])
    now[0] = 12.7
    assert n.report() == "Still on it. 12 seconds so far."
    n("play_youtube", {"query": "lofi"})
    assert n.report() == "Still on it. Finding lofi on YouTube. 12 seconds so far."


def test_long_silence_is_broken_twice_at_most(monkeypatch):
    from app.agents.coordinator import CoordinatorBrain

    monkeypatch.setattr(narrate, "STILL_AFTER", 0.05)
    said = []

    async def go():
        n = narrate.Narrator("en-IN", lambda text, lang: said.append(text))
        n.go_live("On it.")
        task = asyncio.create_task(asyncio.sleep(0.6))
        await asyncio.wait_for(CoordinatorBrain._keep_company(task, n), 2)
        await task

    asyncio.run(go())
    assert said == ["Still working on it."] * narrate.STILL_TIMES


# ---- hearing: words the owner taught ----------------------------------------------------------------

@pytest.mark.parametrize("said, kind, heard, means", [
    ("I said lofi music, not lovely music.", "correct", "lovely music", "lofi music"),
    ("No, I said lofi music not lovely music", "correct", "lovely music", "lofi music"),
    ("When you hear lovely music, I mean lofi music", "teach", "lovely music", "lofi music"),
    ("Forget the word lovely music", "forget", "lovely music", ""),
    ("Forget the words you learned", "forget_all", "", ""),
    ("What words have you learned?", "list", "", ""),
])
def test_teaching_a_word(said, kind, heard, means):
    assert learned.parse(said) == learned.Said(kind, heard, means)


@pytest.mark.parametrize("said", [
    "I said close, not open", "I said yes, not no", "I said 40, not 60", "I said volume down, not volume up",
    "when you hear stop, I mean yes", "I said hello, not goodbye", "I said open Chrome",
    "when you hear jumbo rocket, I mean yes", "I said forty, not sixty",
])
def test_what_can_never_be_taught_away(said):
    assert learned.parse(said) is None


def test_taught_words_are_put_right_inside_a_sentence_confirmed_ones_only_whole():
    assert learned.learn("lovely music", "lofi music")
    assert learned.learn("same brake thing", "open brave", anywhere=False)
    assert learned.fix("Play Lovely music on YouTube") == "Play lofi music on YouTube"
    assert learned.fix("play lovely musical") == "play lovely musical"
    assert learned.fix("Same brake thing.") == "open brave"
    assert learned.fix("what is the same brake thing") == "what is the same brake thing"
    assert learned.forget("lofi music") == 1 and learned.known() == [("same brake thing", "open brave")]


class Primary:
    """The AI: remembers what it was asked."""

    def __init__(self):
        self.asked = []

    async def respond(self, ctx, history, text):
        self.asked.append(text)
        yield "ok"


def talk(brain, text, history=()):
    ctx = CallContext(call_id="local-1", direction="local", language="en-IN", from_number="", to_number="")

    async def go():
        return "".join([str(o) async for o in brain.respond(ctx, list(history), text)])

    return asyncio.run(go())


@pytest.fixture
def brain(monkeypatch):
    async def online():
        return True

    return OfflineFallbackBrain(Primary(), is_online=online)


def test_a_correction_does_the_last_request_again_as_meant(brain):
    talk(brain, "I said lofi beats for coding, not lovely bits for coding",
         [Turn(role="user", text="Tell me about lovely bits for coding"), Turn(role="assistant", text="Sure.")])
    assert brain.primary.asked == ["Tell me about lofi beats for coding"]
    assert "lofi beats for coding" in talk(brain, "what words have you learned")


def test_a_persons_name_is_never_learned_away(brain, monkeypatch):
    from app.tools import whatsapp

    monkeypatch.setattr(whatsapp, "known_chats", lambda: ["Nikhil"])
    talk(brain, "I said Nithin, not Nikhil")
    assert learned.known() == []


@pytest.mark.parametrize("heard, meant", [
    ("Play offline music in YouTube.", "Play lofi music in YouTube."),  # 28 Dec
    ("play low five music", "play lofi music"), ("Play low key songs.", "Play lofi songs."),
    ("Play offline music", "Play offline music"),  # Spotify's downloads
    ("what is offline music", "what is offline music"),
])
def test_lofi(brain, heard, meant):
    assert brain._as_meant(heard) == meant


# ---- "send the link to ..." ---------------------------------------------------------------------------

@pytest.mark.parametrize("said, name", [
    ("Send the link to Nithin in WhatsApp. It has Nithin Home.", "Nithin Home"),  # 28 Dec
    ("send the link to Nithin in WhatsApp", "Nithin"), ("share the video link with Ravi", "Ravi"),
    ("send Ravi the link", "Ravi"),
])
def test_the_link_is_a_link(said, name):
    assert follow_up.parse(said) == follow_up.Follow("link_to", name)
    assert whatsapp_local.parse(said) is None  # never the words "the link"


def test_the_last_videos_link_is_sent_and_asked_about_by_name(brain):
    recent.put("link", {"url": "https://www.youtube.com/watch?v=abc", "of": "lofi music"})
    asked = talk(brain, "Send the link to Nithin in WhatsApp. It has Nithin Home.")
    assert asked == "Should I send the YouTube link for lofi music to Nithin Home on WhatsApp?"
    waiting = brain.whatsapp()._waiting["local-1"].request
    assert waiting.text == "https://www.youtube.com/watch?v=abc" and brain.primary.asked == []


def test_without_a_link_the_ai_decides(brain):
    talk(brain, "send the link to Nithin in WhatsApp")
    assert brain.primary.asked == ["send the link to Nithin in WhatsApp"]


# ---- names, hints and the wake word ----------------------------------------------------------------------

def person(name):
    return {"name": name, "account": "", "email": "", "folder": name, "used": 0.0}


def test_a_misheard_profile_name():
    found = [person(n) for n in ("Work", "Surya", "Meera", "Tarun")]
    assert [p["name"] for p in profiles.match(found, "the survey profile")] == ["Surya"]
    assert profiles.match(found, "my facebook profile") == []
    assert profiles.match([person("Surya"), person("Suriya")], "survey") == []  # two of them: asked


def test_profile_names_are_hinted_never_an_address(monkeypatch):
    monkeypatch.setattr(profiles, "_spoken", {"at": float("-inf"), "names": []})
    monkeypatch.setattr(profiles, "profiles", lambda b: [person(n) for n in ("Surya", "a@b.com", "vbit.ac.in")])
    assert profiles.spoken_names(("chrome",)) == ["Surya profile"]


def test_own_words_come_before_the_commands():
    hints = misheard.hint_words(["Ravi"], ["Naukri"], ["Nithin home"], ["Surya profile"])
    assert hints[:4] == ["Nithin home chat", "Ravi", "Surya profile", "lofi music"]
    assert len(hints) <= misheard.MOST_HINTS


@pytest.mark.parametrize("heard, peak, again, strong, wakes", [
    ("jar is", 0.80, False, 1, True), ("jar is", 0.3, False, 0, False), ("the jar is", 0.8, False, 1, False),
    ("is", 0.97, True, 2, True), ("", 0.63, True, 2, True),
    ("", 0.99, False, 3, False), ("", 0.63, True, 1, False), ("charles is this", 0.9, True, 3, False),
])
def test_said_a_second_time_it_wakes(heard, peak, again, strong, wakes):
    assert wakeword.is_wake(heard, peak, again=again, strong=strong) is wakes


# ---- Kokoro --------------------------------------------------------------------------------------------------

class Model:
    def __init__(self, clock, takes):
        self.clock, self.takes = clock, takes

    def create(self, text, voice, lang):
        self.clock[0] += self.takes
        return [0.0] * 24000, 24000  # one second of speech


@pytest.mark.parametrize("takes, used", [(0.2, True), (1.2, False)])
def test_kokoro_only_speaks_where_it_is_fast(takes, used):
    now = [0.0]
    k = kokoro_voice.KokoroFirst(load=lambda: Model(now, takes), clock=lambda: now[0])
    assert k.try_it() is used and (k.model is not None) is used


def test_kokoro_is_off_unless_asked_for(monkeypatch):
    monkeypatch.delenv("KOKORO_VOICE", raising=False)
    assert kokoro_voice.chosen() == "" and type(kokoro_voice.speech()) is kokoro_voice.PiperSpeech
    monkeypatch.setenv("KOKORO_VOICE", "on")
    assert kokoro_voice.chosen() == "am_michael"
