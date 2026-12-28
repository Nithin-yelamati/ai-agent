#!/usr/bin/env python3
"""ai-phone-caller: an AI that phones someone for you in Telugu, Hindi or English, asks what you
need to know, listens to the answers and sends you the result.

    python caller.py setup                                    # one time: Twilio keys, your name
    python caller.py call --to +919876543210 --task "Ask if she took her evening tablets"
    python caller.py call --to +91... --task "Confirm tomorrow's 10am appointment" --language en-IN
    python caller.py call --to +91... --question "Did you reach home?" --question "Did you eat?"
    python caller.py call --to +91... --task "..." --ai       # a real back-and-forth (needs GEMINI_API_KEY)
    python caller.py call --to +91... --task "..." --dry-run  # practise in the terminal: you play the person
    python caller.py check                                    # is everything set up?

How a call goes: "Hello! This is an AI assistant calling on behalf of <you>." Then each question,
listening after each one (Twilio speech recognition in te-IN / hi-IN / en-IN). If nobody speaks it
asks once more. At the end it thanks them and hangs up, then prints the answers, saves them, and
sends them to your Telegram if notify-when-done or TELEGRAM_* is set up.

With --ai (and a free Gemini key) the AI talks naturally: it answers "who is this?", asks follow-up
questions and ends the call once it has what you asked for, in at most 8 turns.

Twilio has to reach this computer while the call runs: the script starts a free Cloudflare quick
tunnel (cloudflared) for the length of the call, or uses PUBLIC_URL if you have your own. Every
request is checked against Twilio's signature, so nobody else can drive the call.

Settings (.env in %APPDATA%\\ai-phone-caller or ~/.config/ai-phone-caller, next to this script, or
environment variables): TWILIO_ACCOUNT_SID, TWILIO_AUTH_TOKEN, TWILIO_FROM, CALLER_OWNER_NAME,
CALLER_LANGUAGE; optional GEMINI_API_KEY, GEMINI_MODEL, PUBLIC_URL, TELEGRAM_BOT_TOKEN, TELEGRAM_CHAT_ID.
Network: api.twilio.com, your tunnel, and with --ai generativelanguage.googleapis.com, plus
api.telegram.org for the result. Python 3.9+, standard library only (certifi is used if installed).
"""

from __future__ import annotations

import argparse
import base64
import datetime as dt
import getpass
import hashlib
import hmac
import json
import os
import re
import secrets
import shutil
import ssl
import subprocess
import sys
import threading
import time
import urllib.error
import urllib.parse
import urllib.request
from http.server import BaseHTTPRequestHandler, ThreadingHTTPServer
from pathlib import Path
from xml.sax.saxutils import escape, quoteattr


def settings_folder(name: str) -> Path:
    if os.name == "nt" and os.environ.get("APPDATA"):
        return Path(os.environ["APPDATA"]) / name
    return Path(os.environ.get("XDG_CONFIG_HOME") or Path.home() / ".config") / name


HOME = settings_folder("ai-phone-caller")
ENV_FILE = HOME / ".env"
LOCAL_ENV = Path(__file__).resolve().with_name(".env")
SHARED_ENVS = [settings_folder("telugu-reminder-call") / ".env", settings_folder("notify-when-done") / ".env"]
RESULTS = HOME / "calls"
MAX_NUMBERS = 5  # one person at a time, a few at most: this is not a robocaller
MAX_QUESTIONS = 6
MAX_AI_TURNS = 8
CALL_LIMIT = 6 * 60  # seconds; a stuck call never runs up a bill
FINISHED = {"completed", "busy", "no-answer", "failed", "canceled"}
DEFAULT_MODEL = "gemini-3.5-flash-lite"  # same as Jarvis; GEMINI_MODEL overrides

VOICES = {"te-IN": "Google.te-IN-Chirp3-HD-Charon", "hi-IN": "Google.hi-IN-Chirp3-HD-Charon",
          "en-IN": "Google.en-IN-Chirp3-HD-Charon"}
