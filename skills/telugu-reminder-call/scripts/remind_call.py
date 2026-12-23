#!/usr/bin/env python3
"""telugu-reminder-call: a phone call that reads a reminder out, in Telugu, Hindi or English.

    python remind_call.py setup                             # one time: saves your Twilio keys
    python remind_call.py call --to +919876543210 --text "మందులు వేసుకోండి" --language te-IN
    python remind_call.py call --to +919876543210 --text "Take your tablets" --at 18:00 --date tomorrow
    python remind_call.py call ... --in-minutes 30          # half an hour from now
    python remind_call.py call ... --dry-run                # show what would be said, call nobody
    python remind_call.py list                              # reminders still to come
    python remind_call.py cancel <id>                       # cancel one
    python remind_call.py test --to +91...                  # check Twilio with a short call now

The call says "Hello, this is a reminder [from Nithin]", the reminder, "once again", the reminder.
If nobody picks up it tries again (once by default, 5 minutes later), and if Telegram is set up the
owner gets a message when the call wasn't answered.

Timed reminders use Windows Task Scheduler (or `at` on macOS/Linux), so nothing has to keep running;
the computer only has to be on (or wake up) at that time. A reminder more than 30 minutes late (the
laptop was off) is not made: a call at the wrong time is worse than none, and the owner is told.

Settings, reminders and the log live in your settings folder (%APPDATA%\\telugu-reminder-call on
Windows, ~/.config/telugu-reminder-call elsewhere); a timed reminder also keeps a copy of this script
there, so it still runs if the original is moved or deleted. Settings (.env there, or next to this
script, or environment variables): TWILIO_ACCOUNT_SID, TWILIO_AUTH_TOKEN, TWILIO_FROM, and optionally
REMIND_FROM_NAME, REMIND_LANGUAGE, TELEGRAM_BOT_TOKEN, TELEGRAM_CHAT_ID.
Network: only api.twilio.com (calls) and api.telegram.org (missed-call messages), with your own keys.
Python 3.9+, standard library only (certifi is used if installed).
"""

from __future__ import annotations

import argparse
import base64
import datetime as dt
import getpass
import json
import os
import re
import secrets
import shutil
import ssl
import subprocess
import sys
import time
import urllib.error
import urllib.parse
import urllib.request
from pathlib import Path
from xml.sax.saxutils import escape, quoteattr


def settings_folder(name: str) -> Path:
    """A folder of your own that stays put, wherever this script is run from."""
    if os.name == "nt" and os.environ.get("APPDATA"):
        return Path(os.environ["APPDATA"]) / name
    return Path(os.environ.get("XDG_CONFIG_HOME") or Path.home() / ".config") / name


HOME = settings_folder("telugu-reminder-call")
ENV_FILE = HOME / ".env"
LOCAL_ENV = Path(__file__).resolve().with_name(".env")  # also read, for a copy kept next to the script
NOTIFY_ENV = settings_folder("notify-when-done") / ".env"  # Telegram, if notify-when-done is set up
JOBS = HOME / "reminders"  # one JSON file per reminder still to come
LOG = HOME / "reminders.log"  # what happened to timed reminders (they run with no window)
LATE_LIMIT = dt.timedelta(minutes=30)
ANSWER_WAIT = 180  # seconds to wait for a call to end before checking how it went
NOT_ANSWERED = {"no-answer", "busy", "failed", "canceled"}

VOICES = {"te-IN": "Google.te-IN-Chirp3-HD-Charon", "hi-IN": "Polly.Aditi", "en-IN": "Polly.Aditi"}
WORDS = {  # hello (without / with a name), once again
    "te-IN": ("నమస్కారం, ఇది ఒక రిమైండర్.", "నమస్కారం, ఇది {name} నుంచి ఒక రిమైండర్.", "మళ్ళీ చెప్తున్నాను."),
    "hi-IN": ("नमस्ते, यह एक रिमाइंडर है।", "नमस्ते, यह {name} की तरफ़ से एक रिमाइंडर है।", "फिर से बता रहा हूँ।"),
    "en-IN": ("Hello, this is a reminder.", "Hello, this is a reminder from {name}.", "Once again."),
}


# ---- settings ------------------------------------------------------------------------------------


