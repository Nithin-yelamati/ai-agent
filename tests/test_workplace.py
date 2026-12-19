# ruff: noqa: E501  (tables of phrases)
"""Jarvis stays in the window the owner opened, and knows what is said about it (19 Dec 2026, 12:01-12:52): typing, sending
and removing a message in the open WhatsApp chat, half-heard chat names, and the search box with an old search in it.
Nothing here touches a window, a key or the network."""

from __future__ import annotations

import asyncio

import pytest

from app.agents.coordinator import honest_typing
from app.agents.instant import instant_reply
from app.contracts import CallContext, Turn
from app.desktop import offline, workplace
from app.desktop.compound import split
from app.desktop.offline_brain import LocalFirst
from app.desktop.workplace import Here, Window, Workplace, parse
from app.tools import keyboard, screen, whatsapp, windows
from tests.test_part1_bugs import Ai
from tests.test_social import whatsapp_app, words  # noqa: F401  (a fixture)

CHAT = "Nithin home"
WHATSAPP, CHROME, POPUP = Window(10, "WhatsApp", "whatsapp.root.exe"), Window(20, "News - Chrome", "chrome.exe"), Window(30, "Update", "updater.exe")


# ---- what is said about the window -----------------------------------------------------------------------------

@pytest.mark.parametrize("said", [
    "Type", "Okay. Type", "type.", "type a message", "Type your message.", "type the message", "type something", "start typing", "write a message",
    "type in WhatsApp", "type here", "by itself? Type in WhatsApp.", "type a message in the chat", "టైప్ చేయి", "మెసేజ్ టైప్ చెయ్యి", "వాట్సాప్‌లో టైప్ చేయండి".replace("\u200c", ""),
    "टाइप करो", "मैसेज टाइप करो", "Now type.", "please type"])
def test_nothing_was_said_to_type(said):
    assert parse(said, chat=CHAT, typed=True) == Here("what_to_type") == parse(said)


@pytest.mark.parametrize("said, text", [
    ("Type earphones.", "earphones"), ("type hello how are you?", "hello how are you?"), ("type I'm leaving now", "I'm leaving now"),
    ("type hello in WhatsApp", "hello"), ("type here see you soon", "see you soon"), ("type the message I am late", "I am late"),
    ("Okay. Type my earphones are with you", "my earphones are with you"), ("type in whatsapp good morning", "good morning"), ("type this is great", "this is great"),
    ("నేను వస్తున్నాను అని టైప్ చేయి", "నేను వస్తున్నాను"), ("వాట్సాప్‌లో హాయ్ అని టైప్ చెయ్యి".replace("\u200c", ""), "హాయ్"), ("मैं आ रहा हूँ टाइप करो", "मैं आ रहा हूँ"), ("टाइप करो कल मिलते हैं", "कल मिलते हैं")])
def test_the_words_to_type_are_exactly_theirs(said, text):
    assert parse(said, chat=CHAT) == Here("type", text) == parse(said)


@pytest.mark.parametrize("said", [
    "Delete the message.", "No. Delete the message.", "remove the message", "Remove the type of message.".replace("type of", "typed"), "clear the text", "delete it", "remove that", "erase what you typed",
    "remove the text you typed", "clear the box", "clear the message box", "delete everything you typed", "take back the message", "don't send it, delete it",
    "It is still not sender, so you can, remove the message.", "it is not sent yet so remove it", "remove the typed text from the chat", "delete the message in WhatsApp",
    "మెసేజ్ డిలీట్ చేయి", "అది తీసేయ్", "టైప్ చేసింది తీసేయ్", "मैसेज हटा दो", "वो डिलीट करो", "जो टाइप किया वो हटाओ"])
def test_removing_what_was_typed(said):
    assert parse(said, chat=CHAT, typed=True) == Here("clear") == parse(said, typed=True)  # any window, if Jarvis typed there
    assert parse(said) is None  # nothing was typed and no chat is open: not this


def test_the_half_heard_one_from_the_log():
    assert parse("Remove the type of message.", chat=CHAT, typed=True) == Here("clear")


@pytest.mark.parametrize("said", ["send it", "Send.", "send the message", "send it now", "send this", "okay send it", "send what you typed", "పంపు", "మెసేజ్ పంపండి", "भेज दो", "इसे भेजो"])
def test_sending_what_was_typed(said):
    assert parse(said, chat=CHAT, typed=True) == Here("send_typed")
    assert (parse(said) or Here("")).kind != "send_typed"
    assert parse(said, typed=True) is None  # not in WhatsApp: Enter in a document isn't sending


@pytest.mark.parametrize("said, text", [
    ("send hello", "hello"), ("Send hello.", "hello"), ("say I will come at 5", "I will come at 5"), ("reply okay", "okay"), ("tell him I'm late", "I'm late"), ("send him good night", "good night"),
    ("send are you home?", "are you home?"), ("send a message saying call me", "call me"), ("నేను వస్తాను అని పంపు", "నేను వస్తాను"), ("कल मिलते हैं भेज दो", "कल मिलते हैं")])