LANGUAGE_NAMES = {"te-IN": "Telugu", "hi-IN": "Hindi", "en-IN": "English"}
WORDS = {
    "en-IN": {
        "intro": "Hello! This is an AI assistant calling on behalf of {owner}.",
        "again": "Sorry, I couldn't hear you. {question}",
        "thanks": "Thank you! I'll let {owner} know. Bye!",
        "no_answer": "Okay, I'll let {owner} know you were busy. Bye!",
        "sorry": "Sorry, something went wrong on my side. {owner} will call you. Bye!",
    },
    "hi-IN": {
        "intro": "नमस्ते! मैं {owner} की ओर से AI असिस्टेंट बोल रहा हूँ।",
        "again": "माफ़ कीजिए, आवाज़ नहीं आई। {question}",
        "thanks": "धन्यवाद! मैं {owner} को बता दूँगा। नमस्ते।",
        "no_answer": "ठीक है, मैं {owner} को बता दूँगा कि आप व्यस्त थे। नमस्ते।",
        "sorry": "माफ़ कीजिए, कुछ गड़बड़ हो गई। {owner} आपको कॉल करेंगे। नमस्ते।",
    },
    "te-IN": {
        "intro": "నమస్కారం! నేను {owner} తరఫున మాట్లాడుతున్న AI అసిస్టెంట్‌ని.",
        "again": "క్షమించండి, మీ మాట వినిపించలేదు. {question}",
        "thanks": "ధన్యవాదాలు! నేను {owner} కి తెలియజేస్తాను. ఉంటాను.",
        "no_answer": "సరే, మీరు బిజీగా ఉన్నారని {owner} కి చెప్తాను. ఉంటాను.",
        "sorry": "క్షమించండి, ఏదో సమస్య వచ్చింది. {owner} మీకు కాల్ చేస్తారు. ఉంటాను.",
    },
}


# ---- settings ------------------------------------------------------------------------------------


def load_env(paths: list[Path] | None = None) -> None:
    for one in paths if paths is not None else [ENV_FILE, LOCAL_ENV, *SHARED_ENVS]:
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


def say(text: str) -> None:
    try:
        print(text, flush=True)
    except UnicodeEncodeError:  # an old Windows console that can't show Telugu
        print(text.encode("ascii", "replace").decode(), flush=True)


def ask(prompt: str, secret: bool = False) -> str:
    if not sys.stdin or not sys.stdin.isatty():
        return ""
    try:
        return (getpass.getpass(prompt) if secret else input(prompt)).strip()
    except (EOFError, KeyboardInterrupt):
        print()
        return ""


def command_for(args: str) -> str:
    return f'python "{Path(__file__).resolve()}" {args}'


def phone_number(text: str) -> str | None:
    """'+91 98765 43210' -> '+919876543210'. The country code is required."""
    digits = re.sub(r"[\s\-().]", "", text or "")
    return digits if re.fullmatch(r"\+[1-9]\d{7,14}", digits) else None


def masked(number: str) -> str:
    return number[:3] + "•" * max(0, len(number) - 7) + number[-4:] if len(number) > 7 else number


def owner() -> str:
    return env("CALLER_OWNER_NAME") or env("REMIND_FROM_NAME") or "my owner"


def language_or_default(code: str | None) -> str:
    code = (code or env("CALLER_LANGUAGE") or "te-IN").strip()
    aliases = {"te": "te-IN", "telugu": "te-IN", "hi": "hi-IN", "hindi": "hi-IN", "en": "en-IN", "english": "en-IN"}
    code = aliases.get(code.lower(), code)
    return code if code in WORDS else "en-IN"


# ---- the conversation ----------------------------------------------------------------------------


def _say_xml(text: str, language: str) -> str:
    return f"<Say voice={quoteattr(VOICES[language])} language={quoteattr(language)}>{escape(text)}</Say>"


def gather_xml(text: str, language: str, action: str, timeout_url: str) -> str:
    """Say `text`, then listen. If nobody speaks, Twilio goes to `timeout_url`."""
    return (f'<?xml version="1.0" encoding="UTF-8"?><Response>'
            f'<Gather input="speech" language={quoteattr(language)} speechTimeout="auto" '
            f'action={quoteattr(action)} method="POST">{_say_xml(text, language)}</Gather>'
            f'<Redirect method="POST">{escape(timeout_url)}</Redirect></Response>')


