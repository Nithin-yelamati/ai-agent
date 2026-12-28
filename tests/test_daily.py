"""Daily assistant (Jai Surya): times, reminders, notes, briefing, Google, WhatsApp, browser,
radios, screen reading, the offline fallback and the widget. No network, no Windows needed."""

import asyncio
import base64
import email
import json
from datetime import date, datetime

import httpx
import pytest

from app.agents.base import Task
from app.agents.daily import DailyAgent, daily_tools
from app.agents.tool_contract import check_tools
from app.contracts import CallContext
from app.desktop import offline, widget
from app.tools import _when, briefing, browser, google, notes, reminders, screen, system, whatsapp
from tests.test_agents import ScriptedLLM, call, say
from tests.test_laptop import Recorder, done


def run(coro):
    return asyncio.run(coro)


NOW = datetime(2026, 12, 1, 21, 0)  # a Tuesday evening


@pytest.fixture(autouse=True)
def data(tmp_path, monkeypatch):
    monkeypatch.setenv("AGENT_DATA_DIR", str(tmp_path))
    return tmp_path


@pytest.fixture
def windows(monkeypatch):
    for module in (reminders, system, screen, whatsapp):
        monkeypatch.setattr(module, "is_windows", lambda: True)


# ---- spoken times ---------------------------------------------------------------


@pytest.mark.parametrize("text,expected", [
    ("17:30", (17, 30)), ("5 pm", (17, 0)), ("5:15pm", (17, 15)), ("12 am", (0, 0)), ("7", (7, 0)),
    ("noon", (12, 0)), ("6.30 a.m.", (6, 30)),
    ("7 in the morning", (7, 0)), ("5:30 in the evening", (17, 30)), ("9 at night", (21, 0)),
    ("7 o'clock", (7, 0)), ("3 in the afternoon", (15, 0)), ("8 tonight", (20, 0)),
    ("1730", (17, 30)), ("730 pm", (19, 30)), ("half past 5", (5, 30)), ("half past 5 in the evening", (17, 30)),
    ("quarter past 7 pm", (19, 15)), ("quarter to 6", (5, 45)), ("quarter to 1 pm", (12, 45)),
])
def test_parse_time(text, expected):
    assert _when.parse_time(text) == expected


def test_resolve_days():
    assert _when.resolve("7:00", now=NOW) == datetime(2026, 12, 2, 7, 0)  # 7 am already passed -> tomorrow
    assert _when.resolve("22:00", now=NOW) == datetime(2026, 12, 1, 22, 0)
    assert _when.resolve("9 am", "friday", now=NOW) == datetime(2026, 12, 4, 9, 0)
    assert _when.resolve("9 am", "tuesday", now=NOW) == datetime(2026, 12, 8, 9, 0)  # next week
    assert _when.resolve(in_minutes=15, now=NOW) == datetime(2026, 12, 1, 21, 15)
    with pytest.raises(_when.WhenError, match="past"):
        _when.resolve("8:00", "today", now=NOW)
    with pytest.raises(_when.WhenError):
        _when.resolve("25:00", now=NOW)
    assert _when.spoken(datetime(2026, 12, 2, 7, 0), NOW) == "tomorrow at 07:00"
    assert _when.spoken(datetime(2026, 12, 4, 9, 0), NOW) == "Friday 4 December at 09:00"


# ---- reminders --------------------------------------------------------------------


def test_reminder_is_scheduled_with_only_an_id(monkeypatch, windows):
    monkeypatch.setattr(reminders, "_now", lambda: NOW)
    ps = Recorder(done("ok"))
    monkeypatch.setattr(reminders, "powershell", ps)
    out = run(reminders.set_reminder("call Amma'; Remove-Item C:\\", time="5 pm", day="tomorrow"))
    assert out["when"] == "tomorrow at 17:00"
    args = ps.calls[0][1]
    assert args["at"] == "2026-12-02T17:00:00" and args["repeat"] == "none" and args["wake"] == "0"
    assert f"-Id {out['id']}" in args["args"] and "Amma" not in args["args"]  # text stays in the JSON file
    assert reminders.STORE.load()["items"][out["id"]]["text"].startswith("call Amma")


def test_alarm_wakes_the_laptop_and_repeats(monkeypatch, windows):
    monkeypatch.setattr(reminders, "_now", lambda: NOW)
    ps = Recorder(done("ok"))
    monkeypatch.setattr(reminders, "powershell", ps)
    out = run(reminders.set_alarm(time="6:30", repeat="weekdays"))
    assert out["repeat"] == "weekdays" and ps.calls[0][1]["wake"] == "1"
    ps.outputs.append(done("ok"))
    assert run(reminders.set_alarm(time="8:00", repeat="weekends"))["repeat"] == "weekends"
    assert ps.calls[1][1]["repeat"] == "weekends" and "'weekends' {" in reminders.REGISTER
    assert "Saturday,Sunday" in reminders.REGISTER
    assert "repeat must be" in run(reminders.set_alarm(time="6:30", repeat="hourly"))["error"]
    assert "Say when" in run(reminders.set_alarm())["error"]


def test_reminder_rejected_by_windows_is_not_kept(monkeypatch, windows):
    monkeypatch.setattr(reminders, "powershell", Recorder(done("", stderr="Access denied")))
    assert "Access denied" in run(reminders.set_reminder("x", in_minutes=5))["error"]
    assert reminders.STORE.load()["items"] == {}


def test_list_and_cancel(monkeypatch, windows):
    reminders.STORE.save({"items": {
        "old": {"kind": "reminder", "text": "gone", "at": "2026-12-01T08:00:00", "repeat": "none"},
        "gym": {"kind": "alarm", "text": "Alarm", "at": "2026-11-01T06:00:00", "repeat": "daily"},
        "amma": {"kind": "reminder", "text": "call Amma", "at": "2026-12-02T17:00:00", "repeat": "none"},
    }})
    monkeypatch.setattr(reminders, "_now", lambda: NOW)
    ps = Recorder(done("ok"))
    monkeypatch.setattr(reminders, "powershell", ps)
    listed = run(reminders.list_reminders())["reminders"]
    assert [(r["number"], r["id"], r["when"]) for r in listed] == [(1, "gym", "daily at 06:00"),
                                                                   (2, "amma", "tomorrow at 17:00")]

    assert run(reminders.cancel_reminder("amma")) == {"cancelled": "call Amma", "kind": "reminder"}
    assert ps.calls[-1][1]["name"] == "reminder-amma"
    assert "amma" not in reminders.STORE.load()["items"]
    assert "No reminder" in run(reminders.cancel_reminder("nope"))["error"]


def test_snooze_the_one_that_just_went_off(monkeypatch, windows):
    monkeypatch.setattr(reminders, "_now", lambda: NOW)  # 21:00
    ps = Recorder(done("ok"), done("ok"))
    monkeypatch.setattr(reminders, "powershell", ps)
    assert "Nothing went off" in run(reminders.snooze_reminder())["error"]
    reminders.STORE.save({"items": {
        "old": {"kind": "reminder", "text": "lunch", "at": "2026-12-01T13:00:00", "repeat": "none"},
        "gym": {"kind": "alarm", "text": "Alarm", "at": "2026-11-01T20:40:00", "repeat": "daily"},
        "oven": {"kind": "reminder", "text": "check the oven", "at": "2026-12-01T20:50:00", "repeat": "none"},
        "later": {"kind": "reminder", "text": "call Amma", "at": "2026-12-01T21:30:00", "repeat": "none"},
    }})
    out = run(reminders.snooze_reminder(5))
    assert out["snoozed"] == "check the oven" and out["when"] == "today at 21:05"
    assert ps.calls[-1][1]["at"] == "2026-12-01T21:05:00"
    items = reminders.STORE.load()["items"]
    reminders.STORE.save({"items": {k: items[k] for k in ("old", "gym", "later")}})  # no oven this time
    assert run(reminders.snooze_reminder())["snoozed"] == "Alarm"  # the daily 20:40 alarm went off last


def test_next_time_of_repeating_reminders():
    first = datetime(2026, 11, 2, 22, 0)  # a Monday, 22:00; NOW is Tuesday 1 Dec 21:00
    assert reminders.next_time(first, "daily", NOW) == datetime(2026, 12, 1, 22, 0)  # still today
    assert reminders.next_time(first.replace(hour=6), "daily", NOW) == datetime(2026, 12, 2, 6, 0)
    assert reminders.next_time(first, "weekly", NOW) == datetime(2026, 12, 7, 22, 0)  # next Monday
    friday_night = datetime(2026, 12, 4, 23, 0)
    assert reminders.next_time(datetime(2026, 11, 1, 6, 0), "weekdays", friday_night) == datetime(2026, 12, 7, 6, 0)
    # weekends: from Tuesday the next is Saturday; on Saturday night, Sunday morning
    assert reminders.next_time(datetime(2026, 11, 1, 8, 0), "weekends", NOW) == datetime(2026, 12, 5, 8, 0)
    saturday_night = datetime(2026, 12, 5, 23, 0)
    assert reminders.next_time(datetime(2026, 11, 1, 8, 0), "weekends", saturday_night) == datetime(2026, 12, 6, 8, 0)
    later = datetime(2026, 12, 25, 9, 0)
    assert reminders.next_time(later, "daily", NOW) == later  # hasn't started yet
    assert reminders.next_time(later, "none", NOW) == later


