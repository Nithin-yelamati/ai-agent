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
