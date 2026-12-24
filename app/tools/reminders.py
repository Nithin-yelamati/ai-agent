"""Reminders and alarms (Jai Surya).

Each one is a Windows scheduled task (folder \\AIAgent\\ in Task Scheduler) that runs notify.ps1
at the set time and shows a notification: reminders also speak, alarms ring until dismissed.
Using Task Scheduler means they still go off after a restart or when the assistant isn't running.
The text lives in <data dir>/reminders.json; the task only gets the store path and an id.

"Call me at 6 to ..." (call_me=True): at the set time the owner's phone also rings and the
reminder is read out (Twilio, in CALL_LANGUAGE, Telugu by default). notify.ps1 makes that call
itself with the TWILIO_* and OWNER_PHONE_NUMBER values from the project's .env, so it works even
when the assistant isn't running. Each call costs a little Twilio credit, so only when asked.
"""

from __future__ import annotations

import re
from datetime import datetime, timedelta
from pathlib import Path

from app.agents.base import Tool, params
from app.tools import _pick, _when
from app.tools._shell import NOT_WINDOWS, JsonStore, is_windows, new_id, powershell

STORE = JsonStore("reminders.json", {"items": {}})
NOTIFY_SCRIPT = Path(__file__).with_name("notify.ps1")
TASK_FOLDER = "\\AIAgent\\"
REPEATS = ("none", "daily", "weekdays", "weekends", "weekly")
_last_set: dict[str, str | None] = {"id": None}  # the one just set: "cancel it"
FILLER = {"the", "my", "a", "an", "one", "reminder", "reminders", "to", "about", "for", "that", "this"}

REGISTER = r"""
$at = [datetime]::ParseExact($env:ARG_AT, 'yyyy-MM-ddTHH:mm:ss', [Globalization.CultureInfo]::InvariantCulture)
switch ($env:ARG_REPEAT) {
  'daily'    { $t = New-ScheduledTaskTrigger -Daily -At $at }
  'weekdays' { $t = New-ScheduledTaskTrigger -Weekly -DaysOfWeek Monday,Tuesday,Wednesday,Thursday,Friday -At $at }
  'weekends' { $t = New-ScheduledTaskTrigger -Weekly -DaysOfWeek Saturday,Sunday -At $at }
  'weekly'   { $t = New-ScheduledTaskTrigger -Weekly -DaysOfWeek $at.DayOfWeek -At $at }
  default    { $t = New-ScheduledTaskTrigger -Once -At $at }
}
$a = New-ScheduledTaskAction -Execute 'powershell.exe' -Argument $env:ARG_ARGS
$s = New-ScheduledTaskSettingsSet -AllowStartIfOnBatteries -DontStopIfGoingOnBatteries -StartWhenAvailable `
     -WakeToRun:($env:ARG_WAKE -eq '1')
Register-ScheduledTask -TaskName $env:ARG_NAME -TaskPath $env:ARG_FOLDER -Action $a -Trigger $t -Settings $s `
  -Description 'AI assistant reminder' -Force | Out-Null
'ok'
"""

UNREGISTER = ("Unregister-ScheduledTask -TaskName $env:ARG_NAME -TaskPath $env:ARG_FOLDER "
              "-Confirm:$false -ErrorAction SilentlyContinue; 'ok'")


def task_name(item_id: str) -> str:
    return f"reminder-{item_id}"


def task_arguments(item_id: str) -> str:
    return (f'-NoProfile -NonInteractive -WindowStyle Hidden -ExecutionPolicy Bypass '
            f'-File "{NOTIFY_SCRIPT}" -Store "{STORE.path}" -Id {item_id}')


def _now() -> datetime:
    return datetime.now().replace(microsecond=0)


CALL_NOT_SET_UP = {"error": "Reminder calls need Twilio: put TWILIO_ACCOUNT_SID, TWILIO_AUTH_TOKEN, "
                            "TWILIO_PHONE_NUMBER and OWNER_PHONE_NUMBER in .env (see docs/TOOLS.md)."}


