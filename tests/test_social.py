"""Social media actions (like, subscribe, comments...) and WhatsApp by name, on fake windows."""

import asyncio

import pytest

from app.tools import screen, social, uia, whatsapp
from app.tools.uia import Element


def run(coro):
    return asyncio.run(coro)


def el(id, type, name, y=500, toggle=None, offscreen=False, x=100, w=80, h=40):
    return Element(id, type, name, x, y, w, h, offscreen, toggle)


class FakeWindow:
    """A window whose buttons change when pressed, like a real page. on_press[id](window) runs on a press."""

    def __init__(self, elements, title="Song - YouTube - Google Chrome", on_press=None):
        self.elements = {e.id: e for e in elements}
        self.title = title
        self.on_press = on_press or {}
        self.pressed = []
        self.clicked = []

    async def window_elements(self, hwnd=None):
        return self.title, list(self.elements.values())

    async def act(self, element, do="press", hwnd=None, unless=""):
        e = self.elements.get(element.id)
        if e is None:
            return uia.Result("gone")
        if do == "press":
            state = {True: "On", False: "Off"}.get(e.toggle, "")
            if unless and state == unless:
                return uia.Result("already", e.name, e.toggle)
            self.pressed.append(e.name)
            if e.id in self.on_press:
                self.on_press[e.id](self)
            elif e.toggle is not None:
                e.toggle = not e.toggle
        e = self.elements.get(element.id, e)
        return uia.Result({"press": "toggle"}.get(do, do), e.name, e.toggle, e.x, e.y, e.w, e.h, e.offscreen)

    async def click(self, element):
        self.clicked.append((element.x, element.y))


@pytest.fixture
def page(monkeypatch):
    def make(elements, **kw):
        window = FakeWindow(elements, **kw)
        monkeypatch.setattr(social, "is_windows", lambda: True)
        monkeypatch.setattr(uia, "window_elements", window.window_elements)
        monkeypatch.setattr(uia, "act", window.act)
        monkeypatch.setattr(uia, "click", window.click)
        real_sleep = asyncio.sleep
        monkeypatch.setattr(asyncio, "sleep", lambda s, result=None: real_sleep(0, result))
        return window
    return make


def youtube(liked=False):
    return [
        el("doc", "Document", "Song - YouTube", y=100, h=900, w=1500),
        el("sub", "Button", "Subscribe to Jai Music.", y=600),
        el("like", "Button", "like this video along with 1,234 other people", y=600, toggle=liked),
        el("dis", "Button", "Dislike this video", y=600, toggle=False),
        el("share", "Button", "Share", y=600),
        el("more", "Button", "More actions", y=600),
        el("heading", "Text", "1,234 Comments", y=1400, offscreen=True),
        el("clike", "Button", "Like this comment along with 5 other people", y=1600, toggle=False, offscreen=True),
    ]


# ---- reading the window ---------------------------------------------------------------------


def test_parse_list_and_act():
    out = ("WINDOW\tSong - YouTube - Google Chrome\n"
           "42.7.1\tButton\tlike this video along with 1 other people\t530\t1001\t136\t61\tFalse\tOff\t\n"
           "42.7.2\tText\t1,234 Comments\t61\t1269\t148\t43\tTrue\t\t\n"
           "broken line\n")
    title, found = uia.parse_list(out)
    assert title == "Song - YouTube - Google Chrome"
    assert found[0] == Element("42.7.1", "Button", "like this video along with 1 other people", 530, 1001, 136, 61,
                               False, False)
    assert found[1].offscreen and found[1].toggle is None and not found[1].on_screen
    assert found[0].center == (598, 1031)
    assert uia.parse_act("toggle\tlike this video\tOn\t1\t2\t3\t4\tFalse") == uia.Result(
        "toggle", "like this video", True, 1, 2, 3, 4, False)
    assert uia.parse_act("GONE").did == "gone" and uia.parse_act("").did == "gone"


