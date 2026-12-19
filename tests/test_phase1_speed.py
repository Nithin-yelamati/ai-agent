"""Fewer AI calls, no waiting for an AI that doesn't answer, and less memory (Jai Surya)."""

import asyncio
import os
import subprocess
import sys
import types
from types import SimpleNamespace

import pytest

from app.agents import instant
from app.agents.backup_llm import NoBackup, WithBackup
from app.agents.base import LLMMessage, LLMResponse, Tool, ToolCall, params
from app.agents.coordinator import CoordinatorBrain
from app.contracts import CallContext, Turn
from app.desktop import compound, offline, plainly, window_words
from app.desktop.offline_brain import LocalFirst, asks_here
from app.desktop.offline_commands import understand

KNOWN = {"unmute the video", "play the second video", "increase the volume", "scroll down", "brightness to 80",
         "go back", "decrease the video volume", "open youtube", "repeat from the beginning"}


def knows(text):
    return text.lower() in KNOWN


# ---- the same command said another way ---------------------------------------------------------------------


@pytest.mark.parametrize("said, meant", [
    ("Ok. Ink... Unmute the video.", "Unmute the video"),
    ("Ok. Now repeat the... Repeat from the beginning.", "Repeat from the beginning"),
    ("play the second video that showing in the YouTube", "play the second video"),
    ("Now play the second video that opened in YouTube.", "play the second video"),
    ("decrease the volume of the video", "decrease the video volume"),
    ("ఇంక్రీజ్ ద వాల్యూమ్", "increase the volume"),
    ("స్క్రోల్ డౌన్ స్క్రోల్ డౌన్", "scroll down"),
    ("गो बैक", "go back"),
    ("okay now, open YouTube", "open YouTube"),
])
def test_another_way_of_saying_it(said, meant):
    assert plainly.plainly(said, knows) == meant


@pytest.mark.parametrize("said", [
    "Nithin said so. Unmute the video.",  # the first sentence means something: not a false start
    "don't open YouTube", "go to the bank", "ఇంక్రీజ్ ద జీతం",  # one word isn't in the list
    "open YouTube", "", "tell me about the second video that is showing a tiger",
])
def test_anything_else_stays_as_it_was_said(said):
    assert plainly.plainly(said, knows) == said


def test_a_level_is_for_what_was_changed_last(monkeypatch):
    monkeypatch.setattr(plainly, "_level", {"what": "", "at": float("-inf")})
    now = [100.0]
    assert plainly.last_level(lambda: now[0]) == ""
    plainly.level_changed("brightness", lambda: now[0])
    assert plainly.plainly("Increase it to 80%.", knows, plainly.last_level(lambda: now[0])) == "brightness to 80"
    assert plainly.plainly("increase it to 80%", knows) == "increase it to 80%"  # nothing was changed: the AI's
    assert plainly.plainly("increase the rent to 80%", knows, "brightness") == "increase the rent to 80%"
    assert plainly.plainly("increase it to 800%", knows, "brightness") == "increase it to 800%"
    now[0] += plainly.LEVEL_FOR + 1
    assert plainly.last_level(lambda: now[0]) == ""


def test_ok_alone_is_no_command_in_a_row_of_them():
    assert compound.pieces("Ok. Open Brave and open YouTube") == ["Open Brave", "open YouTube"]
    assert compound.pieces("Okay.") == ["Okay"]


@pytest.mark.parametrize("said, folder", [("Go to videos.", "videos"),
                                          ("Okay. Now open camera roll. Folder.", "camera roll"),
                                          ("open my pictures folder", "pictures")])
def test_folders(said, folder):
    assert window_words.window_command(said) == ("folder", {"name": folder})


def test_videos_of_something_are_not_the_folder():
    assert window_words.window_command("show me videos of cats") is None


# ---- asked on the laptop, no AI ----------------------------------------------------------------------------


class NoAI:
    async def generate(self, **kw):
        raise AssertionError("the AI was asked")


