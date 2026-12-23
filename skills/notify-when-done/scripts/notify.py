#!/usr/bin/env python3
"""notify-when-done: run a long command and tell the owner when it ends.

    python notify.py setup                               # one time: connects your Telegram, saves .env
    python notify.py test [--call]                       # checks everything works
    python notify.py run [--call] [--name "the build"] [--min-seconds 60] -- npm run build
    python notify.py run --every-minutes 60 -- python train.py   # also a 'still running' message each hour
    python notify.py send [--call] "Deploy finished"     # just a message

When the command ends you get a Telegram message: success or failure, how long it took, on which
computer, and the last lines it printed (where errors usually are). With --call (and Twilio set up)
your phone also rings and says it, in English, Telugu or Hindi (NOTIFY_LANGUAGE).

Settings come from environment variables or a .env file in your settings folder
(%APPDATA%\\notify-when-done on Windows, ~/.config/notify-when-done elsewhere; a .env next to this
script is read too):
    TELEGRAM_BOT_TOKEN, TELEGRAM_CHAT_ID                    messages (setup fills these in)
    TWILIO_ACCOUNT_SID, TWILIO_AUTH_TOKEN, TWILIO_FROM, NOTIFY_PHONE   for --call
    NOTIFY_LANGUAGE = en-IN (default) | te-IN | hi-IN

Network: only api.telegram.org (messages) and api.twilio.com (calls), with your own keys.
Python 3.9+, standard library only (certifi is used if installed).
"""

from __future__ import annotations

import argparse
import base64
import getpass
import json
import locale
import os
import platform
import re
import shutil
import ssl
import subprocess
import sys
import threading
import time
import urllib.error
import urllib.parse
import urllib.request
from collections import deque
from pathlib import Path
from xml.sax.saxutils import escape, quoteattr

TAIL_LINES = 5
LINE_LIMIT = 300  # characters kept from each output line
TELEGRAM_LIMIT = 4000  # Telegram allows 4096 characters per message
ERROR_LINES = 6  # the first lines that look like an error, shown when a job fails
ERROR = re.compile(r"\b(?:error|exception|traceback|fatal|panic|failed|failure|cannot|denied)\b"
                   r"|\b[A-Z]\w*(?:Error|Exception)\b|^E\s{2,}|^FAILED\b",
                   re.IGNORECASE)
NOT_ERROR = re.compile(r"\b0 (?:failed|errors?)\b|\bno errors?\b|\berrors?: 0\b|\bwarnings?\b", re.IGNORECASE)


def settings_folder(name: str) -> Path:
    """A folder of your own that stays put, wherever this script is run from."""
    if os.name == "nt" and os.environ.get("APPDATA"):
        return Path(os.environ["APPDATA"]) / name
    return Path(os.environ.get("XDG_CONFIG_HOME") or Path.home() / ".config") / name


ENV_FILE = settings_folder("notify-when-done") / ".env"  # setup saves here
LOCAL_ENV = Path(__file__).with_name(".env")  # also read, for a copy kept next to the script


def kept_script() -> Path:
    """A copy of this script in the settings folder. Skill stores run a skill's script from a temporary
    file and delete it, so a command the user is told to run must point at a copy that stays."""
    me = Path(__file__).resolve()
    keep = ENV_FILE.parent / "notify.py"
    try:
        if me != keep.resolve():
            keep.parent.mkdir(parents=True, exist_ok=True)
            keep.write_bytes(me.read_bytes())
    except OSError:
        return me
    return keep


def command_for(words: str) -> str:
    """The exact command the user can type, e.g. python "C:\\...\\notify.py" setup."""
    python = "python" if shutil.which("python") else f'"{sys.executable}"'
    return f'{python} "{kept_script()}" {words}'
HELLO = "✅ notify-when-done is connected. You'll get a message here when a job ends."