def test_pick_prefers_the_post_in_the_middle_of_the_screen():
    feed = [el("a", "Button", "Like", y=150), el("b", "Button", "Like", y=520), el("c", "Button", "Like", y=900),
            el("d", "Button", "Like", y=2000, offscreen=True)]
    window = el("doc", "Document", "Feed", y=100, h=900)
    assert social.pick(feed, window).id == "b"
    assert social.pick([feed[3]], window).id == "d"  # none on screen: the first, scrolled to
    assert social.pick([], window) is None


@pytest.mark.parametrize(("name", "action", "found"), [
    ("like this video along with 20,175,646 other people", "like", True),  # YouTube
    ("Like", "like", True),  # Instagram, Facebook
    ("123 Likes. Like", "like", True),  # X
    ("React Like", "like", True),  # LinkedIn
    ("Like this comment along with 5 other people", "like", False),  # a comment, not the video
    ("Dislike this video", "like", False),
    ("Subscribe to jawed.", "subscribe", True),
    ("Unsubscribe from jawed.", "subscribe", False),
    ("Follow", "follow", True),
    ("Followers", "follow", False),
    ("Share", "share", True),
    ("Save", "save", True),
    ("Save as PDF", "save", False),
    ("upvote", "upvote", True),
])
def test_which_buttons_do_what(name, action, found):
    assert bool(social.matches([el("x", "Button", name)], social.ACTIONS[action])) is found


# ---- like, subscribe, follow ------------------------------------------------------------------


def test_like_presses_the_video_and_checks_it(page):
    window = page(youtube())
    out = run(social.social_action("like"))
    assert out["done"] == "liked" and window.pressed == ["like this video along with 1,234 other people"]
    assert window.elements["clike"].toggle is False  # the comment's like was left alone


def test_like_never_unlikes(page):
    window = page(youtube(liked=True))
    assert run(social.social_action("like"))["already"] == "liked"
    assert window.pressed == []


def test_like_checked_again_right_before_pressing(page, monkeypatch):
    window = page(youtube())

    async def stale(hwnd=None):  # the list says not liked, but it was liked meanwhile
        title, items = await window.window_elements()
        return title, [Element(**{**e.__dict__, "toggle": False}) if e.id == "like" else e for e in items]

    window.elements["like"].toggle = True
    monkeypatch.setattr(uia, "window_elements", stale)
    assert run(social.social_action("like"))["already"] == "liked"
    assert window.pressed == []


def test_unlike(page):
    window = page(youtube(liked=True))
    assert run(social.social_action("unlike"))["done"] == "un-liked"
    assert window.elements["like"].toggle is False
    assert run(social.social_action("unlike")) == {"already": "not liked", "window": window.title}


def test_like_that_needs_a_sign_in(page):
    def sign_in_box(w):  # signed out: the button stays, a sign-in box opens
        w.elements["signin"] = el("signin", "Button", "Sign in", y=300)
    page(youtube(), on_press={"like": sign_in_box})
    out = run(social.social_action("like"))
    assert "sign in" in out["error"] and "done" not in out


def test_subscribe_and_already_subscribed(page):
    def subscribed(w):  # YouTube swaps the button
        del w.elements["sub"]
        w.elements["sub2"] = el("sub2", "Button", "Unsubscribe from Jai Music.", y=600)
    window = page(youtube(), on_press={"sub": subscribed})
    assert run(social.social_action("subscribe"))["done"] == "subscribed"
    assert run(social.social_action("subscribe"))["already"] == "subscribed"
    assert window.pressed == ["Subscribe to Jai Music."]


def test_unsubscribe_answers_the_are_you_sure_box(page):
    def menu(w):
        w.elements["confirm"] = el("confirm", "Button", "Unsubscribe", y=400)

    def gone(w):
        del w.elements["subbed"]
        del w.elements["confirm"]
        w.elements["sub"] = el("sub", "Button", "Subscribe to Jai Music.", y=600)
    window = page([el("subbed", "Button", "Subscribed", y=600)], on_press={"subbed": menu, "confirm": gone})
    assert run(social.social_action("unsubscribe"))["done"] == "unsubscribed"
    assert window.pressed == ["Subscribed", "Unsubscribe"]


def test_save_behind_the_more_menu(page):
    def open_menu(w):
        w.elements["save"] = el("save", "MenuItem", "Save", y=650)
    window = page(youtube(), on_press={"more": open_menu, "save": lambda w: None})
    out = run(social.social_action("save"))
    assert window.pressed == ["More actions", "Save"]
    assert out["pressed"] == "Save"


