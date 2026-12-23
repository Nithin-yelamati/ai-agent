"""The telugu-reminder-call agent skill (skills/telugu-reminder-call): Twilio, the scheduler and the clock faked."""

import datetime as dt
import importlib.util
import json
import os
import subprocess
from pathlib import Path

import pytest

SKILL = Path(__file__).resolve().parents[1] / "skills" / "telugu-reminder-call"
SETTINGS = ("TWILIO_ACCOUNT_SID", "TWILIO_AUTH_TOKEN", "TWILIO_FROM", "REMIND_LANGUAGE", "REMIND_FROM_NAME",
            "TELEGRAM_BOT_TOKEN", "TELEGRAM_CHAT_ID")
NOW = dt.datetime(2026, 12, 21, 12, 0)
AMMA = "+919876543210"


@pytest.fixture
def rc(monkeypatch, tmp_path):
    spec = importlib.util.spec_from_file_location("remind_call_skill", SKILL / "scripts" / "remind_call.py")
    mod = importlib.util.module_from_spec(spec)
    spec.loader.exec_module(mod)
    for name in SETTINGS:
        monkeypatch.delenv(name, raising=False)
    monkeypatch.setattr(mod, "HOME", tmp_path)
    monkeypatch.setattr(mod, "ENV_FILE", tmp_path / ".env")
    monkeypatch.setattr(mod, "LOCAL_ENV", tmp_path / "next-to-script.env")
    monkeypatch.setattr(mod, "NOTIFY_ENV", tmp_path / "notify.env")
    monkeypatch.setattr(mod, "JOBS", tmp_path / "reminders")
    monkeypatch.setattr(mod, "LOG", tmp_path / "reminders.log")
    yield mod
    for name in SETTINGS:  # save_env and load_env set os.environ directly
        os.environ.pop(name, None)


@pytest.fixture
def twilio(monkeypatch):
    for k, v in {"TWILIO_ACCOUNT_SID": "AC1", "TWILIO_AUTH_TOKEN": "tok123", "TWILIO_FROM": "+14632822765"}.items():
        monkeypatch.setenv(k, v)


class FakeTwilio:
    """Places calls; each call ends with the next status in `endings` (completed, no-answer, ...)."""

    def __init__(self, endings=("completed",), refuse=None):
        self.endings, self.refuse, self.posts, self.telegram = list(endings), refuse, [], []

    def __call__(self, url, data=None, headers=None, tries=2):
        if "api.telegram.org" in url:
            self.telegram.append(data["text"])
            return {"ok": True}
        if data is not None:  # a new call
            if self.refuse:
                return self.refuse
            self.posts.append(data)
            return {"sid": f"CA{len(self.posts)}"}
        return {"status": self.endings[min(len(self.posts), len(self.endings)) - 1]}


class FakeScheduler:
    def __init__(self, returncode=0):
        self.commands, self.returncode = [], returncode

    def __call__(self, cmd, stdin=None):
        self.commands.append((cmd, stdin))
        return subprocess.CompletedProcess(cmd, self.returncode, stdout="", stderr="Access denied")


def no_sleep(seconds):
    pass


def ps_text(cmd):
    """The PowerShell script inside an -EncodedCommand."""
    import base64

    assert cmd[:4] == ["powershell", "-NoProfile", "-NonInteractive", "-EncodedCommand"]
    return base64.b64decode(cmd[4]).decode("utf-16-le")


# ---- the skill folder ----------------------------------------------------------------------------


def test_skill_file_has_the_standard_header():
    text = (SKILL / "SKILL.md").read_text(encoding="utf-8")
    assert text.startswith("---\nname: telugu-reminder-call\ndescription: ")
    assert "--dry-run" in text and (SKILL / "scripts" / ".env.example").is_file()


# ---- understanding the request -------------------------------------------------------------------


def test_phone_numbers_need_a_country_code(rc):
    assert rc.phone_number("+91 98765-43210") == AMMA
    assert rc.phone_number("9876543210") is None and rc.phone_number("call amma") is None
    assert rc.masked(AMMA) == "+91••••••3210"


