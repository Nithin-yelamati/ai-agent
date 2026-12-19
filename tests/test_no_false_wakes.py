# ruff: noqa: E501  (tables of phrases)
"""The owner's log of 19 Dec 2026, 14:45-14:53: waking by itself, a song nobody asked for, scrolling that went to the browser,
"Mommy" saved as "Mummy", and "Sent" for a message that hadn't gone. No window, key, mouse or network is touched."""

from __future__ import annotations

import asyncio
import types

import pytest

from app.agents.base import ANSWERING, SAID, Tool, params, said_for
from app.agents.coordinator import WORKING_IN, may_approve
from app.contracts import CallContext, Turn
from app.desktop import offline, wakeword, workplace
from app.desktop.assistant import State, addressed_to_jarvis
from app.desktop.offline_brain import LocalFirst
from app.desktop.whatsapp_local import parse
from app.tools import browser, keyboard, screen, whatsapp, windows
from app.voice.stt import Transcript
from tests.test_agents import ScriptedLLM, call
from tests.test_agents import say as ai_says
from tests.test_coordinator import brain as build
from tests.test_coordinator import local
from tests.test_desktop import make, until
from tests.test_part1_bugs import REAL_SCROLL, Ai
from tests.test_share_files import Hears
from tests.test_social import whatsapp_app, words  # noqa: F401  (a fixture)


def run(coro):
    return asyncio.run(coro)


# ---- "hey Jarvis" ---------------------------------------------------------------------------------------------------

FRAME = b"\x01\x00" * 1280


def detector(monkeypatch, scores, hears):
    pytest.importorskip("numpy")  # with the laptop extras (requirements-desktop.txt), not in CI
    left, asked = list(scores), []
    model = types.SimpleNamespace(predict=lambda pcm: {"hey_jarvis": left.pop(0)}, reset=lambda: None)
    monkeypatch.setattr(wakeword.OpenWakeWordDetector, "_load", lambda self, *a: model)

    def confirm(pcm):
        asked.append(len(pcm))
        return hears
    d = wakeword.OpenWakeWordDetector("hey_jarvis", 0.3, confirm=confirm)
    return d, asked, [d.process(FRAME) for _ in range(len(scores))]


def test_a_clear_hey_jarvis_wakes_without_a_second_look(monkeypatch):
    _, asked, woke = detector(monkeypatch, [0.1, 0.4, 0.8, 0.9, 1.0, 0.99, 0.9, 0.2], False)
    assert woke == [False] * 5 + [True, False, False] and asked == []


@pytest.mark.parametrize("hears, wakes", [(True, True), (False, False), (None, False)])
def test_a_weak_one_is_listened_to_again(monkeypatch, hears, wakes):
    _, asked, woke = detector(monkeypatch, [0.0, 0.35, 0.45, *[0.0] * 10], hears)
    # turned down, it is looked at twice more: the score often falls before "Jarvis" is said to its end
    assert any(woke) is wakes and len(asked) == (3 if hears is False else 1) and asked[0] <= wakeword.KEEP_BYTES


def test_a_quiet_one_is_looked_at_too(monkeypatch):
    """20 Dec: "I have to shout 3 to 4 times": scores under 0.3 were never even looked at."""
    assert any(detector(monkeypatch, [0.0, 0.1, 0.15, 0.0, 0.0], True)[2])
    assert detector(monkeypatch, [0.0, 0.04, 0.05, 0.0, 0.0], True)[1] == []  # plain talk costs nothing


def test_heard_at_the_second_look(monkeypatch):
    answers = iter([False, True])
    d, _, _ = detector(monkeypatch, [], True)
    scores = iter([0.4, 0.0, 0.0, 0.0, 0.0, 0.0])
    d._model.predict, d.confirm = lambda pcm: {"hey_jarvis": next(scores)}, lambda pcm: next(answers)
    assert [d.process(FRAME) for _ in range(6)] == [False, False, False, False, True, False]


