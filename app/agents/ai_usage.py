"""How much of each AI Jarvis used, per day and per model, kept in a file (Jai Surya).

Every answer from an AI model is counted here (UsageTracker.record in app/agents/base.py): the calls and the words in
and out ("tokens"). The numbers survive a restart, so Jarvis can say how much is left of a free daily limit before it
runs out, and the owner can ask "how much AI did you use today?".

Free tiers are not unlimited (Gemini's allowed about 500 requests a day per project in Dec 2026). AI_DAILY_LIMITS in
.env sets the limits known for each provider, for example ``AI_DAILY_LIMITS=gemini=500,groq=1000``; a provider with
no limit set is only counted. Nothing here is sent anywhere: the file is <data dir>/ai_usage.json and keeps 30 days.

Caps the owner sets (AI_DAILY_CAPS=gemini=400): once a provider has answered that many times today it isn't asked
again until tomorrow (capped() is asked before every request), so the backup or the laptop's own rules answer.
Prices (AI_PRICES=gemini=0.10/0.40,groq=0.15/0.60: dollars per million tokens in/out) give an estimate of the cost,
per day and per request; with no price set a provider counts as free.
"""

from __future__ import annotations

import json
import logging
import os
import threading
from datetime import date, timedelta
from pathlib import Path

log = logging.getLogger(__name__)

FILE = "ai_usage.json"
KEEP_DAYS = 30
DEFAULT_LIMITS = {"gemini": 500}
WARN_AT = 0.8  # share of a daily limit used when Jarvis says it's running low

_lock = threading.Lock()
_warned: set[tuple[str, str]] = set()  # (day, provider) already warned about


def provider(model: str) -> str:
    """'gemini-3.5-flash-lite' -> 'gemini', 'groq/openai/gpt-oss-120b' -> 'groq', 'ollama/llama3' -> 'ollama'."""
    model = (model or "").strip().lower()
    if "/" in model:
        return model.split("/", 1)[0]
    if model.startswith(("gemini", "gemma")):
        return "gemini"
    return model.split("-", 1)[0] or "unknown"


def limits() -> dict[str, int]:
    out = dict(DEFAULT_LIMITS)
    for part in os.environ.get("AI_DAILY_LIMITS", "").split(","):
        name, _, n = part.partition("=")
        if name.strip() and n.strip().isdigit():
            out[name.strip().lower()] = int(n)
    return out


def _pairs(name: str) -> dict[str, str]:
    out = {}
    for part in os.environ.get(name, "").split(","):
        key, _, value = part.partition("=")
        if key.strip() and value.strip():
            out[key.strip().lower()] = value.strip()
    return out


def caps() -> dict[str, int]:
    return {k: int(v) for k, v in _pairs("AI_DAILY_CAPS").items() if v.isdigit()}


def prices() -> dict[str, tuple[float, float]]:
    out = {}
    for name, value in _pairs("AI_PRICES").items():
        given, _, taken = value.partition("/")
        try:
            out[name] = (float(given), float(taken or given))
        except ValueError:
            continue
    return out


def used_today(name: str, today: date | None = None) -> int:
    day = (today or date.today()).isoformat()
    with _lock:
        models = _load(_path()).get(day, {})
    return sum(int(c.get("calls", 0)) for m, c in models.items() if provider(m) == name)


def capped(name: str, today: date | None = None) -> bool:
    """Has the owner's daily cap for this provider been reached? (No cap set: never.)"""
    cap = caps().get(name)
    return cap is not None and used_today(name, today) >= cap


def cost(provider_name: str, tokens_in: int, tokens_out: int) -> float | None:
    price = prices().get(provider_name)
    return None if price is None else (tokens_in * price[0] + tokens_out * price[1]) / 1_000_000


def _path() -> Path:
    from app.tools._shell import data_dir

    return data_dir() / FILE