def test_times_and_dates(rc):
    assert rc.parse_time("18:00") == dt.time(18, 0) and rc.parse_time("6pm") == dt.time(18, 0)
    assert rc.parse_time("6:30 am") == dt.time(6, 30) and rc.parse_time("12am") == dt.time(0, 0)
    assert rc.parse_time("25:00") is None and rc.parse_time("13pm") is None and rc.parse_time("soon") is None
    assert rc.when("21:00", "today", None, NOW) == dt.datetime(2026, 12, 21, 21, 0)
    assert rc.when("8am", "tomorrow", None, NOW) == dt.datetime(2026, 12, 22, 8, 0)
    assert rc.when("", "", 30, NOW) == dt.datetime(2026, 12, 21, 12, 30)
    assert "already passed" in rc.when("9am", "today", None, NOW)
    assert "Couldn't read the date" in rc.when("9am", "someday", None, NOW)


def test_the_call_says_hello_then_the_reminder_twice_in_telugu(rc):
    twiml = rc.twiml("అమ్మా, మందులు వేసుకోండి.", "te-IN", "Nithin")
    assert "ఇది Nithin నుంచి ఒక రిమైండర్" in twiml and twiml.count("మందులు వేసుకోండి") == 2
    assert 'voice="Google.te-IN-Chirp3-HD-Charon"' in twiml and twiml.endswith("<Hangup/></Response>")
    assert "a reminder." in rc.twiml("Pay the bill & <check>", "en-IN") and "&amp; &lt;check&gt;" in rc.twiml(
        "Pay the bill & <check>", "en-IN")


# ---- calling -------------------------------------------------------------------------------------


def test_call_now_answered(rc, twilio):
    tw = FakeTwilio(["completed"])
    code = rc.main(["call", "--to", AMMA, "--label", "Amma", "--text", "మందులు వేసుకోండి"], now=NOW,
                   request=tw, sleep=no_sleep)
    assert code == 0 and len(tw.posts) == 1 and tw.posts[0]["To"] == AMMA and tw.posts[0]["From"] == "+14632822765"
    assert 'language="te-IN"' in tw.posts[0]["Twiml"]  # Telugu by default


def test_no_answer_tries_again_then_tells_the_owner(rc, twilio, monkeypatch):
    monkeypatch.setenv("TELEGRAM_BOT_TOKEN", "1:T")
    monkeypatch.setenv("TELEGRAM_CHAT_ID", "42")
    tw, slept = FakeTwilio(["no-answer", "busy"]), []
    code = rc.main(["call", "--to", AMMA, "--label", "Amma", "--text", "Take your tablets", "--language", "en-IN"],
                   now=NOW, request=tw, sleep=slept.append)
    assert code == 1 and len(tw.posts) == 2 and 300 in slept  # one retry, 5 minutes later
    assert tw.telegram == ['📵 Amma didn\'t answer the reminder call: "Take your tablets"']


def test_answered_on_the_retry(rc, twilio):
    tw = FakeTwilio(["no-answer", "completed"])
    assert rc.main(["call", "--to", AMMA, "--text", "x", "--retries", "2"], now=NOW, request=tw, sleep=no_sleep) == 0
    assert len(tw.posts) == 2


def test_twilio_problems_are_explained(rc, twilio, capsys):
    refused = {"error": "HTTP 400: tok123", "status": 400, "detail": {"code": 21219}}
    assert rc.main(["call", "--to", AMMA, "--text", "x"], now=NOW, request=FakeTwilio(refuse=refused),
                   sleep=no_sleep) == 1
    out = capsys.readouterr().out
    assert "verified numbers" in out and "tok123" not in out


def test_nothing_happens_without_twilio_or_with_a_bad_number(rc, capsys):
    tw = FakeTwilio()
    assert rc.main(["call", "--to", AMMA, "--text", "x"], now=NOW, request=tw) == 1
    assert "TWILIO_ACCOUNT_SID" in capsys.readouterr().out and tw.posts == []
    assert rc.main(["call", "--to", "9876543210", "--text", "x"], now=NOW, request=tw) == 1
    assert "country code" in capsys.readouterr().out
    assert rc.main(["call", "--to", AMMA, "--text", "x", "--language", "ta-IN"], now=NOW, request=tw) == 1


def test_dry_run_shows_the_plan_and_calls_nobody(rc, capsys):
    tw = FakeTwilio()
    code = rc.main(["call", "--to", AMMA, "--label", "Amma", "--from-name", "Nithin", "--text", "మందులు వేసుకోండి",
                    "--at", "21:00", "--dry-run"], now=NOW, request=tw)
    out = capsys.readouterr().out
    assert code == 0 and tw.posts == [] and "At Mon 21 Dec 21:00: call Amma" in out
    assert "Nithin నుంచి" in out and "Not ready yet" in out  # no Twilio yet, and it says so


