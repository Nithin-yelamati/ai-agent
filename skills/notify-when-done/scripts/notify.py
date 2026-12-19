#!/usr/bin/env python3
"""notify-when-done: run a long command and tell the owner when it ends.

    python notify.py run [--call] [--name "the build"] -- npm run build
    python notify.py send "Deploy finished"            # just a message
    python notify.py setup                             # find your Telegram chat id

When the command ends you get a Telegram message: success or failure, how long it took, and the
last lines it printed (where errors usually are). With --call (and Twilio set up) your phone also
rings and reads the news out, in English, Telugu or Hindi (NOTIFY_LANGUAGE).

Settings come from environment variables (or a .env file next to this script):
    TELEGRAM_BOT_TOKEN, TELEGRAM_CHAT_ID                    required for messages
    TWILIO_ACCOUNT_SID, TWILIO_AUTH_TOKEN, TWILIO_FROM, NOTIFY_PHONE   for --call
    NOTIFY_LANGUAGE = en-IN (default) | te-IN | hi-IN

Python 3.9+, standard library only. Part of ai-agent (github.com/Nithin-yelamati/ai-agent).
"""

from __future__ import annotations

import argparse
import base64
import json
import os
import shutil
import ssl
import subprocess
import sys
import time
import urllib.error
import urllib.parse
import urllib.request
from collections import deque
from pathlib import Path
from xml.sax.saxutils import escape, quoteattr

TAIL_LINES = 5
TELEGRAM_LIMIT = 4000  # Telegram allows 4096 characters per message

# What the phone call says around the news, and the Twilio voice for each language.
CALL_WORDS = {
    "en-IN": ("Hello, your job has finished.", "Once again.", "Polly.Aditi"),
    "te-IN": ("నమస్కారం, మీ పని అయిపోయింది.", "మళ్ళీ చెప్తున్నాను.", "Google.te-IN-Chirp3-HD-Charon"),
    "hi-IN": ("नमस्ते, आपका काम पूरा हो गया।", "फिर से।", "Polly.Aditi"),
}


# ---- settings ------------------------------------------------------------------------------------


def load_env(path: Path | None = None) -> None:
    """Read KEY=value lines from .env next to this script, without overriding real env vars."""
    path = path or Path(__file__).with_name(".env")
    if not path.is_file():
        return
    for line in path.read_text(encoding="utf-8").splitlines():
        line = line.strip()
        if not line or line.startswith("#") or "=" not in line:
            continue
        key, value = line.split("=", 1)
        value = value.split(" #", 1)[0].strip().strip('"').strip("'")
        os.environ.setdefault(key.strip(), value)


def env(name: str) -> str:
    return os.environ.get(name, "").strip()


# ---- running the command -------------------------------------------------------------------------


CMD_OWN = frozenset("call cd copy del dir echo exit md mkdir move rd ren rmdir set start type ver".split())  # not files


def run_command(command: list[str], *, tail: int = TAIL_LINES, echo=sys.stdout) -> dict:
    """Run the command, showing its output as usual, and keep the last few lines for the report."""
    started = time.time()
    last: deque[str] = deque(maxlen=tail)
    # One quoted string ("npm run build && npm test") runs in the shell. On Windows the shell is also
    # needed for npm, yarn and other .cmd programs.
    one_string = len(command) == 1
    if os.name == "nt" and not one_string and command[0].lower() not in CMD_OWN and shutil.which(command[0]) is None:
        # Windows' shell only says "not recognized" and exit code 1, as if the program had run and failed
        return {"ok": False, "exit_code": None, "seconds": 0, "last_output": [f"There is no program {command[0]!r}."]}
    try:
        proc = subprocess.Popen(command[0] if one_string else command, stdout=subprocess.PIPE,
                                stderr=subprocess.STDOUT, text=True, encoding="utf-8", errors="replace",
                                shell=one_string or os.name == "nt")
    except OSError as exc:
        return {"ok": False, "exit_code": None, "seconds": 0, "last_output": [str(exc)]}
    assert proc.stdout is not None
    try:
        for line in proc.stdout:
            if echo is not None:
                echo.write(line)
                echo.flush()
            if line.strip():
                last.append(line.rstrip())
        code = proc.wait()
    except KeyboardInterrupt:
        proc.kill()
        code = 130
    return {"ok": code == 0, "exit_code": code, "seconds": round(time.time() - started),
            "last_output": list(last)}


def took(seconds: int) -> str:
    if seconds < 60:
        return f"{seconds} s"
    minutes, s = divmod(seconds, 60)
    if minutes < 60:
        return f"{minutes} min {s} s"
    hours, minutes = divmod(minutes, 60)
    return f"{hours} h {minutes} min"


def report(name: str, result: dict) -> str:
    """The Telegram message for a finished command."""
    if result["ok"]:
        head = f"✅ {name} finished successfully in {took(result['seconds'])}."
    elif result["exit_code"] is None:
        head = f"❌ {name} couldn't start."
    else:
        head = f"❌ {name} failed (exit code {result['exit_code']}) after {took(result['seconds'])}."
    lines = result.get("last_output") or []
    text = head + ("\n\nLast lines:\n" + "\n".join(lines) if lines else "")
    return text[:TELEGRAM_LIMIT]


def spoken(name: str, result: dict) -> str:
    """What the phone call reads out: short, no log lines."""
    if result["ok"]:
        return f"{name} finished successfully, in {took(result['seconds'])}."
    return f"{name} failed. Check Telegram for the error."


# ---- telling the owner ---------------------------------------------------------------------------


