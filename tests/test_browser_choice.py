"""'Open YouTube in Brave': browser tools open the browser the owner names."""

import asyncio

import pytest

browser = pytest.importorskip("app.tools.browser")


def run(coro):
    return asyncio.run(coro)


@pytest.fixture
def opened(monkeypatch):
    log = {"default": [], "named": []}
    monkeypatch.setattr(browser, "_open", lambda url: log["default"].append(url) or True)
    monkeypatch.setattr(browser.os, "startfile",
                        lambda target, arguments="": log["named"].append((target, arguments)), raising=False)
    return log


def test_browser_names():
    assert browser.browser_key("Brave") == "brave" and browser.browser_key("brave browser") == "brave"
    assert browser.browser_key("the Google Chrome") == "chrome" and browser.browser_key("Edge") == "edge"
    assert browser.browser_key("") is None and browser.browser_key("Safari") is None


def test_opens_in_the_named_browser(monkeypatch, opened):
    monkeypatch.setattr("app.tools.apps.find_app", lambda name: rf"C:\\Apps\\{name}.exe")
    out = run(browser.open_website("youtube.com", browser="Brave"))
    assert out == {"opened": "https://youtube.com", "browser": "brave"}
    assert opened["named"] == [(r"C:\\Apps\\brave.exe", "https://youtube.com")] and opened["default"] == []

    async def video(q):
        return "dQw4w9WgXcQ"

    monkeypatch.setattr(browser, "first_video", video)
    assert run(browser.play_youtube("naatu naatu", browser="brave"))["browser"] == "brave"
    assert opened["named"][-1][1] == "https://www.youtube.com/watch?v=dQw4w9WgXcQ"
    run(browser.web_search("weather", browser="Firefox"))
    assert opened["named"][-1] == (r"C:\\Apps\\firefox.exe", "https://www.google.com/search?q=weather")


def test_falls_back_to_default_browser_and_says_so(monkeypatch, opened):
    monkeypatch.setattr("app.tools.apps.find_app", lambda name: None)  # not installed
    out = run(browser.open_website("youtube.com", browser="Brave"))
    assert out["opened"] == "https://youtube.com" and "default browser" in out["note"]
    assert opened["default"] == ["https://youtube.com"]
    out = run(browser.open_website("youtube.com", browser="Safari"))  # not a browser we know
    assert opened["default"][-1] == "https://youtube.com" and "note" in out


def test_no_browser_named_works_as_before(opened):
    assert run(browser.open_website("github.com")) == {"opened": "https://github.com"}
    assert opened["default"] == ["https://github.com"] and opened["named"] == []


def test_tools_offer_a_browser_argument():
    tools = {t.name: t for t in browser.get_tools()}
    for name in ("open_website", "web_search", "play_youtube"):
        assert "browser" in tools[name].parameters["properties"]
        assert "browser" not in tools[name].parameters["required"]


def test_well_known_sites_by_name(opened):
    assert browser.site_url("Gmail") == "https://mail.google.com"
    assert browser.site_url("open my Gmail") == "https://mail.google.com"
    assert browser.site_url("Google Drive") == "https://drive.google.com"
    assert browser.site_url("instagram account") == "https://www.instagram.com"
    assert browser.site_url("github.com") == "https://github.com"  # addresses work as before
    assert browser.site_url("cheap flights") is None  # still not a site
    assert run(browser.open_website("Gmail")) == {"opened": "https://mail.google.com"}


def test_ordering_and_booking_sites_by_name():
    assert browser.site_url("Swiggy") == "https://www.swiggy.com"
    assert browser.site_url("open my Zomato app") == "https://www.zomato.com"
    assert browser.site_url("IRCTC website") == "https://www.irctc.co.in"
    assert browser.site_url("BookMyShow") == "https://in.bookmyshow.com"
    assert browser.site_url("prime video") == "https://www.primevideo.com"


def test_play_a_later_search_result(monkeypatch, opened):
    async def ids(q):
        return ["aaaaaaaaaaa", "bbbbbbbbbbb", "ccccccccccc"]

    monkeypatch.setattr(browser, "video_ids", ids)
    assert run(browser.play_youtube("naatu naatu", result=2)).items() >= {"playing": "naatu naatu", "result": 2}.items()
    assert opened["default"][-1] == "https://www.youtube.com/watch?v=bbbbbbbbbbb"
    assert run(browser.play_youtube("naatu naatu"))["playing"] == "naatu naatu"  # top result as before
    assert opened["default"][-1].endswith("aaaaaaaaaaa")
    out = run(browser.play_youtube("naatu naatu", result=9))  # fewer results: show the list
    assert out == {"opened_results_for": "naatu naatu"}


