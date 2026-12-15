"""Google Calendar + Gmail (Jai Surya).

One-time setup (see docs/TOOLS.md): put an OAuth "Desktop app" client file at GOOGLE_CLIENT_SECRETS
(default <data dir>/google_client_secret.json), then run

    python -m app.tools.google          # opens the browser to sign in; saves the login locally

The login token stays on this laptop (<data dir>/google_token.json); never commit or share it.
Needs: pip install -r requirements-desktop.txt (google-api-python-client, google-auth-oauthlib).
"""

from __future__ import annotations

import asyncio
import base64
import json
import os
import re
import threading
from datetime import datetime, timedelta
from email.message import EmailMessage
from email.utils import parseaddr
from html import unescape
from pathlib import Path

from app.agents.base import Tool, params
from app.tools import _pick as _pick_from
from app.tools import _when
from app.tools._shell import data_dir

SCOPES = [
    "https://www.googleapis.com/auth/calendar.events",
    "https://www.googleapis.com/auth/gmail.readonly",
    "https://www.googleapis.com/auth/gmail.send",
]
NOT_CONNECTED = {"error": "Google isn't connected yet. It needs a one-time Google sign-in on the laptop: "
                          "follow 'Google setup' in docs/TOOLS.md, then run: python -m app.tools.google. "
                          "Tell the owner this; don't search the web for it. Opening the Gmail website "
                          "(open_website 'Gmail') works without it."}
MAX_BODY = 1500

_services: dict[str, object] = {}  # built once per run; tests put fakes here
# googleapiclient's HTTP connection (httplib2) isn't thread-safe: two requests at once on it corrupt
# the TLS stream ("SSL: ENCRYPTED_LENGTH_TOO_LONG"). So requests run in a thread, one at a time.
_http_lock = threading.Lock()
# What the owner last heard about, so "open the second one" / "open that mail" work in the next turn
# (the coordinator's history keeps only the spoken text, not ids).
_recent: dict = {"listed": [], "last": None, "about": {}}  # listed: [(id, thread_id)], last: (id, thread_id)


def token_path() -> Path:
    return data_dir() / "google_token.json"


def client_secrets_path() -> Path:
    return Path(os.environ.get("GOOGLE_CLIENT_SECRETS") or data_dir() / "google_client_secret.json")


def _read_token() -> dict:
    from app.tools import sealed

    return json.loads(sealed.unseal(token_path().read_text(encoding="utf-8")))


def _save_token(text: str) -> None:
    from app.tools import sealed

    token_path().write_text(sealed.seal(text), encoding="utf-8")  # only this Windows account can read it


def is_connected() -> bool:
    return bool(_services) or token_path().exists()


def _credentials():
    from google.auth.transport.requests import Request
    from google.oauth2.credentials import Credentials

    creds = Credentials.from_authorized_user_info(_read_token(), SCOPES)
    if not creds.valid and creds.expired and creds.refresh_token:
        creds.refresh(Request())
        _save_token(creds.to_json())
    return creds


def service(api: str):
    """'calendar' or 'gmail' client, or None when Google isn't connected."""
    if api not in _services:
        if not token_path().exists():
            return None
        try:
            creds = _credentials()
        except Exception as exc:  # RefreshError: the login expired or was revoked (test apps: after 7 days)
            if type(exc).__name__ != "RefreshError":
                raise
            # A dead login: move it aside, so the owner is told to sign in again (NOT_CONNECTED).
            token_path().replace(token_path().with_name("google_token.expired.json"))
            return None
        from googleapiclient.discovery import build  # only once the login is known to work

        version = "v3" if api == "calendar" else "v1"
        _services[api] = build(api, version, credentials=creds, cache_discovery=False)
    return _services[api]


