"""Deleting the owner's own WhatsApp message (app/tools/whatsapp_delete.py) on a made-up screen: no real WhatsApp,
mouse or key is used."""

import asyncio

import pytest

from app.tools import screen, whatsapp, whatsapp_delete

BOX = (0, 0, 1000, 800)  # WhatsApp's window: chat list on the left 300 px, the chat on the right


def w(line, x, y, text, width=None):
    return {"line": line, "x": x, "y": y, "w": width or 9 * len(text), "h": 18, "text": text}


CHAT = [
    w(0, 320, 40, "Daddy"),                              # the chat's name, at the top
    w(1, 20, 200, "Amma"),                               # the chat list
    w(2, 320, 300, "Did you reach home?"),               # Daddy's message: on the left of the chat
    w(3, 700, 400, "Yes, reached 10 min ago", 280),      # mine: on the right
    w(4, 760, 470, "hello", 60), w(4, 900, 470, "10:45", 60),  # mine, the newest
    w(5, 330, 760, "Type a message"),                    # the message box
]
MENU = CHAT + [w(10, 780, 500, "Reply"), w(11, 780, 530, "Copy"), w(12, 780, 560, "Delete")]
DIALOG = CHAT + [w(20, 400, 380, "Delete message?"), w(21, 400, 430, "Delete for everyone", 170),
                 w(22, 400, 470, "Delete for me", 120), w(23, 400, 510, "Cancel")]
DONE = [x for x in CHAT if x["text"] != "hello"] + [w(4, 700, 470, "You deleted this message", 220)]


@pytest.fixture
def phone(monkeypatch):
    state = {"screens": [CHAT, MENU, DIALOG, DONE], "clicks": [], "escape": 0, "front": True, "opened": []}

    async def chat(name, text="", browser="", exact=False):
        state["opened"].append((name, exact))
        return {"opened_chat": "Daddy", "screen_text": ""}

    async def words(browser):
        if not state["front"]:
            return {"error": whatsapp.AWAY}
        return state["screens"].pop(0) if len(state["screens"]) > 1 else state["screens"][0]

    async def still(browser):
        return state["front"]

    monkeypatch.setattr(whatsapp, "whatsapp_chat", chat)
    monkeypatch.setattr(whatsapp, "_whatsapp_words", words)
    monkeypatch.setattr(whatsapp, "_still_whatsapp", still)
    monkeypatch.setattr(whatsapp, "_press_escape", lambda: state.__setitem__("escape", state["escape"] + 1))
    monkeypatch.setattr(screen, "_window_box", lambda: BOX)
    monkeypatch.setattr(screen, "_click", lambda x, y: state["clicks"].append(("left", x, y)))
    monkeypatch.setattr(screen, "_right_click", lambda x, y: state["clicks"].append(("right", x, y)))
    monkeypatch.setattr(whatsapp_delete, "is_windows", lambda: True, raising=False)
    monkeypatch.setattr("app.tools._shell.is_windows", lambda: True)
    for name in ("MENU_SETTLE", "DIALOG_SETTLE", "DONE_SETTLE"):
        monkeypatch.setattr(whatsapp_delete, name, 0)
    return state


def run(coro):
    return asyncio.run(coro)


def test_only_my_own_messages_and_the_newest_first():
    mine = whatsapp_delete.my_messages(CHAT, BOX)
    assert [m["text"] for m in mine] == ["Yes, reached 10 min ago", "hello 10:45"]
    assert whatsapp_delete.pick(CHAT, BOX)["text"] == "hello 10:45"
    assert whatsapp_delete.pick(CHAT, BOX, "reached")["text"] == "Yes, reached 10 min ago"
    assert whatsapp_delete.pick(CHAT, BOX, "did you reach") is None  # Daddy's message: never


def test_deletes_the_newest_for_everyone_and_checks_it(phone):
    out = run(whatsapp_delete.delete_whatsapp_message("Daddy"))
    assert out == {"deleted": "hello 10:45", "in": "Daddy", "for": "everyone"}
    assert phone["opened"] == [("Daddy", True)]  # the chat, opened as carefully as for sending
    kinds = [c[0] for c in phone["clicks"]]
    assert kinds == ["right", "left", "left"]  # the message, Delete, Delete for everyone
    assert phone["clicks"][2][2] == 439  # the middle of "Delete for everyone", not "Delete for me"


def test_too_old_for_everyone_deletes_nothing(phone):
    phone["screens"] = [CHAT, MENU, [x for x in DIALOG if x["text"] != "Delete for everyone"], DONE]
    out = run(whatsapp_delete.delete_whatsapp_message("Daddy"))
    assert "deleted nothing" in out["error"] and "only for me" in out["error"]
    assert phone["escape"] == 1 and len(phone["clicks"]) == 2  # cancelled: no third click


def test_only_for_me_when_asked(phone):
    phone["screens"] = [CHAT, MENU, DIALOG, [x for x in CHAT if x["text"] != "hello"]]
    out = run(whatsapp_delete.delete_whatsapp_message("Daddy", for_everyone=False))
    assert out["for"] == "you only" and "not_seen" not in out
    assert phone["clicks"][2][2] == 479  # "Delete for me"


def test_nothing_of_mine_or_no_delete_in_the_menu(phone):
    phone["screens"] = [CHAT]
    out = run(whatsapp_delete.delete_whatsapp_message("Daddy", "good night"))
    assert "can't see a message of yours" in out["error"]
    phone["screens"] = [CHAT, CHAT]  # the menu never came
    out = run(whatsapp_delete.delete_whatsapp_message("Daddy"))
    assert "didn't show Delete" in out["error"] and phone["escape"] == 1


def test_stops_when_another_window_comes_up(phone):
    phone["front"] = False
    assert run(whatsapp_delete.delete_whatsapp_message("Daddy"))["error"] == whatsapp.AWAY
    assert phone["clicks"] == []


def test_it_asks_first_and_needs_the_words():
    from app.agents import risk
    from app.agents.base import SAID, said_for

    tool = whatsapp_delete.get_tools()[0]
    assert tool.confirm and risk.level(tool.name) == 4
    token = SAID.set("send hello to daddy")
    try:
        assert said_for("delete_whatsapp_message")  # a misheard request can't delete
    finally:
        SAID.reset(token)
    token = SAID.set("delete the message I sent to daddy")
    try:
        assert said_for("delete_whatsapp_message") is None
    finally:
        SAID.reset(token)