# ---- timed reminders -----------------------------------------------------------------------------


def test_a_timed_reminder_is_handed_to_the_scheduler_and_can_be_listed_and_cancelled(rc, twilio, monkeypatch, capsys):
    monkeypatch.setattr(rc, "on_windows", lambda: True)
    sched = FakeScheduler()
    code = rc.main(["call", "--to", AMMA, "--label", "Amma", "--text", "మందులు", "--at", "9pm"], now=NOW, runner=sched)
    assert code == 0
    cmd, _ = sched.commands[0]
    script = ps_text(cmd)
    assert "New-ScheduledTaskTrigger -Once -At ([datetime]'2026-12-21T21:00:00')" in script
    assert "-StartWhenAvailable" in script and "remind_call.py\" fire " in script
    kept = rc.HOME / "remind_call.py"  # the reminder runs a copy that stays, not a temporary script
    assert str(kept) in script and kept.read_bytes() == (SKILL / "scripts" / "remind_call.py").read_bytes()
    (job_file,) = rc.JOBS.glob("*.json")
    job = json.loads(job_file.read_text(encoding="utf-8"))
    assert job["to"] == AMMA and job["text"] == "మందులు" and job["at"] == "2026-12-21T21:00"
    rc.main(["list"])
    assert "Mon 21 Dec 21:00  Amma" in capsys.readouterr().out
    assert rc.main(["cancel", job["id"]], runner=sched) == 0
    assert "Unregister-ScheduledTask -TaskName 'RemindCall-" in ps_text(sched.commands[-1][0]) and not job_file.exists()


def test_a_refused_schedule_leaves_nothing_behind(rc, twilio, monkeypatch, capsys):
    monkeypatch.setattr(rc, "on_windows", lambda: True)
    assert rc.main(["call", "--to", AMMA, "--text", "x", "--in-minutes", "10"], now=NOW,
                   runner=FakeScheduler(returncode=1)) == 1
    assert "Access denied" in capsys.readouterr().out and not list(rc.JOBS.glob("*.json"))


def test_on_linux_it_uses_at(rc, twilio, monkeypatch):
    monkeypatch.setattr(rc, "on_windows", lambda: False)
    monkeypatch.setattr(rc.shutil, "which", lambda name: "/usr/bin/at")
    sched = FakeScheduler()
    assert rc.main(["call", "--to", AMMA, "--text", "x", "--at", "18:30"], now=NOW, runner=sched) == 0
    cmd, stdin = sched.commands[0]
    assert cmd == ["at", "-t", "202612211830"] and " fire " in stdin
    assert str(rc.HOME / "remind_call.py") in stdin and (rc.HOME / "remind_call.py").is_file()


def test_the_reminder_fires_once_on_time(rc, twilio):
    job = {"id": "abc123", "to": AMMA, "text": "x", "language": "te-IN", "at": "2026-12-21T21:00", "retries": 0}
    rc.save_job(job)
    tw = FakeTwilio(["completed"])
    assert rc.fire("abc123", dt.datetime(2026, 12, 21, 21, 1), request=tw, sleep=no_sleep, say=print) == "answered"
    assert len(tw.posts) == 1 and rc.load_job("abc123") is None
    assert rc.fire("abc123", dt.datetime(2026, 12, 21, 21, 2), request=tw) == "cancelled"  # never twice


def test_a_reminder_hours_late_is_skipped_and_the_owner_told(rc, twilio, monkeypatch):
    monkeypatch.setenv("TELEGRAM_BOT_TOKEN", "1:T")
    monkeypatch.setenv("TELEGRAM_CHAT_ID", "42")
    rc.save_job({"id": "late1", "to": AMMA, "label": "Amma", "text": "tablets", "language": "te-IN",
                 "at": "2026-12-21T21:00", "retries": 1})
    tw = FakeTwilio()
    assert rc.fire("late1", dt.datetime(2026, 12, 22, 7, 15), request=tw, say=print) == "too late"
    assert tw.posts == [] and "was skipped" in tw.telegram[0] and "07:15" in tw.telegram[0]


def test_firing_writes_to_the_log(rc, twilio):
    rc.save_job({"id": "log1", "to": AMMA, "text": "x", "language": "en-IN", "at": "2026-12-21T12:00", "retries": 0})
    rc.main(["fire", "log1"], now=NOW, request=FakeTwilio(["completed"]), sleep=no_sleep)
    log = rc.LOG.read_text(encoding="utf-8")
    assert "log1: ☎ Calling" in log and "log1: answered" in log


