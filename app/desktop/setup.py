"""First-time setup: the keys Jarvis needs, asked one by one and kept safely (Jai Surya; master prompt phase 17).

    python -m app.desktop.setup            ask for each key (hidden typing), check it, keep it
    python -m app.desktop.setup --check    which keys are set and whether each one works (asks the provider)
    python -m app.desktop.setup --env      keep them in .env instead of Windows Credential Manager

The keys go to Windows Credential Manager (app/desktop/secrets_store.py): not in a file in the project, so they can't
be copied or pushed by mistake. Jarvis reads them from there when it starts; a key that is in .env still wins.
Checking a key sends it only to its own provider (Gemini's key to Google, and so on), with a request that does
nothing but say whether the key is good. Nothing else is sent anywhere.
"""

from __future__ import annotations

import argparse
import getpass
import os
import re
import sys
from dataclasses import dataclass
from pathlib import Path

ENV = Path(__file__).resolve().parents[2] / ".env"


@dataclass(frozen=True)
class Key:
    name: str
    what: str
    where: str
    needed: bool = False
    looks: str = r".{10,}"
    secret: bool = True


KEYS = [
    Key("GEMINI_API_KEY", "the main AI brain: understanding requests, talking, Telugu and Hindi",
        "aistudio.google.com > Get API key (free)", needed=True, looks=r"AIza[0-9A-Za-z_\-]{30,}"),
    Key("GROQ_API_KEY", "a fast backup AI, used when Gemini is slow or at its daily limit",
        "console.groq.com > API Keys (free)", looks=r"gsk_[0-9A-Za-z]{20,}"),
    Key("DEEPGRAM_API_KEY", "hearing you: turns speech into text (without it, typing still works)",
        "console.deepgram.com > API Keys (free credit)", looks=r"[0-9a-f]{32,}"),
    Key("ELEVENLABS_API_KEY", "Jarvis's natural voice (without it, a free voice is used)",
        "elevenlabs.io > Profile > API key", looks=r"(?:sk_)?[0-9a-f]{32,}"),
    Key("TELEGRAM_BOT_TOKEN", "messages and voice notes to your phone",
        "Telegram: message @BotFather, /newbot", looks=r"\d{6,12}:[A-Za-z0-9_\-]{30,}"),
]


def masked(value: str) -> str:
    return "set" if value else "empty"


def looks_right(key: Key, value: str) -> bool:
    return bool(re.fullmatch(key.looks, value.strip()))


def current(name: str) -> str:
    from app.desktop import secrets_store

    return (os.environ.get(name) or "").strip() or (secrets_store.load(name) or "")


def check(name: str, value: str, http=None) -> tuple[bool | None, str]:
    """(works, why): True / False from the provider itself; None when it couldn't be asked (no internet)."""
    import httpx

    http = http or httpx.Client(timeout=10)
    try:
        if name == "GEMINI_API_KEY":
            r = http.get("https://generativelanguage.googleapis.com/v1beta/models", params={"pageSize": 1},
                         headers={"x-goog-api-key": value})
        elif name == "GROQ_API_KEY":
            r = http.get("https://api.groq.com/openai/v1/models", headers={"Authorization": f"Bearer {value}"})
        elif name == "DEEPGRAM_API_KEY":
            r = http.get("https://api.deepgram.com/v1/projects", headers={"Authorization": f"Token {value}"})
        elif name == "ELEVENLABS_API_KEY":
            r = http.get("https://api.elevenlabs.io/v1/user", headers={"xi-api-key": value})
        elif name == "TELEGRAM_BOT_TOKEN":
            r = http.get(f"https://api.telegram.org/bot{value}/getMe")
        else:
            return None, "not checked"
    except httpx.HTTPError:
        return None, "couldn't reach it (no internet?)"
    if r.status_code == 200:
        return True, "works"
    if r.status_code in (401, 403):
        return False, "the provider says this key is wrong or switched off"
    if r.status_code == 429:
        return True, "works (busy right now)"
    return None, f"the provider answered {r.status_code}"