def hangup_xml(text: str, language: str) -> str:
    return f'<?xml version="1.0" encoding="UTF-8"?><Response>{_say_xml(text, language)}<Hangup/></Response>'


class Conversation:
    """What to say next. Fixed questions, or (with `llm`) a natural chat about the task."""

    def __init__(self, task: str, questions: list[str], language: str, owner_name: str,
                 llm=None, max_turns: int = MAX_AI_TURNS) -> None:
        self.task, self.language, self.owner = task.strip(), language, owner_name
        fixed = [q.strip() for q in questions if q.strip()][:MAX_QUESTIONS]
        self.questions = fixed or ([self.task] if self.task else [])
        self.llm, self.max_turns = llm, max_turns
        self.turns: list[dict] = []  # {"role": "assistant"|"person", "text": ...}
        self.answers: dict[str, str] = {}
        self.index = 0
        self.retried = False
        self.current = ""
        self.done = False

    def words(self, key: str, **extra) -> str:
        return WORDS[self.language][key].format(owner=self.owner, **extra)

    def _assistant(self, text: str) -> str:
        self.current = text
        self.turns.append({"role": "assistant", "text": text})
        return text

    def opening(self) -> str:
        """The first thing said: who is calling, then the first question."""
        first = self._next_ai("") if self.llm else (self.questions[0] if self.questions else "")
        if self.done:  # the AI couldn't start, or had nothing to ask: say why, then end
            return self._assistant(f"{self.words('intro')} {first or self.words('thanks')}")
        return self._assistant(f"{self.words('intro')} {first}".strip())

    def hear(self, speech: str) -> tuple[str, bool]:
        """They said something: (what to say next, hang up after saying it?)."""
        speech = " ".join((speech or "").split())
        self.turns.append({"role": "person", "text": speech})
        self.retried = False
        if self.llm:
            nxt = self._next_ai(speech)
            if self.done:
                return self._assistant(nxt or self.words("thanks")), True
            return self._assistant(nxt), False
        if self.index < len(self.questions):
            self.answers[self.questions[self.index]] = speech
        self.index += 1
        if self.index >= len(self.questions):
            self.done = True
            return self._assistant(self.words("thanks")), True
        return self._assistant(self.questions[self.index]), False

    def silence(self) -> tuple[str, bool]:
        """Nobody spoke: ask once more, then give up politely."""
        if self.retried:
            self.done = True
            self.turns.append({"role": "person", "text": "(no answer)"})
            return self._assistant(self.words("no_answer")), True
        self.retried = True
        question = self.current.replace(self.words("intro"), "").strip() or self.current
        return self._assistant(self.words("again", question=question)), False

    # -- AI mode --
    def _next_ai(self, speech: str) -> str:
        ai_turns = sum(1 for t in self.turns if t["role"] == "assistant")
        if ai_turns >= self.max_turns:
            self.done = True
            return self.words("thanks")
        transcript = "\n".join(f"{'You' if t['role'] == 'assistant' else 'Them'}: {t['text']}" for t in self.turns)
        prompt = AI_PROMPT.format(owner=self.owner, task=self.task or "; ".join(self.questions),
                                  language=LANGUAGE_NAMES[self.language],
                                  transcript=transcript or "(the call just connected)",
                                  intro=self.words("intro"))
        reply = self.llm(prompt)
        data = parse_json_reply(reply)
        if data is None:
            self.done = True
            return self.words("sorry")
        self.done = bool(data.get("done"))
        if data.get("answers") and isinstance(data["answers"], dict):
            self.answers.update({str(k): str(v) for k, v in data["answers"].items()})
        return str(data.get("say") or "").strip()

    def result(self) -> dict:
        return {"answers": self.answers, "turns": self.turns, "finished": self.done}