def login() -> None:
    from google_auth_oauthlib.flow import InstalledAppFlow

    secrets = client_secrets_path()
    if not secrets.exists():
        raise SystemExit(f"Put your OAuth client file at {secrets} first (see docs/TOOLS.md).")
    creds = InstalledAppFlow.from_client_secrets_file(str(secrets), SCOPES).run_local_server(port=0)
    _save_token(creds.to_json())
    print(f"Google connected. Login saved to {token_path()}")


def _execute(request):
    with _http_lock:
        return request.execute()


def _run(request):
    return asyncio.to_thread(_execute, request)


def _local(dt: datetime) -> str:
    return dt.astimezone().isoformat()  # naive local time -> RFC 3339 with offset


# ---- Calendar -------------------------------------------------------------------

# Events read out last ([(id, title)], in that order) and the one just added, for "cancel the second one"
# / "cancel it".
_events: dict = {"listed": [], "last": None}
EVENT_FILLER = {"the", "my", "a", "an", "one", "meeting", "event", "appointment"}


def _event_summary(e: dict) -> dict:
    start = e.get("start", {})
    if "dateTime" in start:
        when = datetime.fromisoformat(start["dateTime"]).strftime("%H:%M")
    else:
        when = "all day"
    return {"time": when, "title": e.get("summary", "(no title)"), "where": e.get("location", "")}


async def list_events(day: str = "today") -> dict:
    cal = service("calendar")
    if cal is None:
        return NOT_CONNECTED
    try:
        chosen = _when.parse_day(day or "today", datetime.now().date())
    except _when.WhenError as exc:
        return {"error": str(exc)}
    start = datetime.combine(chosen, datetime.min.time())
    result = await _run(cal.events().list(
        calendarId="primary", timeMin=_local(start), timeMax=_local(start + timedelta(days=1)),
        singleEvents=True, orderBy="startTime", maxResults=15))
    items = result.get("items", [])
    _events["listed"] = [(e.get("id", ""), e.get("summary", "(no title)")) for e in items]
    events = [{"number": n, **_event_summary(e)} for n, e in enumerate(items, 1)]
    return {"day": f"{chosen:%A %d %B}", "events": events}


async def create_event(title: str, time: str, day: str = "", duration_minutes: int = 60,
                       location: str = "") -> dict:
    cal = service("calendar")
    if cal is None:
        return NOT_CONNECTED
    try:
        start = _when.resolve(time, day, now=datetime.now())
    except _when.WhenError as exc:
        return {"error": str(exc)}
    end = start + timedelta(minutes=max(5, int(duration_minutes)))
    body = {"summary": title, "start": {"dateTime": _local(start)}, "end": {"dateTime": _local(end)}}
    if location:
        body["location"] = location
    event = await _run(cal.events().insert(calendarId="primary", body=body))
    _events["last"] = (event.get("id"), title)
    return {"created": title, "when": _when.spoken(start, datetime.now()), "id": event.get("id")}


def _which_event(said: str) -> list[tuple[str, str]] | None:
    """Events the owner means: "it" (the one just added), "the second one" (as list_events read them
    out), an id, or words from the title. None = not clear: ask."""
    listed: list = _events["listed"]
    said = (said or "").strip()
    if _pick_from.is_this_one(said):
        return [_events["last"]] if _events["last"] else None
    if _pick_from.position(said) is not None:
        n = _pick_from.which_number(said, len(listed))
        return [listed[n - 1]] if n else None
    if hit := [e for e in listed if e[0] == said]:
        return hit
    words = [w for w in re.findall(r"\w+", said.lower()) if w not in EVENT_FILLER]
    known = listed + [e for e in [_events["last"]] if e and e not in listed]  # "cancel the team sync" I just added
    return [e for e in known if words and all(
        any(t.startswith(w) for t in re.findall(r"\w+", e[1].lower())) for w in words)]


def _one_event(which: str) -> tuple[str, str] | dict:
    """The one event meant, or the error to give back."""
    hits = _which_event(which)
    if hits is None:
        return {"error": "Which event? Read the day's events (list_events) and ask the owner."}
    if not hits:
        return {"error": f"No event matches {which!r} in the events I read out; use list_events first."}
    if len(hits) > 1:
        return {"error": "Several events match; which one?", "matches": [t for _, t in hits[:5]]}
    return hits[0]