def calls_ready() -> bool:
    """Can a reminder phone the owner? (notify.ps1 reads the same values from .env)"""
    from app.config import get_settings

    s = get_settings()
    return bool(s.twilio_account_sid and s.twilio_auth_token and s.twilio_phone_number and s.owner_phone_number)


CALL_WORDS = {  # what the reminder call says: intro, the reminder, "once again", the reminder
    "te-IN": ("సార్, మీకు ఒక రిమైండర్.", "మళ్ళీ చెప్తున్నాను."),
    "hi-IN": ("सर, आपके लिए एक रिमाइंडर।", "फिर से।"),
    "en-IN": ("Sir, this is your reminder.", "Once again."),
}


def call_script(kind: str, text: str, language: str | None = None) -> dict:
    """What notify.ps1 says on the reminder call (kept in the JSON, so the .ps1 stays plain ASCII)."""
    from app.config import get_settings
    from app.voice.languages import get_language

    lang = get_language(language or get_settings().call_language or "te-IN")
    intro, again = CALL_WORDS.get(lang.code, CALL_WORDS["en-IN"])
    if kind == "alarm" and text == "Alarm":
        text = {"te-IN": "అలారం.", "hi-IN": "अलार्म।"}.get(lang.code, "Alarm.")
    return {"language": lang.code, "voice": lang.twilio_voice, "lines": [intro, text, again, text]}


def on_server() -> bool:
    """Server mode (app/server): no Task Scheduler; reminders are only saved, and
    app/server/reminder_runner.py sets them off from the running server."""
    from app.config import server_mode

    return server_mode() and not is_windows()


async def _schedule(kind: str, text: str, time: str, day: str, in_minutes: float, repeat: str,
                    call_me: bool = False) -> dict:
    if not is_windows() and not on_server():
        return NOT_WINDOWS
    if call_me and not calls_ready():
        return CALL_NOT_SET_UP
    repeat = (repeat or "none").lower()
    if repeat not in REPEATS:
        return {"error": f"repeat must be one of {', '.join(REPEATS)}"}
    now = _now()
    try:
        when = _when.resolve(time, day, in_minutes, now=now)
    except _when.WhenError as exc:
        return {"error": str(exc)}

    item_id = new_id()
    data = STORE.load()
    data["items"][item_id] = {"kind": kind, "text": text.strip(), "at": when.isoformat(), "repeat": repeat}
    if call_me:
        data["items"][item_id]["call"] = call_script(kind, text.strip())
    STORE.save(data)  # before the task exists, so it can always find its text

    out = await _register(kind, when, repeat, item_id)
    if out is not None:
        data = STORE.load()
        data["items"].pop(item_id, None)
        STORE.save(data)
        return {"error": out}
    _last_set["id"] = item_id
    result = {"id": item_id, "when": _when.spoken(when, now)}
    if repeat != "none":
        result["repeat"] = repeat
    if call_me:
        result["calls_your_phone"] = True
    return result


async def _register(kind: str, when: datetime, repeat: str, item_id: str) -> str | None:
    """Make the Windows task for a saved reminder; None when done, else what went wrong.
    On the server there is nothing to register: the runner reads reminders.json."""
    if on_server():
        return None
    out = await powershell(REGISTER, at=when.isoformat(), repeat=repeat, args=task_arguments(item_id),
                           name=task_name(item_id), folder=TASK_FOLDER, wake="1" if kind == "alarm" else "0")
    if "ok" not in out.stdout:
        return "Windows didn't accept the reminder: " + (out.stderr or out.stdout).strip()[:200]
    return None


async def set_reminder(text: str, time: str = "", day: str = "", in_minutes: float = 0,
                       repeat: str = "none", call_me: bool = False) -> dict:
    if not text.strip():
        return {"error": "What should I remind you about?"}
    return await _schedule("reminder", text, time, day, in_minutes, repeat, call_me)