AI_PROMPT = """You are an AI assistant on a phone call, calling on behalf of {owner}.
Why you are calling: "{task}"
Speak {language} only (short, simple, friendly phone sentences; the other person may mix in English).
The call already started with: "{intro}" (don't repeat it).

Rules:
- One or two short sentences per turn. Ask one thing at a time.
- If they ask who you are or why, answer briefly (you are {owner}'s AI assistant; the reason is above),
  then return to the question.
- Don't agree to anything for {owner} (money, meetings, promises): say you will tell {owner}.
- Don't ask for passwords, OTPs, bank or card details, ever.
- When you have what {owner} needs, or they don't want to talk, thank them in one sentence and end.

Conversation so far:
{transcript}

Reply with JSON only:
{{"say": "<your next sentence(s) in {language}>", "done": <true if this is your goodbye>,
  "answers": {{"<what {owner} wanted to know>": "<what they said, in English>"}}}}"""


def parse_json_reply(text: str) -> dict | None:
    if not text:
        return None
    m = re.search(r"\{.*\}", text, re.S)
    if not m:
        return None
    try:
        data = json.loads(m.group(0))
    except ValueError:
        return None
    return data if isinstance(data, dict) and (data.get("say") or data.get("done")) else None


# ---- network -------------------------------------------------------------------------------------


def tls_context() -> ssl.SSLContext:
    ctx = ssl.create_default_context()
    try:
        import certifi

        ctx.load_verify_locations(certifi.where())
    except (ImportError, OSError):
        pass
    return ctx


def http(url: str, data: dict | None = None, headers: dict | None = None, json_body: dict | None = None) -> dict:
    """GET, POST a form, or POST JSON; the JSON answer, or {"error", "status", "detail"}."""
    headers = dict(headers or {})
    body = None
    if json_body is not None:
        body = json.dumps(json_body).encode()
        headers["Content-Type"] = "application/json"
    elif data is not None:
        body = urllib.parse.urlencode(data).encode()
    req = urllib.request.Request(url, data=body, headers=headers, method="POST" if body else "GET")
    try:
        with urllib.request.urlopen(req, timeout=30, context=tls_context()) as resp:
            return json.loads(resp.read().decode() or "{}")
    except urllib.error.HTTPError as exc:
        text = exc.read().decode(errors="replace")
        try:
            detail = json.loads(text)
        except ValueError:
            detail = {}
        return {"error": f"HTTP {exc.code}: {text[:300]}", "status": exc.code, "detail": detail}
    except (urllib.error.URLError, TimeoutError, OSError) as exc:
        return {"error": f"no connection ({getattr(exc, 'reason', exc)})", "status": 0}


def gemini(prompt: str, request=http) -> str:
    """One Gemini answer as text, or "" on any problem (the call then ends politely)."""
    model = env("GEMINI_MODEL") or DEFAULT_MODEL
    url = f"https://generativelanguage.googleapis.com/v1beta/models/{urllib.parse.quote(model)}:generateContent"
    # The key goes in a header, not the URL: URLs end up in logs and error messages.
    out = request(url, headers={"x-goog-api-key": env("GEMINI_API_KEY")},
                  json_body={"contents": [{"role": "user", "parts": [{"text": prompt}]}],
                             "generationConfig": {"temperature": 0.4, "responseMimeType": "application/json"}})
    try:
        return out["candidates"][0]["content"]["parts"][0]["text"]
    except (KeyError, IndexError, TypeError):
        return ""


TWILIO_CODES = {
    20003: "The Twilio Account SID or Auth Token is wrong (Twilio console -> Account info).",
    21210: "TWILIO_FROM isn't one of your Twilio numbers.",
    21211: "That phone number isn't valid. Use the +91... form.",
    21215: "Calls to that country are blocked: Twilio console -> Voice -> Geo permissions -> allow it.",
    21219: "On a Twilio trial you can only call verified numbers: verify it in the Twilio console first.",
}


def twilio_auth() -> dict:
    basic = base64.b64encode(f"{env('TWILIO_ACCOUNT_SID')}:{env('TWILIO_AUTH_TOKEN')}".encode()).decode()
    return {"Authorization": f"Basic {basic}"}


def twilio_problem(out: dict) -> str:
    code = (out.get("detail") or {}).get("code")
    if code in TWILIO_CODES:
        return TWILIO_CODES[code]
    if out.get("status") == 401:
        return "The Twilio Account SID or Auth Token is wrong."
    if out.get("status") == 0:
        return "Couldn't reach Twilio. Check the internet connection."
    return out.get("error", "").replace(env("TWILIO_AUTH_TOKEN") or "\0", "<hidden>")