def test_share_and_unknown(page):
    page(youtube())
    assert run(social.social_action("share"))["done"] == "opened sharing"
    assert "can_do" in run(social.social_action("dance"))
    assert "can't find a follow button" in run(social.social_action("follow"))["error"]


# ---- comments ---------------------------------------------------------------------------------


def test_show_comments_scrolls_to_them_and_reads_the_screen(page, monkeypatch):
    window = page(youtube())
    wheel = []
    monkeypatch.setattr(social, "_scroll_page", lambda p, ticks: wheel.append(ticks))

    async def text():
        return "1,234 Comments\n@ravi great song\n@sita nice"
    monkeypatch.setattr(social, "_screen_text", text)
    out = run(social.social_action("see comments"))
    assert out == {"comments": "scrolled", "window": window.title, "screen_text": "1,234 Comments\n@ravi great song\n"
                                                                                  "@sita nice"}
    assert wheel and wheel[0] < 0  # turned the wheel down so they're near the top


def test_show_comments_opens_the_comments_button(page, monkeypatch):
    window = page([el("c", "Button", "View 87 comments", y=500), el("like", "Button", "Like", y=400)],
                  title="Reel - Instagram")
    monkeypatch.setattr(social, "_screen_text", lambda: asyncio.sleep(0, "comments here"))
    assert run(social.social_action("show_comments"))["comments"] == "opened"
    assert window.pressed == ["View 87 comments"]


def test_comment_box(page):
    window = page(youtube() + [el("box", "Text", "Add a comment...", y=700)])
    out = run(social.social_action("comment"))
    assert out == {"ready_to_type": True, "box": "Add a comment...", "window": window.title}
    assert window.clicked == [(100, 700)]  # YouTube's box opens on a click


def test_no_window(page, monkeypatch):
    page([])
    assert "can't find a like button" in run(social.social_action("like"))["error"]
    assert "comment box" in run(social.social_action("comment_box"))["error"]


# ---- click_on_screen finds icons by name --------------------------------------------------------


def test_click_on_screen_falls_back_to_button_names(page, monkeypatch):
    window = page([el("bell", "Button", "Notifications", y=50), el("s", "Button", "Search", y=50, x=300),
                   el("t", "Text", "Search results for cats", y=200)])
    monkeypatch.setattr(screen, "is_windows", lambda: True)
    monkeypatch.setattr(screen, "_words", lambda: asyncio.sleep(0, []))  # no words on screen at all
    assert run(screen.click_on_screen("notifications"))["button"] == "Notifications"
    assert run(screen.click_on_screen("Search"))["button"] == "Search"  # the button, not the text
    assert window.pressed == ["Notifications", "Search"]
    assert "can't see" in run(screen.click_on_screen("Gallery"))["error"]
    window.elements["post"] = el("post", "Button", "Send message now", y=50, x=500)
    assert "can't see" in run(screen.click_on_screen("message now"))["error"]
    window.elements["post2"] = el("post2", "Button", "Send now", y=50, x=600)
    assert "can't see" in run(screen.click_on_screen("Send now"))["error"]  # sending: never by click_on_screen
    assert run(screen.send_now("Send now"))["button"] == "Send now"  # send_now (the owner was asked) may
    assert window.pressed == ["Notifications", "Search", "Send now"]


# ---- WhatsApp by name -------------------------------------------------------------------------

CHATS = [  # line, x, y, w, h, text: after typing "amma" in the search box at y=120
    (0, 60, 110, 200, 20, "amma"),  # the search box itself
    (1, 120, 200, 60, 20, "Chats"),
    (2, 120, 260, 60, 20, "Amma"),
    (3, 120, 290, 200, 20, "Call me when you reach amma said"),
    (4, 120, 340, 60, 20, "Amma"), (4, 190, 340, 60, 20, "Hyd"),
]


def words(rows):
    return screen.parse_words("\n".join("\t".join(map(str, r)) for r in rows))