async def set_alarm(time: str = "", day: str = "", in_minutes: float = 0, repeat: str = "none",
                    label: str = "", call_me: bool = False) -> dict:
    return await _schedule("alarm", label or "Alarm", time, day, in_minutes, repeat, call_me)


def next_time(first: datetime, repeat: str, now: datetime) -> datetime:
    """When a reminder goes off next: `first` for a one-off, else the next daily/weekday/weekly
    time at or after now (a daily alarm set last month still rings today)."""
    if repeat == "none" or first > now:
        return first
    when = datetime.combine(now.date(), first.time())
    if when < now:
        when += timedelta(days=1)
    for _ in range(8):
        if repeat == "daily" or (repeat == "weekdays" and when.weekday() < 5) or \
                (repeat == "weekends" and when.weekday() >= 5) or \
                (repeat == "weekly" and when.weekday() == first.weekday()):
            return when
        when += timedelta(days=1)
    return when


def upcoming(now: datetime | None = None) -> list[dict]:
    """Reminders and alarms still to come, soonest first. One-offs that already went off are dropped.
    `_at` is the next time each one goes off."""
    now = now or _now()
    data = STORE.load()
    items = []
    for item_id, item in data["items"].items():
        when = datetime.fromisoformat(item["at"])
        if item["repeat"] == "none" and when <= now:
            continue
        items.append({"id": item_id, **item, "_at": next_time(when, item["repeat"], now)})
    items.sort(key=lambda i: i["_at"])
    return items


SNOOZE_WINDOW = timedelta(minutes=30)  # "snooze it" means one that went off in the last half hour


def just_went_off(now: datetime | None = None) -> dict | None:
    """The reminder or alarm that went off most recently, within SNOOZE_WINDOW; None if none did."""
    now = now or _now()
    latest = None
    for item_id, item in STORE.load()["items"].items():
        first = datetime.fromisoformat(item["at"])
        when = first if item["repeat"] == "none" else next_time(first, item["repeat"], now - SNOOZE_WINDOW)
        if now - SNOOZE_WINDOW <= when <= now and (latest is None or when > latest["_at"]):
            latest = {"id": item_id, **item, "_at": when}
    return latest


async def snooze_reminder(minutes: float = 10) -> dict:
    """'Snooze it' / 'remind me again in 10 minutes': the one that just went off, again in a while."""
    went_off = just_went_off()
    if went_off is None:
        return {"error": "Nothing went off in the last half hour. Ask the owner what to remind them about."}
    out = await _schedule(went_off["kind"], went_off["text"], "", "", max(1.0, float(minutes or 10)), "none")
    if "error" in out:
        return out
    return {"snoozed": went_off["text"], "kind": went_off["kind"], "when": out["when"], "id": out["id"]}


FINISHED_AFTER = timedelta(hours=1)  # notify.ps1 reads the text at the set time: leave it a while


async def clean_up_finished(now: datetime | None = None) -> int:
    """Forget one-off reminders that went off over an hour ago, and remove their Windows tasks.
    Without this, every past reminder stayed in reminders.json and Task Scheduler forever."""
    now = now or _now()
    data = STORE.load()
    gone = [item_id for item_id, item in data["items"].items()
            if item["repeat"] == "none" and datetime.fromisoformat(item["at"]) < now - FINISHED_AFTER]
    if not gone:
        return 0
    for item_id in gone:
        await powershell(UNREGISTER, name=task_name(item_id), folder=TASK_FOLDER)
        data["items"].pop(item_id, None)
    STORE.save(data)
    return len(gone)


async def list_reminders() -> dict:
    now = _now()
    if is_windows():
        await clean_up_finished(now)
    items = upcoming(now)
    return {"reminders": [
        {"number": n, "id": i["id"], "kind": i["kind"], "text": i["text"],
         "when": _when.spoken(i["_at"], now) if i["repeat"] == "none" else f"{i['repeat']} at {i['_at']:%H:%M}"}
        for n, i in enumerate(items[:15], 1)
    ]}