def test_play_the_next_one_reuses_the_last_search(monkeypatch, opened):
    assert "Nothing was searched on YouTube" in run(browser.play_youtube(""))["error"]  # only YouTube opened

    async def ids(q):
        assert q == "telugu songs"
        return ["aaaaaaaaaaa", "bbbbbbbbbbb"]

    monkeypatch.setattr(browser, "video_ids", ids)
    run(browser.play_youtube("telugu songs"))
    assert run(browser.play_youtube(result=2)).items() >= {"playing": "telugu songs", "result": 2}.items()
    assert opened["default"][-1].endswith("bbbbbbbbbbb")


def test_play_another_one_moves_on_instead_of_replaying(monkeypatch, opened):
    async def ids(q):
        return ["aaaaaaaaaaa", "bbbbbbbbbbb", "ccccccccccc"]

    monkeypatch.setattr(browser, "video_ids", ids)  # first_video uses it too
    run(browser.play_youtube("lofi"))
    run(browser.play_youtube())  # "play another video"
    run(browser.play_youtube())  # and another
    assert [u[-11:] for u in opened["default"][-2:]] == ["bbbbbbbbbbb", "ccccccccccc"]
    run(browser.play_youtube(result=1))  # "play the first one again"
    assert opened["default"][-1].endswith("aaaaaaaaaaa")
    run(browser.play_youtube())  # the second
    assert run(browser.play_youtube(again=True)).items() >= {"playing": "lofi", "result": 2}.items()
    assert opened["default"][-1].endswith("bbbbbbbbbbb")


@pytest.fixture
def typed(monkeypatch):
    from app.tools import _shell, keyboard

    sent = []
    monkeypatch.setattr(_shell, "is_windows", lambda: True)
    monkeypatch.setattr(keyboard, "_send", sent.append)
    monkeypatch.setattr("time.sleep", lambda s: None)
    return sent


def test_open_brave_then_youtube_stays_in_brave_and_that_tab(monkeypatch, opened, typed):
    from app.tools import apps

    monkeypatch.setattr(apps, "is_windows", lambda: True)
    monkeypatch.setattr(apps, "find_app", lambda name: rf"C:\\Apps\\{name}.exe")
    monkeypatch.setattr(apps, "_launch", lambda target: None)
    monkeypatch.setattr("app.tools.apps.find_app", lambda name: rf"C:\\Apps\\{name}.exe")
    run(apps.open_app("Brave browser"))
    assert browser._last_browser["name"] == "brave"

    monkeypatch.setattr(browser, "_foreground_browser", lambda: "brave")  # Brave is the window in front
    assert run(browser.open_website("YouTube")) == {"opened": "https://www.youtube.com", "browser": "brave"}
    assert opened["named"] == [] and opened["default"] == []  # no new tab, no other browser
    keys = [k for chunk in typed for k in chunk]
    assert keys[:2] == [(0x11, 0, 0), (ord("L"), 0, 0)]  # Ctrl+L: the address bar of this tab
    assert keys[-2:] == [(0x0D, 0, 0), (0x0D, 0, 2)]  # then Enter

    out = run(browser.open_website("Gmail", new_tab=True))  # "open Gmail in a new tab"
    assert out["browser"] == "brave" and opened["named"][-1][1] == "https://mail.google.com"


def test_no_typing_when_another_app_comes_in_front(monkeypatch, opened, typed):
    monkeypatch.setattr("app.tools.apps.find_app", lambda name: rf"C:\\Apps\\{name}.exe")
    fronts = iter(["brave", None])  # Brave in front, then the owner clicks into another app
    monkeypatch.setattr(browser, "_foreground_browser", lambda: next(fronts))
    assert run(browser.open_website("youtube.com"))["browser"] == "brave"
    assert typed == [] and opened["named"] == [(r"C:\\Apps\\brave.exe", "https://youtube.com")]


def test_browser_used_last_wins_over_the_default(monkeypatch, opened):
    monkeypatch.setattr("app.tools.apps.find_app", lambda name: rf"C:\\Apps\\{name}.exe")
    browser._last_browser["name"] = "brave"  # Brave was opened earlier, VS Code is in front now
    assert run(browser.open_website("youtube.com"))["browser"] == "brave"
    assert opened["named"] == [(r"C:\\Apps\\brave.exe", "https://youtube.com")] and opened["default"] == []