def start_call(to: str, start_url: str, status_url: str, request=http) -> dict:
    url = f"https://api.twilio.com/2010-04-01/Accounts/{env('TWILIO_ACCOUNT_SID')}/Calls.json"
    out = request(url, data={"To": to, "From": env("TWILIO_FROM"), "Url": start_url, "Method": "POST",
                             "StatusCallback": status_url, "StatusCallbackMethod": "POST",
                             "StatusCallbackEvent": "completed", "TimeLimit": str(CALL_LIMIT)},
                  headers=twilio_auth())
    if "error" in out:
        return {"error": twilio_problem(out)}
    return {"sid": out.get("sid", ""), "status": out.get("status", "queued")}


def call_status(sid: str, request=http) -> str:
    out = request(f"https://api.twilio.com/2010-04-01/Accounts/{env('TWILIO_ACCOUNT_SID')}/Calls/{sid}.json",
                  headers=twilio_auth())
    return out.get("status", "") if "error" not in out else ""


def hang_up(sid: str, request=http) -> None:
    request(f"https://api.twilio.com/2010-04-01/Accounts/{env('TWILIO_ACCOUNT_SID')}/Calls/{sid}.json",
            data={"Status": "completed"}, headers=twilio_auth())


def twilio_signature(token: str, url: str, params: dict) -> str:
    """Twilio's X-Twilio-Signature: HMAC-SHA1 over the URL plus the sorted POST fields."""
    payload = url + "".join(f"{k}{params[k]}" for k in sorted(params))
    return base64.b64encode(hmac.new(token.encode(), payload.encode(), hashlib.sha1).digest()).decode()


def send_telegram(text: str, request=http) -> bool:
    token, chat = env("TELEGRAM_BOT_TOKEN"), env("TELEGRAM_CHAT_ID")
    if not (token and chat):
        return False
    out = request(f"https://api.telegram.org/bot{token}/sendMessage", data={"chat_id": chat, "text": text[:4000]})
    return bool(out.get("ok"))


# ---- tunnel --------------------------------------------------------------------------------------


TUNNEL_URL = re.compile(r"https://[a-z0-9-]+\.trycloudflare\.com")


def find_cloudflared() -> str | None:
    found = shutil.which("cloudflared")
    if found:
        return found
    for guess in (r"C:\Program Files\cloudflared\cloudflared.exe",
                  r"C:\Program Files (x86)\cloudflared\cloudflared.exe",
                  str(Path.home() / "AppData/Local/Microsoft/WinGet/Links/cloudflared.exe")):
        if os.path.isfile(guess):
            return guess
    return None


INSTALL_CLOUDFLARED = ("Twilio needs to reach this computer during the call. Install cloudflared (free): "
                       "Windows: winget install Cloudflare.cloudflared | macOS: brew install cloudflared | "
                       "Linux: see developers.cloudflare.com/cloudflare-one/connections/connect-networks/downloads "
                       "- or set PUBLIC_URL to your own https address for this computer.")


def start_tunnel(port: int, wait: float = 30.0) -> tuple[subprocess.Popen | None, str]:
    """(process, https URL) of a Cloudflare quick tunnel to this port; (None, problem) if it can't."""
    exe = find_cloudflared()
    if not exe:
        return None, INSTALL_CLOUDFLARED
    proc = subprocess.Popen([exe, "tunnel", "--url", f"http://127.0.0.1:{port}", "--no-autoupdate"],
                            stdout=subprocess.PIPE, stderr=subprocess.STDOUT, text=True, encoding="utf-8",
                            errors="replace")
    found: list[str] = []

    def read() -> None:
        assert proc.stdout is not None
        for line in proc.stdout:
            m = TUNNEL_URL.search(line)
            if m and not found:
                found.append(m.group(0))

    threading.Thread(target=read, daemon=True).start()
    end = time.monotonic() + wait
    while time.monotonic() < end and not found and proc.poll() is None:
        time.sleep(0.2)
    if not found:
        proc.terminate()
        return None, "cloudflared started but gave no address in time. Check the internet connection and try again."
    time.sleep(3)  # a new quick tunnel takes a moment before it answers
    return proc, found[0]