def test_a_message_for_the_open_chat(said, text):
    assert parse(said, chat=CHAT) == Here("say", text)
    assert parse(said) is None  # no chat open: not for here


@pytest.mark.parametrize("said", ["send a message", "Send a message in WhatsApp.", "send another message", "ఒక మెసేజ్ పంపు", "एक मैसेज भेजो"])
def test_a_message_without_words(said):
    assert parse(said, chat=CHAT) == Here("what_to_say")


@pytest.mark.parametrize("said", [
    "టెర్మినల్‌లో జైసూర్య అని టైప్ చేయండి", "విఎస్ కోడ్ టెర్మినల్లో జైసూర్యా అని టైప్ చేయండి", "नोटपैड में हेलो टाइप करो", "send hi to daddy", "Send a message to Nithin home in WhatsApp. That I am late", "send an email to Ravi", "send the file", "send this photo", "send it to my phone", "say it again", "say that again", "tell me a joke", "type a letter to my boss",
    "type hello in notepad", "write an essay about dogs", "delete the file", "delete my 6 am alarm", "remove Ravi from contacts", "clear my history", "open Daddy chat", "what is the time",
    "what type of phone is this", "cancel the shutdown", "send my location", "అమ్మకి హాయ్ అని పంపు", "डैडी को हाय भेजो", "close tab", "scroll down", "undo"])
def test_other_requests_are_left_alone(said):
    got = parse(said, chat=CHAT, typed=True)
    assert got is None, got


# ---- the window stays until the owner changes it ----------------------------------------------------------------

@pytest.fixture
def desk(monkeypatch):
    state = {"front": WHATSAPP, "input": 1, "gone": set(), "back": []}

    def back(window):
        state["back"].append(window.program)
        state["front"] = window
        return True

    monkeypatch.setattr("app.tools._shell.is_windows", lambda: True)
    monkeypatch.setattr(workplace, "_front", lambda: state["front"])
    monkeypatch.setattr(workplace, "_last_input", lambda: state["input"])
    monkeypatch.setattr(workplace, "_exists", lambda hwnd: hwnd not in state["gone"])
    monkeypatch.setattr(workplace, "_bring_back", back)
    return state


def turn(place, desk, text, then=None):
    async def go():
        await place.hold(text)
        if then:
            desk["front"] = then
        await place.settle(text)
    asyncio.run(go())
    return place.window.program


def test_a_window_that_comes_up_by_itself_does_not_take_over(desk):
    place = Workplace()
    assert turn(place, desk, "open whatsapp", then=WHATSAPP) == WHATSAPP.program
    turn(place, desk, "type hello")
    desk["front"] = POPUP
    assert turn(place, desk, "what is the time") == WHATSAPP.program and desk["back"] == []  # no need to disturb anything
    desk["front"] = POPUP
    assert turn(place, desk, "scroll down") == WHATSAPP.program and desk["back"] == [WHATSAPP.program]


def test_it_changes_when_the_owner_says_so_or_does_it(desk):
    place = Workplace()
    turn(place, desk, "type hello")
    assert turn(place, desk, "open chrome") == WHATSAPP.program  # Chrome is still starting
    desk["front"] = CHROME
    assert turn(place, desk, "scroll down") == CHROME.program  # it came up after the reply: that's the place now
    desk.update(front=WHATSAPP, input=2)  # clicked by hand
    assert turn(place, desk, "type hi") == WHATSAPP.program and desk["back"] == []
    desk["front"] = CHROME
    desk["gone"].add(WHATSAPP.hwnd)  # closed
    assert turn(place, desk, "scroll down") == CHROME.program


def test_jarvis_going_to_another_window_for_a_request_moves_the_place(desk):
    place = Workplace()
    desk["front"] = CHROME
    turn(place, desk, "type x")
    assert turn(place, desk, "yes", then=WHATSAPP) == WHATSAPP.program


def test_the_empty_desktop_is_no_place(desk):
    desk["front"] = Window(5, "Program Manager", "explorer.exe")
    place = Workplace()
    asyncio.run(place.hold("type hi"))
    assert place.window is None and place.chat == "" and place.describe() == ""


# ---- the whole thing at the laptop -------------------------------------------------------------------------------

