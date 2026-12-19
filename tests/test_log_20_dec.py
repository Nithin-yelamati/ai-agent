# ruff: noqa: E501  (sentences from the log)
"""What went wrong in the log of 19 Dec, 23:23 to 23:33, and "I have to shout 3 to 4 times" (Jai Surya)."""

import asyncio
import types

import pytest

from app.agents import recent
from app.desktop import site_search, window_words
from app.desktop.offline_commands import understand
from app.tools import browser, keyboard, uia, windows
from app.voice import free_voice as fv
from app.voice.edge_stream import EdgeStream


def run(coro):
    return asyncio.run(coro)


# ---- searching inside a site --------------------


@pytest.mark.parametrize("said, site, words", [
    ("search for video songs in YouTube", "youtube", "video songs"), ("Search for video songs in YouTube.", "youtube", "video songs"),
    ("Now search in Amazon dot in search bar. For Moto G60 Pro.", "amazon", "Moto G60 Pro"),
    ("search in Amazon search portal for moto Edge 60 Pro", "amazon", "moto Edge 60 Pro"),
    ("Now search in Flipkart that there is a mobile called Moto G60 Pro.", "flipkart", "Moto G60 Pro"),
    ("search amazon for running shoes", "amazon", "running shoes"), ("find a red kurta on flipkart", "flipkart", "a red kurta"),
    ("youtube lo telugu songs search chey", "youtube", "telugu songs"), ("యూట్యూబ్", None, None),
    ("search for python on wikipedia", "wikipedia", "python")])
def test_search_in_the_site_that_was_named(said, site, words):
    call = understand(said)
    if site is None:
        assert call["tool"] != "search_site"
    else:
        assert call == {"tool": "search_site", "args": {"site": site, "query": words}}


def test_the_search_bar_is_the_one_of_the_open_site():
    said = "now search in search bar for moto g 60 pro"
    assert understand(said)["tool"] == "none"  # no site is open: the AI asks, never Google for "in search bar for ..."
    recent.note("open_website", {"site": "Amazon"}, {"opened": "x"})
    assert understand(said)["args"] == {"site": "amazon", "query": "moto g 60 pro"}


def test_only_the_site_was_said():
    assert understand("search amazon dot in in brave") == {"tool": "open_website", "args": {"site": "Amazon", "browser": "Brave"}}


@pytest.mark.parametrize("said", ["Now search for", "search", "search for"])
def test_half_a_search_searches_nothing(said):
    assert understand(said)["tool"] == "none"


def test_other_searches_stay_google():
    assert understand("search google for python jobs") == {"tool": "web_search", "args": {"query": "python jobs"}}
    assert understand("search for best laptops under 50000") == {"tool": "web_search", "args": {"query": "best laptops under 50000"}}
    assert site_search.parse("search for the amazon rainforest") is None


def test_the_address_is_the_sites_own_search(monkeypatch):
    went = []

    async def go(url, b=None, new_tab=False):
        went.append(url)
        return "brave"

    monkeypatch.setattr(browser, "_go", go)
    assert run(browser.search_site("Amazon.in", "Moto G60 & more"))["site"] == "Amazon"
    assert went == ["https://www.amazon.in/s?k=Moto+G60+%26+more"]
    assert "error" in run(browser.search_site("mybank", "x")) and "error" in run(browser.search_site("youtube", " "))


# ---- a private window, and keys by name --------------------


@pytest.mark.parametrize("said, named", [("Open Brave new private tab", "brave"), ("open a private window", ""), ("open incognito mode in chrome", "chrome"),
                                         ("new incognito tab", ""), ("open a new private tab in brave", "brave")])
def test_a_private_window(said, named):
    assert window_words.window_command(said) == ("private", {"browser": named})


def test_it_opens_without_pressing_keys(monkeypatch):
    from app.tools import apps

    started = []
    monkeypatch.setattr(apps, "find_app", lambda name: f"C:/{name}.exe")
    monkeypatch.setattr(apps, "_launch_with", lambda target, how: started.append((target, how)))
    assert run(browser.private_window("Brave")) == {"private_window": "Brave"} and started == [("C:/brave.exe", "--incognito")]


@pytest.mark.parametrize("said, keys", [("Press control plus shift plus n.", "control shift n"), ("press ctrl+t", "control t"), ("press F5", "f5"),
                                        ("press windows d", "windows d"), ("press page down", "page down")])
def test_keys_said_by_name(said, keys):
    assert window_words.window_command(said) == ("keys", {"keys": keys})


@pytest.mark.parametrize("said", ["press yes", "press the blue button", "press enter", "press charges against him", "press a", "click post"])
def test_other_things_to_press_are_not_keys(said):
    found = window_words.window_command(said)
    assert found is None or said == "press a"


def test_dangerous_keys_are_not_pressed(monkeypatch):
    pressed = []
    monkeypatch.setattr(keyboard, "is_windows", lambda: True)
    monkeypatch.setattr(keyboard, "_send", pressed.append)
    for keys in ("alt f4", "control w", "shift delete", "control enter", "windows r", "control shift delete"):
        assert "don't press" in run(keyboard.press_keys(keys))["error"]
    assert pressed == []
    assert run(keyboard.press_keys("control shift n"))["pressed_keys"] == "Control + Shift + N" and len(pressed) == 1


# ---- the video that was always "gone" --------------------


def link(name, x=100, y=100, id="1"):
    return uia.Element(id=id, type="Hyperlink", name=name, x=x, y=y, w=300, h=40)