async def cancel_event(which: str) -> dict:
    cal = service("calendar")
    if cal is None:
        return NOT_CONNECTED
    if isinstance(picked := _one_event(which), dict):
        return picked
    event_id, title = picked
    await _run(cal.events().delete(calendarId="primary", eventId=event_id))
    _events["listed"] = [e for e in _events["listed"] if e[0] != event_id]
    if _events["last"] and _events["last"][0] == event_id:
        _events["last"] = None
    return {"cancelled_event": title}


async def move_event(which: str, time: str, day: str = "") -> dict:
    """Move an event to a new start time (and day), keeping how long it is."""
    cal = service("calendar")
    if cal is None:
        return NOT_CONNECTED
    if isinstance(picked := _one_event(which), dict):
        return picked
    event_id, title = picked
    event = await _run(cal.events().get(calendarId="primary", eventId=event_id))
    old_start, old_end = event.get("start", {}), event.get("end", {})
    if "dateTime" not in old_start:
        return {"error": f"{title} is an all-day event; I can only move events that have a time."}
    try:
        start = _when.resolve(time, day or datetime.fromisoformat(old_start["dateTime"]).date().isoformat(),
                              now=datetime.now())
    except _when.WhenError as exc:
        return {"error": str(exc)}
    length = (datetime.fromisoformat(old_end.get("dateTime", old_start["dateTime"]))
              - datetime.fromisoformat(old_start["dateTime"]))
    body = {"start": {"dateTime": _local(start)}, "end": {"dateTime": _local(start + length)}}
    await _run(cal.events().patch(calendarId="primary", eventId=event_id, body=body))
    return {"moved_event": title, "when": _when.spoken(start, datetime.now())}


# ---- Gmail ----------------------------------------------------------------------


def _headers(msg: dict) -> dict[str, str]:
    return {h["name"].lower(): h["value"] for h in msg.get("payload", {}).get("headers", [])}


def _sender(value: str) -> str:
    name, addr = parseaddr(value)
    return name or addr


def _plain_text(part: dict) -> str:
    """First text/plain body in a Gmail message payload (falls back to stripped HTML)."""
    stack, html = [part], ""
    while stack:
        p = stack.pop(0)
        data = p.get("body", {}).get("data")
        if data:
            text = base64.urlsafe_b64decode(data + "=" * (-len(data) % 4)).decode("utf-8", "replace")
            if p.get("mimeType") == "text/plain":
                return text
            if p.get("mimeType") == "text/html" and not html:
                html = html_to_text(text)
        stack.extend(p.get("parts", []))
    return html


def html_to_text(html: str) -> str:
    """Readable text of an HTML mail: no tags, no CSS or scripts, entities decoded (&amp; -> &)."""
    text = re.sub(r"(?is)<(style|script|head)\b.*?</\1\s*>", " ", html)
    text = re.sub(r"(?s)<!--.*?-->", " ", text)
    text = re.sub(r"<[^>]+>", " ", text)
    return re.sub(r"\s+", " ", unescape(text)).strip()


async def count_unread() -> dict:
    gmail = service("gmail")
    if gmail is None:
        return NOT_CONNECTED
    label = await _run(gmail.users().labels().get(userId="me", id="INBOX"))
    return {"unread": label.get("messagesUnread", 0)}