def load_env(path: Path | None = None) -> None:
    for one in [path] if path else [ENV_FILE, LOCAL_ENV, NOTIFY_ENV]:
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


def env(name: str) -> str:
    return os.environ.get(name, "").strip()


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


SETUP_ASKS = (  # key, question, hidden
    ("TWILIO_ACCOUNT_SID", "Account SID from the Twilio console (starts with AC): ", False),
    ("TWILIO_AUTH_TOKEN", "Auth token from the same page (it stays hidden): ", True),
    ("TWILIO_FROM", "Your Twilio phone number, with country code (+1...): ", False),
)


def setup(say=print, asker=ask) -> int:
    """Ask for the three Twilio settings that are missing and save them in the settings folder."""
    for key, question, hidden in SETUP_ASKS:
        if env(key):
            say(f"✓ {key} is already set.")
            continue
        value = asker(question, hidden)
        if not value:
            say(f"Put {key}=... in {ENV_FILE} and run setup again.")
            return 1
        save_env(key, value)
    say(f"✓ Saved in {ENV_FILE}. Now test it: {command_for('test --to +91<your number>')}")
    if not (env("TELEGRAM_BOT_TOKEN") and env("TELEGRAM_CHAT_ID")):
        say("Optional: set up notify-when-done too, and you'll get a Telegram message when a call isn't answered.")
    return 0


def phone_number(text: str) -> str | None:
    """'+91 98765 43210' -> '+919876543210'. Needs the country code: calls abroad must be deliberate."""
    digits = re.sub(r"[\s\-().]", "", text or "")
    return digits if re.fullmatch(r"\+[1-9]\d{7,14}", digits) else None


def masked(number: str) -> str:
    return number[:3] + "•" * max(0, len(number) - 7) + number[-4:] if len(number) > 7 else number


# ---- when ----------------------------------------------------------------------------------------


def parse_time(text: str) -> dt.time | None:
    """'18:00', '6pm', '6:30 pm', '0630' -> a time."""
    t = (text or "").strip().lower().replace(".", ":")
    m = re.fullmatch(r"(\d{1,2})(?::?(\d{2}))?\s*(am|pm)?", t)
    if not m:
        return None
    hour, minute, half = int(m.group(1)), int(m.group(2) or 0), m.group(3)
    if half:
        if not 1 <= hour <= 12:
            return None
        hour = hour % 12 + (12 if half == "pm" else 0)
    if hour > 23 or minute > 59:
        return None
    return dt.time(hour, minute)


def parse_date(text: str, today: dt.date) -> dt.date | None:
    t = (text or "today").strip().lower()
    if t == "today":
        return today
    if t == "tomorrow":
        return today + dt.timedelta(days=1)
    try:
        return dt.date.fromisoformat(t)
    except ValueError:
        return None


def when(at: str, date: str, in_minutes: int | None, now: dt.datetime) -> dt.datetime | str:
    """The moment to call, or a sentence saying what's wrong."""
    if in_minutes is not None:
        if in_minutes < 1:
            return "--in-minutes must be 1 or more."
        return (now + dt.timedelta(minutes=in_minutes)).replace(second=0, microsecond=0)
    t, d = parse_time(at), parse_date(date, now.date())
    if t is None:
        return f"Couldn't read the time {at!r}. Use 18:00 or 6pm."
    if d is None:
        return f"Couldn't read the date {date!r}. Use today, tomorrow or 2026-12-24."
    moment = dt.datetime.combine(d, t)
    if moment <= now:
        return f"{moment:%d %b %H:%M} has already passed. Pick a later time, or --date tomorrow."
    return moment


# ---- the call ------------------------------------------------------------------------------------


def twiml(text: str, language: str, from_name: str = "") -> str:
    language = language if language in WORDS else "en-IN"
    hello, hello_from, again = WORDS[language]
    first = hello_from.format(name=from_name) if from_name else hello
    voice = VOICES[language]
    say = "".join(f"<Say voice={quoteattr(voice)} language={quoteattr(language)}>{escape(line)}</Say>"
                  '<Pause length="1"/>' for line in (first, text, again, text))
    return f'<?xml version="1.0" encoding="UTF-8"?><Response>{say}<Hangup/></Response>'


