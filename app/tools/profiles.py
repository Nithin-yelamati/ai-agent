"""Browser profiles (Jai Surya): "open Chrome with my Work profile", and remember it for next time.

Chrome, Brave and Edge keep their profiles in "<User Data>/Local State" (profile.info_cache): the
folder ("Profile 3"), the name shown in the profile picker ("Work") and the Google account on it.
A browser starts in a profile with --profile-directory="Profile 3".

The chosen profile is remembered per browser (<data dir>/browser_profiles.json), so later "open
YouTube in Chrome" opens in it too. Emails are only used here, to match what the owner says; they
are never sent to the AI.
"""

from __future__ import annotations

import json
import os
import re
from pathlib import Path

from app.tools._shell import JsonStore

USER_DATA = {  # under %LOCALAPPDATA%
    "chrome": "Google/Chrome/User Data",
    "brave": "BraveSoftware/Brave-Browser/User Data",
    "edge": "Microsoft/Edge/User Data",
}
CHOSEN = JsonStore("browser_profiles.json", {})  # browser -> profile folder


def user_data_dir(browser: str) -> Path | None:
    base = os.environ.get("LOCALAPPDATA")
    if not base or browser not in USER_DATA:
        return None
    return Path(base) / USER_DATA[browser]


def read_profiles(local_state: dict) -> list[dict]:
    """[{"folder", "name", "account", "email"}] from a parsed Local State, in a stable order."""
    cache = (local_state.get("profile") or {}).get("info_cache") or {}
    out = []
    for folder, info in cache.items():
        if not isinstance(info, dict):
            continue
        try:
            used = float(info.get("active_time") or 0)
        except (TypeError, ValueError):
            used = 0.0
        out.append({"folder": folder, "name": (info.get("name") or folder).strip(),
                    "account": (info.get("gaia_name") or "").strip(),
                    "email": (info.get("user_name") or "").strip().lower(), "used": used})
    return sorted(out, key=lambda p: (p["folder"] != "Default", _folder_number(p["folder"])))


def _folder_number(folder: str) -> int:
    m = re.search(r"\d+$", folder)
    return int(m[0]) if m else 0


def profiles(browser: str) -> list[dict]:
    folder = user_data_dir(browser)
    if folder is None:
        return []
    try:
        return read_profiles(json.loads((folder / "Local State").read_text(encoding="utf-8")))
    except (OSError, ValueError):
        return []


def _words(text: str) -> list[str]:
    return re.findall(r"[a-z0-9]+", text.lower())


FILLER = {"my", "the", "profile", "account", "one", "a", "use", "open", "with", "in", "chrome", "brave", "edge",
          "google", "gmail", "com", "at", "dot", "email", "id"}


def match(found: list[dict], said: str) -> list[dict]:
    """Profiles that fit what the owner said: the exact picker name first ("Work"); else every word
    said starts a word of its name, account or email ("surya", "vignan" for vignanits.ac.in); else
    the words said run together start its email ("surya kunchala 0505" for suryakunchala0505@...)."""
    asked = [w for w in _words(said) if w not in FILLER] or _words(said)
    if not asked:
        return []
    exact = [p for p in found if _words(p["name"]) == asked]
    if exact:
        return exact
    joined = "".join(asked)  # "Jai Surya" for the profile called "jaisurya" (26 Dec)
    together = [p for p in found if "".join(_words(p["name"])) == joined]
    if together:
        return together
    hits = []
    for p in found:
        words = _words(f"{p['name']} {p['account']} {p['email']}")
        if all(any(w.startswith(a) for w in words) for a in asked):
            hits.append(p)
    if hits:
        return hits
    # a spoken email: "surya kunchala zero five" -> suryakunchala05...
    if len(asked) > 1 and (hits := [p for p in found if p["email"]
                                    and "".join(_words(p["email"].split("@")[0])).startswith(joined)]):
        return hits
    return _sounds_like(found, " ".join(asked))


SOUNDS, CLEARLY = 0.7, 0.1  # how alike a misheard name must sound, and how much more than any other profile's


def _sounds_like(found: list[dict], said: str) -> list[dict]:
    """The one profile whose name sounds like it: "survey" for Surya (26 Dec). None when two do."""
    from app.desktop.misheard import alike

    if len(said) < 4 or not re.fullmatch(r"[a-z ]+", said):  # with a number in it: an email address, not a name
        return []
    best: dict[str, float] = {}
    for p in found:
        best[p["name"]] = alike(said, p["name"].lower())
    ranked = sorted(best.items(), key=lambda kv: -kv[1])
    if not ranked or ranked[0][1] < SOUNDS or (len(ranked) > 1 and ranked[0][1] - ranked[1][1] < CLEARLY):
        return []
    return [p for p in found if p["name"] == ranked[0][0]]


_spoken: dict = {"at": float("-inf"), "names": []}
SPOKEN_FOR = 600.0  # seconds the names are kept before the browser's file is read again


def spoken_names(browsers: tuple[str, ...] = ("chrome", "brave", "edge"), most: int = 5) -> list[str]:
    """"Surya profile": the profiles used most recently, for the speech-to-text to listen for (26 Dec: heard as "survey
    file" and "surgery pump"). Names only, never an email address."""
    import time

    if time.monotonic() - _spoken["at"] > SPOKEN_FOR:
        names = [p["name"] for b in browsers for p in to_offer(profiles(b))]
        names = [n for n in dict.fromkeys(names) if re.fullmatch(r"[^\W\d_]+(?: [^\W\d_]+)?", n)]
        _spoken.update(at=time.monotonic(), names=[f"{n} profile" for n in names[:most]])
    return list(_spoken["names"])


def describe(p: dict, same_name: bool = False) -> str:
    """How to say a profile: its name, plus the account's name when two profiles share a name."""
    if same_name and p["account"] and p["account"].lower() != p["name"].lower():
        return f"{p['name']} ({p['account']})"
    return p["name"]


OFFER = 4  # profiles named in the question: the most recently used (26 Dec: all 11 were read out)


def to_offer(found: list[dict]) -> list[dict]:
    """The profiles to name when asking: the most recently used first, one of each name, at most OFFER."""
    seen, out = set(), []
    for p in sorted(found, key=lambda p: -p.get("used", 0)):
        if (said := describe(p).lower()) not in seen:
            seen.add(said)
            out.append(p)
    return out[:OFFER]


def remembered(browser: str) -> str | None:
    """The profile folder chosen last time for this browser, if it still exists."""
    folder = CHOSEN.load().get(browser)
    return folder if folder and any(p["folder"] == folder for p in profiles(browser)) else None


def remember(browser: str, folder: str) -> None:
    data = CHOSEN.load()
    data[browser] = folder
    CHOSEN.save(data)
