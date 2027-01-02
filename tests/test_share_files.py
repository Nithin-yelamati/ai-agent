# ruff: noqa: E501  (tables of phrases)
"""The owner's log of 19 Dec 2026, 13:26-13:38: files sent as files, never their paths; quick answers; sentences not cut off.
No window, key, clipboard or network is touched."""

from __future__ import annotations

import asyncio
import datetime as dt
import os
import types

import pytest

from app.agents.base import SAID, ToolCall
from app.agents.instant import instant_reply
from app.contracts import CallContext, Turn
from app.desktop import offline, workplace
from app.desktop.assistant import State, finished, repeats
from app.desktop.offline_brain import LocalFirst
from app.desktop.offline_commands import understand
from app.desktop.whatsapp_local import parse as chat_request
from app.desktop.window_words import window_command
from app.desktop.workplace import Here
from app.tools import files, keyboard, screen, share, whatsapp
from app.voice.stt import Transcript
from tests.test_agents import ScriptedLLM, call
from tests.test_coordinator import brain as build
from tests.test_coordinator import local
from tests.test_desktop import EchoBrain, make, until
from tests.test_part1_bugs import Ai
from tests.test_sent_is_seen import EMPTY, row
from tests.test_social import words

NUMBER = "+919800000000"


class _Dec19(dt.datetime):
    """"Now" for these tests: the day of the log they replay, so "30 June" stays "30 June" in any year."""

    @classmethod
    def now(cls, tz=None):
        return cls(2026, 12, 19, 13, 30)


@pytest.fixture(autouse=True)
def log_day(monkeypatch):
    monkeypatch.setattr(share, "dt", types.SimpleNamespace(datetime=_Dec19, timedelta=dt.timedelta, date=dt.date))


def run(coro):
    return asyncio.run(coro)


# ---- what is asked -----------------------------------------------------------------------------------------------

@pytest.mark.parametrize("said, file, who", [
    ("Now send this screenshot to daddy.", "this screenshot", "daddy"), ("send the last video", "the last video", ""), ("No. Send the last video.", "the last video", ""),
    ("Send that video.", "that video", ""), ("send the file", "the file", ""), ("Okay. Copy that screenshot and paste in this chat.", "that screenshot", ""),
    ("You are sending part, Jarvis. I want the video. Copy that video and paste the video.", "that video", ""), ("Now paste the video that you copied", "the video", ""),
    ("I want to send a file to daddy. Open files.", "", "daddy"), ("share my latest photo with Nithin home", "my latest photo", "Nithin home"), ("send daddy the last photo", "the last photo", "daddy"),
    ("send this pdf to Ravi on WhatsApp", "this pdf", "Ravi"), ("forward that picture to amma", "that picture", "amma"), ("send my resume pdf to Ravi", "my resume pdf", "Ravi"),
    ("attach the photo here", "the photo", ""), ("send the screenshot you just took to Nithin home", "the screenshot", "Nithin home"), ("paste that photo in this chat", "that photo", ""),
    ("ఈ స్క్రీన్‌షాట్ డాడీకి పంపు", "ఈ స్క్రీన్‌షాట్", "డాడీ"), ("డాడీకి లాస్ట్ వీడియో పంపు", "లాస్ట్ వీడియో", "డాడీ"), ("ఈ ఫోటో పంపు", "ఈ ఫోటో", ""),
    ("यह फोटो पापा को भेजो", "यह फोटो", "पापा"), ("पापा को आखिरी वीडियो भेज दो", "आखिरी वीडियो", "पापा"), ("यह वीडियो भेजो", "यह वीडियो", "")])
def test_a_file_to_send(said, file, who):
    assert share.parse(said) == (file, who)


@pytest.mark.parametrize("said", [
    "send hello", "send a message", "send hi to daddy", "open the last video", "play the video", "take a screenshot", "delete the screenshot", "send this photo to my phone",
    "email this file to Ravi", "copy that file and paste it in documents", "send the report by email", "what is this video", "find my resume pdf", "I recently sent a screenshot to daddy in WhatsApp. Please delete that screenshot."])
def test_not_a_file_to_send(said):
    assert share.parse(said) is None


# ---- which file ---------------------------------------------------------------------------------------------------