@pytest.fixture
def chat_open(monkeypatch, desk):
    """WhatsApp in front with Nithin home's chat; what is pressed is recorded."""
    desk["keys"], desk["online"], desk["sent"] = [], True, []
    monkeypatch.setattr(keyboard, "is_windows", lambda: True)
    monkeypatch.setattr(screen, "is_windows", lambda: True)
    monkeypatch.setattr(offline, "_there_is", lambda name: False)  # no app is called "meeting home chat"
    monkeypatch.setattr(windows, "_front", lambda: windows.Front(desk["front"].hwnd, desk["front"].title, "w"))
    monkeypatch.setattr(keyboard, "_send", lambda events: desk["keys"].append(events))
    monkeypatch.setattr("app.tools._shell.foreground_exe", lambda: desk["front"].program)
    monkeypatch.setattr(whatsapp, "foreground_app", lambda: desk["front"].program)
    monkeypatch.setitem(whatsapp.opened, "chat", CHAT)

    async def online():
        return desk["online"]

    async def no_chat(text, language, owner):
        return None

    ai = Ai("(AI)")
    brain = offline.OfflineFallbackBrain(LocalFirst(ai, chat=no_chat), is_online=online)

    async def send(tool, **args):
        desk["sent"].append((tool, args))
        return {"sent_whatsapp_to": args.get("name")}

    brain.whatsapp()._run = send
    asyncio.run(brain.place.hold("open whatsapp"))
    history = []

    def say(text, language="en-IN"):
        ctx = CallContext(call_id="c", direction="local", language=language, from_number="local", to_number="local")

        async def go():
            return [x async for x in brain.respond(ctx, list(history), text)]
        reply = "".join(asyncio.run(go()))
        history.extend([Turn("user", text), Turn("assistant", reply)])
        return reply
    desk["say"], desk["ai"] = say, ai
    return desk


def test_the_conversation_from_the_log_now(chat_open):
    say, keys = chat_open["say"], chat_open["keys"]
    assert say("Okay.") == "Okay."
    assert say("Type your message.") == "What should I type?" and keys == []
    assert say("my earphones are still at your place") == 'Typed "my earphones are still at your place".'
    assert keys == [keyboard.key_events("my earphones are still at your place")]
    assert say("No. Delete the message.") == "Removed what was typed."
    assert keys[-1] == keyboard.chord(keyboard.SHORTCUTS["select_all"]) + keyboard.chord((keyboard.VK_BACK,))
    assert say("Okay. Type") == "What should I type?"
    assert say("never mind") == "Okay, I typed nothing." and len(keys) == 2
    assert say("Type earphones.") == 'Typed "earphones".'
    assert say("send it") == "Sent it." and keys[-1] == keyboard.chord((keyboard.VK_RETURN,))
    assert say("delete the message").startswith("I emptied the message box. A message that was already sent")
    assert chat_open["ai"].said == []


def test_send_goes_to_the_open_chat_after_a_yes(chat_open):
    say = chat_open["say"]
    assert say("send hello") == 'Should I send "hello" to Nithin home on WhatsApp?' and chat_open["sent"] == []
    assert say("S.") == "Sent it to Nithin home."
    assert chat_open["sent"] == [("send_whatsapp_to", {"name": CHAT, "text": "hello"})]
    assert say("send a message") == "What should I send to Nithin home?"
    assert say("I will come at 5") == 'Should I send "I will come at 5" to Nithin home on WhatsApp?'
    assert say("no") == "Okay, I didn't send it." and len(chat_open["sent"]) == 1


def test_offline_nothing_is_sent_but_typing_works(chat_open):
    chat_open["online"] = False
    assert chat_open["say"]("type hello") == 'Typed "hello".'
    for said in ("send it", "send hello"):
        assert chat_open["say"](said) == offline.NO_SENDING["en-IN"]
    assert chat_open["sent"] == [] and len(chat_open["keys"]) == 1


def test_in_another_window_only_what_jarvis_typed_is_taken_back(chat_open):
    chat_open.update(front=CHROME, input=9)
    say, keys = chat_open["say"], chat_open["keys"]
    say("type abc")
    say("type de")
    assert say("remove that") == "Removed what was typed." and keys[-1] == keyboard.chord((keyboard.VK_BACK,)) * 5
    say("send hello")  # not in a chat: the AI's
    assert chat_open["ai"].said == ["send hello"]


def test_okay_after_a_question_is_an_answer(chat_open):
    chat_open["ai"].reply = "Do you want me to try again?"
    chat_open["say"]("is the server broken")
    chat_open["say"]("Okay.")
    assert chat_open["ai"].said == ["is the server broken", "Okay."]


def test_the_ai_cannot_make_up_words_to_type():
    from app.agents.base import SAID

    async def go(said):
        SAID.set(said)
        return await tool.handler(text="Hello, how are you doing today?")
    typed = []

    async def type_text(text):
        typed.append(text)
        return {"typed_characters": len(text)}
    tool = honest_typing(next(t for t in keyboard.get_tools() if t.name == "type_text"))
    tool = honest_typing(type(tool)("type_text", "t", tool.parameters, type_text))
    assert "didn't say what to type" in asyncio.run(go("Okay. Type"))["error"] and typed == []
    assert asyncio.run(go("type a poem about rain"))["typed_characters"] and len(typed) == 1