def test_daily_reminder_set_last_month_counts_for_today():
    reminders.STORE.save({"items": {
        "pill": {"kind": "reminder", "text": "take the pill", "at": "2026-11-02T22:00:00", "repeat": "daily"},
        "amma": {"kind": "reminder", "text": "call Amma", "at": "2026-12-01T21:30:00", "repeat": "none"},
    }})
    items = reminders.upcoming(NOW)
    assert [(i["id"], i["_at"]) for i in items] == [("amma", datetime(2026, 12, 1, 21, 30)),
                                                   ("pill", datetime(2026, 12, 1, 22, 0))]


def test_finished_reminders_are_cleaned_up(monkeypatch, windows):
    reminders.STORE.save({"items": {
        "old": {"kind": "reminder", "text": "gone", "at": "2026-12-01T08:00:00", "repeat": "none"},
        "just": {"kind": "reminder", "text": "just now", "at": "2026-12-01T20:30:00", "repeat": "none"},
        "gym": {"kind": "alarm", "text": "Alarm", "at": "2026-11-01T06:00:00", "repeat": "daily"},
    }})
    monkeypatch.setattr(reminders, "_now", lambda: NOW)
    ps = Recorder(done("ok"))
    monkeypatch.setattr(reminders, "powershell", ps)
    run(reminders.list_reminders())
    assert set(reminders.STORE.load()["items"]) == {"just", "gym"}  # 30 min ago may still be showing
    assert [c[1]["name"] for c in ps.calls] == ["reminder-old"]
    assert run(reminders.clean_up_finished(NOW)) == 0


def test_cancel_reminder_by_words(monkeypatch, windows):
    reminders.STORE.save({"items": {
        "a": {"kind": "reminder", "text": "call Amma", "at": "2026-12-02T17:00:00", "repeat": "none"},
        "b": {"kind": "reminder", "text": "pay the rent", "at": "2026-12-03T09:00:00", "repeat": "none"},
        "c": {"kind": "reminder", "text": "pay the phone bill", "at": "2026-12-04T09:00:00", "repeat": "none"},
    }})
    monkeypatch.setattr(reminders, "_now", lambda: NOW)
    monkeypatch.setattr(reminders, "powershell", Recorder(done("ok")))
    assert run(reminders.cancel_reminder("Amma")) == {"cancelled": "call Amma", "kind": "reminder"}
    assert run(reminders.cancel_reminder("pay"))["matches"] == ["pay the rent", "pay the phone bill"]
    assert set(reminders.STORE.load()["items"]) == {"b", "c"}
    assert "No reminder" in run(reminders.cancel_reminder("am"))["error"]  # whole words: not "Amma"


def test_cancel_the_second_one_it_and_the_alarm(monkeypatch, windows):
    monkeypatch.setattr(reminders, "_now", lambda: NOW)
    monkeypatch.setattr(reminders, "powershell", Recorder(*[done("ok")] * 7))  # 3 set, 3 cancelled
    assert "Which reminder" in run(reminders.cancel_reminder("it"))["error"]  # nothing set yet: ask
    run(reminders.set_reminder("pay the rent", time="9 am", day="tomorrow"))
    run(reminders.set_alarm(time="6:30", repeat="weekdays"))
    run(reminders.set_reminder("call Amma", time="5 pm", day="tomorrow"))
    # read out soonest first: alarm 06:30, rent 09:00, Amma 17:00
    assert run(reminders.cancel_reminder("it"))["cancelled"] == "call Amma"  # the one just set
    assert run(reminders.cancel_reminder("the second one"))["cancelled"] == "pay the rent"
    assert "Which reminder" in run(reminders.cancel_reminder("the third one"))["error"]  # one is left
    assert run(reminders.cancel_reminder("the alarm")) == {"cancelled": "Alarm", "kind": "alarm"}
    assert reminders.STORE.load()["items"] == {}


# ---- notes and to-dos ----------------------------------------------------------------


def test_notes():
    run(notes.add_note("wifi password is on the router"))
    run(notes.add_note("Ravi's birthday is 3 March"))
    assert [n["text"] for n in run(notes.find_notes("birthday"))["notes"]] == ["Ravi's birthday is 3 March"]
    assert run(notes.find_notes())["total"] == 2
    nid = run(notes.find_notes("wifi"))["notes"][0]["id"]
    assert run(notes.delete_note(nid)) == {"deleted": nid, "note": "wifi password is on the router"}
    assert "error" in run(notes.add_note("  "))


def test_delete_the_second_note_or_it():
    assert "Which note" in run(notes.delete_note("it"))["error"]  # nothing saved or found yet
    for text in ("gate code 4521", "parking level 2", "parking pillar B7"):
        run(notes.add_note(text))
    assert run(notes.delete_note("it"))["note"] == "parking pillar B7"  # the one just saved
    assert run(notes.find_notes("parking"))["total"] == 1
    assert run(notes.delete_note("that one"))["note"] == "parking level 2"  # the only one found
    run(notes.add_note("wifi is on the router"))
    assert [(n["number"], n["text"]) for n in run(notes.find_notes())["notes"]] == [
        (1, "wifi is on the router"), (2, "gate code 4521")]  # newest first, numbered as read out
    assert run(notes.delete_note("the second one"))["note"] == "gate code 4521"
    assert "Which note" in run(notes.delete_note("the third one"))["error"]
    assert "Which note" in run(notes.delete_note("nope"))["error"]


def test_todos():
    run(notes.add_todo("buy milk"))
    run(notes.add_todo("pay electricity bill"))
    run(notes.add_todo("pay phone bill"))
    assert run(notes.complete_todo("milk")) == {"completed": "buy milk", "open_todos": 2}
    assert run(notes.complete_todo("pay bill"))["matches"] == ["pay electricity bill", "pay phone bill"]
    assert run(notes.complete_todo("milk"))["error"].startswith("No open to-do")
    assert [t["text"] for t in run(notes.list_todos())["todos"]] == ["pay electricity bill", "pay phone bill"]
    assert run(notes.list_todos(include_done=True))["total"] == 3


def test_todo_words_match_whole_words_and_skip_filler():
    run(notes.add_todo("open the bank account"))
    run(notes.add_todo("buy a scarf"))
    run(notes.add_todo("pay bills"))
    assert "No open to-do" in run(notes.complete_todo("pen"))["error"]  # not "open"
    assert "No open to-do" in run(notes.complete_todo("car"))["error"]  # not "scarf"
    assert run(notes.complete_todo("the bill one"))["completed"] == "pay bills"  # "bill" starts "bills"
    assert run(notes.complete_todo("the scarf item"))["completed"] == "buy a scarf"
    run(notes.add_note("Parking: level 2, pillar B7"))
    assert run(notes.find_notes("my parking note"))["total"] == 1


def test_todos_by_position_as_read_out_and_it():
    assert "No open to-do" in run(notes.complete_todo("it"))["error"]  # nothing added yet: no guessing
    for text in ("buy milk", "pay rent", "call the bank", "fix the item list"):
        run(notes.add_todo(text))
    assert [t["number"] for t in run(notes.list_todos())["todos"]] == [1, 2, 3, 4]
    assert run(notes.complete_todo("it"))["completed"] == "fix the item list"  # the one just added
    assert run(notes.complete_todo("the second one"))["completed"] == "pay rent"
    assert run(notes.remove_todo("the last one"))["removed"] == "call the bank"
    assert "No open to-do" in run(notes.complete_todo("the fifth one"))["error"]  # only one is left
    assert run(notes.complete_todo("1st"))["completed"] == "buy milk"


def test_remove_todo_and_clear_done():
    run(notes.add_todo("buy milk"))
    run(notes.add_todo("pay phone bill"))
    run(notes.add_todo("pay rent"))
    assert run(notes.remove_todo("pay"))["matches"] == ["pay phone bill", "pay rent"]
    assert run(notes.remove_todo("phone")) == {"removed": "pay phone bill", "open_todos": 2}
    assert "No to-do" in run(notes.remove_todo("phone"))["error"]
    run(notes.complete_todo("milk"))
    assert run(notes.clear_done_todos()) == {"cleared": 1, "open_todos": 1}
    assert [t["text"] for t in run(notes.list_todos(include_done=True))["todos"]] == ["pay rent"]


def test_same_todo_is_not_added_twice():
    first = run(notes.add_todo("Call the bank"))
    again = run(notes.add_todo("call the bank "))
    assert again == {"already_on_list": "Call the bank", "id": first["id"], "open_todos": 1}
    run(notes.complete_todo("bank"))
    assert "added_todo" in run(notes.add_todo("call the bank"))  # done before: a new one is fine
    run(notes.add_todo("Buy milk."))
    assert "already_on_list" in run(notes.add_todo("buy  milk"))
    assert "added_todo" in run(notes.add_todo("buy milk powder"))