async def list_emails(unread_only: bool = True, limit: int = 5, query: str = "") -> dict:
    gmail = service("gmail")
    if gmail is None:
        return NOT_CONNECTED
    q = " ".join(filter(None, ["in:inbox", "is:unread" if unread_only else "", query]))
    found = await _run(gmail.users().messages().list(userId="me", q=q, maxResults=max(1, min(int(limit), 10))))
    ids = [m["id"] for m in found.get("messages", [])]
    _recent["listed"] = [(m["id"], m.get("threadId", m["id"])) for m in found.get("messages", [])]
    msgs = [await _run(gmail.users().messages().get(userId="me", id=i, format="metadata",
                                                    metadataHeaders=["From", "Subject"])) for i in ids]
    _recent["about"] = {m["id"]: f"{_headers(m).get('from', '')} {_headers(m).get('subject', '')}" for m in msgs}
    return {"emails": [
        {"number": n, "id": m["id"], "from": _sender(_headers(m).get("from", "")),
         "subject": _headers(m).get("subject", "(no subject)"), "snippet": m.get("snippet", "")[:150]}
        for n, m in enumerate(msgs, 1)
    ]}


def _pick(which: str) -> tuple[str, str] | None:
    """'' -> the email last read (or the first listed); '2' / 'second' -> from the last list; else an id."""
    listed = _recent["listed"]
    said = (which or "").strip()
    if _pick_from.is_this_one(said):
        return _recent["last"] or (listed[0] if listed else None)
    if _pick_from.position(said) is not None:  # "the second one", "2nd", "number 3", "the last one"
        n = _pick_from.which_number(said, len(listed))
        return listed[n - 1] if n else None
    for item in listed:
        if item[0] == said:
            return item
    if GMAIL_ID.fullmatch(said):
        return (said, said)  # an id from earlier
    hits = [item for item in listed if _about(item[0], said)]  # "the Amazon one", "the mail from Ravi"
    return hits[0] if len(hits) == 1 else None


GMAIL_ID = re.compile(r"[0-9a-fA-F]{8,24}")
EMAIL_FILLER = {"the", "a", "an", "one", "email", "mail", "message", "from", "about", "my", "that", "open",
                "read", "show"}


def _about(email_id: str, said: str) -> bool:
    """Every word said (besides filler) starts a word of that email's sender or subject."""
    words = re.findall(r"\w+", _recent.get("about", {}).get(email_id, "").lower())
    asked = [w for w in re.findall(r"\w+", said.lower()) if w not in EMAIL_FILLER]
    return bool(asked) and all(any(w.startswith(a) for w in words) for a in asked)


async def read_email(email_id: str = "") -> dict:
    gmail = service("gmail")
    if gmail is None:
        return NOT_CONNECTED
    picked = _pick(email_id)
    if picked is None:
        return {"error": "I don't know which email you mean; list the emails first."}
    m = await _run(gmail.users().messages().get(userId="me", id=picked[0], format="full"))
    _recent["last"] = (m.get("id", picked[0]), m.get("threadId", picked[1]))
    h = _headers(m)
    body = _plain_text(m.get("payload", {}))
    return {"from": _sender(h.get("from", "")), "subject": h.get("subject", ""),
            "body": body[:MAX_BODY] + (" ..." if len(body) > MAX_BODY else "")}


def gmail_link(thread_id: str) -> str:
    return f"https://mail.google.com/mail/u/0/#inbox/{thread_id}"


async def open_email(email_id: str = "", browser: str = "") -> dict:
    """Open one email in Gmail in the browser, so the owner can see it on screen."""
    from app.tools import browser as web

    if service("gmail") is None:
        return NOT_CONNECTED
    picked = _pick(email_id)
    if picked is None:
        return {"error": "I don't know which email you mean; list the emails first."}
    _recent["last"] = picked
    used = await web._go(gmail_link(picked[1]), browser or None)  # the owner's browser, same tab if in front
    if used == web.NOT_OPENED:
        return {"error": "I couldn't start a web browser to show that email."}
    return {"opened_email": picked[0], "browser": used}