# What the phone call says around the news, the Twilio voice, and the words for the news itself.
CALL_WORDS = {
    "en-IN": ("Hello, your job has finished.", "Once again.", "Polly.Aditi"),
    "te-IN": ("నమస్కారం, మీ పని అయిపోయింది.", "మళ్ళీ చెప్తున్నాను.", "Google.te-IN-Chirp3-HD-Charon"),
    "hi-IN": ("नमस्ते, आपका काम पूरा हो गया।", "फिर से।", "Polly.Aditi"),
}
SPOKEN = {
    "en-IN": ("{name} finished successfully, in {took}.", "{name} failed. Check Telegram for the error.",
              "{m} minutes {s} seconds", "{s} seconds"),
    "te-IN": ("{name} విజయవంతంగా పూర్తయింది, {took} పట్టింది.", "{name} ఫెయిల్ అయింది. ఎర్రర్ టెలిగ్రామ్‌లో చూడండి.",
              "{m} నిమిషాల {s} సెకన్లు", "{s} సెకన్లు"),
    "hi-IN": ("{name} सफलतापूर्वक पूरा हुआ, {took} लगे।", "{name} फेल हो गया। एरर टेलीग्राम पर देखें।",
              "{m} मिनट {s} सेकंड", "{s} सेकंड"),
}


# ---- settings ------------------------------------------------------------------------------------


def load_env(path: Path | None = None) -> None:
    """Read KEY=value lines from the settings .env, without overriding real env vars."""
    for one in [path] if path else [ENV_FILE, LOCAL_ENV]:
        if not one.is_file():
            continue
        for line in one.read_text(encoding="utf-8-sig").splitlines():
            line = line.strip()
            if not line or line.startswith("#") or "=" not in line:
                continue
            key, value = line.split("=", 1)
            value = value.split(" #", 1)[0].strip().strip('"').strip("'")
            if value:
                os.environ.setdefault(key.strip(), value)


def save_env(key: str, value: str, path: Path | None = None) -> None:
    """Set KEY=value in .env, keeping every other line (and comments) as they are."""
    path = path or ENV_FILE
    path.parent.mkdir(parents=True, exist_ok=True)
    lines = path.read_text(encoding="utf-8-sig").splitlines() if path.is_file() else []
    pattern = re.compile(rf"^\s*{re.escape(key)}\s*=")
    for i, line in enumerate(lines):
        if pattern.match(line):
            lines[i] = f"{key}={value}"
            break
    else:
        lines.append(f"{key}={value}")
    path.write_text("\n".join(lines) + "\n", encoding="utf-8")
    os.environ[key] = value


def env(name: str) -> str:
    return os.environ.get(name, "").strip()


def language() -> str:
    lang = env("NOTIFY_LANGUAGE") or "en-IN"
    return lang if lang in CALL_WORDS else "en-IN"


# ---- running the command -------------------------------------------------------------------------


def _decode(raw: bytes) -> str:
    """Programs print UTF-8 or the Windows console code page; read both without crashing."""
    try:
        return raw.decode("utf-8")
    except UnicodeDecodeError:
        return raw.decode(locale.getpreferredencoding(False) or "latin-1", errors="replace")


CMD_OWN = frozenset("call cd copy del dir echo exit md mkdir move rd ren rmdir set start type ver".split())  # not files


def find_program(name: str) -> str | None:
    """The program's full path. Python before 3.12 doesn't add .exe to a name with a folder in it
    (.venv/Scripts/python), so the Windows endings are tried here too."""
    found = shutil.which(name)
    if found or not os.path.dirname(name):
        return found
    for ending in [""] + os.environ.get("PATHEXT", ".COM;.EXE;.BAT;.CMD").split(";"):
        if ending and name.lower().endswith(ending.lower()):
            continue
        if os.path.isfile(name + ending):
            return os.path.abspath(name + ending)
    return None


def to_argv(command: list[str]) -> list[str] | str:
    """What to start. One quoted string ("npm run build && npm test") goes to the command shell,
    called by name; npm, yarn and other .cmd programs are found by their full path on Windows."""
    if len(command) == 1 and not re.search(r"[\s&|<>^%\"'();]", command[0]):
        command = [command[0]]  # just a program name ("pytest"): run it directly, not through the shell
    elif len(command) == 1:
        if os.name == "nt":
            return f'{os.environ.get("COMSPEC") or "cmd.exe"} /d /s /c "{command[0]}"'
        return ["/bin/sh", "-c", command[0]]
    if os.name != "nt":
        return command
    if command[0].lower() in CMD_OWN:
        return [os.environ.get("COMSPEC") or "cmd.exe", "/d", "/c", *command]
    found = find_program(command[0])
    if found is None:
        raise LookupError(f"There is no program {command[0]!r}.")
    return [found, *command[1:]]