# ---- the call server -----------------------------------------------------------------------------


class CallServer:
    """A tiny web server Twilio talks to while one call runs. Every request must carry the secret key
    in its URL and a valid Twilio signature."""

    def __init__(self, convo: Conversation, auth_token: str, check_signature: bool = True) -> None:
        self.convo, self.auth_token, self.check_signature = convo, auth_token, check_signature
        self.key = secrets.token_urlsafe(16)
        self.base = ""
        self.status = ""
        self.finished = threading.Event()
        self.lock = threading.Lock()
        self.httpd: ThreadingHTTPServer | None = None

    def url(self, step: str) -> str:
        return f"{self.base}/{step}?k={self.key}"

    def respond(self, path: str, params: dict, signature: str) -> tuple[int, str]:
        """(HTTP status, body) for one request from Twilio."""
        parsed = urllib.parse.urlparse(path)
        query = urllib.parse.parse_qs(parsed.query)
        if not hmac.compare_digest((query.get("k") or [""])[0], self.key):
            return 404, "not found"
        if self.check_signature:
            expected = twilio_signature(self.auth_token, self.base + path, params)
            if not hmac.compare_digest(expected, signature or ""):
                return 403, "bad signature"
        step = parsed.path.strip("/")
        c = self.convo
        with self.lock:
            if step == "status":
                self.status = params.get("CallStatus", "")
                if self.status in FINISHED:
                    self.finished.set()
                return 200, ""
            if step == "start":
                return 200, self._next(c.opening(), c.done)
            if step == "answer":
                speech = params.get("SpeechResult", "")
                text, end = c.hear(speech) if speech.strip() else c.silence()
                return 200, self._next(text, end)
            if step == "silence":
                return 200, self._next(*c.silence())
        return 404, "not found"

    def _next(self, text: str, end: bool) -> str:
        lang = self.convo.language
        return hangup_xml(text, lang) if end else gather_xml(text, lang, self.url("answer"), self.url("silence"))

    def serve(self, port: int = 0) -> int:
        server = self

        class Handler(BaseHTTPRequestHandler):
            def do_POST(self) -> None:  # noqa: N802 (http.server's name)
                length = min(int(self.headers.get("Content-Length") or 0), 100_000)
                fields = urllib.parse.parse_qs(self.rfile.read(length).decode(errors="replace"), keep_blank_values=True)
                params = {k: v[0] for k, v in fields.items()}
                code, body = server.respond(self.path, params, self.headers.get("X-Twilio-Signature", ""))
                data = body.encode()
                self.send_response(code)
                kind = "text/xml; charset=utf-8" if body.startswith("<?xml") else "text/plain"
                self.send_header("Content-Type", kind)
                self.send_header("Content-Length", str(len(data)))
                self.end_headers()
                self.wfile.write(data)

            def log_message(self, *args) -> None:  # keep the terminal quiet
                pass

        self.httpd = ThreadingHTTPServer(("127.0.0.1", port), Handler)
        threading.Thread(target=self.httpd.serve_forever, daemon=True).start()
        return self.httpd.server_address[1]

    def stop(self) -> None:
        if self.httpd:
            self.httpd.shutdown()
            self.httpd.server_close()


# ---- results -------------------------------------------------------------------------------------


def summary_text(to: str, status: str, convo: Conversation, task: str) -> str:
    lines = [f"📞 Call to {masked(to)}: {status or 'unknown'}"]
    if task:
        lines.append(f"Task: {task}")
    if convo.answers:
        lines += [f"• {q}: {a}" for q, a in convo.answers.items()]
    elif any(t["role"] == "person" for t in convo.turns):
        lines += [f"{'AI' if t['role'] == 'assistant' else 'They'}: {t['text']}" for t in convo.turns]
    else:
        lines.append("They didn't say anything." if status == "completed" else "Nobody talked.")
    return "\n".join(lines)