async def reply_email(text: str, email_id: str = "") -> dict:
    gmail = service("gmail")
    if gmail is None:
        return NOT_CONNECTED
    picked = _pick(email_id)
    if picked is None:
        return {"error": "I don't know which email you mean; list the emails first."}
    original = await _run(gmail.users().messages().get(
        userId="me", id=picked[0], format="metadata",
        metadataHeaders=["From", "Reply-To", "Subject", "Message-ID", "References"]))
    h = _headers(original)
    to = h.get("reply-to") or h.get("from", "")
    if not to:
        return {"error": "I can't tell who sent that email."}
    msg = EmailMessage()
    msg["To"] = to
    subject = h.get("subject", "")
    msg["Subject"] = subject if subject.lower().startswith("re:") else f"Re: {subject}"
    if h.get("message-id"):
        msg["In-Reply-To"] = h["message-id"]
        msg["References"] = f"{h.get('references', '')} {h['message-id']}".strip()
    msg.set_content(text)
    raw = base64.urlsafe_b64encode(msg.as_bytes()).decode()
    await _run(gmail.users().messages().send(
        userId="me", body={"raw": raw, "threadId": original.get("threadId")}))
    return {"replied_to": _sender(to), "subject": msg["Subject"]}


EMAIL_ADDRESS = re.compile(r"^[^@\s<>]+@[^@\s<>]+\.[^@\s<>]+$")


async def send_email(to: str, subject: str, text: str) -> dict:
    gmail = service("gmail")
    if gmail is None:
        return NOT_CONNECTED
    to = to.strip()
    if not EMAIL_ADDRESS.match(to):
        return {"error": f"I need a full email address for {to or 'the recipient'}, like name@gmail.com."}
    msg = EmailMessage()
    msg["To"] = to
    msg["Subject"] = subject.strip() or "(no subject)"
    msg.set_content(text)
    raw = base64.urlsafe_b64encode(msg.as_bytes()).decode()
    await _run(gmail.users().messages().send(userId="me", body={"raw": raw}))
    return {"sent_email_to": to, "subject": msg["Subject"]}


# ---- Gmail in the owner's browser (works without the Google sign-in above) -----------------

COMPOSE_URL = "https://mail.google.com/mail/?view=cm&fs=1&"
SEND_KEYS = (0x11, 0x0D)  # Ctrl+Enter: Gmail's "send" in the compose window
_draft: dict = {}  # the email written last, so send_written_email sends exactly that one


def compose_link(to: str, subject: str, text: str) -> str:
    from urllib.parse import urlencode

    return COMPOSE_URL + urlencode({"to": to, "su": subject, "body": text})


async def write_email(to: str, subject: str, text: str, browser: str = "") -> dict:
    """Open Gmail's 'new email' window in the owner's browser, already filled in. Nothing is sent."""
    from app.tools import browser as web

    to = to.strip()
    if not EMAIL_ADDRESS.match(to):
        return {"error": f"I need a full email address for {to or 'the recipient'}, like name@gmail.com."}
    subject = subject.strip() or "(no subject)"
    used = await web._go(compose_link(to, subject, text), browser or None)
    if used == web.NOT_OPENED:
        return {"error": "I couldn't start a web browser to write the email in."}
    _draft.clear()
    _draft.update(to=to.lower(), subject=subject)
    return {"written_to": to, "subject": subject, "browser": used,
            "next": "Nothing is sent yet. Ask the owner to check it; after they say yes, send_written_email."}


async def send_written_email(to: str) -> dict:
    """Send the email write_email opened: Ctrl+Enter in that Gmail window, only if it's in front."""
    from app.tools._shell import foreground_title, is_windows
    from app.tools.keyboard import _send, chord

    if not _draft:
        return {"error": "There's no email written yet; use write_email first."}
    if to.strip().lower() != _draft["to"]:
        return {"error": f"The email I wrote is to {_draft['to']}, not {to}. Ask the owner again."}
    if not is_windows():
        return {"error": "Sending from the browser works on Windows only."}
    title = await asyncio.to_thread(foreground_title)
    if "gmail" not in title.lower():  # never press Ctrl+Enter in some other window
        return {"error": "The Gmail window isn't in front, so I didn't send it. Press Send in Gmail, or "
                         "bring it to the front and ask again."}
    await asyncio.to_thread(_send, chord(SEND_KEYS))
    sent = dict(_draft)
    _draft.clear()
    return {"sent_email_to": sent["to"], "subject": sent["subject"]}