# ---- weather, news, briefing ---------------------------------------------------------

RSS = """<rss><channel>
<item><title>India win the series - The Hindu</title><source>The Hindu</source></item>
<item><title>Rain alert for Hyderabad - Deccan Chronicle</title><source>Deccan Chronicle</source></item>
</channel></rss>"""


def fake_http(monkeypatch, routes: dict):
    def handler(request: httpx.Request) -> httpx.Response:
        for prefix, body in routes.items():
            if str(request.url).startswith(prefix):
                return httpx.Response(200, json=body) if isinstance(body, dict) else httpx.Response(200, text=body)
        return httpx.Response(404)

    monkeypatch.setattr(briefing, "_client", lambda: httpx.AsyncClient(transport=httpx.MockTransport(handler)))


def test_weather_and_news(monkeypatch):
    fake_http(monkeypatch, {
        briefing.GEOCODE_URL: {"results": [{"name": "Hyderabad", "latitude": 17.4, "longitude": 78.5}]},
        briefing.FORECAST_URL: {
            "current": {"temperature_2m": 26.4, "apparent_temperature": 25.1, "weather_code": 3},
            "daily": {"temperature_2m_max": [27.2], "temperature_2m_min": [16.1],
                      "precipitation_probability_max": [10], "weather_code": [61]}},
        briefing.NEWS_URL: RSS,
    })
    w = run(briefing.get_weather("Hyderabad"))
    assert w == {"place": "Hyderabad", "now": "26°C, overcast", "feels_like": "25°C",
                 "today": "light rain, 16 to 27°C", "chance_of_rain": "10%"}
    news = run(briefing.get_news("cricket"))
    assert news["headlines"][0] == {"title": "India win the series", "source": "The Hindu"}


def test_weather_tomorrow(monkeypatch):
    fake_http(monkeypatch, {
        briefing.GEOCODE_URL: {"results": [{"name": "Hyderabad", "latitude": 17.4, "longitude": 78.5}]},
        briefing.FORECAST_URL: {
            "current": {"temperature_2m": 26.4, "apparent_temperature": 25.1, "weather_code": 3},
            "daily": {"temperature_2m_max": [27.2, 24.6], "temperature_2m_min": [16.1, 18.0],
                      "precipitation_probability_max": [10, 80], "weather_code": [61, 95]}},
    })
    assert run(briefing.get_weather("Hyderabad", day="tomorrow")) == {
        "place": "Hyderabad", "tomorrow": "thunderstorm, 18 to 25°C", "chance_of_rain": "80%"}


def test_weather_and_news_say_when_offline(monkeypatch):
    def no_internet(request):
        raise httpx.ConnectError("getaddrinfo failed")

    monkeypatch.setattr(briefing, "_client", lambda: httpx.AsyncClient(transport=httpx.MockTransport(no_internet)))
    assert "internet" in run(briefing.get_weather("Hyderabad"))["error"]
    assert "internet" in run(briefing.get_news())["error"]
    fake_http(monkeypatch, {briefing.NEWS_URL: "<html><body>Before you continue to Google</body"})
    assert "couldn't get the news" in run(briefing.get_news())["error"]  # a consent page, not a feed


def test_briefing_survives_a_failing_source(monkeypatch):
    async def broken(city=""):
        raise httpx.ConnectError("no internet")

    async def news(topic="", language="en-IN"):
        return {"headlines": [{"title": "A"}, {"title": "B"}, {"title": "C"}, {"title": "D"}]}

    async def no_google():
        return {}

    monkeypatch.setattr(briefing, "get_weather", broken)
    monkeypatch.setattr(briefing, "get_news", news)
    monkeypatch.setattr(briefing, "_google_today", no_google)
    run(notes.add_todo("buy milk"))
    out = run(briefing.morning_briefing())
    assert out["weather"] == {"error": "weather unavailable"}
    assert out["headlines"] == ["A", "B", "C"] and out["open_todos"] == ["buy milk"]


# ---- Google ---------------------------------------------------------------------------


class Req:
    def __init__(self, result, log, name, kwargs):
        self.result, self.log = result, log
        log.append((name, kwargs))

    def execute(self):
        return self.result


class FakeGoogle:
    """Mimics the googleapiclient call chains used in app/tools/google.py."""

    def __init__(self, results: dict):
        self.results, self.log = results, []

    def __getattr__(self, name):
        def method(*args, **kwargs):
            if name in self.results:
                return Req(self.results[name], self.log, name, kwargs)
            return self
        return method


def b64(text: str) -> str:
    return base64.urlsafe_b64encode(text.encode()).decode().rstrip("=")


def test_html_mail_reads_as_plain_text():
    html = ("<html><head><title>Offer</title><style>.btn{color:red}</style></head><body>"
            "<script>track()</script><!-- hidden --><p>Hi Jai,&nbsp;your bill is &#8377;499 &amp; due on "
            "<b>5 Jan</b>.</p></body></html>")
    assert google.html_to_text(html) == "Hi Jai, your bill is ₹499 & due on 5 Jan ."
    data = base64.urlsafe_b64encode(html.encode()).decode().rstrip("=")
    assert google._plain_text({"mimeType": "text/html", "body": {"data": data}}).startswith("Hi Jai,")


def test_pick_email_the_way_people_say_it(monkeypatch):
    listed = [("m1", "t1"), ("m2", "t2"), ("m3", "t3")]
    monkeypatch.setattr(google, "_recent", {"listed": listed, "last": None})
    for said, want in [("second", "m2"), ("the second one", "m2"), ("2", "m2"), ("2nd", "m2"),
                       ("number 3", "m3"), ("the last email", "m3"), ("first mail", "m1"), ("that one", "m1")]:
        assert google._pick(said)[0] == want, said
    assert google._pick("fifth") is None  # only three were listed
    assert google._pick("18c2fA9b") == ("18c2fA9b", "18c2fA9b")  # an id is kept as it was


def test_pick_email_by_sender_or_subject_words(monkeypatch):
    listed = [("a1", "t1"), ("b2", "t2"), ("c3", "t3")]
    about = {"a1": "Amazon.in <ship@amazon.in> Your order has shipped",
             "b2": "Ravi Kumar <ravi@x.com> Lunch tomorrow?", "c3": "Amazon Pay Your bill is due"}
    monkeypatch.setattr(google, "_recent", {"listed": listed, "last": None, "about": about})
    assert google._pick("the mail from Ravi") == ("b2", "t2")
    assert google._pick("the lunch one") == ("b2", "t2")
    assert google._pick("amazon order") == ("a1", "t1")
    assert google._pick("the Amazon one") is None  # two Amazon emails: ask, don't guess
    assert google._pick("the netflix one") is None  # not a Gmail id either: no API call with words
    assert google._pick("18c2fA9b44d0e1f2") == ("18c2fA9b44d0e1f2", "18c2fA9b44d0e1f2")


def test_expired_google_login_asks_to_sign_in_again(monkeypatch, tmp_path):
    from google.auth.exceptions import RefreshError

    monkeypatch.setenv("AGENT_DATA_DIR", str(tmp_path))
    monkeypatch.setattr(google, "_services", {})
    google.token_path().write_text("{}", encoding="utf-8")

    def expired():
        raise RefreshError("invalid_grant: Token has been expired or revoked.")

    monkeypatch.setattr(google, "_credentials", expired)
    assert run(google.list_events()) == google.NOT_CONNECTED
    assert not google.token_path().exists() and (tmp_path / "google_token.expired.json").exists()
    assert not google.is_connected()  # the briefing skips Google until the owner signs in again


def test_google_not_connected():
    assert run(google.list_events()) == google.NOT_CONNECTED
    assert run(google.list_emails()) == google.NOT_CONNECTED


def test_calendar(monkeypatch):
    cal = FakeGoogle({"list": {"items": [
        {"summary": "Standup", "start": {"dateTime": "2026-12-01T10:00:00+05:30"}},
        {"summary": "Holiday", "start": {"date": "2026-12-01"}}]}, "insert": {"id": "ev1"}})
    monkeypatch.setitem(google._services, "calendar", cal)
    out = run(google.list_events("today"))
    assert out["events"] == [{"number": 1, "time": "10:00", "title": "Standup", "where": ""},
                             {"number": 2, "time": "all day", "title": "Holiday", "where": ""}]
    created = run(google.create_event("Team sync", "16:00", day="2030-01-07", duration_minutes=30))
    assert created["id"] == "ev1"
    body = cal.log[-1][1]["body"]
    assert body["summary"] == "Team sync" and body["start"]["dateTime"].startswith("2030-01-07T16:00:00")
    assert body["end"]["dateTime"].startswith("2030-01-07T16:30:00")


