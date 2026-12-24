"""Weather, news and the morning briefing (Jai Surya).

Free sources, no API keys: Open-Meteo for weather, Google News RSS for headlines (in English,
Hindi or Telugu). The briefing adds today's reminders, open to-dos, and, if Google is
connected, today's calendar and unread email.
"""

from __future__ import annotations

import asyncio
import logging
import xml.etree.ElementTree as ET
from datetime import datetime

import httpx

from app.agents.base import Tool, params
from app.config import get_settings
from app.tools import notes, reminders

log = logging.getLogger(__name__)

GEOCODE_URL = "https://geocoding-api.open-meteo.com/v1/search"
FORECAST_URL = "https://api.open-meteo.com/v1/forecast"
NEWS_URL = "https://news.google.com/rss"
NEWS_LANGUAGES = {"en-IN": ("en-IN", "IN:en"), "hi-IN": ("hi", "IN:hi"), "te-IN": ("te", "IN:te")}
HEADLINES = 5

WEATHER_CODES = {  # WMO codes used by Open-Meteo
    0: "clear sky", 1: "mainly clear", 2: "partly cloudy", 3: "overcast", 45: "fog", 48: "fog",
    51: "light drizzle", 53: "drizzle", 55: "heavy drizzle", 61: "light rain", 63: "rain",
    65: "heavy rain", 66: "freezing rain", 67: "freezing rain", 71: "light snow", 73: "snow",
    75: "heavy snow", 77: "snow grains", 80: "light showers", 81: "showers", 82: "heavy showers",
    85: "snow showers", 86: "snow showers", 95: "thunderstorm", 96: "thunderstorm with hail",
    99: "thunderstorm with hail",
}


def _client() -> httpx.AsyncClient:
    return httpx.AsyncClient(timeout=10, follow_redirects=True,
                             headers={"User-Agent": "ai-personal-assistant/0.1"})


def _city(city: str) -> str:
    return city.strip() or get_settings().home_city


WEATHER_FOR, NEWS_FOR = 900.0, 600.0  # seconds an answer is kept (app/agents/cache.py): it hasn't changed


async def get_weather(city: str = "", day: str = "today") -> dict:
    from app.agents.cache import cached

    try:
        key = ("weather", _city(city).lower(), (day or "today").strip().lower())
        return await cached(key, WEATHER_FOR, lambda: _weather(city, day))
    except (httpx.HTTPError, ValueError, KeyError) as exc:  # no internet, or the service had a bad moment
        log.warning("weather failed: %s", exc)
        return {"error": "I couldn't reach the weather service. Is the internet on?"}


async def _weather(city: str, day: str) -> dict:
    tomorrow = (day or "").strip().lower() == "tomorrow"
    city = _city(city)
    if not city:
        return {"error": "Which city? (Set HOME_CITY in .env for a default.)"}
    async with _client() as http:
        geo = (await http.get(GEOCODE_URL, params={"name": city, "count": 1, "language": "en"})).json()
        if not geo.get("results"):
            return {"error": f"I couldn't find a place called {city!r}."}
        place = geo["results"][0]
        r = await http.get(FORECAST_URL, params={
            "latitude": place["latitude"], "longitude": place["longitude"], "timezone": "auto",
            "current": "temperature_2m,apparent_temperature,weather_code",
            "daily": "temperature_2m_max,temperature_2m_min,precipitation_probability_max,weather_code",
            "forecast_days": 2 if tomorrow else 1,
        })
        r.raise_for_status()
        w = r.json()
    now, daily = w["current"], w["daily"]
    i = 1 if tomorrow and len(daily["weather_code"]) > 1 else 0
    forecast = (f"{WEATHER_CODES.get(daily['weather_code'][i], 'unknown')}, "
                f"{round(daily['temperature_2m_min'][i])} to {round(daily['temperature_2m_max'][i])}°C")
    rain = f"{daily['precipitation_probability_max'][i] or 0}%"
    if i:
        return {"place": place["name"], "tomorrow": forecast, "chance_of_rain": rain}
    return {
        "place": place["name"],
        "now": f"{round(now['temperature_2m'])}°C, {WEATHER_CODES.get(now['weather_code'], 'unknown')}",
        "feels_like": f"{round(now['apparent_temperature'])}°C",
        "today": forecast,
        "chance_of_rain": rain,
    }