def test_pick_chat():
    assert whatsapp.pick_chat(words(CHATS), "Amma", below_y=120)["y"] == 270  # the exact name, not the box
    hyd = whatsapp.pick_chat(words(CHATS), "amma hyd", below_y=120)
    assert hyd["line"] == "Amma Hyd"
    two = whatsapp.pick_chat(words([(0, 60, 110, 100, 20, "ravi"), (1, 120, 260, 60, 20, "Ravi"),
                                    (1, 190, 260, 60, 20, "Kumar"), (2, 120, 320, 60, 20, "Ravi"),
                                    (2, 190, 320, 60, 20, "Teja")]), "ravi", below_y=120)
    assert two == ["Ravi Kumar", "Ravi Teja"]  # ask which one
    assert whatsapp.pick_chat(words(CHATS[:2]), "Amma", below_y=120) is None


@pytest.fixture
def whatsapp_app(monkeypatch):
    log = []

    async def switched(name):
        log.append(("switch", name))
        return {"switched_to": "WhatsApp"}

    from app.tools import apps, keyboard
    monkeypatch.setattr(whatsapp, "is_windows", lambda: True)
    monkeypatch.setattr(apps, "switch_to_app", switched)
    monkeypatch.setattr(whatsapp, "foreground_app", lambda: "WhatsApp.exe")
    monkeypatch.setattr(whatsapp, "LOAD_SECONDS", 0)
    monkeypatch.setattr(whatsapp, "SEARCH_SETTLE", 0)
    monkeypatch.setattr(whatsapp, "OPEN_SETTLE", 0)
    screens = [words([(0, 60, 110, 200, 20, "Search or start a new chat")]), words(CHATS)]
    monkeypatch.setattr(screen, "_words", lambda: asyncio.sleep(0, screens.pop(0) if len(screens) > 1 else screens[0]))
    monkeypatch.setattr(screen, "_click", lambda x, y: log.append(("click", x, y)))
    monkeypatch.setattr(screen, "_window_box", lambda: (0, 0, 1000, 800))
    monkeypatch.setattr(keyboard, "_send", lambda events: log.append(("keys", len(events))))
    monkeypatch.setattr(whatsapp, "_press_enter", lambda: log.append(("enter",)))
    monkeypatch.setattr(whatsapp, "_press_escape", lambda: log.append(("esc",)))
    return log


def test_send_whatsapp_by_name(whatsapp_app):
    out = run(whatsapp.send_whatsapp_to("Amma", "I'll be late"))
    assert out == {"sent_whatsapp_to": "Amma", "in": "WhatsApp app"}
    clicks = [entry for entry in whatsapp_app if entry[0] == "click"]
    assert clicks == [("click", 160, 120), ("click", 150, 270)]  # the search box, then the chat
    assert whatsapp_app[-1] == ("enter",)


def test_an_old_search_left_in_the_box_doesnt_hide_it(whatsapp_app, monkeypatch):
    """19 Dec: 'Nithin' was still typed in WhatsApp's search box, so its 'Search' words weren't on the screen."""
    from app.tools import uia

    old = words([(0, 60, 110, 80, 20, "Nithin")])
    keys, clicked, named = [], [], []
    monkeypatch.setattr(whatsapp, "SEARCH_BOX_POLL", 0)
    monkeypatch.setattr(whatsapp, "_press_escape", lambda: keys.append("esc"))
    monkeypatch.setattr(uia, "window_elements", lambda hwnd=None: asyncio.sleep(0, ("WhatsApp", named)))

    async def click(element):
        clicked.append(element.name)

    monkeypatch.setattr(uia, "click", click)

    def show(*screens):
        left = list(screens)
        monkeypatch.setattr(screen, "_words", lambda: asyncio.sleep(0, left.pop(0) if len(left) > 1 else left[0]))

    # Esc clears the old search, and the box is seen again
    show(old, words([(0, 60, 110, 200, 20, "Search or start a new chat")]), words(CHATS))
    assert run(whatsapp.read_whatsapp("Amma"))["opened_chat"] == "Amma" and keys == ["esc"]
    # or Windows names the box although it has text in it: no Esc needed
    named.append(el("s", "Edit", "Search or start a new chat", y=100, x=40, w=240, h=20))
    show(old, words(CHATS))
    assert run(whatsapp.read_whatsapp("Amma"))["opened_chat"] == "Amma"
    assert clicked == ["Search or start a new chat"] and keys == ["esc"]
    # nothing at all: said plainly after a few seconds of looking
    named.clear()
    monkeypatch.setattr(whatsapp, "SEARCH_BOX_WAIT", 0)
    show(old)
    assert "search box" in run(whatsapp.read_whatsapp("Amma"))["error"]