def test_gmail_list_read_and_reply(monkeypatch):
    headers = [{"name": "From", "value": "Ravi Kumar <ravi@example.com>"},
               {"name": "Subject", "value": "Project update"},
               {"name": "Message-ID", "value": "<m1@example.com>"}]
    message = {"id": "m1", "threadId": "t1", "snippet": "Hi, the build is green",
               "payload": {"headers": headers, "mimeType": "multipart/alternative", "parts": [
                   {"mimeType": "text/html", "body": {"data": b64("<p>Hi</p>")}},
                   {"mimeType": "text/plain", "body": {"data": b64("Hi, the build is green.")}}]}}
    gmail = FakeGoogle({"list": {"messages": [{"id": "m1"}]}, "get": message, "send": {"id": "sent"}})
    monkeypatch.setitem(google._services, "gmail", gmail)

    assert run(google.list_emails())["emails"] == [
        {"number": 1, "id": "m1", "from": "Ravi Kumar", "subject": "Project update",
         "snippet": "Hi, the build is green"}]
    assert gmail.log[0][1]["q"] == "in:inbox is:unread"
    assert run(google.read_email("m1"))["body"] == "Hi, the build is green."

    assert run(google.reply_email("Thanks, merging now.", "m1")) == {
        "replied_to": "Ravi Kumar", "subject": "Re: Project update"}
    sent = gmail.log[-1][1]["body"]
    assert sent["threadId"] == "t1"
    mime = email.message_from_bytes(base64.urlsafe_b64decode(sent["raw"]))
    assert mime["To"] == "Ravi Kumar <ravi@example.com>" and mime["In-Reply-To"] == "<m1@example.com>"
    assert mime.get_payload().strip() == "Thanks, merging now."


def test_google_requests_never_overlap(monkeypatch):
    """httplib2 breaks (SSL errors) if two requests share it at once, so list_emails goes one by one."""
    import threading
    import time

    state = {"active": 0, "most": 0}
    guard = threading.Lock()

    class SlowReq:
        def __init__(self, result):
            self.result = result

        def execute(self):
            with guard:
                state["active"] += 1
                state["most"] = max(state["most"], state["active"])
            time.sleep(0.02)
            with guard:
                state["active"] -= 1
            return self.result

    class SlowGmail:
        def users(self):
            return self

        def messages(self):
            return self

        def list(self, **kw):
            return SlowReq({"messages": [{"id": f"m{i}"} for i in range(4)]})

        def get(self, **kw):
            return SlowReq({"id": kw["id"], "payload": {"headers": []}, "snippet": ""})

    monkeypatch.setitem(google._services, "gmail", SlowGmail())
    out = run(google.list_emails())
    assert [e["id"] for e in out["emails"]] == ["m0", "m1", "m2", "m3"]
    assert state["most"] == 1


def test_open_email_follow_ups(monkeypatch):
    """'Open that mail' / 'open the second one' work in the next turn without listing again."""
    msgs = {"m1": "t1", "m2": "t2"}

    class Gmail:
        def users(self):
            return self

        def messages(self):
            return self

        def list(self, **kw):
            return Req({"messages": [{"id": i, "threadId": t} for i, t in msgs.items()]}, [], "list", kw)

        def get(self, **kw):
            i = kw["id"]
            return Req({"id": i, "threadId": msgs[i], "payload": {"headers": []}, "snippet": ""}, [], "get", kw)

    opened = []
    monkeypatch.setitem(google._services, "gmail", Gmail())
    monkeypatch.setattr(google, "_recent", {"listed": [], "last": None})
    from app.tools import browser as web
    monkeypatch.setattr(web, "_open_in", lambda url, b=None, *more: opened.append(url) or "default")

    assert "list the emails first" in run(google.open_email())["error"]
    run(google.list_emails())
    run(google.open_email("second"))
    assert opened[-1] == "https://mail.google.com/mail/u/0/#inbox/t2"
    run(google.read_email("1"))
    run(google.open_email(""))  # "open that mail" -> the one just read
    assert opened[-1].endswith("#inbox/t1")
    assert "list the emails first" in run(google.open_email("5"))["error"]


def test_send_new_email(monkeypatch):
    gmail = FakeGoogle({"send": {"id": "sent"}})
    monkeypatch.setitem(google._services, "gmail", gmail)
    assert "full email address" in run(google.send_email("Ravi", "Hi", "Hello"))["error"]
    assert run(google.send_email("ravi@example.com", "Meeting", "See you at 5.")) == {
        "sent_email_to": "ravi@example.com", "subject": "Meeting"}
    mime = email.message_from_bytes(base64.urlsafe_b64decode(gmail.log[-1][1]["body"]["raw"]))
    assert mime["To"] == "ravi@example.com" and mime["Subject"] == "Meeting"
    assert mime.get_payload().strip() == "See you at 5."
    tool = {t.name: t for t in google.get_tools()}["send_email"]
    assert tool.confirm and "{to}" in tool.confirm


# ---- WhatsApp, browser, radios, screen ---------------------------------------------------


def test_whatsapp_link():
    assert whatsapp.whatsapp_link("+91 98765-43210", "hi & bye") == \
        "whatsapp://send?phone=919876543210&text=hi+%26+bye"
    assert whatsapp.whatsapp_link("98765 43210") == "whatsapp://send?phone=919876543210"  # Indian mobile
    assert whatsapp.whatsapp_link("12345 67890") is None  # not a mobile, no country code: don't guess


@pytest.mark.parametrize("said,full", [
    ("+91 98765-43210", "+919876543210"), ("098765 43210", "+919876543210"), ("919876543210", "+919876543210"),
    ("0044 20 7946 0958", "+442079460958"), ("+1 (415) 555-0100", "+14155550100"),
    ("5550100", None), ("", None),
])
def test_full_number(said, full):
    assert whatsapp.full_number(said) == full


def test_whatsapp_sends_only_when_it_is_in_front(monkeypatch, windows):
    opened, enters = [], []
    monkeypatch.setattr(whatsapp, "LOAD_SECONDS", 0)
    monkeypatch.setattr(whatsapp, "WAIT_FOR_FRONT", 0.05)
    monkeypatch.setattr(whatsapp, "POLL_SECONDS", 0.01)
    monkeypatch.setattr(whatsapp, "COLD_START_EXTRA", 0)
    monkeypatch.setattr(whatsapp, "_open", opened.append)
    monkeypatch.setattr(whatsapp, "_press_enter", lambda: enters.append(1))
    monkeypatch.setattr(whatsapp, "foreground_app", lambda: "chrome.exe")
    assert "didn't send" in run(whatsapp.send_whatsapp("+919876543210", "Running late"))["error"]
    assert enters == []
    monkeypatch.setattr(whatsapp, "foreground_app", lambda: "WhatsApp.exe")
    assert run(whatsapp.send_whatsapp("+919876543210", "Running late")) == {"sent_whatsapp_to": "+919876543210"}
    assert enters == [1] and "text=Running+late" in opened[-1]
    assert "country code" in run(whatsapp.send_whatsapp("12345", "x"))["error"]
    # a cold start: WhatsApp comes to the front only on the third look, and is still there for Enter
    fronts = iter(["explorer.exe", "explorer.exe", "WhatsApp.exe", "WhatsApp.exe"])
    monkeypatch.setattr(whatsapp, "foreground_app", lambda: next(fronts))
    assert run(whatsapp.send_whatsapp("+919876543210", "On my way")) == {"sent_whatsapp_to": "+919876543210"}
    assert enters == [1, 1]
    # it came up, but the owner switched away before Enter: don't press it
    fronts = iter(["WhatsApp.exe", "chrome.exe"])
    monkeypatch.setattr(whatsapp, "foreground_app", lambda: next(fronts))
    assert "didn't send" in run(whatsapp.send_whatsapp("+919876543210", "x"))["error"]
    assert enters == [1, 1]


def test_browser(monkeypatch):
    opened = []
    monkeypatch.setattr(browser, "_open", lambda url: opened.append(url) or True)
    assert browser.site_url("github.com") == "https://github.com"
    assert browser.site_url("javascript:alert(1)") is None and browser.site_url("cheap flights") is None
    assert "isn't a web address" in run(browser.open_website("file:///C:/secret"))["error"]
    run(browser.web_search("cheap flights to Delhi"))
    assert opened[-1] == "https://www.google.com/search?q=cheap+flights+to+Delhi"

    async def video(q):
        return "dQw4w9WgXcQ"

    monkeypatch.setattr(browser, "first_video", video)
    out = run(browser.play_youtube("naatu naatu"))
    assert out["playing"] == "naatu naatu" and out["link"].startswith("https://www.youtube.com/watch?v=")
    assert opened[-1] == "https://www.youtube.com/watch?v=dQw4w9WgXcQ"


def test_radios(monkeypatch, windows):
    ps = Recorder(done("Allowed\n"), done("missing"), done("On"), done("Off"))
    monkeypatch.setattr(system, "powershell", ps)
    assert run(system.set_bluetooth(True)) == {"Bluetooth": "on"}
    assert ps.calls[0][1] == {"kind": "Bluetooth", "state": "On"}
    assert "no Wi-Fi" in run(system.set_wifi(True))["error"]
    assert run(system.radio_status()) == {"wifi": "on", "bluetooth": "off"}