@pytest.fixture
def page(monkeypatch):
    state = {"looks": [], "pressed": [], "clicked": []}

    async def elements(hwnd=None):
        return "YouTube", state["looks"].pop(0) if len(state["looks"]) > 1 else state["looks"][0]

    async def press(e, *a, **k):
        state["pressed"].append(e.id)
        return uia.Result("gone")

    async def click(e):
        state["clicked"].append(e.id)

    monkeypatch.setattr("app.tools._shell.is_windows", lambda: True)
    monkeypatch.setattr(browser, "_foreground_browser", lambda: "brave")
    for name, what in (("window_elements", elements), ("press", press), ("click", click)):
        monkeypatch.setattr(uia, name, what)
    return state


def test_a_video_that_is_made_anew_is_clicked_at_its_place(page):
    page["looks"] = [[link("Lofi beats to study 3 hours ago, 12 views", id="a")], [link("Lofi beats to study 3 hours ago, 14 views", id="b")]]
    assert run(browser.play_shown_video(1))["playing"].startswith("Lofi") and page["clicked"] == ["b"]


def test_shorts_are_found_by_their_own_name(page):
    page["looks"] = [[link("A long video about cooking rice, 10 minutes", y=50), link("Funny cat, 2 million views - play Short", x=500, y=400, id="s")]]
    assert run(browser.play_shown_video(1, shorts=True))["playing"].startswith("Funny cat") and page["clicked"] == ["s"]


@pytest.mark.parametrize("said", ["Play the short first video.", "Now play the short first video.", "Play the shots", "play the first short"])
def test_shorts_need_no_ai(said):
    from app.desktop import offline

    assert next(h for p, h in offline.COMMANDS if p.match(offline.clean(said))) is offline._play_short


# ---- scrolling the page, not the menu --------------------


@pytest.mark.parametrize("said", ["Scroll down little bit.", "No. Scroll the YouTube", "scroll the youtube video", "scroll down a little bit"])
def test_scrolling_needs_no_ai(said):
    from app.desktop import offline, plainly

    def knows(t):
        return any(p.match(offline.clean(t)) and h is offline._scroll for p, h in offline.COMMANDS)

    assert knows(plainly.plainly(said, knows))


def test_it_scrolls_with_the_wheel_over_the_page(monkeypatch):
    from app.tools import screen

    turned, keys = [], []
    monkeypatch.setattr(browser, "_foreground_browser", lambda: "brave")
    monkeypatch.setattr(browser, "SCROLL_EVERY", 0)
    monkeypatch.setattr(screen, "_window_box", lambda: (0, 0, 1000, 800))
    monkeypatch.setattr(keyboard, "_send", keys.append)
    monkeypatch.setattr(windows, "wheel_here", lambda box, n: turned.append(n) or len(turned) < 3)
    run(browser._scroll_loop(browser.VK_DOWN, "brave"))
    assert turned == [-1, -1, -1] and keys == []  # it stops when the pointer is taken away; no arrow keys into a menu


# ---- the voice --------------------


def test_a_connection_that_came_too_late_is_kept_for_the_next_sentence():
    class Ws:
        closed = False

        async def close(self):
            self.closed = True

    made = []

    async def connect():
        await asyncio.sleep(0.05)
        made.append(Ws())
        return made[-1], made[-1]

    async def go():
        voice = EdgeStream(plain=types.SimpleNamespace(VOICES={"en-IN": "x"}), connect=connect)
        voice.warm()
        with pytest.raises(TimeoutError):
            await asyncio.wait_for(voice._take(), 0.01)  # (free_voice gave up on it for this sentence)
        await asyncio.sleep(0.06)
        assert await voice._take() is made[0] and len(made) == 1  # not lost, not made again
        await voice.close()
        assert made[0].closed

    run(go())


def test_slow_twice_means_the_laptops_voice_for_a_while(monkeypatch):
    monkeypatch.setattr(fv, "_choice", {"fast": False})
    now = [100.0]

    class Slow:
        asked = 0

        async def stream(self, text, language):
            Slow.asked += 1
            await asyncio.sleep(1)
            yield b"x"

    class Laptop:
        def quick(self, language):
            return True

        async def stream(self, text, language):
            yield b"laptop"

    voice = fv.LaptopVoice(Slow(), Laptop(), clock=lambda: now[0], name="the free voice", patience=0.01)

    async def say():
        return b"".join([c async for c in voice.stream("hi", "en-IN")])

    run(say())
    now[0] += fv.SLOW_SECONDS + 1
    run(say())
    now[0] += 120
    assert run(say()) == b"laptop" and Slow.asked == 2  # not waited for again two minutes later


def test_a_connection_for_a_reply_that_never_came_is_used_again():
    class Ws:
        closed = False

        async def close(self):
            self.closed = True

    made = []

    async def connect():
        made.append(Ws())
        return made[-1], made[-1]

    async def go():
        voice = EdgeStream(plain=types.SimpleNamespace(VOICES={"en-IN": "x"}), connect=connect)
        voice.warm()
        await asyncio.sleep(0.01)
        voice.warm()  # woken again, nothing was said in between
        await asyncio.sleep(0.01)
        assert len(made) == 1
        made[0].closed = True  # the service closed it meanwhile
        voice.warm()
        await asyncio.sleep(0.01)
        assert len(made) == 2 and await voice._take() is made[1]
        await voice.close()

    run(go())


@pytest.mark.parametrize("said, only", [("Hey jarice", True), ("Hey, Jairus.", True), ("Hey Jarvis!", True), ("హే జార్విస్", True),
                                        ("Hey Jarvis open YouTube", False), ("hey Ravi", False), ("Jaipur", False)])
def test_hey_jarvis_again_is_only_a_greeting(said, only):
    from app.desktop import offline

    assert bool(offline._ONLY_WAKE.match(said)) is only