def save_result(to: str, status: str, convo: Conversation, task: str) -> Path:
    RESULTS.mkdir(parents=True, exist_ok=True)
    path = RESULTS / f"{dt.datetime.now():%Y%m%d-%H%M%S}-{to[-4:]}.json"
    path.write_text(json.dumps({"to": masked(to), "status": status, "task": task, "language": convo.language,
                                **convo.result()}, ensure_ascii=False, indent=2), encoding="utf-8")
    return path


# ---- commands ------------------------------------------------------------------------------------


def ready() -> list[str]:
    """What's missing before a real call can be made."""
    problems = [f"{k} isn't set" for k in ("TWILIO_ACCOUNT_SID", "TWILIO_AUTH_TOKEN", "TWILIO_FROM") if not env(k)]
    if not env("PUBLIC_URL") and not find_cloudflared():
        problems.append(INSTALL_CLOUDFLARED)
    return problems


def cmd_setup(args) -> int:
    say("AI phone caller setup. Your keys stay on this computer, in " + str(ENV_FILE))
    for key, prompt, secret in (("TWILIO_ACCOUNT_SID", "Twilio Account SID (starts with AC): ", False),
                                ("TWILIO_AUTH_TOKEN", "Twilio Auth Token (hidden): ", True),
                                ("TWILIO_FROM", "Your Twilio phone number (+1...): ", False),
                                ("CALLER_OWNER_NAME", "Your name, as the AI should say it: ", False),
                                ("CALLER_LANGUAGE", "Default language te-IN / hi-IN / en-IN [te-IN]: ", False)):
        if env(key) and not args.again:
            continue
        value = ask(prompt, secret)
        if key == "CALLER_LANGUAGE":
            value = language_or_default(value or "te-IN")
        if not value:
            say(f"Set {key} in {ENV_FILE}, or run setup in a terminal where you can type.")
            return 1
        save_env(key, value)
    if not env("GEMINI_API_KEY"):
        say("Optional, for --ai calls: a free Gemini key from aistudio.google.com, saved as GEMINI_API_KEY.")
        value = ask("Gemini API key (hidden, Enter to skip): ", True)
        if value:
            save_env("GEMINI_API_KEY", value)
    return cmd_check(args)


def cmd_check(args) -> int:
    problems = ready()
    for p in problems:
        say(f"✗ {p}")
    has_ai = bool(env("GEMINI_API_KEY"))
    say(f"{'✓' if has_ai else '-'} --ai calls {'ready' if has_ai else 'need GEMINI_API_KEY'}")
    say(f"{'✓' if env('TELEGRAM_BOT_TOKEN') and env('TELEGRAM_CHAT_ID') else '-'} results on Telegram")
    if not problems:
        example = command_for('call --to +91<your number> --question "Are you free now?"')
        say(f"✓ Ready. Try:  {example}")
    return 1 if problems else 0


def build_conversation(args, llm=None) -> Conversation | str:
    if not args.task and not args.question:
        return "Say what the call is for: --task \"Ask if she took her tablets\" or --question ... (up to 6)."
    if len(args.question or []) > MAX_QUESTIONS:
        return f"At most {MAX_QUESTIONS} questions per call: long calls lose people."
    if args.ai and llm is None:
        if not env("GEMINI_API_KEY"):
            return ("--ai needs a free Gemini key: GEMINI_API_KEY (aistudio.google.com). "
                    "Or drop --ai to ask fixed questions.")
        llm = gemini
    return Conversation(args.task or "", args.question or [], language_or_default(args.language), owner(),
                        llm=llm if args.ai else None)


def cmd_call(args, request=http, llm=None) -> int:
    numbers = [phone_number(n) for n in args.to]
    if not numbers or None in numbers:
        say("Give numbers with the country code, like --to +919876543210.")
        return 2
    if len(numbers) > MAX_NUMBERS:
        say(f"At most {MAX_NUMBERS} numbers per run. This is for calling people you know, not for campaigns.")
        return 2
    if args.dry_run:
        return dry_run(args, llm)
    problems = ready()
    if problems:
        for p in problems:
            say(f"✗ {p}")
        say(f"Run:  {command_for('setup')}")
        return 1
    worst = 0
    for to in numbers:
        convo = build_conversation(args, llm)
        if isinstance(convo, str):
            say(convo)
            return 2
        worst = max(worst, one_call(to, convo, args.task or "; ".join(args.question), request))
    return worst