def laptop_brain():
    closed = []

    async def close_app(name):
        closed.append(name)
        return {"closed": name}

    async def shutdown_computer():
        closed.append("laptop")
        return {"shutting_down": True}

    agent = SimpleNamespace(name="laptop", description="", tools={t.name: t for t in (
        Tool("close_app", "Close an app.", params(["name"], name={"type": "string"}), close_app,
             confirm="Close {name}? Unsaved work may be lost."),
        Tool("shutdown_computer", "Shut down.", params(), shutdown_computer, confirm="Shut down the laptop?"))})
    brain = CoordinatorBrain(llm=NoAI(), agents=[agent], owner_name="Sir")

    async def online():
        return True

    return offline.OfflineFallbackBrain(LocalFirst(brain), is_online=online), closed


def say(brain, *texts, language="en-IN", online=True):
    ctx = CallContext(call_id="c1", direction="local", to_number="local", from_number="local", language=language)

    async def go():
        history, replies = [], []
        for text in texts:
            out = "".join([str(x) async for x in brain.respond(ctx, history, text)])
            history += [Turn(role="user", text=text), Turn(role="assistant", text=out)]
            replies.append(out.strip())
        return replies

    return asyncio.run(go())


def test_close_asks_and_closes_on_a_yes_without_the_ai():
    brain, closed = laptop_brain()
    asked, = say(brain, "Close Chrome.")
    assert asked == "Close Chrome? Unsaved work may be lost." and closed == []
    brain, closed = laptop_brain()
    assert say(brain, "chrome band karo", "yes")[1] == "Closed Chrome." and closed == ["Chrome"]


def test_the_question_is_in_their_language():
    brain, closed = laptop_brain()
    assert "మూసేయమంటారా" in say(brain, "క్రోమ్ క్లోజ్ చెయ్యి", language="te-IN")[0] and closed == []


def test_a_yes_is_only_for_its_own_question():
    brain, closed = laptop_brain()
    say(brain, "Close Chrome", "shut down the laptop", "yes")
    assert closed == ["laptop"]  # the last question, once; Chrome was never agreed to


def test_offline_nothing_is_closed_or_asked():
    brain, closed = laptop_brain()

    async def no_internet():
        return False

    async def no_chat(*a):
        return None

    brain.is_online, brain.primary.chat = no_internet, no_chat
    asked, _ = say(brain, "close chrome", "yes")
    assert "Close Chrome?" not in asked and closed == []


@pytest.mark.parametrize("said", [
    "don't close chrome", "close all the apps except chrome", "close chrome and shut down the laptop",
    "spotify band mat karo",
    "shut down the laptop at 10 pm", "turn off the laptop in 30 minutes", "క్రోమ్ క్లోజ్ చెయ్యకు", "क्रोम बंद मत करो",
    "close notepad after saving it", "I closed chrome yesterday", "is it bad to shut down a laptop every day",
    "restart the discussion with nithin", "the laptop went to sleep by itself", "restart from where we left the story"])
def test_not_plainly_now_is_left_to_the_ai(said):
    assert not asks_here(understand(said), said)


@pytest.mark.parametrize("said, tool", [
    ("shut down the laptop", "shutdown_computer"), ("Okay. Restart my computer.", "restart_computer"),
    ("put the laptop to sleep", "sleep_computer"), ("ల్యాప్‌టాప్‌ని షట్ డౌన్ చెయ్యి", "shutdown_computer"),
    ("लैपटॉप रीस्टार्ट करो", "restart_computer"), ("notepad band kar do", "close_app")])
def test_said_plainly_it_is_asked(said, tool):
    call = understand(said)
    assert call["tool"] == tool and asks_here(call, said)


def test_quit_jarvis_and_a_book():
    asks = LocalFirst(SimpleNamespace()).asks
    assert asks("Ok. Quit Jarvis.")["tool"] == asks("shut down yourself")["tool"] == "quit_jarvis"
    assert asks("quit smoking, Jarvis") is None
    assert understand("volume three of harry potter")["tool"] == "none"