@pytest.mark.parametrize("heard, peak, wakes", [
    ("hey jarvis", 0.1, True), ("hey jar is", 0.43, True), ("[unk] hey jar is", 0.2, True), ("hey jar", 0.4, True), ("jarvis", 0.5, True),
    ("jarvis", 0.1, False), ("the jar is", 0.5, False), ("hey jar this", 0.5, False), ("java is", 0.9, False), ("hey charles", 0.6, False), ("", 0.9, False)])
def test_what_counts_as_hey_jarvis(heard, peak, wakes):
    assert wakeword.is_wake(heard, peak) is wakes


def test_said_twice_in_a_row_it_is_meant():
    assert wakeword.is_wake("hey john", 0.4, again=True) and not wakeword.is_wake("hey john", 0.4)
    assert not wakeword.is_wake("service is", 0.4, again=True) and not wakeword.is_wake("hey", 0.1, again=True)


def test_the_second_try_wakes(monkeypatch):
    pytest.importorskip("numpy")
    monkeypatch.setattr(wakeword, "_hear", lambda pcm: "hey job")
    scores = iter([0.4, *[0.0] * 8, 0.4, *[0.0] * 8])
    monkeypatch.setattr(wakeword.OpenWakeWordDetector, "_load", lambda self, *a: types.SimpleNamespace(
        predict=lambda pcm: {"hey_jarvis": next(scores)}, reset=lambda: None))
    d = wakeword.OpenWakeWordDetector("hey_jarvis", 0.3)
    woke = [d.process(FRAME) for _ in range(18)]
    assert not any(woke[:9]) and any(woke[9:])


def test_without_the_offline_model_two_strong_moments_are_needed(monkeypatch):
    assert any(detector(monkeypatch, [0.6, 0.9, 0.0], None)[2]) and not any(detector(monkeypatch, [0.0, 0.9, 0.0], None)[2])


def test_what_is_said_right_after_it_is_not_lost(monkeypatch):
    d, _, woke = detector(monkeypatch, [0.6, 1.0, 0.9, 0.8], True)
    assert woke[-1] and d.said_after == [FRAME, FRAME]  # since its best moment

    async def scenario():
        a, stt, *_ = make(beeps=False)
        await a.on_wake(d.said_after)
        assert bytes(stt.session.audio) == FRAME * 2
        await a.close()
    run(scenario())


# ---- a stray word after a reply ----------------------------------------------------------------------------------------

@pytest.mark.parametrize("said, ours", [
    ("Love", False), ("Don't", True), ("hmm the", False), ("Pay", False), ("రా ఇటు", False), ("अरे यार", False), ("S", True), ("no", True), ("scroll up", True), ("thanks", True),
    ("open chrome", True), ("what's that?", True), ("volume up", True), ("పెంచు", True), ("ఎవరు", True), ("now go to b g m ultra squad chart", True), ("tell me more", True), ("okay bye", True)])
def test_stray_words_are_not_for_jarvis(said, ours):
    assert addressed_to_jarvis(said) is ours


def test_a_stray_word_goes_nowhere_but_an_answer_does():
    async def scenario(reply):
        brain = Hears(reply)
        a, stt, *_ = make(brain=brain, barge_in=True, beeps=False, followup_seconds=5)
        await a.on_wake()
        await stt.session.on_event(Transcript("stay here please.", is_final=True, speech_final=True))
        await until(lambda: a.state is State.LISTENING and a._responding is None and a._said_now)
        a._echo_until = 0.0
        await stt.session.on_event(Transcript("Love", is_final=True, speech_final=True))
        await asyncio.sleep(0.03)
        await a.close()
        return brain.heard
    assert run(scenario("I'll stay right here.")) == ["stay here please."]
    assert run(scenario("What should I play?")) == ["stay here please.", "Love"]  # asked: one word is enough


def test_no_song_unless_one_is_asked_for():
    SAID.set("Love")
    ANSWERING.set(False)
    assert "didn't ask" in said_for("play_youtube")
    ANSWERING.set(True)  # "What should I play?" - "Love"
    assert said_for("play_youtube") is None
    ANSWERING.set(False)
    for said in ("play love songs", "బుట్ట బొమ్మ పాట పెట్టు", "arijit ka gaana chalao", "I want to listen to rahman"):
        SAID.set(said)
        assert said_for("play_youtube") is None, said