@pytest.fixture
def laptop_files(tmp_path, monkeypatch):
    """Pictures with a Camera Roll and Screenshots, Downloads with a PDF."""
    pictures, downloads = tmp_path / "Pictures", tmp_path / "Downloads"
    made = {}
    for n, (folder, name) in enumerate([(pictures / "Camera Roll", "WIN_20260630_09_57_39_Pro.mp4"), (pictures / "Camera Roll", "WIN_20260630_10_00_00_Pro.jpg"),
                                        (pictures / "Screenshots", "assistant-20261219-133049.png"), (downloads, "My resume.pdf"), (downloads, "trip.mp4"), (downloads, "desktop.ini")]):
        folder.mkdir(parents=True, exist_ok=True)
        path = folder / name
        path.write_bytes(b"x" * 10)
        at = dt.datetime(2026, 6, 30, 9, n).timestamp()
        os.utime(path, (at, at))
        made[name] = path
    places = {"pictures": pictures, "downloads": downloads}
    monkeypatch.setattr(share, "known_folder", lambda n: places.get(n))
    monkeypatch.setattr(files, "search_roots", lambda folder="": [pictures, downloads])
    monkeypatch.setattr(files, "protected", lambda path: "")
    monkeypatch.setattr(screen, "screenshot_folder", lambda: pictures / "Screenshots")
    monkeypatch.setattr(files, "_recent", {"found": [], "last": None})
    monkeypatch.setattr(files, "_clipboard", {"path": None, "cut": False})
    return types.SimpleNamespace(**{k: v for k, v in (("video", made["WIN_20260630_09_57_39_Pro.mp4"]), ("shot", made["assistant-20261219-133049.png"]),
                                                      ("pdf", made["My resume.pdf"]), ("trip", made["trip.mp4"]), ("pictures", pictures))})


def test_the_file_that_is_meant(laptop_files):
    f = laptop_files
    assert share.pick("this screenshot") == share.pick("the last screenshot") == share.pick("ఈ స్క్రీన్‌షాట్") == f.shot
    assert share.pick("the last video") == f.trip  # the newest anywhere
    assert share.pick("the last photo").suffix == ".jpg"  # not the newer screenshot
    files._recent["last"] = f.pictures / "Camera Roll"  # "open camera roll", then
    assert share.pick("the last video") == share.pick("that video") == f.video
    files._clipboard["path"] = f.trip  # "copy that video"
    assert share.pick("the video") == f.trip and share.pick("my resume pdf") == f.pdf and share.pick(str(f.pdf)) == f.pdf
    assert share.pick("the song") is None and share.pick("D:\\nothing\\here.mp4") is None


def test_a_file_is_said_by_what_it_is(laptop_files, tmp_path):
    f = laptop_files
    assert share.describe(f.video) == "the video from 30 June" and share.describe(f.pdf) == "the PDF My resume" and share.describe(f.shot) == "the screenshot from 30 June"
    assert share.describe(f.video, "te-IN").startswith("వీడియో (30-06")
    new = tmp_path / "IMG_2.jpg"
    new.write_bytes(b"x")
    os.utime(new, (_Dec19.now().timestamp(),) * 2)  # made "now", on the pinned day
    assert share.describe(new).startswith("the photo from ") and share.describe(new).endswith(" today")


def test_a_path_is_never_sent_as_a_message(laptop_files):
    tools = {"send_whatsapp_file": 1}
    for name, args in (("send_whatsapp_to", {"name": "daddy", "text": str(laptop_files.video)}), ("send_whatsapp", {"phone": NUMBER, "text": str(laptop_files.video)})):
        got = share.prepare(ToolCall("1", name, args), tools)
        assert got.name == "send_whatsapp_file" and got.args["file"] == str(laptop_files.video) and "text" not in got.args
    posix = share._PATH.match
    assert posix("/tmp/a b/c.mp4") and not posix("/ see you") and not posix("and/or") and not posix("at 5/6 pm")
    assert "couldn't find" in share.prepare(ToolCall("1", "send_whatsapp_to", {"name": "daddy", "text": "D:\\gone.mp4"}), tools)
    assert "Who should I send" in share.prepare(ToolCall("1", "send_whatsapp_file", {"file": "the last video"}), tools)


def test_a_browser_nobody_named_is_dropped_and_a_number_is_said_as_a_name():
    SAID.set("send hello to daddy")
    to_web = ToolCall("1", "send_whatsapp_to", {"name": "daddy", "text": "hello", "browser": "chrome"})
    assert "browser" not in share.prepare(to_web, {}).args
    SAID.set("send hello to daddy on whatsapp in Chrome")
    assert share.prepare(to_web, {}).args["browser"] == "chrome"
    SAID.set("")
    whatsapp.remember_names([types.SimpleNamespace(name="Daddy", phone=NUMBER)])
    by_number = ToolCall("1", "send_whatsapp", {"phone": NUMBER, "text": "hello"})
    assert share.question(by_number, "x") == 'Send this WhatsApp to Daddy: "hello"?' and whatsapp.name_of("98111 11111") == ""