def tls_context() -> ssl.SSLContext:
    ctx = ssl.create_default_context()
    try:
        import certifi

        ctx.load_verify_locations(certifi.where())
    except (ImportError, OSError):
        pass
    return ctx


def http(url: str, data: dict | None = None, headers: dict | None = None, tries: int = 2) -> dict:
    """GET (data=None) or POST a form; the JSON answer, or {"error", "status", "detail"}."""
    body = urllib.parse.urlencode(data).encode() if data is not None else None
    for attempt in range(tries):
        req = urllib.request.Request(url, data=body, headers=headers or {}, method="POST" if body else "GET")
        try:
            with urllib.request.urlopen(req, timeout=20, context=tls_context()) as resp:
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


TWILIO_CODES = {
    20003: "The Twilio Account SID or Auth Token is wrong (Twilio console -> Account info).",
    21210: "TWILIO_FROM isn't one of your Twilio numbers.",
    21211: "That phone number isn't valid. Use the +91... form.",
    21215: "Calls to that country are blocked: Twilio console -> Voice -> Geo permissions -> allow it.",
    21219: "On a Twilio trial you can only call verified numbers: verify it in the Twilio console first.",
}


def twilio_ready() -> str | None:
    missing = [k for k in ("TWILIO_ACCOUNT_SID", "TWILIO_AUTH_TOKEN", "TWILIO_FROM") if not env(k)]
    return f"Twilio isn't set up yet ({', '.join(missing)}): run  {command_for('setup')}" if missing else None


def _auth() -> dict:
    basic = base64.b64encode(f"{env('TWILIO_ACCOUNT_SID')}:{env('TWILIO_AUTH_TOKEN')}".encode()).decode()
    return {"Authorization": f"Basic {basic}"}


def _explain(out: dict) -> dict:
    out["error"] = out["error"].replace(env("TWILIO_AUTH_TOKEN") or "\0", "<hidden>")
    code = (out.get("detail") or {}).get("code")
    out["problem"] = TWILIO_CODES.get(code) or (
        "The Twilio Account SID or Auth Token is wrong." if out.get("status") == 401
        else "Couldn't reach Twilio. Check the internet connection." if out.get("status") == 0 else out["error"])
    return out


def place_call(to: str, text: str, language: str, from_name: str = "", request=http) -> dict:
    url = f"https://api.twilio.com/2010-04-01/Accounts/{env('TWILIO_ACCOUNT_SID')}/Calls.json"
    out = request(url, {"To": to, "From": env("TWILIO_FROM"), "Twiml": twiml(text, language, from_name)},
                  headers=_auth())
    return _explain(out) if "error" in out else out


def call_status(sid: str, request=http) -> str:
    url = f"https://api.twilio.com/2010-04-01/Accounts/{env('TWILIO_ACCOUNT_SID')}/Calls/{sid}.json"
    out = request(url, None, headers=_auth())
    return out.get("status", "unknown")