@pytest.fixture
def keys(monkeypatch):
    from app.tools import _shell, keyboard

    sent = []
    monkeypatch.setattr(_shell, "is_windows", lambda: True)
    monkeypatch.setattr(keyboard, "_send", sent.append)
    monkeypatch.setattr(browser, "_last_browser", {"name": None})
    real_sleep = asyncio.sleep
    monkeypatch.setattr(browser.asyncio, "sleep", lambda s: real_sleep(0))
    return sent


def test_chord_and_tab_keys():
    assert browser.chord((0x11, ord("T"))) == [(0x11, 0, 0), (84, 0, 0), (84, 0, 2), (0x11, 0, 2)]
    assert browser.tab_keys(3) == [(0x11, ord("3"))]
    assert browser.tab_keys(11) == [(0x11, ord("8"))] + [(0x11, browser.VK_TAB)] * 3  # not Ctrl+9 = the last
    assert browser.BROWSER_KEYS["last_tab"] == (0x11, ord("9"))


def test_browser_control_uses_the_browser_in_front(monkeypatch, keys):
    monkeypatch.setattr(browser, "_foreground_browser", lambda: "chrome")
    assert run(browser.browser_control("new tab")) == {"done": "new_tab", "browser": "chrome"}
    assert keys == [browser.chord(browser.BROWSER_KEYS["new_tab"])]
    assert run(browser.browser_control("go_to_tab", number=2))["tab"] == 2
    assert run(browser.browser_control("go_to_tab", number=10))["tab"] == 10
    assert keys[-1] == [e for k in browser.tab_keys(10) for e in browser.chord(k)]  # one send, tab 8 + 2
    assert "up to tab" in run(browser.browser_control("go_to_tab", number=80))["error"]
    assert "Which tab" in run(browser.browser_control("go_to_tab"))["error"]
    assert "can_do" in run(browser.browser_control("print page"))


def test_browser_control_switches_to_the_named_browser_only(monkeypatch, keys):
    switched = []

    async def switch_to_app(name):
        switched.append(name)
        return {"switched_to": "YouTube - Brave"} if name == "brave" else {"error": "no window"}

    monkeypatch.setattr("app.tools.apps.switch_to_app", switch_to_app)
    monkeypatch.setattr(browser, "_foreground_browser", lambda: None)
    assert run(browser.browser_control("go_back", browser="Brave"))["browser"] == "brave"
    out = run(browser.browser_control("reload", browser="Firefox"))
    assert out == {"error": "Firefox isn't open."} and switched[-1] == "firefox"  # never another browser


def test_media_keys_need_no_browser_window(monkeypatch, keys):
    def no_window():
        raise AssertionError("media keys must not look for a window")

    monkeypatch.setattr(browser, "_foreground_browser", no_window)
    assert run(browser.browser_control("play pause")) == {"done": "play_pause"}
    assert run(browser.browser_control("next_track")) == {"done": "next_track"}
    assert keys == [browser.chord((0xB3,)), browser.chord((0xB0,))]


async def let_it_run(until=lambda: False):
    import time

    for _ in range(500):  # up to about a second, on a slow machine too
        if until():
            return
        await asyncio.to_thread(time.sleep, 0.002)


@pytest.fixture
def turns(monkeypatch):
    """The mouse wheel over the page, only noted down (arrow keys went into Brave's menus, 19 Dec)."""
    from app.tools import screen, windows

    turned = []
    monkeypatch.setattr(screen, "_window_box", lambda: (0, 0, 1000, 800))
    monkeypatch.setattr(windows, "wheel_here", lambda box, notches: turned.append(notches) or True)
    return turned


def test_scroll_keeps_going_until_stop(monkeypatch, keys, turns):
    monkeypatch.setattr(browser, "_foreground_browser", lambda: "chrome")

    async def scenario():
        out = await browser.browser_control("auto_scroll_down")
        assert out["scrolling"] == "down" and out["browser"] == "chrome" and browser.is_scrolling()
        await let_it_run(until=lambda: len(turns) >= 3)  # the fake sleep returns at once: it keeps scrolling
        assert len(turns) >= 3 and set(turns) == {-1} and keys == []  # down, again and again
        assert await browser.browser_control("stop_scrolling") == {"stopped_scrolling": True}
        await let_it_run(until=lambda: False)  # a press already on its way may still land once
        steps = len(turns)
        await let_it_run(until=lambda: False)
        assert len(turns) == steps and not browser.is_scrolling()  # stopped for good
        assert await browser.browser_control("stop_scrolling") == {"stopped_scrolling": False}

    run(scenario())