def parse_headlines(rss: str, limit: int = HEADLINES) -> list[dict]:
    root = ET.fromstring(rss)
    out = []
    for item in root.iter("item"):
        title = (item.findtext("title") or "").strip()
        source = (item.findtext("source") or "").strip()
        if source and title.endswith(f" - {source}"):
            title = title[: -len(source) - 3]
        if title:
            out.append({"title": title, "source": source})
        if len(out) >= limit:
            break
    return out


async def get_news(topic: str = "", language: str = "en-IN") -> dict:
    from app.agents.cache import cached

    try:
        key = ("news", (topic or "").strip().lower(), language)
        return await cached(key, NEWS_FOR, lambda: _news(topic, language))
    except (httpx.HTTPError, ET.ParseError) as exc:  # no internet, or a consent page instead of the feed
        log.warning("news failed: %s", exc)
        return {"error": "I couldn't get the news right now. Is the internet on?"}


async def _news(topic: str, language: str) -> dict:
    hl, ceid = NEWS_LANGUAGES.get(language, NEWS_LANGUAGES["en-IN"])
    query = {"hl": hl, "gl": "IN", "ceid": ceid}
    url = NEWS_URL
    if topic.strip():
        url, query["q"] = f"{NEWS_URL}/search", topic.strip()
    async with _client() as http:
        r = await http.get(url, params=query)
        r.raise_for_status()
    headlines = parse_headlines(r.text)
    if not headlines:
        return {"error": "No news found for that."}
    return {"topic": topic or "top stories", "headlines": headlines}


async def _google_today() -> dict:
    from app.tools import google

    if not google.is_connected():
        return {}
    events, mail = await asyncio.gather(google.list_events("today"), google.count_unread(),
                                        return_exceptions=True)
    out = {}
    if isinstance(events, dict) and "events" in events:
        out["calendar_today"] = events["events"]
    if isinstance(mail, dict) and "unread" in mail:
        out["unread_emails"] = mail["unread"]
    return out


async def _safe(coro, what: str):
    try:
        return await coro
    except Exception as exc:  # one failing source mustn't spoil the whole briefing
        log.warning("briefing: %s failed: %s", what, exc)
        return {"error": f"{what} unavailable"}


async def morning_briefing(city: str = "", language: str = "en-IN") -> dict:
    now = datetime.now()
    weather, news, google = await asyncio.gather(
        _safe(get_weather(city), "weather"), _safe(get_news("", language), "news"),
        _safe(_google_today(), "Google"),
    )
    today = [r for r in reminders.upcoming() if r["_at"].date() == now.date()]
    todos = (await notes.list_todos())["todos"]
    return {
        "date": f"{now:%A %d %B}",
        "weather": weather,
        "headlines": [h["title"] for h in news.get("headlines", [])][:3],
        "reminders_today": [f"{r['_at']:%H:%M} {r['text']}" for r in today],
        "open_todos": [t["text"] for t in todos[:5]],
        **google,
    }


def get_tools() -> list[Tool]:
    lang = {"type": "string", "enum": list(NEWS_LANGUAGES)}
    return [
        Tool("get_weather",
             "Current weather and today's forecast for a city (default: the owner's home city); "
             "day='tomorrow' for tomorrow's forecast ('will it rain tomorrow?').",
             params([], city={"type": "string"}, day={"type": "string", "enum": ["today", "tomorrow"]}),
             get_weather),
        Tool("get_news",
             "Latest news headlines, optionally about a topic, e.g. 'cricket', 'Hyderabad', 'AI'.",
             params([], topic={"type": "string"}, language=lang), get_news),
        Tool("morning_briefing",
             "Everything for a morning briefing in one go: weather, top headlines, today's reminders, "
             "open to-dos, and today's calendar and unread email if Google is connected.",
             params([], city={"type": "string"}, language=lang), morning_briefing, timeout=40),
    ]