def test_stop_with_nothing_running_needs_no_ai():
    brain, _ = laptop_brain()
    assert say(brain, "Stop.") == ["Okay."]


def test_shutting_down_is_said_with_how_to_stop_it():
    call = ToolCall(id="1", name="shutdown_computer")
    assert "cancel" in instant.instant_reply([(call, {"shutting_down": True, "in_seconds": 30})])


# ---- an AI that doesn't answer -----------------------------------------------------------------------------


class Says:
    def __init__(self, text, after=0.0, error=None):
        self.text, self.after, self.error, self.asked = text, after, error, 0

    async def generate(self, **kw):
        self.asked += 1
        await asyncio.sleep(self.after)
        if self.error:
            raise self.error
        return LLMResponse(text=self.text)


def ask(llm):
    return asyncio.run(llm.generate(system="", messages=[LLMMessage(role="user", content="hi")], tools=[]))


def test_a_silent_gemini_doesnt_keep_the_owner_waiting():
    backup = Says("backup")
    assert ask(WithBackup(Says("gemini", after=5), backup, silent_after=0.02)).text == "backup"


def test_gemini_is_enough_when_it_answers():
    backup = Says("backup")
    assert ask(WithBackup(Says("gemini"), backup, silent_after=0.5)).text == "gemini" and backup.asked == 0


def test_a_slow_gemini_still_counts_when_the_backup_cant():
    llm = WithBackup(Says("gemini", after=0.1), Says("", error=NoBackup("none")), silent_after=0.02)
    assert ask(llm).text == "gemini"


def test_a_silent_gemini_that_then_fails():
    failed = TimeoutError("gemini")
    with pytest.raises(TimeoutError):
        ask(WithBackup(Says("", after=0.05, error=failed), Says("", error=NoBackup("none")), silent_after=0.02))


# ---- which tools are shown ---------------------------------------------------------------------------------


def test_ask_ai_website_is_a_tool_not_an_agent():
    from app.agents.tool_search import ToolIndex, choose

    tools = {n: Tool(n, d, params(), lambda: {}) for n, d in (
        ("ask_ai_website", "Ask ChatGPT, Gemini or Claude on their website."), ("ask_web_agent", "Works on websites."))}
    index, shown = ToolIndex(tools), [t.declaration() for t in tools.values()]

    def names(said):
        return {d["name"] for d in choose(shown, [LLMMessage(role="user", content=said)], index)}

    assert names("open my downloads") == {"ask_web_agent"}
    assert "ask_ai_website" in names("ask chatgpt for a poem")
    assert index.search("chatgpt website") == ["ask_ai_website"]


# ---- start and memory --------------------------------------------------------------------------------------


def test_one_maths_thread_is_set_before_numpy():
    env = {k: v for k, v in os.environ.items() if k != "OPENBLAS_NUM_THREADS"}
    code = "import app.desktop.assistant, os, sys; print(os.environ['OPENBLAS_NUM_THREADS'])"
    out = subprocess.run([sys.executable, "-c", code], env=env, capture_output=True, text=True, check=True)
    assert out.stdout.strip() == "1"


def test_the_training_parts_are_left_out_and_put_back(monkeypatch):
    from app.desktop.wakeword import _without_training

    name = "openwakeword.custom_verifier_model"
    for module in ("openwakeword", name):
        monkeypatch.delitem(sys.modules, module, raising=False)
    with _without_training(True):
        assert isinstance(sys.modules[name], types.ModuleType)
    assert name not in sys.modules
    with _without_training(False):  # a voice verifier needs the real one
        assert name not in sys.modules


def test_warming_up_never_stops_the_start():
    from app.desktop.__main__ import warm_up

    class Broken:
        @property
        def coordinator(self):
            raise RuntimeError("no")

    warm_up(Broken())
    warm_up(object())


def test_a_locked_laptop_opens_no_ai_website():
    from app.agents import locked

    token = locked.LOCKED.set(True)
    try:
        assert locked.refusal("ask_ai_website") is not None and locked.refusal("ask_laptop_agent") is None
    finally:
        locked.LOCKED.reset(token)