def test_the_ai_asks_about_the_file_not_its_path(laptop_files):
    sent = []

    async def send(file, name="", phone="", caption=""):
        sent.append((file, name))
        return {"sent_file": "x.mp4", "said": "the video from 30 June", "sent_whatsapp_to": name}

    from dataclasses import replace

    tools = [*whatsapp.get_tools(), *(replace(t, handler=send) for t in share.get_tools())]
    b = build(ScriptedLLM(call(("send_whatsapp_to", {"name": "Daddy", "text": str(laptop_files.video)}))), agents=[])
    b.tool_search = False
    b._coordinator = b._build([], tools)

    async def tell(text):
        return "".join([x async for x in b.respond(local(), [], text)])
    assert run(tell("send the last one to daddy")) == "Send the video from 30 June to Daddy on WhatsApp?"
    assert run(tell("S")) == "Sent the video from 30 June to Daddy." and sent == [(str(laptop_files.video), "Daddy")]


# ---- sending it ----------------------------------------------------------------------------------------------------

CHAT = [*row(1, 700, 200, "good morning beta"), *row(2, 450, 300, "coming home today evening"), *EMPTY]
PREVIEW = [*row(1, 600, 700, "Add a caption")]


@pytest.fixture
def desk(monkeypatch, laptop_files):
    state = {"front": True, "screens": [CHAT, PREVIEW, CHAT], "did": []}

    async def chat(name, text="", browser="", exact=False):
        state["did"].append(("open", name))
        return {"opened_chat": "Daddy"}

    async def look():
        rows = state["screens"].pop(0) if len(state["screens"]) > 1 else state["screens"][0]
        return words(rows)

    async def clipboard(path):
        state["did"].append(("copy", path.name))
        return True

    async def front():
        return state["front"]

    async def still(browser):
        return state["front"]
    for where, name, what in ((share, "is_windows", lambda: True), (share, "ATTACH_EVERY", 0), (share, "to_clipboard", clipboard), (whatsapp, "whatsapp_chat", chat),
                              (whatsapp, "_in_front", front), (whatsapp, "_still_whatsapp", still), (screen, "_words", look), (screen, "_window_box", lambda: (0, 0, 1000, 800)),
                              (keyboard, "_send", lambda e: state["did"].append("paste" if e == keyboard.chord(keyboard.SHORTCUTS["paste"]) else "type")),
                              (whatsapp, "_press_enter", lambda: state["did"].append("enter"))):
        monkeypatch.setattr(where, name, what)
    return state


def test_a_file_is_pasted_and_sent_once_it_is_attached(desk, laptop_files):
    out = run(share.send_whatsapp_file(str(laptop_files.video), name="daddy"))
    assert out == {"sent_file": laptop_files.video.name, "said": "the video from 30 June", "sent_whatsapp_to": "Daddy"}
    assert desk["did"] == [("open", "daddy"), ("copy", laptop_files.video.name), "paste", "enter"]
    assert instant_reply([(ToolCall("1", "send_whatsapp_file", {}), out)]) == "Sent the video from 30 June to Daddy."


def test_enter_is_not_pressed_when_nothing_was_attached(desk, laptop_files):
    desk["screens"] = [CHAT]
    out = run(share.send_whatsapp_file(str(laptop_files.video), name="daddy"))
    assert "didn't press Send" in out["error"] and "enter" not in desk["did"]


def test_a_preview_without_a_caption_box_is_seen_too():
    before = share._chat_words(words(CHAT), (0, 0, 1000, 800))
    assert share.attached(words(row(1, 600, 400, "crop draw sticker")), before, (0, 0, 1000, 800), "a.png")  # the chat is covered
    assert share.attached(words([*CHAT, *row(7, 500, 500, "resume.pdf")]), before, (0, 0, 1000, 800), "resume.pdf")
    assert not share.attached(words(CHAT), before, (0, 0, 1000, 800), "a.png")


def test_the_newest_message_right_above_the_box_is_seen():
    """19 Dec 13:28: "Hello" was sent, but it stood so low that it was taken for unsent."""
    assert whatsapp.message_seen(words([*row(1, 700, 722, "Hello"), *EMPTY]), "Hello", (0, 0, 1000, 800))
    assert not whatsapp.message_seen(words(row(1, 450, 760, "Hello")), "Hello", (0, 0, 1000, 800))