def test_scroll_stops_when_another_app_comes_in_front(monkeypatch, keys, turns):
    fronts = iter(["chrome", "chrome", "chrome", None])
    monkeypatch.setattr(browser, "_foreground_browser", lambda: next(fronts, None))

    async def scenario():
        await browser.browser_control("auto_scroll_up")
        await let_it_run(until=lambda: not browser.is_scrolling())
        assert not browser.is_scrolling()  # the owner switched apps: no arrow keys sent there

    run(scenario())
    assert turns == [1, 1] and keys == []


def fake_results_page(videos):
    """A cut-down YouTube results page: ytInitialData with videoRenderers, compact JSON like YouTube's."""
    import json

    items = [{"videoRenderer": {"videoId": vid, "thumbnail": {}, "title": {"runs": [{"text": title}]}}}
             for vid, title in videos]
    data = json.dumps({"contents": items}, ensure_ascii=False, separators=(",", ":"))
    return f"var ytInitialData = {data};"


def test_parse_results_reads_titles_in_order():
    page = fake_results_page([("GWNrPJyRTcA", "Full Video: Chuttamalle - Devara | NTR"),
                              ("QQwDeJFSVvc", 'Daavudi - దావూదీ | "Devara"'),
                              ("GWNrPJyRTcA", "repeat of the first")])
    assert browser.parse_results(page) == [
        {"id": "GWNrPJyRTcA", "title": "Full Video: Chuttamalle - Devara | NTR"},
        {"id": "QQwDeJFSVvc", "title": 'Daavudi - దావూదీ | "Devara"'}]
    assert browser.parse_results('"videoId":"aaaaaaaaaaa"') == [{"id": "aaaaaaaaaaa", "title": ""}]


def test_choices_first_then_play_the_one_picked(monkeypatch, opened):
    page = fake_results_page([("aaaaaaaaaaa", "Chuttamalle"), ("bbbbbbbbbbb", "Daavudi"),
                              ("ccccccccccc", "Dheere Dheere")])

    async def results(q):
        assert q == "ntr janhvi kapoor song"
        return browser.parse_results(page)

    monkeypatch.setattr(browser, "video_results", results)
    out = run(browser.youtube_choices("ntr janhvi kapoor song", count=3))
    assert [r["title"] for r in out["results"]] == ["Chuttamalle", "Daavudi", "Dheere Dheere"]
    assert opened["default"] == []  # nothing plays until the owner picks
    assert run(browser.play_youtube(result=2)).items() >= {"playing": "ntr janhvi kapoor song", "result": 2}.items()
    assert opened["default"][-1].endswith("bbbbbbbbbbb")  # "the second one" = Daavudi, as read out
    assert "What should I look for" in run(browser.youtube_choices(" "))["error"]


def test_says_so_when_no_browser_could_start(monkeypatch):
    monkeypatch.setattr(browser, "_open", lambda url: False)  # webbrowser found nothing to start
    for out in (run(browser.open_website("github.com")), run(browser.web_search("weather"))):
        assert out == {"error": "I couldn't start a web browser on this laptop."}
    assert browser._last_browser["name"] is None


def test_default_browser_errors_are_a_no_not_a_crash(monkeypatch):
    def broken(url, new=0):
        raise browser.webbrowser.Error("could not locate runnable browser")

    monkeypatch.setattr(browser.webbrowser, "open", broken)
    assert browser._open("https://github.com") is False


def test_addresses_cannot_add_browser_flags():
    """A crafted address (say, from a web page) must stay one argument on the browser's command line."""
    evil = 'https://evil.example/" --load-extension=C:\\x --remote-debugging-port=9222 "'
    url = browser.site_url(evil)
    assert url is not None and " " not in url and '"' not in url and "\\" not in url
    assert url.startswith("https://evil.example/%22%20--load-extension")
    assert browser.site_url("https://example.com/a b\r\nc") == "https://example.com/a%20b%0D%0Ac"
    assert browser.site_url("https://x.com/search?q=a%20b&x=1#top") == "https://x.com/search?q=a%20b&x=1#top"
    assert browser.site_url("https://te.wikipedia.org/wiki/తెలుగు").startswith("https://te.wikipedia.org/wiki/%E0")
    with pytest.raises(ValueError):
        browser.launch_arguments('https://x.com" --flag', None)