def test_wifi_off_waits_for_the_reply(monkeypatch, windows):
    switched = []

    async def switch(kind, label, on):
        held = [t for t in system._background if not t.done()]
        switched.append((on, len(held)))  # the task doing this is held, so it can't be garbage-collected
        return {}

    monkeypatch.setattr(system, "_switch", switch)
    monkeypatch.setattr(system, "WIFI_OFF_DELAY", 0.01)

    async def scenario():
        out = await system.set_wifi(False)
        assert switched == []  # not yet: the answer still has to be spoken
        await asyncio.sleep(0.05)
        return out

    assert "turning off" in run(scenario())["Wi-Fi"]
    assert switched == [(False, 1)]
    assert not system._background  # let go once it finished


def test_read_screen_deletes_the_capture(monkeypatch, windows):
    grabbed = []
    monkeypatch.setattr(screen, "_grab", lambda path, all_screens=True: grabbed.append(path))

    async def ocr(path):
        return ["TypeError: cannot add int and str", "  "]

    monkeypatch.setattr(screen, "ocr", ocr)
    assert run(screen.read_screen()) == {"text": "TypeError: cannot add int and str", "truncated": False}
    assert not grabbed[0].exists()


def test_read_screen_without_an_ocr_language(monkeypatch, windows):
    import subprocess

    monkeypatch.setattr(screen, "_grab", lambda path, all_screens=True: None)

    async def powershell(script, timeout=15, **args):
        return subprocess.CompletedProcess([], 0, stdout="NO_OCR_LANGUAGE ", stderr="")

    monkeypatch.setattr(screen, "powershell", powershell)
    assert "Optical character recognition" in run(screen.read_screen())["error"]


# ---- offline fallback ----------------------------------------------------------------------


@pytest.fixture
def offline_tools(monkeypatch):
    did = []

    def fake(name, result):
        async def f(*args, **kwargs):
            did.append((name, args, kwargs))
            return result
        return f

    monkeypatch.setattr(offline.apps, "open_app", fake("open_app", {"opened": "x"}))
    monkeypatch.setattr(offline.system, "set_volume", fake("set_volume", {"volume": 40}))
    monkeypatch.setattr(offline.system, "change_volume", fake("change_volume", {}))
    monkeypatch.setattr(offline.system, "set_bluetooth", fake("set_bluetooth", {}))
    monkeypatch.setattr(offline.system, "lock_screen", fake("lock_screen", {}))
    monkeypatch.setattr(offline.reminders, "set_reminder", fake("set_reminder", {"when": "today at 21:10"}))
    return did


@pytest.mark.parametrize("said,tool,reply", [
    ("Hey Jarvis, open VS Code please.", "open_app", "Opening VS Code."),
    ("open notepad in my laptop", "open_app", "Opening notepad."),
    ("set the volume to 40%", "set_volume", "Volume set to 40."),
    ("louder", "change_volume", "Turned it up."),
    ("volume to fifty", "set_volume", "Volume set to 40."),
    ("full volume", "set_volume", "Volume set to 40."),
    ("put the volume on max", "set_volume", "Volume set to 40."),
    ("bluetooth off", "set_bluetooth", "Bluetooth is off."),
    ("Lock the laptop", "lock_screen", "Locking the laptop."),
    ("remind me in 10 minutes to check the oven", "set_reminder", "Okay, I'll remind you today at 21:10."),
])
def test_offline_commands(offline_tools, said, tool, reply):
    assert run(offline.handle(said)) == reply
    assert offline_tools[-1][0] == tool


def test_offline_switch_to_it_says_which_app(monkeypatch, windows):
    from app.tools import _shell

    monkeypatch.setattr(offline.apps, "is_windows", lambda: True)
    monkeypatch.setattr(offline.apps, "find_app", lambda n: r"C:\Spotify.exe")
    monkeypatch.setattr(offline.apps, "_launch", lambda target: None)
    monkeypatch.setattr(offline.apps, "powershell", lambda script, **kw: _ps_answer("Spotify Premium\n"))
    monkeypatch.setattr(_shell, "foreground_title", lambda: "")
    assert run(offline.handle("switch to it")) == "Which app? Say its name."
    assert run(offline.handle("open Spotify")) == "Opening Spotify."
    assert run(offline.handle("switch to it")) == "Switched to Spotify."


async def _ps_answer(stdout):
    import subprocess

    return subprocess.CompletedProcess([], 0, stdout=stdout, stderr="")


@pytest.mark.parametrize("said,minutes", [("snooze", 10), ("Snooze it for 5 minutes.", 5),
                                           ("five more minutes", 5), ("snooze the alarm for ten minutes", 10),
                                           ("remind me again", 10), ("20 more minutes", 20)])
def test_offline_snooze(monkeypatch, said, minutes):
    asked = []

    async def snooze(m):
        asked.append(m)
        return {"snoozed": "check the oven", "when": "today at 21:05"}

    monkeypatch.setattr(offline.reminders, "snooze_reminder", snooze)
    assert run(offline.handle(said)) == "Okay, again today at 21:05."
    assert asked == [minutes]


def test_offline_snooze_with_nothing_to_snooze(monkeypatch, windows):
    monkeypatch.setattr(reminders, "_now", lambda: NOW)
    assert run(offline.handle("snooze")) == "Nothing went off just now. Say what to remind you about, and when."


def test_offline_notes_todos_and_unknown(offline_tools):
    assert run(offline.handle("add a note: parking is on level 2")) == "Noted."
    assert run(offline.handle("add buy milk to my to-do list")) == "Added buy milk to your to-do list."
    assert run(notes.find_notes("parking"))["total"] == 1
    for risky_or_unknown in ("close chrome", "shut down the laptop", "send a message to Ravi", "tell me a joke"):
        assert run(offline.handle(risky_or_unknown)) is None
    assert offline_tools == []


def test_offline_open_a_known_site_opens_the_website(offline_tools, monkeypatch):
    from app.tools import browser

    opened = []

    async def open_website(site, browser=None):
        opened.append((site, browser))
        return {"opened": "https://www.youtube.com"}

    monkeypatch.setattr(browser, "open_website", open_website)
    assert run(offline.handle("open YouTube")) == "Opening YouTube."
    assert opened == [("YouTube", None)] and offline_tools == []  # not open_app
    assert run(offline.handle("open VS Code")) == "Opening VS Code."
    assert offline_tools[-1][0] == "open_app"


def test_offline_site_in_a_named_browser(offline_tools, monkeypatch):
    from app.tools import browser

    opened = []

    async def open_website(site, browser=None):
        opened.append((site, browser))
        return {"opened": site}

    monkeypatch.setattr(browser, "open_website", open_website)
    assert run(offline.handle("Open YouTube in Brave browser.")) == "Opening YouTube in Brave."
    assert run(offline.handle("open chrome and go to gmail")) == "Opening gmail in Chrome."
    assert opened == [("YouTube", "Brave"), ("gmail", "chrome")] and offline_tools == []


class EchoBrain:
    memory = "the memory"

    def __init__(self, reply):
        self.reply = reply

    async def respond(self, ctx, history, user_text):
        yield self.reply


CTX = CallContext(call_id="c", direction="local", language="en-IN", from_number="local", to_number="local")


async def collect(gen):
    return [x async for x in gen]


def test_fallback_brain(offline_tools):
    async def online():
        return True

    async def offline_now():
        return False

    brain = offline.OfflineFallbackBrain(EchoBrain("From the AI."), is_online=online)
    assert run(collect(brain.respond(CTX, [], "open chrome"))) == ["From the AI."]
    assert brain.memory == "the memory"  # passes through for speech key terms

    brain.is_online = offline_now
    assert run(collect(brain.respond(CTX, [], "open chrome"))) == ["Opening chrome."]
    assert run(collect(brain.respond(CTX, [], "write me a poem"))) == [offline.OFFLINE_HELP]

    from app.agents.coordinator import UNAVAILABLE

    down = offline.OfflineFallbackBrain(EchoBrain(UNAVAILABLE["en-IN"]), is_online=online)
    assert run(collect(down.respond(CTX, [], "volume 40"))) == ["Volume set to 40."]
    assert run(collect(down.respond(CTX, [], "write me a poem"))) == [UNAVAILABLE["en-IN"]]


class CountingBrain(EchoBrain):
    def __init__(self, reply):
        super().__init__(reply)
        self.asked = []

    async def respond(self, ctx, history, user_text):
        self.asked.append(user_text)
        yield self.reply