def test_a_copied_file_reaches_windows_clipboard(monkeypatch, laptop_files):
    got = []

    async def clipboard(path):
        got.append(path.name)
        return True
    monkeypatch.setattr(files, "_to_windows_clipboard", clipboard)
    assert "clipboard" in run(files.cut_or_copy_file(str(laptop_files.pdf)))["note"] and got == ["My resume.pdf"]
    run(files.cut_or_copy_file(str(laptop_files.pdf), cut=True))
    assert len(got) == 1  # a cut file is only moved by paste_file


# ---- the conversation from the log ------------------------------------------------------------------------------------

@pytest.fixture
def talk(monkeypatch, laptop_files):
    did = []

    async def online():
        return True

    async def none(*a):
        return None

    class Memory:
        class store:
            @staticmethod
            async def list_contacts(user):
                return [types.SimpleNamespace(name="Daddy", phone=NUMBER, relation="father", names=lambda: ["Daddy"])]
    ai = Ai("(AI)")
    ai.memory = Memory()
    brain = offline.OfflineFallbackBrain(LocalFirst(ai, chat=none), is_online=online)
    window = workplace.Window(1, "WhatsApp", "whatsapp.root.exe")
    monkeypatch.setattr("app.tools._shell.is_windows", lambda: True)
    monkeypatch.setattr(workplace, "_front", lambda: window)
    monkeypatch.setattr(workplace, "_last_input", lambda: 1)

    async def tool(name, **args):
        did.append((name, args))
        return {"open_whatsapp_chat": {"opened_chat_with": NUMBER}}.get(name, {"sent_whatsapp_to": NUMBER, "sent_file": "x"})
    brain.whatsapp()._run = tool
    history = []

    def say(text):
        ctx = CallContext(call_id="c", direction="local", language="en-IN", from_number="local", to_number="local")

        async def go():
            return "".join([x async for x in brain.respond(ctx, list(history), text)])
        reply = run(go())
        history.extend([Turn("user", text), Turn("assistant", reply)])
        return reply
    return types.SimpleNamespace(say=say, did=did, ai=ai, files=laptop_files)


def test_the_whole_conversation_without_an_ai(talk):
    say, did = talk.say, talk.did
    assert say("Now open daddy chat") == "Opened the chat with daddy."
    assert say("Send message. Hello?") == 'Should I send "Hello?" to daddy on WhatsApp?'
    assert say("S") == "Sent it to daddy." and did[-1] == ("send_whatsapp", {"phone": NUMBER, "text": "Hello?"})
    assert say("Okay. Send daddy a message. Hello.") == 'Should I send "Hello" to daddy on WhatsApp?'
    assert say("no") == "Okay, I didn't send it."
    assert "can't delete a message that was already sent" in say("Jarvis delete the message sent")
    assert "can't delete a message that was already sent" in say("I recently sent a screenshot to daddy in WhatsApp. Please delete that screenshot.")
    assert say("Now send this screenshot to daddy.") == "Should I send the screenshot from 30 June to daddy on WhatsApp?"
    assert say("S.") == "Sent the screenshot from 30 June to daddy."
    assert did[-1] == ("send_whatsapp_file", {"file": str(talk.files.shot), "phone": NUMBER})
    assert say("I want to send a file to daddy. Open files.").startswith("Which file should I send to daddy?")
    assert say("the last video") == "Should I send the video trip to daddy on WhatsApp?"
    assert say("No.") == "Okay, I didn't send it."
    assert say("No.") == "Okay. What should I do instead?"
    assert talk.ai.said == [] and len(did) == 3


def test_which_file_can_be_answered_by_name_or_dropped(talk):
    talk.say("open daddy chat")
    talk.say("send a file to daddy")
    assert talk.say("it's my resume") == "Should I send the PDF My resume to daddy on WhatsApp?"
    assert talk.say("yes") == "Sent the PDF My resume to daddy."
    talk.say("send a file to daddy")
    assert talk.say("xyzzy plugh").startswith("Which file")
    assert talk.say("never mind") == "Okay, I didn't send it."


# ---- rules that misfired ------------------------------------------------------------------------------------------------

@pytest.mark.parametrize("said, not_tool", [
    ("But you have pasted screenshot.", "take_screenshot"), ("No. I have WhatsApp in desktop. Use that.", "find_file"), ("copy that screenshot", "take_screenshot")])