def run_command(command: list[str], *, tail: int = TAIL_LINES, echo=None) -> dict:
    """Run the command, showing its output as usual (echo=False hides it), and keep the last few
    lines for the report."""
    if echo is None:
        echo = getattr(sys.stdout, "buffer", None)
    started = time.time()
    last: deque[str] = deque(maxlen=tail)
    errors: list[str] = []
    try:
        argv = to_argv(command)
    except LookupError as exc:  # said plainly, not as "not recognized ... exit 1" as if it had run and failed
        return {"ok": False, "exit_code": None, "seconds": 0, "last_output": [str(exc)]}
    try:
        proc = subprocess.Popen(argv, stdout=subprocess.PIPE, stderr=subprocess.STDOUT)
    except OSError as exc:
        return {"ok": False, "exit_code": None, "seconds": 0, "last_output": [str(exc)]}
    assert proc.stdout is not None
    try:
        for raw in proc.stdout:
            if echo:
                echo.write(raw)
                echo.flush()
            line = _decode(raw).rstrip()
            if line.strip():
                last.append(line[:LINE_LIMIT])
                if len(errors) < ERROR_LINES and ERROR.search(line) and not NOT_ERROR.search(line):
                    errors.append(line.strip()[:LINE_LIMIT])
        code = proc.wait()
    except KeyboardInterrupt:
        proc.kill()
        code = 130
    return {"ok": code == 0, "exit_code": code, "seconds": round(time.time() - started),
            "last_output": list(last), "error_lines": errors}


def took(seconds: int) -> str:
    if seconds < 60:
        return f"{seconds} s"
    minutes, s = divmod(seconds, 60)
    if minutes < 60:
        return f"{minutes} min {s} s" if s else f"{minutes} min"
    hours, minutes = divmod(minutes, 60)
    return f"{hours} h {minutes} min"


def where() -> str:
    """'on DESKTOP-J1A7HMI in ai-agent': which of your computers and projects this was."""
    return f"on {platform.node() or 'this computer'} in {Path.cwd().name or Path.cwd()}"


def report(name: str, result: dict) -> str:
    """The Telegram message for a finished command."""
    if result["ok"]:
        head = f"✅ {name} finished successfully in {took(result['seconds'])}"
    elif result["exit_code"] is None:
        head = f"❌ {name} couldn't start"
    elif result["exit_code"] == 130:
        head = f"⏹ {name} was stopped after {took(result['seconds'])}"
    else:
        head = f"❌ {name} failed (exit code {result['exit_code']}) after {took(result['seconds'])}"
    lines = result.get("last_output") or []
    text = f"{head} ({where()})."
    # When it failed, the first error lines are often far above the last ones: show those too.
    first = [e for e in result.get("error_lines") or [] if e not in {x.strip() for x in lines}]
    if not result["ok"] and first:
        text += "\n\nFirst errors:\n" + "\n".join(first)
    if lines:
        text += "\n\nLast lines:\n" + "\n".join(lines)
    return text[:TELEGRAM_LIMIT]


def spoken(name: str, result: dict, lang: str = "en-IN") -> str:
    """What the phone call says: short, in the call's language, no log lines."""
    done, failed, min_words, sec_words = SPOKEN.get(lang, SPOKEN["en-IN"])
    if not result["ok"]:
        return failed.format(name=name)
    m, s = divmod(result["seconds"], 60)
    return done.format(name=name, took=(min_words if m else sec_words).format(m=m, s=s))


# ---- talking to Telegram and Twilio --------------------------------------------------------------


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


def _post(url: str, data: dict, headers: dict | None = None, timeout: int = 20, tries: int = 2) -> dict:
    """POST a form and return the JSON answer, or {"error": ..., "status": ...}. Retries a dropped
    connection once (Wi-Fi blips are common when you walk away from the laptop)."""
    body = urllib.parse.urlencode(data).encode()
    for attempt in range(tries):
        req = urllib.request.Request(url, data=body, headers=headers or {}, method="POST")
        try:
            with urllib.request.urlopen(req, timeout=timeout, context=tls_context()) as resp:
                return json.loads(resp.read().decode() or "{}")
        except urllib.error.HTTPError as exc:
            text = exc.read().decode(errors="replace")
            try:
                detail = json.loads(text)
            except ValueError:
                detail = {}
            return {"error": f"HTTP {exc.code}: {text[:300]}", "status": exc.code, "detail": detail}
        except (urllib.error.URLError, TimeoutError, OSError) as exc:
            if attempt + 1 == tries:
                return {"error": f"no connection ({getattr(exc, 'reason', exc)})", "status": 0}
            time.sleep(2)
    return {"error": "no connection", "status": 0}