def test_plain_commands_skip_the_ai(offline_tools, monkeypatch):
    """'volume up' / 'go back' run at once (no 2-20 s AI call); anything else still goes to the AI."""
    from app.tools import browser

    pressed = []

    async def browser_control(action, browser=None, number=None):
        pressed.append(action)
        return {"done": action}

    monkeypatch.setattr(browser, "browser_control", browser_control)

    async def online():
        return True

    ai = CountingBrain("From the AI.")
    brain = offline.OfflineFallbackBrain(ai, is_online=online)
    for said, reply in [("Jarvis, volume up.", "Turned it up."), ("Go back, Jarvis.", "Gone back."),
                        ("refresh the page", "Reloaded."),
                        ("next song", "Next one."), ("go forward", "Gone forward.")]:
        assert run(collect(brain.respond(CTX, [], said))) == [reply], said
    assert ai.asked == []
    assert pressed == ["go_back", "reload", "next_track", "go_forward"]
    for to_ai in ("open chrome", "go back to YouTube", "add a note: milk", "lock the laptop",
                  "యూట్యూబ్ ఓపెన్ చేయి", "save", "like this video", "go back and open Gmail"):
        assert run(collect(brain.respond(CTX, [], to_ai))) == ["From the AI."], to_ai
    assert len(ai.asked) == 8


@pytest.mark.parametrize("said,english", [
    ("వాల్యూమ్ పెంచు", "volume up"), ("జార్విస్, సౌండ్ తగ్గించండి.", "volume down"), ("మ్యూట్ చేయి", "mute"),
    ("నెక్స్ట్ సాంగ్ పెట్టు", "next song"), ("వెనక్కి వెళ్ళు", "go back"), ("స్క్రోల్ డౌన్ చేయండి", "scroll down"),
    ("आवाज़ बढ़ाओ", "volume up"), ("वॉल्यूम कम करो", "volume down"), ("अगला गाना चलाओ", "next song"),
    ("पीछे जाओ", "go back"), ("Jarvis, म्यूट कर दो।", "mute"),
    ("వాల్యూమ్ పెంచి యూట్యూబ్ ఓపెన్ చేయి", None), ("కొత్త టాప్ అది కూడా సూర్య ప్రొఫైల్తో ఓపెన్ చేయండి", None),
    ("आवाज़ बढ़ाओ और गाना बदलो", None), ("ఆపు", None),
])
def test_spoken_fast_commands_in_telugu_and_hindi(said, english):
    assert offline.spoken_fast(said) == english


def test_telugu_volume_up_skips_the_ai_and_answers_in_telugu(offline_tools):
    async def online():
        return True

    ai = CountingBrain("From the AI.")
    brain = offline.OfflineFallbackBrain(ai, is_online=online)
    te = CallContext(call_id="c", direction="local", language="te-IN", from_number="local", to_number="local")
    assert run(collect(brain.respond(te, [], "వాల్యూమ్ పెంచు"))) == ["పెంచాను."]  # says what it did
    assert offline_tools[-1][0] == "change_volume" and ai.asked == []
    assert run(collect(brain.respond(te, [], "యూట్యూబ్ ఓపెన్ చేయి"))) == ["From the AI."]


def test_offline_commands_on_a_locked_laptop_are_only_the_harmless_ones(offline_tools, monkeypatch):
    from app.tools import _shell

    monkeypatch.setattr(_shell, "session_locked", lambda: True)

    async def offline_now():
        return False

    laptop = CallContext(call_id="c", direction="local", language="en-IN", from_number="local", to_number="local")
    brain = offline.OfflineFallbackBrain(EchoBrain("From the AI."), is_online=offline_now)
    assert run(collect(brain.respond(laptop, [], "add a note: bank pin is 1234"))) == [offline.LOCKED_HELP]
    assert run(collect(brain.respond(laptop, [], "open chrome"))) == [offline.LOCKED_HELP]
    assert run(collect(brain.respond(laptop, [], "volume 40"))) == ["Volume set to 40."]
    assert [name for name, *_ in offline_tools] == ["set_volume"]
    phone = CallContext(call_id="p", direction="inbound", language="en-IN", from_number="+91", to_number="x")
    assert run(collect(brain.respond(phone, [], "open chrome"))) == ["Opening chrome."]  # not the laptop's mic


def test_battery_is_a_fast_command_in_three_languages(monkeypatch):
    async def battery():
        return {"battery": True, "percent": 36, "plugged_in": False, "charging": False}

    monkeypatch.setattr(offline.system, "battery_status", battery)

    async def online():
        return True

    ai = CountingBrain("From the AI.")
    brain = offline.OfflineFallbackBrain(ai, is_online=online)
    for said in ("how much battery do I have", "Jarvis, battery?", "what's the battery level", "is it charging"):
        assert run(collect(brain.respond(CTX, [], said))) == ["Battery is at 36%."], said
    te = CallContext(call_id="c", direction="local", language="te-IN", from_number="local", to_number="local")
    hi = CallContext(call_id="c", direction="local", language="hi-IN", from_number="local", to_number="local")
    assert run(collect(brain.respond(te, [], "బ్యాటరీ ఎంత ఉంది"))) == ["బ్యాటరీ 36% ఉంది."]
    assert run(collect(brain.respond(hi, [], "बैटरी कितनी है"))) == ["बैटरी 36% है।"]
    assert ai.asked == []


def test_stop_listening_for_a_while(monkeypatch):
    async def online():
        return True

    ai = CountingBrain("From the AI.")
    brain = offline.OfflineFallbackBrain(ai, is_online=online)
    offline.take_pause_request()
    for said, minutes in (("stop listening", offline.PAUSE_DEFAULT), ("Jarvis, stop listening for 20 minutes", 20),
                          ("don't listen for ten minutes", 10), ("stop listening for an hour", 60),
                          ("stop listening for 2 hours", 120), ("stop listening for 500 minutes", 120)):
        reply = run(collect(brain.respond(CTX, [], said)))
        assert reply == [f"Okay, I won't listen for {minutes} minutes. Unmute me from the tray icon to start sooner."]
        assert offline.take_pause_request() == minutes, said
        assert offline.take_pause_request() == 0  # taken once
    te = CallContext(call_id="c", direction="local", language="te-IN", from_number="local", to_number="local")
    hi = CallContext(call_id="c", direction="local", language="hi-IN", from_number="local", to_number="local")
    assert run(collect(brain.respond(te, [], "వినడం ఆపు"))) == ["సరే, 10 నిమిషాలు వినను."]
    assert offline.take_pause_request() == 10
    assert run(collect(brain.respond(hi, [], "सुनना बंद करो"))) == ["ठीक है, 10 मिनट तक नहीं सुनूँगा।"]
    assert offline.take_pause_request() == 10
    assert run(collect(brain.respond(CTX, [], "what are you listening to"))) == ["From the AI."]
    assert offline.take_pause_request() == 0
    assert len(ai.asked) == 1


# ---- widget ----------------------------------------------------------------------------------


def test_widget_remembers_the_last_few_steps():
    history = []
    for step in ("Done: open app", "Done: set volume", "Done: open app", "Done: take screenshot",
                 "Done: lock screen"):
        history = widget.earlier(history, step)
    assert history == ["lock screen", "take screenshot", "open app"]  # newest first, no repeats, 3 at most
    assert widget.STATE_LABELS["paused"][0].startswith("Paused")
    assert widget.describe("state", "paused") == ("state", "paused")


def test_widget_lines():
    assert widget.describe("state", "listening") == ("state", "listening")
    assert widget.describe("user", "open chrome") == ("heard", "open chrome")
    assert widget.describe("tool", "open_app") == ("doing", "Done: open app")
    assert widget.describe("assistant", "x" * 500)[1] == "x" * widget.MAX_CHARS
    assert widget.describe("something-else", "x") is None
    seen = []
    widget.tee(lambda k, t: seen.append(1), lambda k, t: seen.append(2))("user", "hi")
    assert seen == [1, 2]


def test_tool_log_lines_reach_the_widget():
    got = []

    class W:
        def status(self, kind, text):
            got.append((kind, text))

    import logging

    handler = widget.ToolLogHandler(W())
    handler.emit(logging.LogRecord("app.agents.base", logging.INFO, "", 0,
                                   "tool agent=%s tool=%s took=%.2fs", ("laptop", "open_app", 0.2), None))
    assert got == [("tool", "open_app")]


def test_cancel_an_event_the_way_people_say_it(monkeypatch):
    cal = FakeGoogle({"list": {"items": [
        {"id": "e1", "summary": "Standup", "start": {"dateTime": "2026-12-01T10:00:00+05:30"}},
        {"id": "e2", "summary": "Dentist appointment", "start": {"dateTime": "2026-12-01T15:00:00+05:30"}},
        {"id": "e3", "summary": "Dinner with Ravi", "start": {"dateTime": "2026-12-01T20:00:00+05:30"}}]},
        "insert": {"id": "new1"}, "delete": ""})
    monkeypatch.setitem(google._services, "calendar", cal)
    assert "Which event" in run(google.cancel_event("it"))["error"]  # nothing added yet: ask
    run(google.create_event("Team sync", "16:00", day="2030-01-07"))
    assert run(google.cancel_event("the team sync")) == {"cancelled_event": "Team sync"}
    assert cal.log[-1] == ("delete", {"calendarId": "primary", "eventId": "new1"})
    assert "Which event" in run(google.cancel_event("it"))["error"]  # it's gone now

    run(google.list_events("today"))
    assert run(google.cancel_event("the second one")) == {"cancelled_event": "Dentist appointment"}
    assert run(google.cancel_event("the dinner")) == {"cancelled_event": "Dinner with Ravi"}
    assert "No event matches" in run(google.cancel_event("gym"))["error"]
    assert "Which event" in run(google.cancel_event("the third one"))["error"]  # only Standup is left
    assert cal.log[-1][1]["eventId"] == "e3"  # nothing else was deleted