def test_env_file_is_read(rc, tmp_path):
    rc.ENV_FILE.write_text("\ufeffTWILIO_FROM=+1555  # mine\nREMIND_LANGUAGE=hi-IN\nREMIND_FROM_NAME=\n",
                           encoding="utf-8")
    rc.load_env()
    try:
        assert os.environ["TWILIO_FROM"] == "+1555" and os.environ["REMIND_LANGUAGE"] == "hi-IN"
        assert "REMIND_FROM_NAME" not in os.environ
    finally:
        for k in ("TWILIO_FROM", "REMIND_LANGUAGE"):
            os.environ.pop(k, None)


# ---- setup and settings ----------------------------------------------------------------------------


def test_setup_asks_for_the_twilio_keys_and_saves_them(rc, capsys):
    answers = iter(["AC123", "secret-token", "+14632822765"])
    hidden = []

    def asker(question, secret):
        hidden.append(secret)
        return next(answers)

    assert rc.setup(asker=asker) == 0
    saved = rc.ENV_FILE.read_text(encoding="utf-8")
    assert "TWILIO_ACCOUNT_SID=AC123" in saved and "TWILIO_FROM=+14632822765" in saved
    assert hidden == [False, True, False] and "secret-token" not in capsys.readouterr().out
    assert rc.twilio_ready() is None


def test_setup_stops_kindly_when_nothing_is_typed(rc, capsys):
    assert rc.setup(asker=lambda q, s: "") == 1
    assert "run setup again" in capsys.readouterr().out and not rc.ENV_FILE.exists()


def test_missing_twilio_points_to_setup(rc):
    kept = rc.HOME / "remind_call.py"
    assert f'"{kept}" setup' in rc.twilio_ready()


def test_telegram_from_notify_when_done_is_used_too(rc):
    rc.NOTIFY_ENV.write_text("TELEGRAM_BOT_TOKEN=1:T\nTELEGRAM_CHAT_ID=42\n", encoding="utf-8")
    rc.load_env()
    assert rc.env("TELEGRAM_CHAT_ID") == "42"


def test_setup_input_that_ends_at_once_is_no_crash(rc, monkeypatch):
    """On Windows an empty input (an agent running setup) says it's a keyboard, then ends at once."""
    monkeypatch.setattr(rc, "can_type", lambda: True)  # it looked like a keyboard
    monkeypatch.setattr("builtins.input", lambda prompt="": (_ for _ in ()).throw(EOFError))
    monkeypatch.setattr(rc.getpass, "getpass", lambda prompt="": (_ for _ in ()).throw(EOFError))
    assert rc.ask("token: ", secret=True) == "" and rc.ask("number: ") == ""


def test_nobody_at_the_keyboard_means_no_question_is_asked(rc, monkeypatch):
    monkeypatch.setattr(rc, "can_type", lambda: False)
    monkeypatch.setattr(rc.getpass, "getpass", lambda prompt="": pytest.fail("it would wait forever"))
    assert rc.ask("token: ", secret=True) == ""


def test_a_reminder_fires_from_the_folder_it_was_set_up_in(rc, twilio, tmp_path, monkeypatch, capsys):
    monkeypatch.setattr(rc, "on_windows", lambda: True)
    sched = FakeScheduler()
    assert rc.main(["call", "--to", AMMA, "--text", "x", "--in-minutes", "5", "--retries", "0"], now=NOW,
                   runner=sched) == 0
    script = ps_text(sched.commands[0][0])
    assert f'--home \\"{rc.HOME}\\"' in script or f'--home "{rc.HOME}"' in script
    (job,) = rc.JOBS.glob("*.json")
    job_id = job.stem
    other = tmp_path / "somewhere-else"  # Windows starts it with other settings: it still finds the job
    monkeypatch.setattr(rc, "HOME", other)
    monkeypatch.setattr(rc, "JOBS", other / "reminders")
    monkeypatch.setattr(rc, "LOG", other / "reminders.log")
    rc.main(["fire", job_id, "--home", str(tmp_path)], now=NOW + dt.timedelta(minutes=5),
            request=FakeTwilio(["completed"]), sleep=no_sleep)
    assert "answered" in (tmp_path / "reminders.log").read_text(encoding="utf-8") and not job.exists()