def tls_context() -> ssl.SSLContext:
    """The system's trusted certificates, plus certifi's list when it's installed. A freshly installed
    Windows only downloads root certificates when a browser asks for them, so Python alone can fail
    with CERTIFICATE_VERIFY_FAILED; certifi's list fixes that. Verification always stays on."""
    ctx = ssl.create_default_context()
    try:
        import certifi

        ctx.load_verify_locations(certifi.where())
    except (ImportError, OSError):
        pass
    return ctx


def _post(url: str, data: dict, headers: dict | None = None, timeout: int = 20) -> dict:
    body = urllib.parse.urlencode(data).encode()
    req = urllib.request.Request(url, data=body, headers=headers or {}, method="POST")
    try:
        with urllib.request.urlopen(req, timeout=timeout, context=tls_context()) as resp:
            return json.loads(resp.read().decode() or "{}")
    except urllib.error.HTTPError as exc:
        return {"error": f"HTTP {exc.code}: {exc.read().decode(errors='replace')[:200]}"}
    except (urllib.error.URLError, TimeoutError, OSError) as exc:
        return {"error": str(exc)}


def send_telegram(text: str, post=_post) -> dict:
    token, chat = env("TELEGRAM_BOT_TOKEN"), env("TELEGRAM_CHAT_ID")
    if not token or not chat:
        return {"error": "Set TELEGRAM_BOT_TOKEN and TELEGRAM_CHAT_ID (run: python notify.py setup)."}
    out = post(f"https://api.telegram.org/bot{token}/sendMessage", {"chat_id": chat, "text": text})
    if "error" in out:
        out["error"] = out["error"].replace(token, "<token>")  # never print the token
    return out


def call_twiml(text: str, language: str) -> str:
    intro, again, voice = CALL_WORDS.get(language, CALL_WORDS["en-IN"])
    lang = language if language in CALL_WORDS else "en-IN"
    say = "".join(f"<Say voice={quoteattr(voice)} language={quoteattr(lang)}>{escape(line)}</Say>"
                  '<Pause length="1"/>' for line in (intro, text, again, text))
    return f'<?xml version="1.0" encoding="UTF-8"?><Response>{say}<Hangup/></Response>'


def phone_call(text: str, post=_post) -> dict:
    sid, auth = env("TWILIO_ACCOUNT_SID"), env("TWILIO_AUTH_TOKEN")
    frm, to = env("TWILIO_FROM"), env("NOTIFY_PHONE")
    if not (sid and auth and frm and to):
        return {"error": "For --call set TWILIO_ACCOUNT_SID, TWILIO_AUTH_TOKEN, TWILIO_FROM and NOTIFY_PHONE."}
    basic = base64.b64encode(f"{sid}:{auth}".encode()).decode()
    out = post(f"https://api.twilio.com/2010-04-01/Accounts/{sid}/Calls.json",
               {"To": to, "From": frm, "Twiml": call_twiml(text, env("NOTIFY_LANGUAGE") or "en-IN")},
               headers={"Authorization": f"Basic {basic}"})
    if "error" in out:
        out["error"] = out["error"].replace(auth, "<token>")
    return out


def find_chat_id(post=_post) -> str:
    """After the owner messages their bot once, the chat id is in getUpdates."""
    token = env("TELEGRAM_BOT_TOKEN")
    if not token:
        return "Set TELEGRAM_BOT_TOKEN first (Telegram: @BotFather -> /newbot)."
    out = post(f"https://api.telegram.org/bot{token}/getUpdates", {})
    if "error" in out:
        return "Couldn't reach Telegram: " + out["error"].replace(token, "<token>")
    chats = {str(u["message"]["chat"]["id"]) for u in out.get("result", []) if "message" in u}
    if not chats:
        return "No messages yet: open your bot in Telegram, press Start, send 'hi', then run setup again."
    return "TELEGRAM_CHAT_ID=" + sorted(chats)[-1]


# ---- command line --------------------------------------------------------------------------------


def main(argv: list[str] | None = None) -> int:
    load_env()
    parser = argparse.ArgumentParser(prog="notify.py", description="Tell me when the job is done.")
    sub = parser.add_subparsers(dest="action", required=True)
    run_p = sub.add_parser("run", help="run a command, then notify")
    run_p.add_argument("--name", default="", help="what to call it in the message, e.g. 'the build'")
    run_p.add_argument("--call", action="store_true", help="also phone the owner (Twilio)")
    run_p.add_argument("command", nargs=argparse.REMAINDER, help="the command, after --")
    send_p = sub.add_parser("send", help="send a message now")
    send_p.add_argument("text")
    send_p.add_argument("--call", action="store_true")
    sub.add_parser("setup", help="print your TELEGRAM_CHAT_ID")
    args = parser.parse_args(argv)

    if args.action == "setup":
        print(find_chat_id())
        return 0
    if args.action == "send":
        sent = send_telegram(args.text)
        print("Telegram:", sent.get("error", "sent"))
        if args.call:
            print("Call:", phone_call(args.text).get("error", "ringing"))
        return 0 if "error" not in sent else 1

    command = args.command[1:] if args.command[:1] == ["--"] else args.command
    if not command:
        parser.error("give the command after --, e.g. notify.py run -- npm test")
    name = args.name or " ".join(command)[:60]
    result = run_command(command)
    sent = send_telegram(report(name, result))
    if "error" in sent:
        print("notify: Telegram:", sent["error"], file=sys.stderr)
    if args.call:
        called = phone_call(spoken(name, result))
        if "error" in called:
            print("notify: call:", called["error"], file=sys.stderr)
    return result["exit_code"] if result["exit_code"] is not None else 1  # the command's own result


if __name__ == "__main__":
    sys.exit(main())