def one_call(to: str, convo: Conversation, task: str, request=http) -> int:
    server = CallServer(convo, env("TWILIO_AUTH_TOKEN"))
    port = server.serve()
    tunnel = None
    try:
        if env("PUBLIC_URL"):
            server.base = env("PUBLIC_URL").rstrip("/")
        else:
            tunnel, base = start_tunnel(port)
            if tunnel is None:
                say(f"✗ {base}")
                return 1
            server.base = base
        started = start_call(to, server.url("start"), server.url("status"), request)
        if "error" in started:
            say(f"✗ {started['error']}")
            return 1
        say(f"Calling {masked(to)} in {LANGUAGE_NAMES[convo.language]}... (Ctrl+C hangs up)")
        end = time.monotonic() + CALL_LIMIT + 60
        try:
            while not server.finished.wait(10):
                status = call_status(started["sid"], request)
                if status in FINISHED:
                    server.status = status
                    break
                if time.monotonic() > end:
                    hang_up(started["sid"], request)
                    server.status = server.status or "canceled"
                    break
        except KeyboardInterrupt:
            hang_up(started["sid"], request)
            server.status = "canceled"
        status = server.status or "unknown"
        text = summary_text(to, status, convo, task)
        say(text)
        path = save_result(to, status, convo, task)
        say(f"Saved: {path}")
        if send_telegram(text, request):
            say("Sent to your Telegram.")
        return 0 if status == "completed" else 3
    finally:
        server.stop()
        if tunnel is not None:
            tunnel.terminate()


def dry_run(args, llm=None) -> int:
    """Practise the call in the terminal: the AI's lines are printed, you type what the person says
    (Enter = silence). Nothing is dialled and nothing is sent."""
    convo = build_conversation(args, llm)
    if isinstance(convo, str):
        say(convo)
        return 2
    say(f"[dry run, {LANGUAGE_NAMES[convo.language]}; type the person's answers, Enter = silence, q = hang up]")
    say(f"AI: {convo.opening()}")
    end = convo.done
    while not end:
        if sys.stdin and sys.stdin.isatty():
            heard = ask("Them: ")
        else:  # answers piped in (tests, or an agent practising)
            line = sys.stdin.readline() if sys.stdin else ""
            if not line:
                break
            heard = line.strip()
            say(f"Them: {heard or '(silence)'}")
        if heard.lower() == "q":
            break
        text, end = convo.hear(heard) if heard else convo.silence()
        say(f"AI: {text}")
    say("")
    task = args.task or "; ".join(args.question)
    say(summary_text(args.to[0] if args.to else "+910000000000", "dry run", convo, task))
    return 0


def main(argv: list[str] | None = None) -> int:
    load_env()
    p = argparse.ArgumentParser(description="An AI that phones someone for you and reports what they said.")
    sub = p.add_subparsers(dest="command", required=True)
    s = sub.add_parser("setup", help="save your Twilio keys and name")
    s.add_argument("--again", action="store_true", help="ask for every setting again")
    sub.add_parser("check", help="is everything set up?")
    c = sub.add_parser("call", help="call someone")
    c.add_argument("--to", action="append", required=True, help="number with country code (up to 5)")
    c.add_argument("--task", default="", help="what you want to know, in your words")
    c.add_argument("--question", action="append", default=[], help="a question to ask (repeat, up to 6)")
    c.add_argument("--language", help="te-IN, hi-IN or en-IN (default: CALLER_LANGUAGE or te-IN)")
    c.add_argument("--ai", action="store_true", help="talk naturally with Gemini instead of fixed questions")
    c.add_argument("--dry-run", action="store_true", help="practise in the terminal, call nobody")
    args = p.parse_args(argv)
    if args.command == "setup":
        return cmd_setup(args)
    if args.command == "check":
        return cmd_check(args)
    return cmd_call(args)


if __name__ == "__main__":
    sys.exit(main())