def _hide(text: str, *secrets: str) -> str:
    for secret in secrets:
        if secret:
            text = text.replace(secret, "<hidden>")
    return text


def telegram_problem(out: dict) -> str:
    """A plain-English reason for a failed Telegram call."""
    status = out.get("status")
    said = str((out.get("detail") or {}).get("description", out.get("error", "")))
    if status in (401, 404):
        return "The bot token is wrong. Copy it again from @BotFather (/mybots -> your bot -> API Token)."
    if status == 400 and "chat not found" in said:
        return "The chat id is wrong. Run: " + command_for("setup")
    if status == 403:
        return "The bot can't message you: open the bot in Telegram and press Start (or unblock it)."
    if status == 409:
        return ("Another program is reading this bot's messages (Jarvis, or a webhook). Close it, or "
                "make a separate bot for notifications with @BotFather.")
    if status == 0:
        return f"Couldn't reach Telegram: {out.get('error')}. Check the internet connection."
    return out.get("error", "unknown error")


def telegram(method: str, data: dict, post=_post) -> dict:
    token = env("TELEGRAM_BOT_TOKEN")
    if not token:
        return {"error": "No Telegram bot yet.", "problem": "No Telegram bot yet. Run: " + command_for("setup")}
    out = post(f"https://api.telegram.org/bot{token}/{method}", data)
    if "error" in out:
        out["error"] = _hide(out["error"], token)
        out["problem"] = _hide(telegram_problem(out), token)
    return out


def send_telegram(text: str, post=_post) -> dict:
    if not env("TELEGRAM_CHAT_ID") or not env("TELEGRAM_BOT_TOKEN"):
        return {"error": "Telegram isn't set up.", "problem": "Telegram isn't set up yet. Run: " + command_for("setup")}
    return telegram("sendMessage", {"chat_id": env("TELEGRAM_CHAT_ID"), "text": text}, post=post)


def outbox() -> Path:
    return ENV_FILE.parent / "unsent.json"  # messages that couldn't go out, sent with the next one


def deliver(text: str, post=None) -> dict:
    """Send the message; if there's no internet, keep it and send it next time. Messages kept from
    before go first, marked as late."""
    kw = {"post": post} if post else {}
    box = outbox()
    try:
        waiting = json.loads(box.read_text(encoding="utf-8")) if box.is_file() else []
    except ValueError:
        waiting = []
    still = []
    for old in waiting:
        if still or "error" in send_telegram("📬 Sent late (there was no internet then):\n\n" + old["text"], **kw):
            still.append(old)
    sent = send_telegram(text, **kw) if not still else {"error": "no connection (older messages still waiting)",
                                                             "status": 0}
    if sent.get("status") == 0 and "error" in sent:
        still.append({"text": text, "at": time.strftime("%Y-%m-%d %H:%M")})
        sent = dict(sent, problem=problem(sent) + " The message is kept and will be sent with the next one.")
    if still:
        box.parent.mkdir(parents=True, exist_ok=True)
        box.write_text(json.dumps(still[-20:], ensure_ascii=False, indent=1), encoding="utf-8")
    elif box.is_file():
        box.unlink()
    return sent


def start_pings(name: str, every_minutes: int, post=_post, unit: float = 60) -> threading.Event:
    """A 'still running' message every N minutes until the returned event is set."""
    stop = threading.Event()

    def ping() -> None:
        n = 0
        while not stop.wait(every_minutes * unit):
            n += 1
            send_telegram(f"⏳ {name} is still running: {took(n * every_minutes * 60)} so far ({where()}).", post=post)

    if every_minutes > 0:
        threading.Thread(target=ping, daemon=True).start()
    return stop


def call_twiml(text: str, lang: str) -> str:
    lang = lang if lang in CALL_WORDS else "en-IN"
    intro, again, voice = CALL_WORDS[lang]
    say = "".join(f"<Say voice={quoteattr(voice)} language={quoteattr(lang)}>{escape(line)}</Say>"
                  '<Pause length="1"/>' for line in (intro, text, again, text))
    return f'<?xml version="1.0" encoding="UTF-8"?><Response>{say}<Hangup/></Response>'