def test_move_an_event_keeps_its_length_and_day(monkeypatch):
    cal = FakeGoogle({
        "list": {"items": [{"id": "e1", "summary": "Standup", "start": {"date": "2030-01-07"}},
                           {"id": "e2", "summary": "Design review"}]},
        "get": {"start": {"dateTime": "2030-01-07T10:00:00+05:30"}, "end": {"dateTime": "2030-01-07T10:45:00+05:30"}},
        "patch": {}})
    monkeypatch.setitem(google._services, "calendar", cal)
    run(google.list_events("2030-01-07"))
    out = run(google.move_event("the design review", "5 pm"))
    assert out == {"moved_event": "Design review", "when": "Monday 7 January at 17:00"}
    body = cal.log[-1][1]["body"]
    assert body["start"]["dateTime"].startswith("2030-01-07T17:00") and body["end"]["dateTime"].startswith(
        "2030-01-07T17:45")  # same day, still 45 minutes
    run(google.move_event("the second one", "9:30", day="2030-01-08"))
    assert cal.log[-1][1]["body"]["start"]["dateTime"].startswith("2030-01-08T09:30")

    cal.results["get"] = {"start": {"date": "2030-01-07"}, "end": {"date": "2030-01-08"}}
    assert "all-day" in run(google.move_event("standup", "11:00"))["error"]
    assert "Which event" in run(google.move_event("it", "11:00"))["error"]


# ---- the agent ---------------------------------------------------------------------------------


def test_daily_tools_follow_the_contract():
    tools = daily_tools()
    assert check_tools(tools) == []
    assert {t.name for t in tools if t.confirm} == {"delete_note", "remove_todo", "reply_email", "send_email",
                                                  "send_whatsapp", "send_whatsapp_file", "send_whatsapp_to",
                                                  "send_written_email",
                                                  "cancel_event"}


def test_daily_agent_sets_a_reminder(monkeypatch, windows):
    monkeypatch.setattr(reminders, "powershell", Recorder(done("ok")))
    llm = ScriptedLLM(call(("set_reminder", {"text": "call Amma", "in_minutes": 30})),
                      say("Okay, I'll remind you in 30 minutes."))
    result = run(DailyAgent(llm, owner="Jai Surya").run(Task("remind me in 30 minutes to call Amma")))
    assert result.ok and result.data["set_reminder"]["id"]
    assert json.loads(llm.requests[1]["messages"][-1].content)["id"] == result.data["set_reminder"]["id"]


def test_daily_agent_whatsapp_needs_yes(monkeypatch, windows):
    opened = []
    monkeypatch.setattr(whatsapp, "_open", opened.append)
    llm = ScriptedLLM(call(("send_whatsapp", {"phone": "+919876543210", "text": "Running late"})))
    result = run(DailyAgent(llm).run(Task("whatsapp Ravi I'm running late")))
    assert result.needs_confirmation and "Running late" in result.summary
    assert opened == []


def test_call_me_reminder_keeps_what_the_call_says(monkeypatch, windows):
    monkeypatch.setattr(reminders, "_now", lambda: NOW)
    monkeypatch.setattr(reminders, "powershell", Recorder(done("ok"), done("ok")))
    monkeypatch.setattr(reminders, "calls_ready", lambda: True)
    out = run(reminders.set_reminder("call Amma", time="6 pm", day="tomorrow", call_me=True))
    assert out["calls_your_phone"] is True
    call = reminders.STORE.load()["items"][out["id"]]["call"]
    assert call["language"] == "te-IN" and call["voice"] == "Google.te-IN-Chirp3-HD-Charon"
    assert call["lines"] == ["సార్, మీకు ఒక రిమైండర్.", "call Amma", "మళ్ళీ చెప్తున్నాను.", "call Amma"]
    plain = run(reminders.set_reminder("drink water", in_minutes=5))
    assert "call" not in reminders.STORE.load()["items"][plain["id"]]  # only when asked: calls cost money


def test_call_me_needs_twilio(monkeypatch, windows):
    monkeypatch.setattr(reminders, "calls_ready", lambda: False)
    monkeypatch.setattr(reminders, "powershell", Recorder(done("ok")))
    assert run(reminders.set_reminder("x", in_minutes=5, call_me=True)) == reminders.CALL_NOT_SET_UP
    assert reminders.STORE.load()["items"] == {}


def test_reminder_call_words_per_language():
    assert reminders.call_script("reminder", "standup", "en-IN")["lines"][0] == "Sir, this is your reminder."
    alarm = reminders.call_script("alarm", "Alarm", "te-IN")
    assert alarm["lines"][1] == "అలారం."


def test_notify_script_places_the_call_and_stays_ascii():
    from pathlib import Path

    raw = Path(reminders.__file__).with_name("notify.ps1").read_bytes()
    assert all(b < 128 for b in raw)  # Windows PowerShell 5.1 misreads non-ASCII .ps1 files
    script = raw.decode()
    assert "api.twilio.com/2010-04-01/Accounts/$sid/Calls.json" in script
    assert "OWNER_PHONE_NUMBER" in script and "SecurityElement]::Escape([string]$l)" in script


def test_offline_volume_levels_in_words(offline_tools):
    for said, level in (("volume to fifty", 50), ("set the volume to one hundred", 100),
                        ("volume 30 percent", 30), ("full volume", 100), ("volume at maximum", 100),
                        ("increase the volume to 80", 80), ("turn the sound down to 20", 20),
                        ("reduce my volume to 10%", 10)):
        run(offline.handle(said))
        assert offline_tools[-1][1] == (level,), said


def test_offline_louder_and_quieter_phrases(offline_tools):
    for said, step in (("raise the sound", 20), ("turn my volume up", 20), ("reduce my volume", -20),
                       ("turn the sound down", -20), ("lower the volume", -20)):
        run(offline.handle(said))
        assert offline_tools[-1] == ("change_volume", (step,), {"target": ""}), said  # not "the video's"


def test_offline_clean_strips_polite_starts():
    assert offline.clean("Ok. Can you please open Notepad?") == "open Notepad"
    assert offline.clean("Jarvis, will you lock the laptop, please.") == "lock the laptop"
    assert offline.clean("Okay! Open settings") == "Open settings"


def test_offline_brightness(offline_tools, monkeypatch):
    calls = []

    async def set_brightness(level):
        calls.append(("set", level))
        return {"brightness": level}

    async def change_brightness(by):
        calls.append(("change", by))
        return {"brightness": 50 + by}

    monkeypatch.setattr(offline.system, "set_brightness", set_brightness)
    monkeypatch.setattr(offline.system, "change_brightness", change_brightness)
    assert run(offline.handle("brightness to seventy")) == "Brightness set to 70."
    assert run(offline.handle("set the screen brightness at 40%")) == "Brightness set to 40."
    assert run(offline.handle("make the screen brighter")) == "Brightness is 70."
    assert run(offline.handle("dim the screen")) == "Brightness is 30."
    assert run(offline.handle("reduce brightness")) == "Brightness is 30."
    assert calls == [("set", 70), ("set", 40), ("change", 20), ("change", -20), ("change", -20)]


def test_offline_help_lists_websites():
    assert "website" in offline.OFFLINE_HELP and "volume or brightness" in offline.OFFLINE_HELP
    assert "pause or skip a song" in offline.OFFLINE_HELP


def test_parse_day_spoken_dates():
    today = NOW.date()  # Tuesday 1 December 2026
    assert _when.parse_day("24 December", today) == date(2026, 12, 24)
    assert _when.parse_day("Dec 24th", today) == date(2026, 12, 24)
    assert _when.parse_day("the 15th", today) == date(2026, 12, 15)
    assert _when.parse_day("5th of January", today) == date(2027, 1, 5)  # gone this year: next year
    assert _when.parse_day("march 3, 2027", today) == date(2027, 3, 3)
    with pytest.raises(_when.WhenError, match="real date"):
        _when.parse_day("31 february", today)
    with pytest.raises(_when.WhenError):
        _when.parse_day("someday", today)


def test_daily_agent_knows_spoken_dates_and_removing_todos():
    from app.agents.daily import INSTRUCTIONS

    assert "24 December" in INSTRUCTIONS and "remove_todo" in INSTRUCTIONS and "clear_done_todos" in INSTRUCTIONS


