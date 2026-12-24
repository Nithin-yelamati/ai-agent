"""Weather and news kept for a short while (app/agents/cache.py); never an error, never past its time."""

import asyncio

from app.agents import cache
from app.tools import briefing


def test_kept_until_its_time():
    now, made = [0.0], []

    async def make():
        made.append(1)
        return {"temp": 30}

    def get():
        return asyncio.run(cache.cached("k", 60, make, clock=lambda: now[0]))

    assert get() == get() == {"temp": 30} and made == [1]
    now[0] = 61
    get()
    assert made == [1, 1]


def test_an_error_is_asked_again():
    tries = []

    async def broken():
        tries.append(1)
        return {"error": "no internet"}

    asyncio.run(cache.cached("e", 60, broken))
    asyncio.run(cache.cached("e", 60, broken))
    assert tries == [1, 1]


def test_weather_twice_asks_the_service_once(monkeypatch):
    asked = []

    async def weather(city, day):
        asked.append((city, day))
        return {"city": "Hyderabad", "temp_c": 29}

    monkeypatch.setattr(briefing, "_weather", weather)
    monkeypatch.setattr(briefing, "_city", lambda city: city or "Hyderabad")
    first = asyncio.run(briefing.get_weather("Hyderabad"))
    assert asyncio.run(briefing.get_weather("hyderabad")) == first and len(asked) == 1
    asyncio.run(briefing.get_weather("Hyderabad", "tomorrow"))  # another day: asked
    assert len(asked) == 2
