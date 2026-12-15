"""'Jarvis, check yourself': what works and what doesn't, in a sentence.

Each check is quick (a few seconds at most, all at once) and costs nothing: listing Gemini's models
and Deepgram's projects proves a key works without using any of its quota. Keys are never said or
returned, only whether they work.
"""

from __future__ import annotations

import asyncio
import json
import logging
import time
import urllib.error
import urllib.request

from app.agents.base import Tool, params

log = logging.getLogger(__name__)

TIMEOUT = 12.0  # on a poor connection Deepgram can take ~11 s to answer
SLOW = 5.0  # seconds: answered, but slowly enough to notice
QUIET = 8  # loudest sample in 10 s below this (of 32767): a muted mic, or headphones without one
SIGN_IN = "python -m app.tools.google"


def _get(url: str, headers: dict) -> tuple[int, float]:
    """(HTTP status of a GET, seconds it took); status 0 if it couldn't be reached in time."""
    req = urllib.request.Request(url, headers=headers)  # noqa: S310 (fixed https URLs only)
    start = time.monotonic()
    try:
        with urllib.request.urlopen(req, timeout=TIMEOUT) as r:  # noqa: S310
            r.read(1)
            status = r.status
    except urllib.error.HTTPError as e:
        status = e.code
    except (urllib.error.URLError, TimeoutError, OSError):
        status = 0
    return status, time.monotonic() - start


async def _fetch(url: str, headers: dict) -> tuple[int, float]:
    """_get with a hard limit: a socket timeout alone can let a slow answer take twice as long."""
    try:
        return await asyncio.wait_for(asyncio.to_thread(_get, url, headers), TIMEOUT)
    except TimeoutError:
        return 0, TIMEOUT


def _works(what: str, name: str, seconds: float):
    if seconds > SLOW:  # a note, not a problem: it works, the connection is slow
        return (what, None, f"{name} works but took {seconds:.0f} seconds to answer: the internet is slow")
    return (what, True, name)


# Each check: (what, ok, said) or None when it doesn't apply. ok=None is a note, not a problem.

async def _microphone():
    from app.desktop import audio

    stats = audio.mic_stats()
    if stats is None:
        return None  # not listening by voice (text mode, the server)
    name = audio.default_input_name() or "the microphone"
    if stats["seconds_since_sound"] > 3:
        return ("microphone", False, f"{name} isn't sending any sound")
    if stats["loudest"] < QUIET:
        return ("microphone", False, f"{name} is almost silent: is it muted, or is that a headset without a mic?")
    return ("microphone", True, "microphone")


async def _internet():
    from app.desktop.offline import OnlineCheck

    online = await OnlineCheck()()
    return ("internet", online, "internet" if online else "no internet: only the offline commands work")


async def _gemini(key: str):
    if not key:
        return ("gemini", False, "there's no Gemini key, so I can only do the offline commands")
    status, secs = await _fetch("https://generativelanguage.googleapis.com/v1beta/models?pageSize=1",
                                {"x-goog-api-key": key})
    if status == 200:
        return _works("gemini", "Gemini", secs)
    if status in (400, 401, 403):
        return ("gemini", False, "Google refused the Gemini key: it may be wrong or switched off")
    return ("gemini", False, "Gemini isn't answering")


async def _deepgram(key: str):
    if not key:
        return ("deepgram", None, "no Deepgram key, so I listen with the offline speech only")
    status, secs = await _fetch("https://api.deepgram.com/v1/projects", {"Authorization": f"Token {key}"})
    if status in (200, 403):  # 403: the key works but can't list projects
        return _works("deepgram", "Deepgram", secs)
    if status == 401:
        return ("deepgram", False, "Deepgram refused its key, so I can only understand basic English commands")
    return ("deepgram", False, "Deepgram isn't answering, so I can only understand basic English commands")