def _load(path: Path) -> dict:
    try:
        data = json.loads(path.read_text(encoding="utf-8"))
        return data if isinstance(data, dict) else {}
    except (OSError, ValueError):
        return {}


def record(model: str, input_tokens: int = 0, output_tokens: int = 0, today: date | None = None) -> str | None:
    """Count one answer. Returns a short warning the first time a provider passes WARN_AT of its daily limit."""
    day = (today or date.today()).isoformat()
    name = provider(model)
    try:
        with _lock:
            path = _path()
            data = _load(path)
            counts = data.setdefault(day, {}).setdefault(model or "unknown", {"calls": 0, "in": 0, "out": 0})
            counts["calls"] += 1
            counts["in"] += max(0, int(input_tokens or 0))
            counts["out"] += max(0, int(output_tokens or 0))
            oldest = ((today or date.today()) - timedelta(days=KEEP_DAYS)).isoformat()
            for old in [d for d in data if d < oldest]:
                del data[old]
            tmp = path.with_suffix(".tmp")
            tmp.write_text(json.dumps(data, indent=1), encoding="utf-8")
            tmp.replace(path)
            used = sum(c["calls"] for m, c in data[day].items() if provider(m) == name)
    except OSError:
        log.debug("AI usage not saved", exc_info=True)
        return None
    limit = limits().get(name)
    if limit and used >= WARN_AT * limit and (day, name) not in _warned:
        _warned.add((day, name))
        log.warning("AI usage: %s used %d of about %d requests today", name, used, limit)
        return f"I've used {used} of about {limit} {name.title()} requests today."
    return None


def day_summary(day: date | None = None) -> dict:
    """{'day', 'providers': {name: {calls, in, out, limit?, left?}}, 'models': {...}} for one day."""
    when = (day or date.today()).isoformat()
    with _lock:
        models = _load(_path()).get(when, {})
    known = limits()
    providers: dict[str, dict] = {}
    for model, c in models.items():
        p = providers.setdefault(provider(model), {"calls": 0, "in": 0, "out": 0})
        for k in ("calls", "in", "out"):
            p[k] += int(c.get(k, 0))
    owner_caps = caps()
    for name, p in providers.items():
        if name in known:
            p["limit"] = known[name]
            p["left"] = max(0, known[name] - p["calls"])
        if name in owner_caps:
            p["cap"] = owner_caps[name]
            p["capped"] = p["calls"] >= owner_caps[name]
        if (spent := cost(name, p["in"], p["out"])) is not None:
            p["cost_usd"] = round(spent, 4)
            p["cost_per_request_usd"] = round(spent / max(1, p["calls"]), 5)
    return {"day": when, "providers": providers, "models": models}


async def ai_usage_today(day: str = "") -> dict:
    """The tool: how much AI Jarvis used today (or another day), per provider, and what is left of known limits."""
    import asyncio

    said = (day or "today").strip().lower()
    try:
        when = (date.today() - timedelta(days=1) if said == "yesterday"
                else date.today() if said in {"today", "now"} else date.fromisoformat(said))
    except ValueError:
        return {"error": "Which day? Say today, yesterday, or a date like 2026-12-18."}
    summary = await asyncio.to_thread(day_summary, when)
    if not summary["providers"]:
        return {"day": summary["day"], "calls": 0, "said": "No AI was used that day."}
    parts = []
    for name, p in sorted(summary["providers"].items(), key=lambda kv: -kv[1]["calls"]):
        part = f"{name.title()} {p['calls']} requests"
        if "limit" in p:
            part += f" of about {p['limit']} ({p['left']} left)"
        if p.get("capped"):
            part += f", stopped at your cap of {p['cap']}"
        if "cost_usd" in p:
            part += f", about ${p['cost_usd']:.2f}"
        parts.append(part)
    return {"day": summary["day"], "calls": sum(p["calls"] for p in summary["providers"].values()),
            "providers": summary["providers"], "said": "; ".join(parts) + "."}