# ---- scrolling stays in the window ----------------------------------------------------------------------------------------

@pytest.fixture
def wheel(monkeypatch):
    state = {"turned": [], "pictures": [b"\x00" * 100, b"\xff" * 100]}

    async def shell(script, timeout=15, **args):
        return types.SimpleNamespace(stdout="NOTHING")
    monkeypatch.setattr(windows, "scroll_window", REAL_SCROLL)
    monkeypatch.setattr(windows, "is_windows", lambda: True)
    monkeypatch.setattr("app.tools._shell.powershell", shell)
    monkeypatch.setattr(windows, "_front", lambda: windows.Front(1, "WhatsApp", "w"))
    monkeypatch.setattr(windows, "WHEEL_SETTLE", 0)
    monkeypatch.setattr(screen, "_window_box", lambda: (0, 0, 1000, 800))
    monkeypatch.setattr(windows, "_wheel", lambda box, across, notches: state["turned"].append((across, notches)))
    monkeypatch.setattr(windows, "_picture", lambda box, across: state["pictures"].pop(0))
    return state


def test_whatsapp_is_scrolled_with_the_wheel_over_the_chat(wheel):
    assert run(windows.scroll_window("up")) == {"scrolled": "up"} and wheel["turned"] == [(0.65, 5)]
    wheel["pictures"] = [b"\x10" * 100] * 2
    assert "bottom already" in run(windows.scroll_window("down"))["error"] and wheel["turned"][-1] == (0.65, -5)


@pytest.mark.parametrize("said, way", [
    ("Now scroll down.", "down"), ("scroll up", "up"), ("scroll up in WhatsApp", "up"), ("Scroll the WhatsApp window.", "down"), ("scroll down the chat", "down"), ("scroll up a little more", "up"),
    ("scroll down a bit", "down"), ("keep scrolling", "down"), ("scroll this window down", "down")])
def test_scroll_said_many_ways_stays_in_the_window(monkeypatch, said, way):
    did = []

    async def scroll(direction="down"):
        did.append(direction)
        return {"error": "There's nothing to scroll in this window."}

    async def control(*a, **k):
        raise AssertionError("went to the browser")
    monkeypatch.setattr(windows, "scroll_window", scroll)
    monkeypatch.setattr(browser, "browser_control", control)
    WORKING_IN.set("WhatsApp, the chat with Amma")
    assert run(offline.handle(said, fast_only=True)) and did == [way]


def test_the_ais_browser_scroll_stays_in_the_window_too(monkeypatch):
    did = []

    async def scroll(direction="down"):
        did.append(direction)
        return {"scrolled": direction}
    monkeypatch.setattr("app.tools._shell.is_windows", lambda: True)
    monkeypatch.setattr(windows, "scroll_window", scroll)
    WORKING_IN.set("WhatsApp")
    SAID.set("no don't switch the tap, scroll the whatsapp window")
    assert run(browser.browser_control("scroll_up")) == {"scrolled": "up"} and run(browser.browser_control("auto_scroll_down")) == {"scrolled": "down"}
    SAID.set("scroll the page in chrome")
    assert "isn't open" in str(run(browser.browser_control("scroll_down"))) and did == ["up", "down"]


# ---- "Mommy" is saved as "Mummy" --------------------------------------------------------------------------------------------

SEARCH, NONE = [(0, 60, 110, 200, 20, "Search or start a new chat")], [(0, 60, 110, 60, 20, "x")]
FOUND = [(0, 60, 110, 60, 20, "mummy"), (2, 120, 260, 60, 20, "Mummy")]


def test_another_spelling_is_opened_but_asked_about_before_sending(whatsapp_app, monkeypatch):  # noqa: F811
    def show(*screens):
        left = [words(s) for s in screens]
        monkeypatch.setattr(screen, "_words", lambda: asyncio.sleep(0, left.pop(0) if len(left) > 1 else left[0]))
    show(SEARCH, NONE, FOUND)
    assert run(whatsapp.read_whatsapp("mommy"))["opened_chat"] == "Mummy" and whatsapp.opened["chat"] == "Mummy"
    show(SEARCH, NONE, FOUND)
    out = run(whatsapp.send_whatsapp_to("mommy", "hi"))
    assert out["did_you_mean"] == ["Mummy"] and ("enter",) not in whatsapp_app
    assert whatsapp.other_spellings("ravi") == [] and whatsapp.other_spellings("Dad")[0] == "daddy"