def test_several_chats_are_named_and_no_search_is_left_behind(whatsapp_app, monkeypatch):
    keys = []
    monkeypatch.setattr(whatsapp, "_press_escape", lambda: keys.append("esc"))
    monkeypatch.setattr(whatsapp, "pick_chat", lambda words, name, below: ["Nithin Home", "Nithin Office"])
    out = run(whatsapp.send_whatsapp_to("Nithin", "hi"))
    assert out["error"] == "Several chats match 'Nithin': Nithin Home, Nithin Office. Which one?" and keys == ["esc"]
    assert ("enter",) not in whatsapp_app


def test_read_whatsapp_by_name(whatsapp_app):
    out = run(whatsapp.read_whatsapp("Amma"))
    assert out["opened_chat"] == "Amma" and "Call me when you reach" in out["screen_text"]
    assert ("enter",) not in whatsapp_app


def test_whatsapp_reads_only_its_own_window(whatsapp_app, monkeypatch):
    monkeypatch.setattr(screen, "_window_box", lambda: (0, 0, 1000, 330))  # the Amma Hyd line is outside
    out = run(whatsapp.read_whatsapp("Amma"))
    assert "Amma Hyd" not in out["screen_text"] and "Chats" in out["screen_text"]


def test_whatsapp_stops_when_another_window_comes_up(whatsapp_app, monkeypatch):
    fronts = iter(["WhatsApp.exe"] * 3 + ["brave.exe"] * 50)  # the owner clicked on Brave meanwhile
    monkeypatch.setattr(whatsapp, "foreground_app", lambda: next(fronts))
    out = run(whatsapp.send_whatsapp_to("Amma", "hi"))
    assert "isn't the window in front" in out["error"]
    assert not [e for e in whatsapp_app if e[0] in ("keys", "enter")]  # nothing typed anywhere


def test_whatsapp_never_sends_when_unsure(whatsapp_app, monkeypatch):
    assert "no WhatsApp chat called" in run(whatsapp.send_whatsapp_to("Gopal", "hi"))["error"]
    assert "empty" in run(whatsapp.send_whatsapp_to("Amma", "  "))["error"]
    monkeypatch.setattr(whatsapp, "foreground_app", lambda: "chrome.exe")  # WhatsApp went away
    monkeypatch.setattr(whatsapp, "WAIT_FOR_FRONT", 0.01)
    monkeypatch.setattr(whatsapp, "POLL_SECONDS", 0.001)
    assert "front" in run(whatsapp.send_whatsapp_to("Amma", "hi"))["error"]
    assert ("enter",) not in whatsapp_app


def test_whatsapp_web_in_the_named_browser(page, monkeypatch, whatsapp_app):
    from app.tools import browser
    opened = []

    async def open_website(site, browser=None, new_tab=False):
        opened.append((site, browser))
        return {"opened": "https://web.whatsapp.com", "browser": browser}
    monkeypatch.setattr(browser, "open_website", open_website)
    box = el("search", "Edit", "Search input textbox", y=100, x=40, w=240, h=20)
    window = page([el("doc", "Document", "WhatsApp", y=0, h=900), box], title="WhatsApp - Google Chrome")
    monkeypatch.setattr(whatsapp, "foreground_title", lambda: "(2) WhatsApp - Google Chrome")
    monkeypatch.setattr(screen, "_words", lambda: asyncio.sleep(0, words(CHATS)))
    out = run(whatsapp.send_whatsapp_to("Amma", "hi", browser="chrome"))
    assert opened == [("whatsapp web", "chrome")]
    assert out == {"sent_whatsapp_to": "Amma", "in": "chrome"}
    assert window.clicked == [(40, 100)]  # into the search box

    window.elements = {"qr": el("qr", "Text", "Scan the QR code to log in")}
    assert "isn't logged in" in run(whatsapp.read_whatsapp("Amma", browser="chrome"))["error"]

    window.title = "Brave Search - Brave"  # the owner's own search page is in front: not its search box
    window.elements = {"s": el("s", "Edit", "Search", y=100)}
    monkeypatch.setattr(whatsapp, "WEB_READY_SECONDS", 0)
    assert "isn't the window in front" in run(whatsapp.read_whatsapp("Amma", browser="brave"))["error"]
    assert window.clicked == [(40, 100)]