def _which_reminders(said: str, items: list[dict]) -> list[str] | None:
    """Ids of the reminders the owner means, from `items` as list_reminders read them out (soonest
    first). None when it's "the fifth one" of three, or "it" with nothing just set: ask."""
    if _pick.position(said) is not None:
        n = _pick.which_number(said, len(items))
        return None if n is None else [items[n - 1]["id"]]
    if _pick.is_this_one(said):
        return [i["id"] for i in items if i["id"] == _last_set["id"]] or None
    asked = re.findall(r"\w+", said.lower())
    words = [w for w in asked if w not in FILLER]
    if words in (["alarm"], ["alarms"]):  # "cancel the alarm"
        return [i["id"] for i in items if i["kind"] == "alarm"]
    words = words or asked
    return [i["id"] for i in items if words and all(
        any(w.startswith(a) for w in re.findall(r"\w+", i["text"].lower())) for a in words)]


async def cancel_reminder(reminder_id: str) -> dict:
    if not is_windows() and not on_server():
        return NOT_WINDOWS
    data = STORE.load()
    if reminder_id not in data["items"]:  # "call Amma", "the second one", "it", "the alarm"
        hits = _which_reminders(reminder_id, upcoming())
        if hits is None:
            return {"error": "Which reminder? Ask the owner.", "reminders": [i["text"] for i in upcoming()[:5]]}
        if len(hits) > 1:
            return {"error": "Several reminders match; which one?",
                    "matches": [data["items"][h]["text"] for h in hits[:5]]}
        if hits:
            reminder_id = hits[0]
    item = data["items"].pop(reminder_id, None)
    if item is None:
        return {"error": f"No reminder with id {reminder_id}; use list_reminders."}
    if not on_server():
        await powershell(UNREGISTER, name=task_name(reminder_id), folder=TASK_FOLDER)
    STORE.save(data)
    return {"cancelled": item["text"], "kind": item["kind"]}


def get_tools() -> list[Tool]:
    when = dict(
        time={"type": "string", "description": "clock time, e.g. '17:30', '7 am' or '9 at night'"},
        day={"type": "string", "description": "optional: 'today', 'tomorrow', a weekday, '24 December', or YYYY-MM-DD"},
        in_minutes={"type": "number", "description": "instead of time: minutes from now"},
        repeat={"type": "string", "enum": list(REPEATS)},
        call_me={"type": "boolean", "description": "true only if the owner asks to be phoned/called for it "
                                                   "('call me at 6 to...'): their phone rings and it's read out"},
    )
    return [
        Tool("snooze_reminder",
             "Snooze the reminder or alarm that just went off: 'snooze it', 'remind me again in 10 "
             "minutes', 'five more minutes'.",
             params([], minutes={"type": "number", "description": "default 10"}), snooze_reminder),
        Tool("set_reminder",
             "Remind the owner about something at a time: a notification pops up on the laptop and is "
             "read aloud, and sent to the phone on Telegram. E.g. 'remind me at 5 pm to call Amma', 'in 20 "
             "minutes check the oven'. Use repeat for 'every day' / 'every weekday' / 'every weekend' / "
             "'every week'. 'Call me at 6 to ...' also phones the owner: call_me=true.",
             params(["text"], text={"type": "string", "description": "what to remind about"}, **when),
             set_reminder),
        Tool("set_alarm",
             "Set an alarm that rings on the laptop until dismissed, e.g. 'wake me at 6:30 tomorrow'.",
             params([], label={"type": "string", "description": "optional name"}, **when), set_alarm),
        Tool("list_reminders", "List the upcoming reminders and alarms with their ids.", params(),
             list_reminders),
        Tool("cancel_reminder",
             "Cancel a reminder or alarm by its id (from list_reminders), by words from its text "
             "('call Amma'), 'the alarm', 'the second one' as list_reminders read them out, or 'it' "
             "(the one just set).",
             params(["reminder_id"], reminder_id={"type": "string"}), cancel_reminder),
    ]
