"""When the owner is away from the laptop, announcements also go to their phone."""

import asyncio

from app.desktop import away


def test_away_announcement_also_goes_to_the_phone():
    spoken, sent = [], []

    async def send(text):
        sent.append(text)
        return {"sent_to_phone": True}

    async def go(is_away):
        announce = away.also_to_phone(lambda t, lang=None: spoken.append((t, lang)), away=lambda: is_away, send=send)
        announce("The cheapest flight is at 6 am, Rs 3,200.", "en-IN")
        await asyncio.sleep(0.01)

    asyncio.run(go(False))
    assert spoken == [("The cheapest flight is at 6 am, Rs 3,200.", "en-IN")] and sent == []  # at the laptop
    asyncio.run(go(True))
    assert sent == ["Jarvis: The cheapest flight is at 6 am, Rs 3,200."] and len(spoken) == 2  # spoken too


def test_phone_trouble_never_breaks_the_announcement():
    spoken = []

    async def broken(text):
        raise RuntimeError("no internet")

    async def go():
        away.also_to_phone(lambda t, lang=None: spoken.append(t), away=lambda: True, send=broken)("Done.", None)
        await asyncio.sleep(0.01)

    asyncio.run(go())
    assert spoken == ["Done."]


def test_phone_message_is_held_until_it_is_sent():
    release = asyncio.Event()
    sent = []

    async def slow_send(text):
        await release.wait()
        sent.append(text)
        return {"sent_to_phone": True}

    async def go():
        away.also_to_phone(lambda t, lang=None: None, away=lambda: True, send=slow_send)("Done.", None)
        await asyncio.sleep(0)
        assert len(away._PENDING) == 1  # referenced, so asyncio can't drop it mid-send
        release.set()
        await asyncio.sleep(0.01)
        assert not away._PENDING  # and released once finished

    asyncio.run(go())
    assert sent == ["Jarvis: Done."]


def test_owner_away_when_locked_or_idle(monkeypatch):
    monkeypatch.setattr("app.tools._shell.session_locked", lambda: False)
    monkeypatch.setattr(away, "idle_seconds", lambda: 30.0)
    assert away.owner_away() is False
    monkeypatch.setattr(away, "idle_seconds", lambda: away.AWAY_AFTER + 1)
    assert away.owner_away() is True
    monkeypatch.setattr(away, "idle_seconds", lambda: 0.0)
    monkeypatch.setattr("app.tools._shell.session_locked", lambda: True)
    assert away.owner_away() is True


def test_idle_seconds_is_a_number():
    assert away.idle_seconds() >= 0.0


# ---- habits worth a routine (activity.suggest_routines) ----------------------------------------------------


def test_suggests_what_was_done_at_the_same_time_on_several_days():
    from datetime import datetime, timedelta

    from app.agents import activity

    today = datetime.now().replace(hour=9, minute=5, second=0, microsecond=0)
    for days_ago, minute in ((1, 2), (2, 40), (3, 15), (5, 0)):  # Chrome around 9 on four days
        when = today - timedelta(days=days_ago) + timedelta(minutes=minute)
        activity.record("coordinator", "open_app", {"name": "Chrome"}, {"opened": "Chrome"}, now=when)
    for days_ago in (1, 2, 3):  # volume every day: never a routine
        activity.record("coordinator", "set_volume", {"level": 40}, {"volume": 40},
                        now=today - timedelta(days=days_ago))
    for days_ago in (1, 2):  # news on only two days: not yet
        activity.record("coordinator", "get_news", {}, {"headlines": []}, now=today - timedelta(days=days_ago))
    activity.record("coordinator", "open_app", {"name": "Spotify"}, {"error": "not found"},
                    now=today - timedelta(days=4))  # failed: doesn't count

    import asyncio

    r = asyncio.run(activity.suggest_routines(14))
    assert r["suggestions"] == [{"what": "open Chrome", "usually": "around 9 AM", "days": 4, "out_of_days": 14,
                                 "only_weekdays": all((today - timedelta(days=d)).weekday() < 5
                                                      for d in (1, 2, 3, 5))}]
    assert "only if the owner says yes" in r["note"]


def test_no_suggestions_without_a_habit():
    import asyncio

    from app.agents import activity

    r = asyncio.run(activity.suggest_routines())
    assert r["suggestions"] == [] and "Nothing done at the same time" in r["note"]