def test_ordinary_talk_is_not_a_command(said, not_tool):
    assert understand(said)["tool"] != not_tool


def test_still_commands():
    assert understand("take a screenshot")["tool"] == "take_screenshot" and understand("find my resume in documents")["tool"] == "find_file"
    assert window_command("Switch to the tab, Jarvis.") == ("tab", {"action": "next"}) and window_command("switch tab to gmail")[0] == "tab_to"
    assert workplace.parse("Send message. Hello?", chat="daddy") == Here("say", "Hello?")
    assert chat_request("Send daddy a message. Hello.").text == "Hello" and chat_request("send a message to amma saying hi").name == "amma"
    assert any(p.match("Screenshot this window") and h is offline._window_screenshot for p, h in offline.COMMANDS)


def test_our_own_voice_filter_keeps_what_the_owner_wants():
    assert not repeats("I want the video.", "I've copied the video file and pasted it into Daddy's chat, sir.")
    assert repeats("The exact message you said is", "The exact message to send is “hello”.")


# ---- listening --------------------------------------------------------------------------------------------------------------

@pytest.mark.parametrize("said, whole", [
    ("I want you to copy the s", False), ("No. You have", False), ("I'll send the", False), ("send the file", False), ("What is the weather today?", True), ("Now open daddy chat", True),
    ("S", True), ("open chrome", True), ("switch tab", True), ("రేపు వస్తాను", True)])
def test_is_the_sentence_finished(said, whole):
    assert finished(said) is whole


class Hears(EchoBrain):
    def __init__(self, reply="Okay then."):
        super().__init__()
        self.reply, self.heard = reply, []

    async def respond(self, ctx, history, text):
        self.heard.append(text)
        yield self.reply


def test_a_pause_in_the_middle_does_not_cut_the_sentence(monkeypatch):
    from app.desktop import assistant

    monkeypatch.setattr(assistant, "MAYBE_MORE_SECONDS", 0.15)

    async def scenario():
        brain = Hears()
        a, stt, *_ = make(brain=brain, barge_in=True, beeps=False)
        await a.on_wake()
        for text in ("I want you to copy the s", "screenshot and paste it."):
            await stt.session.on_event(Transcript(text, is_final=True, speech_final=True, confidence=0.9))
            await asyncio.sleep(0.03)
        await until(lambda: brain.heard)
        assert brain.heard == ["I want you to copy the s screenshot and paste it."]
        await a.close()
    run(scenario())


def test_a_yes_to_a_question_ends_the_turn_at_once(monkeypatch):
    from app.desktop import assistant

    monkeypatch.setattr(assistant, "ANSWER_SECONDS", 0.03)

    async def scenario():
        brain = Hears("Should I send it?")
        a, stt, *_ = make(brain=brain, barge_in=True, beeps=False, followup_seconds=5)
        await a.on_wake()
        await stt.session.on_event(Transcript("send hello to daddy.", is_final=True, speech_final=True))
        await until(lambda: a.state is State.LISTENING and a._asked)
        brain.reply = "Okay, I didn't send it."
        await stt.session.on_event(Transcript("No.", is_final=False))  # the line never goes quiet: a fan, a TV
        await until(lambda: len(brain.heard) == 2)
        assert brain.heard[1] == "No."
        stops = a.output.stops
        await stt.session.on_event(Transcript("No.", is_final=True, speech_final=True))  # the same, now final: not a barge-in
        assert a.output.stops == stops and len(brain.heard) == 2
        await a.close()
    run(scenario())


def test_yes_but_goes_on_is_heard_whole(monkeypatch):
    from app.desktop import assistant

    monkeypatch.setattr(assistant, "ANSWER_SECONDS", 0.1)

    async def scenario():
        brain = Hears("Should I send it?")
        a, stt, *_ = make(brain=brain, barge_in=True, beeps=False, followup_seconds=5)
        await a.on_wake()
        await stt.session.on_event(Transcript("send hello to daddy.", is_final=True, speech_final=True))
        await until(lambda: a.state is State.LISTENING and a._asked)
        await stt.session.on_event(Transcript("Yes", is_final=False))
        await asyncio.sleep(0.03)
        await stt.session.on_event(Transcript("Yes but say hi to him", is_final=False))
        await asyncio.sleep(0.15)
        assert len(brain.heard) == 1
        await stt.session.on_event(Transcript("Yes but say hi to him.", is_final=True, speech_final=True))
        await until(lambda: len(brain.heard) == 2)
        assert brain.heard[1] == "Yes but say hi to him."
        await a.close()
    run(scenario())