def test_typing_is_answered_without_the_ai():
    from app.agents.base import ToolCall

    assert instant_reply([(ToolCall("1", "type_text", {"text": "earphones"}), {"typed_characters": 9})]) == 'Typed "earphones".'
    assert instant_reply([(ToolCall("1", "clear_typed_text", {}), {"removed": "what was typed"})]) == "Removed what was typed."


# ---- WhatsApp: the search box and half-heard names ---------------------------------------------------------------

# The window as it was read on 19 Dec at 12:02: "x WhatsApp B Chats Q Nithin home x All Unread Favorites Groups".
OLD_SEARCH = [(0, 20, 10, 80, 16, "WhatsApp"), (1, 70, 50, 60, 24, "Chats"), (2, 75, 100, 14, 14, "Q"), (2, 100, 98, 50, 18, "Nithin"), (2, 155, 98, 45, 18, "home"),
              (2, 420, 100, 10, 10, "x"), (3, 80, 145, 20, 16, "All"), (3, 130, 145, 50, 16, "Unread"), (3, 210, 145, 70, 16, "Favorites"), (3, 310, 145, 50, 16, "Groups"),
              (4, 120, 200, 60, 18, "Chats"), (5, 120, 240, 60, 18, "Amma"), (6, 600, 60, 50, 18, "Nithin"), (6, 660, 60, 45, 18, "home")]


def test_the_search_box_is_found_with_an_old_search_in_it(whatsapp_app, monkeypatch):  # noqa: F811
    monkeypatch.setattr(screen, "_words", lambda: asyncio.sleep(0, words(OLD_SEARCH)))
    out = asyncio.run(whatsapp.read_whatsapp("Amma"))
    assert out["opened_chat"] == "Amma" and whatsapp.opened["chat"] == "Amma"
    clicks = [e for e in whatsapp_app if e[0] == "click"]
    assert clicks[0] == ("click", 130, 107) and clicks[1] == ("click", 150, 249) and ("esc",) not in whatsapp_app
    assert whatsapp._box_above_filters(words([r for r in OLD_SEARCH if r[0] != 3])) is None


def test_a_half_typed_draft_is_replaced_not_added_to(whatsapp_app, monkeypatch):  # noqa: F811
    asyncio.run(whatsapp.send_whatsapp_to("Amma", "hi"))
    keys = [e[1] for e in whatsapp_app if e[0] == "keys"]
    assert keys[-1] == len(keyboard.chord(keyboard.SHORTCUTS["select_all"]) + keyboard.key_events("hi"))


@pytest.mark.parametrize("heard, near", [("meeting home", True), ("nitin home", True), ("Nithin home", False), ("the team home", False), ("daddy", False), ("mummy", False), ("chrome", False)])
def test_half_heard_names(heard, near):
    whatsapp._chat_opened(CHAT)
    assert (whatsapp.near_chats(heard) == [CHAT]) is near


def test_a_half_heard_name_is_asked_about_never_guessed(chat_open):
    say, brain_sent = chat_open["say"], chat_open["sent"]
    whatsapp._chat_opened(CHAT)
    local = say.__closure__  # the brain's WhatsApp, answering like WhatsApp's own search
    brain = next(c.cell_contents for c in local if isinstance(c.cell_contents, offline.OfflineFallbackBrain))

    async def run(tool, **args):
        brain_sent.append((tool, args))
        return {"opened_chat": CHAT} if args["name"] == CHAT else {"error": "There's no chat.", "did_you_mean": whatsapp.near_chats(args["name"])}
    brain.whatsapp()._run = run
    assert say("Open meeting home chat. Open meeting home chat.").strip() == "There's no chat called meeting home. Did you mean Nithin home?"
    assert len(brain_sent) == 1  # said twice, done once
    assert say("yes") == "Opened the chat with Nithin home."
    assert say("open meeting home chat") == "Did you mean: open nithin home chat?"  # known by now: asked at once
    assert say("no").strip().startswith("There's no chat called meeting home")  # looked for exactly that
    assert say("no") == "Okay. Say the name again."


def test_a_message_said_in_two_sentences():
    from app.desktop.whatsapp_local import parse as chat_request

    got = chat_request("Send a message to Nithin home in WhatsApp. That my earphones are still in your place or not.")
    assert (got.kind, got.name, got.text, got.sure) == ("send", "Nithin home", "my earphones are still in your place or not", True)


def test_the_same_command_twice_is_one():
    assert split("Open chrome. Open Chrome.", lambda t: True) == ["Open chrome"]
    assert split("Open chrome. Open chrome. Scroll.", lambda t: True) == ["Open chrome", "Scroll"]
    assert split("buy milk. buy milk.", lambda t: False) == []