def test_offline_announce_does_a_failed_background_request_itself(offline_tools):
    async def online():
        return True

    brain = offline.OfflineFallbackBrain(EchoBrain("Opening it."), is_online=online)
    heard = []
    announce = brain.offline_announce(lambda text, language=None: heard.append(text))

    async def scenario():
        await collect(brain.respond(CTX, [], "open VS Code"))
        announce("Done, VS Code is open.")  # a normal result goes straight through
        down = next(iter(brain.ai_down))
        await announce(down)  # the AI failed in the background: do it offline
        brain._last_text = "write me a poem"
        await announce(down)  # not an offline command: the real message

    run(scenario())
    assert heard == ["Done, VS Code is open.", "Opening VS Code.", next(iter(brain.ai_down))]
    assert [d[0] for d in offline_tools] == ["open_app"]


@pytest.mark.parametrize("said,args,reply", [
    ("take a screenshot", {}, "Screenshot saved in Pics."),
    ("screenshot of this window", {"what": "window"}, "Screenshot of the window saved in Pics."),
    ("take a window screenshot", {"what": "window"}, "Screenshot of the window saved in Pics."),
    ("screenshot of a part of the screen", {"what": "area"}, "Drag over the part you want."),
    ("snip", {"what": "area"}, "Drag over the part you want."),
    ("take a screenshot and copy it", {"copy": True}, "Screenshot taken and copied. Paste it anywhere."),
])
def test_offline_screenshots(monkeypatch, said, args, reply):
    asked = []

    async def take_screenshot(what="screen", copy=False):
        asked.append({k: v for k, v in (("what", what), ("copy", copy)) if v not in ("screen", False)})
        return {"folder": "Pics", "copied": copy}

    monkeypatch.setattr(offline.screen, "take_screenshot", take_screenshot)
    assert run(offline.handle(said)) == reply
    assert asked == [args]


def test_offline_patterns_match_the_whole_sentence(offline_tools):
    # each pattern with alternatives ("a|b") used to be anchored only at its first and last part
    for not_a_command in ("what's the time in London", "screenshot of my bank page",
                          "turn on bluetooth and call Ravi"):
        assert run(offline.handle(not_a_command)) is None, not_a_command
    assert run(offline.handle("note: parking on level 2")) == "Noted."

def test_offline_media_keys(offline_tools, monkeypatch):
    from app.tools import browser

    pressed = []

    async def browser_control(action, browser=None, number=None):
        pressed.append(action)
        return {"done": action}

    monkeypatch.setattr(browser, "browser_control", browser_control)
    assert run(offline.handle("pause the music")) == "Done."
    assert run(offline.handle("resume")) == "Done."
    assert run(offline.handle("next song")) == "Next one."
    assert run(offline.handle("skip this song")) == "Next one."
    assert run(offline.handle("play the previous track")) == "Previous one."
    assert pressed == ["play_pause", "play_pause", "next_track", "next_track", "previous_track"]
    assert run(offline.handle("play Naatu Naatu")) is None  # a song name needs the AI (YouTube)
    assert run(offline.handle("stop")) is None  # "stop" means stop talking, never play/pause


def test_offline_shortcuts(offline_tools, monkeypatch):
    from app.tools import keyboard

    pressed = []

    async def press_shortcut(shortcut):
        pressed.append(shortcut)
        return {"pressed": shortcut}

    monkeypatch.setattr(keyboard, "press_shortcut", press_shortcut)
    for said in ["copy that", "Paste.", "undo", "redo that", "select all", "save the file", "cut it"]:
        assert run(offline.handle(said)) == "Done."
    assert pressed == ["copy", "paste", "undo", "redo", "select_all", "save", "cut"]
    assert run(offline.handle("copy the file to my desktop")) is None  # needs the AI
    assert run(offline.handle("save this as a note")) is None


def test_stop_stops_the_scrolling_without_asking_the_ai(monkeypatch):
    from app.tools import browser

    async def online():
        return True

    class Coordinator(EchoBrain):
        stopped = []

        def stop_background(self, call_id):
            self.stopped.append(call_id)
            return False

    scrolling = {"on": True}
    monkeypatch.setattr(browser, "is_scrolling", lambda: scrolling["on"])
    monkeypatch.setattr(browser, "stop_scrolling", lambda: scrolling.update(on=False) or True)
    brain = offline.OfflineFallbackBrain(Coordinator("From the AI."), is_online=online)
    assert run(collect(brain.respond(CTX, [], "Jarvis, stop."))) == ["Stopped."]
    assert not scrolling["on"] and Coordinator.stopped == ["c"]  # a background request stops too
    te = CallContext(call_id="t", direction="local", language="te-IN", from_number="local", to_number="local")
    scrolling["on"] = True
    assert run(collect(brain.respond(te, [], "ఆపు"))) == ["ఆపేశాను."]
    # nothing scrolling: "stop" goes to the AI as before; "stop the music" is never a plain stop
    assert run(collect(brain.respond(CTX, [], "stop"))) == ["From the AI."]
    scrolling["on"] = True
    assert run(collect(brain.respond(CTX, [], "stop the music"))) == ["From the AI."] and scrolling["on"]


def test_offline_scroll_commands(monkeypatch):
    from app.tools import browser

    did = []

    async def browser_control(action, browser=None, number=None):
        did.append(action)
        return {"scrolling": action}

    monkeypatch.setattr(browser, "browser_control", browser_control)
    monkeypatch.setattr(browser, "stop_scrolling", lambda: True)
    assert "Say stop" in run(offline.handle("scroll down"))
    assert "Say stop" in run(offline.handle("keep scrolling"))
    assert "Say stop" in run(offline.handle("scroll up the page"))
    assert run(offline.handle("stop scrolling")) == "Stopped."
    assert did == ["auto_scroll_down", "auto_scroll_down", "auto_scroll_up"]


def test_write_an_email_in_the_browser_then_send_it_after_yes(monkeypatch):
    from app.tools import _shell, keyboard
    from app.tools import browser as web

    opened, keys = [], []

    async def go(url, browser=None, new_tab=False):
        opened.append(url)
        return "chrome"

    monkeypatch.setattr(web, "_go", go)
    monkeypatch.setattr(keyboard, "_send", keys.append)
    monkeypatch.setattr(_shell, "is_windows", lambda: True)
    monkeypatch.setattr(google, "_draft", {})
    assert "full email address" in run(google.write_email("Ravi", "Hi", "x"))["error"]

    out = run(google.write_email("ravi@example.com", "Running late", "Hi Ravi, I'll be 10 minutes late & sorry."))
    assert out["written_to"] == "ravi@example.com" and "Nothing is sent" in out["next"]
    assert opened[-1].startswith("https://mail.google.com/mail/?view=cm&fs=1&to=ravi%40example.com&su=Running+late")
    assert "late+%26+sorry" in opened[-1] and keys == []  # written, not sent

    assert "not hemanth@x.com" in run(google.send_written_email("hemanth@x.com"))["error"]  # asked about Ravi
    monkeypatch.setattr(_shell, "foreground_title", lambda: "Inbox - WhatsApp")
    assert "isn't in front" in run(google.send_written_email("ravi@example.com"))["error"] and keys == []
    monkeypatch.setattr(_shell, "foreground_title", lambda: "Compose Mail - Gmail - Google Chrome")
    assert run(google.send_written_email("Ravi@Example.com")) == {"sent_email_to": "ravi@example.com",
                                                               "subject": "Running late"}
    assert keys == [keyboard.chord((0x11, 0x0D))]  # Ctrl+Enter, once
    assert "no email written" in run(google.send_written_email("ravi@example.com"))["error"]  # never twice


def test_write_email_says_so_when_no_browser_could_start(monkeypatch):
    from app.tools import browser as web

    async def go(url, browser=None, new_tab=False):
        return web.NOT_OPENED

    monkeypatch.setattr(web, "_go", go)
    monkeypatch.setattr(google, "_draft", {})
    out = run(google.write_email("ravi@example.com", "Hi", "Running late"))
    assert "couldn't start a web browser" in out["error"]
    assert google._draft == {}  # nothing was written, so nothing can be sent


def test_widget_shows_only_while_jarvis_is_busy(monkeypatch):
    """A real tkinter window, kept off the screen: hidden while idle, shown on 'listening', hidden after."""
    import time

    from app.desktop import widget as w

    pytest.importorskip("tkinter")
    monkeypatch.setattr(w, "POSITION", (-3000, -3000))
    monkeypatch.setattr(w, "HIDE_AFTER_MS", 200)
    monkeypatch.setattr(w, "watch_tool_logs", lambda widget: None)
    win = w.Widget(auto_hide=True).start()
    if not win.available:
        pytest.skip("no display")

    def shown() -> str:
        box = {}
        win._root.after(0, lambda: box.update(state=win._root.state()))
        deadline = time.monotonic() + 2
        while "state" not in box and time.monotonic() < deadline:
            time.sleep(0.02)
        return box.get("state", "?")

    time.sleep(0.3)
    assert shown() == "withdrawn"  # idle: nothing on screen
    win.status("state", "listening")
    time.sleep(0.4)
    assert shown() == "normal"  # "hey Jarvis": it appears
    win.status("state", "responding")
    win.status("state", "idle")
    time.sleep(0.8)
    assert shown() == "withdrawn"  # gone again a moment after
    win._root.after(0, win._root.quit)