def write_env(values: dict[str, str], path: Path | None = None) -> None:
    """Set these names in .env, keeping every other line as it is."""
    path = path or ENV
    lines = path.read_text(encoding="utf-8").splitlines() if path.exists() else []
    left = dict(values)
    out = []
    for line in lines:
        name = line.split("=", 1)[0].strip()
        if name in left:
            out.append(f"{name}={left.pop(name)}")
        else:
            out.append(line)
    out += [f"{n}={v}" for n, v in left.items()]
    path.write_text("\n".join(out) + "\n", encoding="utf-8")


def can_type() -> bool:
    """A person at a keyboard (not an agent or a pipe): getpass would wait forever otherwise."""
    if not sys.stdin or not sys.stdin.isatty():
        return False
    if os.name == "nt":
        import ctypes
        import msvcrt

        try:
            mode = ctypes.c_uint32()
            return bool(ctypes.windll.kernel32.GetConsoleMode(msvcrt.get_osfhandle(sys.stdin.fileno()),
                                                              ctypes.byref(mode)))
        except OSError:
            return False
    return True


def ask(prompt: str, secret: bool = True) -> str:
    try:
        return (getpass.getpass(prompt) if secret else input(prompt)).strip()
    except (EOFError, KeyboardInterrupt):
        return ""


def report(say=print, http=None) -> int:
    """--check: each key, set or not, and whether it works. Returns how many needed keys are missing or wrong."""
    bad = 0
    for key in KEYS:
        value = current(key.name)
        if not value:
            say(f"  {key.name:22} empty{'  <- needed' if key.needed else ''}")
            bad += key.needed
            continue
        works, why = check(key.name, value, http)
        say(f"  {key.name:22} set, {why}")
        bad += key.needed and works is False
    return bad


def setup(say=print, asker=ask, to_env: bool = False, http=None) -> int:
    from app.desktop import secrets_store

    store_in_env = to_env or not secrets_store.available()
    say("Jarvis setup. Press Enter to skip a key (or to keep the one already set).")
    say("Typing is hidden. " + ("Keys are kept in .env." if store_in_env else
                                "Keys are kept in Windows Credential Manager, not in a file."))
    saved: dict[str, str] = {}
    for key in KEYS:
        have = current(key.name)
        say(f"\n{key.name} ({'needed' if key.needed else 'optional'}, now {masked(have)}): {key.what}.")
        say(f"  Get it at: {key.where}")
        value = asker(f"  Paste {key.name}: ")
        if not value:
            continue
        if not looks_right(key, value):
            say("  That doesn't look like this key (copied the whole of it?). Skipped; run setup again to try again.")
            continue
        works, why = check(key.name, value, http)
        if works is False:
            say(f"  Not saved: {why}.")
            continue
        saved[key.name] = value
        say(f"  OK: {why}.")
    if saved:
        if store_in_env:
            write_env(saved)
        else:
            failed = [n for n, v in saved.items() if not secrets_store.save(n, v)]
            if failed:
                write_env({n: saved[n] for n in failed})
                say(f"\nCredential Manager refused {', '.join(failed)}, so those went to .env.")
    missing = [k.name for k in KEYS if k.needed and not (saved.get(k.name) or current(k.name))]
    say("\nSaved: " + (", ".join(saved) if saved else "nothing new") + ".")
    if missing:
        say(f"Still needed: {', '.join(missing)}. Jarvis's simple commands work without it; the AI doesn't.")
        return 1
    say('Done. Start Jarvis from the Start menu (or restart the laptop) and say "Hey Jarvis".')
    return 0


def main(argv: list[str] | None = None) -> int:
    p = argparse.ArgumentParser(prog="python -m app.desktop.setup", description=__doc__.split("\n")[0])
    p.add_argument("--check", action="store_true", help="only say which keys are set and whether they work")
    p.add_argument("--env", action="store_true", help="keep the keys in .env instead of Credential Manager")
    args = p.parse_args(argv)
    if args.check:
        print("Jarvis's keys:")
        return 1 if report() else 0
    if not can_type():
        print("Setup asks you to paste each key, so run it in a terminal window yourself:\n"
              "    python -m app.desktop.setup\n(or double-click install_jarvis.bat). To only check: --check")
        return 2
    return setup(to_env=args.env)


if __name__ == "__main__":  # pragma: no cover
    sys.exit(main())