TWILIO_CODES = {  # the Twilio errors people actually hit, in plain words
    20003: "The Twilio Account SID or Auth Token is wrong (Twilio console -> Account info).",
    21210: "TWILIO_FROM isn't one of your Twilio numbers.",
    21211: "NOTIFY_PHONE isn't a valid number. Use the +91... form.",
    21212: "TWILIO_FROM isn't a valid number. Use your Twilio number in the +1... form.",
    21215: "Calls to that country are blocked: Twilio console -> Voice -> Geo permissions -> allow it.",
    21219: "On a Twilio trial you can only call verified numbers: verify NOTIFY_PHONE in the Twilio console.",
}


def phone_call(text: str, post=_post) -> dict:
    sid, auth = env("TWILIO_ACCOUNT_SID"), env("TWILIO_AUTH_TOKEN")
    frm, to = env("TWILIO_FROM"), env("NOTIFY_PHONE")
    if not (sid and auth and frm and to):
        return {"error": "Twilio isn't set up.",
                "problem": "Calls need TWILIO_ACCOUNT_SID, TWILIO_AUTH_TOKEN, TWILIO_FROM and NOTIFY_PHONE in .env."}
    basic = base64.b64encode(f"{sid}:{auth}".encode()).decode()
    out = post(f"https://api.twilio.com/2010-04-01/Accounts/{sid}/Calls.json",
               {"To": to, "From": frm, "Twiml": call_twiml(text, language())},
               headers={"Authorization": f"Basic {basic}"})
    if "error" in out:
        out["error"] = _hide(out["error"], auth)
        code = (out.get("detail") or {}).get("code")
        out["problem"] = TWILIO_CODES.get(code) or (
            "The Twilio Account SID or Auth Token is wrong." if out.get("status") == 401 else out["error"])
    return out


def problem(out: dict) -> str:
    return out.get("problem") or out.get("error", "unknown error")


# ---- setup and test ------------------------------------------------------------------------------


def can_type() -> bool:
    """Is someone at a keyboard? On Windows an empty input also says it's a keyboard, and the hidden
    password prompt reads the keyboard directly (it would wait forever), so ask Windows itself."""
    if not sys.stdin or not sys.stdin.isatty():
        return False
    if os.name != "nt":
        return True
    try:
        import ctypes
        import msvcrt

        mode = ctypes.c_uint32()
        return bool(ctypes.windll.kernel32.GetConsoleMode(msvcrt.get_osfhandle(sys.stdin.fileno()), ctypes.byref(mode)))
    except (AttributeError, OSError, ValueError):
        return False


def ask(prompt: str, secret: bool = False) -> str:
    """What the user types, or "" when nobody can type (an agent ran it; on Windows an empty input
    still looks like a keyboard, so the end of input is caught too)."""
    if not can_type():
        return ""
    try:
        return (getpass.getpass(prompt) if secret else input(prompt)).strip()
    except (EOFError, KeyboardInterrupt):
        print()
        return ""


def bot_token(pasted: str) -> str:
    """The token inside whatever was pasted: extra words, quotes or stray keys around it are dropped."""
    found = re.search(r"\d{6,12}:[A-Za-z0-9_-]{30,}", pasted)
    return found.group(0) if found else ""


def setup(post=_post, wait_seconds: int = 120, sleep=time.sleep, say=print) -> int:
    """Connect Telegram in one go: save the token, wait for your 'hi', save the chat id, say hello."""
    if not env("TELEGRAM_BOT_TOKEN"):
        say("1. In Telegram open @BotFather, send /newbot, and copy the token it gives you.")
        pasted = ask("   Paste the bot token here (it stays hidden): ", secret=True)
        if not pasted:
            say(f"Put TELEGRAM_BOT_TOKEN=... in {ENV_FILE} and run setup again.")
            return 1
        token = bot_token(pasted)
        if not token:
            say("✗ That doesn't look like a bot token (it looks like 123456789:AAE...). Copy it again from "
                "@BotFather and run setup again.")
            return 1
        save_env("TELEGRAM_BOT_TOKEN", token)
    me = telegram("getMe", {}, post=post)
    if "error" in me:
        say("✗ " + problem(me))
        return 1
    bot = "@" + me.get("result", {}).get("username", "your_bot")
    say(f"✓ Bot {bot} found.")
    if env("TELEGRAM_CHAT_ID"):
        sent = send_telegram(HELLO, post=post)
        if "error" not in sent:
            say("✓ Already set up: a hello message was sent to your Telegram.")
            return 0
        say("✗ " + problem(sent) + " Connecting again.")
    say(f"2. Open {bot} in Telegram, press Start and send it 'hi'. Waiting up to {max(1, wait_seconds // 60)} min...")
    deadline = time.time() + wait_seconds
    while True:
        updates = telegram("getUpdates", {"timeout": 0}, post=post)
        if "error" in updates:
            say("✗ " + problem(updates))
            return 1
        chats = [u["message"]["chat"]["id"] for u in updates.get("result", []) if "message" in u]
        if chats:
            save_env("TELEGRAM_CHAT_ID", str(chats[-1]))
            send_telegram(HELLO, post=post)
            say(f"✓ Connected and saved in {ENV_FILE}. Check Telegram for the hello message.")
            return 0
        if time.time() >= deadline:
            say("✗ No message arrived. If Jarvis (or another program) uses this bot, close it or make a "
                "separate bot with @BotFather, then run setup again.")
            return 1
        sleep(3)