# ---- offline commands and the agents' rules --------------------------------------------------


@pytest.mark.parametrize(("said", "action", "reply"), [
    ("Jarvis, like this video.", "like", "Liked."),
    ("subscribe to this channel", "subscribe", "It's already subscribed."),
    ("unlike it", "unlike", "It isn't liked."),
    ("follow him", "follow", "The site wants you to sign in."),
    ("save this video", "save", "Saved."),
    ("show me the comments", "show_comments", "Here are the comments."),
    ("see the comments below", "show_comments", "Here are the comments."),
])
def test_offline_social(monkeypatch, said, action, reply):
    from app.desktop import offline

    answers = {"like": {"done": "liked"}, "subscribe": {"already": "subscribed"}, "unlike": {"already": "not liked"},
               "follow": {"error": "The site wants you to sign in."}, "save": {"done": "saved"},
               "show_comments": {"comments": "scrolled", "screen_text": "..."}}
    asked = []

    async def social_action(a):
        asked.append(a)
        return answers[a]
    monkeypatch.setattr(social, "social_action", social_action)
    assert run(offline.handle(said)) == reply
    assert asked == [action]


def test_offline_save_the_file_is_still_a_shortcut(monkeypatch):
    from app.desktop import offline
    from app.tools import keyboard

    pressed = []

    async def press(name):
        pressed.append(name)
        return {"pressed": name}
    monkeypatch.setattr(keyboard, "press_shortcut", press)
    run(offline.handle("save the file"))
    assert pressed == ["save"]


def test_agents_know_the_rules():
    from app.agents.daily import DailyAgent
    from app.agents.laptop import LaptopAgent
    from tests.test_agents import ScriptedLLM

    laptop = LaptopAgent(ScriptedLLM()).instructions
    assert "social_action" in laptop and "What should I comment?" in laptop and "show_comments" in laptop
    daily = DailyAgent(ScriptedLLM()).instructions
    assert "send_whatsapp_to" in daily and "read_whatsapp" in daily and "pass it as browser" in daily


def test_read_the_comments_is_not_the_fast_show_comments():
    from app.desktop import offline

    assert run(offline.handle("read the comments below")) is None  # read out (read_aloud), not just opened


def test_a_named_button_is_pressed_without_the_mouse_even_when_its_words_show(page, monkeypatch):
    """Master prompt phase 5: the accessibility name first (no screen position), the screen's words only when
    Windows names none or several."""
    window = page([el("sub", "Button", "Subscribe", y=50), el("a", "Button", "Settings", y=60),
                   el("b", "Button", "Settings", y=70)])
    clicks = []
    monkeypatch.setattr(screen, "is_windows", lambda: True)
    monkeypatch.setattr(screen, "_click", lambda x, y: clicks.append((x, y)))
    monkeypatch.setattr(screen, "_window", lambda: "Song - YouTube")
    shown = screen.parse_words("0\t90\t40\t90\t20\tSubscribe\n1\t90\t60\t60\t20\tSettings\n2\t90\t70\t60\t20\tSettings")
    monkeypatch.setattr(screen, "_words", lambda: asyncio.sleep(0, shown))
    assert run(screen.click_on_screen("Subscribe"))["button"] == "Subscribe"
    assert window.pressed == ["Subscribe"] and clicks == []  # pressed by name: no mouse
    out = run(screen.click_on_screen("Settings"))  # two named Settings buttons: the screen's words decide (and ask)
    assert "Which one" in out["error"] and window.pressed == ["Subscribe"]