def wait_for_end(sid: str, request=http, sleep=time.sleep, limit: int = ANSWER_WAIT) -> str:
    """queued/ringing/in-progress -> completed | no-answer | busy | failed | canceled."""
    status = "queued"
    for _ in range(max(1, limit // 10)):
        sleep(10)
        status = call_status(sid, request=request)
        if status in NOT_ANSWERED | {"completed"}:
            return status
    return status


def tell_owner(text: str, request=http) -> None:
    """A Telegram message to the owner, if Telegram is set up. Never fails the reminder."""
    token, chat = env("TELEGRAM_BOT_TOKEN"), env("TELEGRAM_CHAT_ID")
    if token and chat:
        request(f"https://api.telegram.org/bot{token}/sendMessage", {"chat_id": chat, "text": text})


def ring(job: dict, request=http, sleep=time.sleep, say=print) -> str:
    """Call, and if nobody picks up, try again `retries` times. Returns how it ended."""
    who = job.get("label") or masked(job["to"])
    for attempt in range(job.get("retries", 1) + 1):
        if attempt:
            say(f"No answer. Trying {who} again in {job.get('retry_minutes', 5)} minutes...")
            sleep(job.get("retry_minutes", 5) * 60)
        out = place_call(job["to"], job["text"], job["language"], job.get("from_name", ""), request=request)
        if "error" in out:
            say("✗ " + out["problem"])
            tell_owner(f"⚠️ The reminder call to {who} couldn't be made: {out['problem']}", request=request)
            return "error"
        say(f"☎ Calling {who}...")
        status = wait_for_end(out.get("sid", ""), request=request, sleep=sleep)
        if status == "completed":
            say(f"✓ {who} answered and heard the reminder.")
            return "answered"
        if status not in NOT_ANSWERED:
            say(f"? The call is still {status}; not checking further.")
            return status
    say(f"✗ {who} didn't answer.")
    tell_owner(f"📵 {who} didn't answer the reminder call: \"{job['text']}\"", request=request)
    return "not answered"


# ---- scheduling ----------------------------------------------------------------------------------


def on_windows() -> bool:
    return os.name == "nt"


def powershell(script: str) -> list[str]:
    """Run a PowerShell script passed as -EncodedCommand: no quoting problems with spaces, quotes or
    Telugu in paths."""
    encoded = base64.b64encode(script.encode("utf-16-le")).decode()
    return ["powershell", "-NoProfile", "-NonInteractive", "-EncodedCommand", encoded]


def task_name(job_id: str) -> str:
    return f"RemindCall-{job_id}"


def pythonw() -> str:
    """On Windows pythonw.exe runs the reminder without flashing a console window."""
    exe = Path(sys.executable)
    quiet = exe.with_name("pythonw.exe")
    return str(quiet if on_windows() and quiet.is_file() else exe)


def use_home(folder: Path) -> None:
    """Keep settings, reminders and the log in this folder from now on."""
    global HOME, ENV_FILE, JOBS, LOG
    HOME, ENV_FILE, JOBS, LOG = folder, folder / ".env", folder / "reminders", folder / "reminders.log"
    load_env(ENV_FILE)


def kept_script() -> Path:
    """A copy of this script in the settings folder. Skill stores run a skill's script from a temporary
    file and delete it, so a command the user is told to run must point at a copy that stays."""
    me = Path(__file__).resolve()
    keep = HOME / "remind_call.py"
    try:
        if me != keep.resolve():
            keep.parent.mkdir(parents=True, exist_ok=True)
            keep.write_bytes(me.read_bytes())
    except OSError:
        return me
    return keep


def command_for(words: str) -> str:
    """The exact command the user can type, e.g. python "C:\\...\\remind_call.py" setup."""
    python = "python" if shutil.which("python") else f'"{sys.executable}"'
    return f'{python} "{kept_script()}" {words}'


def schedule_command(job_id: str, moment: dt.datetime) -> list[str] | str:
    """The command that registers the reminder with the OS, or a sentence if there's no scheduler."""
    if on_windows():
        script = kept_script()
        ps = (
            f"$a = New-ScheduledTaskAction -Execute '{pythonw()}' "
            f"-Argument '\"{script}\" fire {job_id} --home \"{HOME}\"' "
            f"-WorkingDirectory '{HOME}'; "
            f"$t = New-ScheduledTaskTrigger -Once -At ([datetime]'{moment:%Y-%m-%dT%H:%M:%S}'); "
            "$s = New-ScheduledTaskSettingsSet -StartWhenAvailable -AllowStartIfOnBatteries "
            "-DontStopIfGoingOnBatteries -WakeToRun; "
            f"Register-ScheduledTask -TaskName '{task_name(job_id)}' -Action $a -Trigger $t -Settings $s "
            "-Description 'telugu-reminder-call' -Force | Out-Null"
        )
        return powershell(ps)
    if shutil.which("at"):
        return ["at", "-t", f"{moment:%Y%m%d%H%M}"]
    return ("Timed calls need Windows Task Scheduler or the `at` command (sudo apt install at). "
            "You can still call right away without --at.")


def unschedule_command(job_id: str) -> list[str] | None:
    if on_windows():
        return powershell(f"Unregister-ScheduledTask -TaskName '{task_name(job_id)}' -Confirm:$false")
    return None  # `at` jobs find no file at fire time and do nothing


def run(cmd: list[str], stdin: str | None = None) -> subprocess.CompletedProcess:
    return subprocess.run(cmd, input=stdin, capture_output=True, text=True, timeout=60)


def save_job(job: dict) -> None:
    JOBS.mkdir(parents=True, exist_ok=True)
    (JOBS / f"{job['id']}.json").write_text(json.dumps(job, ensure_ascii=False, indent=1), encoding="utf-8")


def load_job(job_id: str) -> dict | None:
    path = JOBS / f"{job_id}.json"
    return json.loads(path.read_text(encoding="utf-8")) if path.is_file() else None


def schedule(job: dict, moment: dt.datetime, runner=run) -> str | None:
    """Save the reminder and hand it to the OS scheduler. Returns a problem, or None."""
    cmd = schedule_command(job["id"], moment)
    if isinstance(cmd, str):
        return cmd
    save_job(job)
    if cmd[0] == "at":
        line = f'"{sys.executable}" "{kept_script()}" fire {job["id"]} --home "{HOME}"\n'
        done = runner(cmd, stdin=line)
    else:
        done = runner(cmd)
    if done.returncode != 0:
        (JOBS / f"{job['id']}.json").unlink(missing_ok=True)
        return "The scheduler refused it: " + (done.stderr or done.stdout).strip()[:200]
    return None


def fire(job_id: str, now: dt.datetime, request=http, sleep=time.sleep, say=print) -> str:
    """Run by the scheduler at the set time."""
    job = load_job(job_id)
    if job is None:
        return "cancelled"
    (JOBS / f"{job_id}.json").unlink(missing_ok=True)  # one go only, even if something below fails
    due = dt.datetime.fromisoformat(job["at"])
    if now - due > LATE_LIMIT:
        who = job.get("label") or masked(job["to"])
        tell_owner(f"⏰ The {due:%H:%M} reminder call to {who} was skipped: the computer was off or asleep "
                   f"until {now:%H:%M}. \"{job['text']}\"", request=request)
        say("Skipped: too late.")
        return "too late"
    return ring(job, request=request, sleep=sleep, say=say)


def log_line(text: str) -> None:
    LOG.parent.mkdir(parents=True, exist_ok=True)
    with LOG.open("a", encoding="utf-8") as f:
        f.write(f"{dt.datetime.now():%Y-%m-%d %H:%M}  {text}\n")


def upcoming() -> list[dict]:
    if not JOBS.is_dir():
        return []
    jobs = [json.loads(p.read_text(encoding="utf-8")) for p in JOBS.glob("*.json")]
    return sorted(jobs, key=lambda j: j["at"])


# ---- command line --------------------------------------------------------------------------------


def _safe_console() -> None:
    for stream in (sys.stdout, sys.stderr):
        try:
            stream.reconfigure(errors="replace")
        except (AttributeError, ValueError):
            pass


def main(argv: list[str] | None = None, now: dt.datetime | None = None, runner=run, request=http,
         sleep=time.sleep) -> int:
    _safe_console()
    load_env()
    now = now or dt.datetime.now()
    parser = argparse.ArgumentParser(prog="remind_call.py",
                                     description="A reminder phone call in Telugu, Hindi or English.")
    sub = parser.add_subparsers(dest="action", required=True)
    sub.add_parser("setup", help="one time: save your Twilio keys")
    c = sub.add_parser("call", help="call now, or at a set time")
    c.add_argument("--to", required=True, help="phone number with country code, e.g. +919876543210")
    c.add_argument("--text", required=True, help="the reminder, written in the call's language")
    c.add_argument("--language", default="", help="te-IN, hi-IN or en-IN (default REMIND_LANGUAGE or te-IN)")
    c.add_argument("--label", default="", help="who it is, for messages to you, e.g. 'Amma'")
    c.add_argument("--from-name", default=None, help="said at the start: 'a reminder from Nithin'")
    c.add_argument("--at", default="", help="time, e.g. 18:00 or 6pm")
    c.add_argument("--date", default="today", help="today, tomorrow or 2026-12-24")
    c.add_argument("--in-minutes", type=int, default=None)
    c.add_argument("--retries", type=int, default=1, help="extra tries if nobody answers (0-3)")
    c.add_argument("--retry-minutes", type=int, default=5)
    c.add_argument("--dry-run", action="store_true", help="show what would happen; call nobody")
    t = sub.add_parser("test", help="a short test call now")
    t.add_argument("--to", required=True)
    t.add_argument("--language", default="")
    sub.add_parser("list", help="reminders still to come")
    x = sub.add_parser("cancel", help="cancel a reminder")
    x.add_argument("id")
    f = sub.add_parser("fire", help=argparse.SUPPRESS)
    f.add_argument("id")
    f.add_argument("--home", default="", help=argparse.SUPPRESS)  # the settings folder it was set up in
    args = parser.parse_args(argv)

    if args.action == "setup":
        return setup()
    if args.action == "list":
        jobs = upcoming()
        if not jobs:
            print("No reminder calls waiting.")
        for j in jobs:
            at = dt.datetime.fromisoformat(j["at"])
            print(f"{j['id']}  {at:%a %d %b %H:%M}  {j.get('label') or masked(j['to'])}  \"{j['text']}\"")
        return 0
    if args.action == "cancel":
        if load_job(args.id) is None:
            print(f"No reminder {args.id!r}. See: {command_for('list')}")
            return 1
        cmd = unschedule_command(args.id)
        if cmd:
            runner(cmd)
        (JOBS / f"{args.id}.json").unlink(missing_ok=True)
        print(f"✓ Cancelled {args.id}.")
        return 0
    if args.action == "fire":
        if args.home:  # the folder it was scheduled from, whatever this process's settings say
            use_home(Path(args.home))

        def note(text: str) -> None:
            log_line(f"{args.id}: {text}")

        note(fire(args.id, now, request=request, sleep=sleep, say=note))
        return 0

    to = phone_number(args.to)
    if not to:
        print(f"✗ {args.to!r} isn't a phone number with a country code. Use +91 98765 43210.")
        return 1
    language = args.language or env("REMIND_LANGUAGE") or "te-IN"
    if language not in WORDS:
        print(f"✗ Language {language!r} isn't supported. Use te-IN, hi-IN or en-IN.")
        return 1
    problem = twilio_ready()

    if args.action == "test":
        if problem:
            print("✗ " + problem)
            return 1
        test_text = {"te-IN": "ఇది టెస్ట్ కాల్.", "hi-IN": "यह टेस्ट कॉल है।", "en-IN": "This is a test call."}[language]
        job = {"to": to, "text": test_text, "language": language, "retries": 0, "label": masked(to)}
        return 0 if ring(job, request=request, sleep=sleep) == "answered" else 1

    text = args.text.strip()
    if not text:
        print("✗ The reminder text is empty.")
        return 1
    job = {"id": secrets.token_hex(3), "to": to, "text": text[:500], "language": language,
           "label": args.label.strip(), "from_name": (args.from_name if args.from_name is not None
                                                     else env("REMIND_FROM_NAME")).strip(),
           "retries": max(0, min(3, args.retries)), "retry_minutes": max(1, args.retry_minutes)}
    timed = bool(args.at) or args.in_minutes is not None
    moment = when(args.at, args.date, args.in_minutes, now) if timed else now
    if isinstance(moment, str):
        print("✗ " + moment)
        return 1
    job["at"] = moment.isoformat(timespec="minutes")
    who = job["label"] or masked(to)
    plan = f"{'At ' + format(moment, '%a %d %b %H:%M') if timed else 'Now'}: call {who} ({to}) in {language}"

    if args.dry_run:
        print(plan + (f", from {job['from_name']}" if job["from_name"] else "") + ".")
        said = [WORDS[language][1 if job["from_name"] else 0].format(name=job["from_name"]), text, WORDS[language][2], text]  # noqa: E501
        print("It will say: " + " / ".join(said) + "  (a short pause at each /)")
        print(f"If nobody answers: {job['retries']} more tr{'y' if job['retries'] == 1 else 'ies'}, "
              f"{job['retry_minutes']} min apart." + ("" if not problem else f"\n(Not ready yet: {problem})"))
        return 0
    if problem:
        print("✗ " + problem)
        return 1
    if not timed:
        return 0 if ring(job, request=request, sleep=sleep) in ("answered",) else 1
    refused = schedule(job, moment, runner=runner)
    if refused:
        print("✗ " + refused)
        return 1
    print(f"✓ {plan}. Reminder id {job['id']} (cancel: {command_for('cancel ' + job['id'])}).")
    print("  The computer must be on or asleep (not shut down) at that time.")
    return 0


if __name__ == "__main__":
    sys.exit(main())