def test(call: bool, post=_post, say=print) -> int:
    sent = send_telegram(f"🔔 Test from notify-when-done ({where()}). If you see this, messages work.", post=post)
    say("Telegram: " + ("✓ sent" if "error" not in sent else "✗ " + problem(sent)))
    ok = "error" not in sent
    if call:
        rang = phone_call(spoken("The test", {"ok": True, "seconds": 5}, language()), post=post)
        say("Call: " + (f"✓ ringing {env('NOTIFY_PHONE')}" if "error" not in rang else "✗ " + problem(rang)))
        ok = ok and "error" not in rang
    return 0 if ok else 1


# ---- command line --------------------------------------------------------------------------------


def _safe_console() -> None:
    """Windows consoles can't always print ✓ or Telugu: replace what they can't show instead of crashing."""
    for stream in (sys.stdout, sys.stderr):
        try:
            stream.reconfigure(errors="replace")
        except (AttributeError, ValueError):
            pass


def main(argv: list[str] | None = None) -> int:
    _safe_console()
    load_env()
    parser = argparse.ArgumentParser(prog="notify.py", description="Tell me when the job is done.")
    sub = parser.add_subparsers(dest="action", required=True)
    run_p = sub.add_parser("run", help="run a command, then notify")
    run_p.add_argument("--name", default="", help="what to call it in the message, e.g. 'the build'")
    run_p.add_argument("--call", action="store_true", help="also phone the owner (Twilio)")
    run_p.add_argument("--min-seconds", type=int, default=0,
                       help="only notify about a success if it took at least this long; failures always notify")
    run_p.add_argument("--every-minutes", type=int, default=0,
                       help="also send a 'still running' message every N minutes (for jobs of hours)")
    run_p.add_argument("command", nargs=argparse.REMAINDER, help="the command, after --")
    send_p = sub.add_parser("send", help="send a message now")
    send_p.add_argument("text")
    send_p.add_argument("--call", action="store_true")
    sub.add_parser("setup", help="connect your Telegram (one time)")
    test_p = sub.add_parser("test", help="check that messages (and calls) work")
    test_p.add_argument("--call", action="store_true")
    args = parser.parse_args(argv)

    if args.action == "setup":
        return setup()
    if args.action == "test":
        return test(args.call)
    if args.action == "send":
        sent = deliver(args.text)
        print("Telegram:", "✓ sent" if "error" not in sent else "✗ " + problem(sent))
        if args.call:
            rang = phone_call(args.text)
            print("Call:", "✓ ringing" if "error" not in rang else "✗ " + problem(rang))
        return 0 if "error" not in sent else 1

    command = args.command[1:] if args.command[:1] == ["--"] else args.command
    if not command:
        parser.error("give the command after --, e.g. notify.py run -- npm test")
    name = args.name or " ".join(command)[:60]
    pings = start_pings(name, args.every_minutes)
    try:
        result = run_command(command)
    finally:
        pings.set()
    if result["seconds"] >= args.min_seconds or not result["ok"]:
        sent = deliver(report(name, result))
        if "error" in sent:
            print("notify: Telegram:", problem(sent), file=sys.stderr)
        if args.call:
            rang = phone_call(spoken(name, result, language()))
            if "error" in rang:
                print("notify: call:", problem(rang), file=sys.stderr)
    return result["exit_code"] if result["exit_code"] is not None else 1  # the command's own result


if __name__ == "__main__":
    sys.exit(main())