EMAIL_WHICH = {"type": "string", "description": "id or number from list_emails ('2', 'second'), or words from "
                                      "its sender or subject ('the Amazon one'); empty = the email just read "
                                      "or listed first"}


def get_tools() -> list[Tool]:
    day = {"type": "string", "description": "'today', 'tomorrow', a weekday, '24 December', or YYYY-MM-DD"}
    return [
        Tool("list_events", "Read the owner's Google Calendar for a day (default today).",
             params([], day=day), list_events),
        Tool("create_event",
             "Add an event to the owner's Google Calendar, e.g. 'meeting at 4 pm tomorrow for 30 minutes'.",
             params(["title", "time"], title={"type": "string"},
                    time={"type": "string", "description": "start time, e.g. '16:00'"}, day=day,
                    duration_minutes={"type": "integer", "description": "default 60"},
                    location={"type": "string"}),
             create_event),
        Tool("cancel_event",
             "Delete an event from the owner's Google Calendar: 'it' (the one just added), 'the second one' "
             "(as list_events read them out), or words from its title ('the dentist one').",
             params(["which"], which={"type": "string"}), cancel_event,
             confirm="Delete {which} from your calendar?"),
        Tool("move_event",
             "Move a calendar event to a new time (and day), keeping its length: 'move it to 5 pm', "
             "'push the standup to tomorrow 11'. which works like cancel_event.",
             params(["which", "time"], which={"type": "string"},
                    time={"type": "string", "description": "new start time, e.g. '17:00'"}, day=day),
             move_event),
        Tool("list_emails",
             "List emails in the owner's Gmail inbox (unread by default), with sender, subject and id. "
             "query takes Gmail search words, e.g. 'from:amazon'.",
             params([], unread_only={"type": "boolean"}, limit={"type": "integer", "description": "max 10"},
                    query={"type": "string"}),
             list_emails),
        Tool("read_email", "Read one email's text so it can be summarised or read out.",
             params([], email_id=EMAIL_WHICH), read_email),
        Tool("open_email",
             "Open one email in Gmail in the browser so the owner sees it on screen ('open that mail', "
             "'show me the second one'). Use this, not read_email, when they say open or show.",
             params([], email_id=EMAIL_WHICH,
                    browser={"type": "string", "description": "only if the owner named a browser"}),
             open_email),
        Tool("reply_email", "Reply to an email (by id or number from list_emails) with the owner's words.",
             params(["text"], email_id=EMAIL_WHICH,
                    text={"type": "string", "description": "the reply, written as the owner"}),
             reply_email, confirm='Reply to that email with: "{text}"?'),
        Tool("send_email",
             "Write and send a new email from the owner's Gmail. Needs the full email address; "
             "write the subject and text in the owner's words.",
             params(["to", "subject", "text"], to={"type": "string", "description": "email address"},
                    subject={"type": "string"}, text={"type": "string", "description": "the email body"}),
             send_email, confirm='Send an email to {to}, subject "{subject}": "{text}"?'),
        Tool("write_email",
             "Write a new email in Gmail in the owner's browser, filled in and shown on screen, without "
             "sending it. Use this when Google isn't connected, or when the owner wants to see it first. "
             "Needs the full email address.",
             params(["to", "subject", "text"], to={"type": "string", "description": "email address"},
                    subject={"type": "string"}, text={"type": "string", "description": "the email body"},
                    browser={"type": "string", "description": "only if the owner named a browser"}),
             write_email),
        Tool("send_written_email",
             "Send the email write_email just opened (presses Send in that Gmail window). Only after the "
             "owner said yes; 'to' is its address.",
             params(["to"], to={"type": "string"}), send_written_email,
             confirm="Send the email to {to} now?"),
    ]


if __name__ == "__main__":
    login()