async def _voice(key: str):
    """ElevenLabs (Jarvis's own voice) or the free one: from what happened when Jarvis last spoke (checking the
    credit needs a permission keys often don't have, and a test sentence would spend credit)."""
    from app.voice.free_voice import voice_state

    if not key:
        return ("voice", None, "no ElevenLabs key, so I speak with the free voice")
    if not voice_state["refused_at"]:
        return None  # spoke fine, or hasn't spoken yet
    reason = voice_state["reason"]
    when = voice_state["refused_at"].strftime("%H:%M")
    if "quota_exceeded" in reason:
        why = "the ElevenLabs credit is used up"
    elif "401" in reason or "403" in reason:
        why = "ElevenLabs refused the key"
    else:
        why = "ElevenLabs didn't answer"
    return ("voice", None, f"{why} (at {when}), so I speak with the free voice")


async def _offline_listening():
    from app.voice.offline_stt import installed_models

    try:
        import vosk  # noqa: F401
    except ImportError:
        return ("offline listening", None, "offline listening isn't installed")
    languages = installed_models()
    if not languages:
        return ("offline listening", None, "offline listening has no language model")
    names = {"en": "English", "te": "Telugu", "hi": "Hindi"}
    return ("offline listening", True, "offline listening in " + ", ".join(names.get(x, x) for x in languages))


def _google_login() -> bool | None:
    """True: signed in; False: the sign-in expired; None: never connected."""
    from app.tools import google

    if not google.token_path().exists():
        return None
    try:
        creds = google._credentials()
    except Exception as exc:
        if type(exc).__name__ == "RefreshError":
            return False
        raise
    return bool(creds.valid)


async def _google():
    try:
        signed_in = await asyncio.wait_for(asyncio.to_thread(_google_login), TIMEOUT)
    except Exception:
        log.debug("Google sign-in check failed", exc_info=True)
        return ("gmail and calendar", False, "I couldn't check the Gmail and Calendar sign-in")
    if signed_in is None:
        return ("gmail and calendar", None, "Gmail and Calendar aren't connected")
    if not signed_in:
        return ("gmail and calendar", False, f"the Gmail and Calendar sign-in expired: run {SIGN_IN} to sign in again")
    return ("gmail and calendar", True, "Gmail and Calendar")


async def _send_limits():
    from app.agents import limits

    full = limits.at_limit()
    if full:
        return ("send limits", False, f"I've reached this hour's limit for {' and '.join(full)}")
    return None


async def self_check() -> dict:
    from app.config import get_settings

    s = get_settings()
    checks = [_microphone(), _internet(), _gemini(s.gemini_api_key), _deepgram(s.deepgram_api_key),
              _offline_listening(), _google(), _send_limits(), _voice(s.elevenlabs_api_key)]
    results = await asyncio.gather(*checks, return_exceptions=True)
    working, problems, notes = [], [], []
    for r in results:
        if isinstance(r, BaseException):
            log.warning("a self-check failed: %r", r)
            continue
        if r is None:
            continue
        _what, ok, said = r
        (working if ok else problems if ok is False else notes).append(said)
    if problems:
        summary = (f"{len(problems)} problem{'s' if len(problems) > 1 else ''}: " + "; ".join(problems) + ".")
        if working:
            summary += " Working: " + ", ".join(working) + "."
    else:
        summary = "Everything's working: " + ", ".join(working) + "."
    if notes:
        summary += " Also: " + "; ".join(notes) + "."
    return {"summary": summary, "working": working, "problems": problems, "notes": notes}


def get_tools() -> list[Tool]:
    return [
        Tool("self_check", "Check that Jarvis itself works: microphone, internet, the Gemini and Deepgram keys, "
             "offline listening, the Gmail/Calendar sign-in and the hourly send limits ('check yourself', 'are "
             "you working?', 'why can't you hear me?'). Read-only. Never says a key.",
             params(), self_check, timeout=20),
    ]


if __name__ == "__main__":
    print(json.dumps(asyncio.run(self_check()), indent=1))