@pytest.fixture
def talk(monkeypatch):
    did, answers = [], {}

    async def online():
        return True

    async def none(*a):
        return None
    ai = Ai("(AI)")
    brain = offline.OfflineFallbackBrain(LocalFirst(ai, chat=none), is_online=online)
    monkeypatch.setattr("app.tools._shell.is_windows", lambda: True)
    monkeypatch.setattr(workplace, "_front", lambda: workplace.Window(1, "WhatsApp", "whatsapp.root.exe"))
    monkeypatch.setattr(workplace, "_last_input", lambda: 1)

    async def tool(tool_name, /, **args):
        did.append((tool_name, args))
        return answers.get(args.get("name"), {"opened_chat": args.get("name"), "sent_whatsapp_to": args.get("name")})
    brain.whatsapp()._run = tool
    history = []

    def say(text):
        ctx = CallContext(call_id="c", direction="local", language="en-IN", from_number="local", to_number="local")

        async def go():
            return "".join([x async for x in brain.respond(ctx, list(history), text)])
        reply = run(go())
        history.extend([Turn("user", text), Turn("assistant", reply)])
        return reply
    return types.SimpleNamespace(say=say, did=did, ai=ai, answers=answers)


def test_the_name_said_again_or_spelled_out_is_the_name(talk):
    talk.answers["mommy"] = {"error": "There's no WhatsApp chat called 'mommy'. Say the name as it is saved, or the number."}
    assert "no WhatsApp chat called" in talk.say("Now open mommy chat in WhatsApp.")
    assert talk.say("No. M u m m y, mommy.") == "Opened the chat with Mummy."
    assert talk.did[-1] == ("read_whatsapp", {"name": "Mummy"}) and talk.ai.said == []


@pytest.mark.parametrize("said, name", [
    ("Open BGMI Ultra Squad Chart. In WhatsApp.", "BGMI Ultra Squad"), ("now go to b g m ultra squad chart", "bgm ultra squad"), ("Open mummy chart", "mummy"), ("switch to daddy chat", "daddy")])
def test_chart_is_chat_in_whatsapp(talk, said, name):
    assert talk.say(said) == f"Opened the chat with {name}." and talk.did[-1][1] == {"name": name} and talk.ai.said == []


def test_chart_is_a_chart_elsewhere():
    assert parse("open sales chart") is None
    place = offline.OfflineFallbackBrain(Ai("x"))
    assert place._as_meant("open sales chart") == "open sales chart" and place._as_meant("open downloads folder in File Explorer") == "open downloads folder"


# ---- never "Sent" for what didn't go, never a yes out of something else --------------------------------------------------------

def test_sent_is_not_said_when_the_send_failed():
    async def send(name, text):
        return {"error": "There's no WhatsApp chat called 'Mommy'."}

    b = build(ScriptedLLM(call(("send_whatsapp_to", {"name": "Mommy", "text": "hi"})), ai_says("Sent that message to Mommy.")), agents=[])
    b.tool_search = False
    b._coordinator = b._build([], [Tool("send_whatsapp_to", "s", params(["name", "text"], name={"type": "string"}, text={"type": "string"}), send)])

    async def go():
        return "".join([x async for x in b.respond(local(), [], "send hi to mommy")])
    assert run(go()) == "I couldn't do that: There's no WhatsApp chat called 'Mommy'."


@pytest.mark.parametrize("said, may", [("Open mummy chart m u m m y mommy", False), ("play a song", False), ("send it", True), ("Send that video.", True), ("okay go ahead", True), ("open it and send", False)])
def test_a_new_request_is_not_a_yes(said, may):
    assert may_approve(said) is may


def test_keyboard_is_untouched():
    assert keyboard.VK_RETURN == 0x0D
