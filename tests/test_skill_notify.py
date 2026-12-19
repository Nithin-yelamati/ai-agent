"""The notify-when-done agent skill (skills/notify-when-done): its script, with Telegram and Twilio faked."""

import importlib.util
import io
import sys
import types
from pathlib import Path

import pytest

SKILL = Path(__file__).resolve().parents[1] / "skills" / "notify-when-done"


@pytest.fixture
def notify(monkeypatch):
    spec = importlib.util.spec_from_file_location("notify_skill", SKILL / "scripts" / "notify.py")
    mod = importlib.util.module_from_spec(spec)
    spec.loader.exec_module(mod)
    for name in ("TELEGRAM_BOT_TOKEN", "TELEGRAM_CHAT_ID", "TWILIO_ACCOUNT_SID", "TWILIO_AUTH_TOKEN",
                 "TWILIO_FROM", "NOTIFY_PHONE", "NOTIFY_LANGUAGE"):
        monkeypatch.delenv(name, raising=False)
    monkeypatch.setattr(mod, "load_env", lambda path=None: None)  # never read a real .env in tests
    # a clock that stands still: starting Python took 1-2 s on a laptop, and "in 0 s" failed there
    monkeypatch.setattr(mod, "time", types.SimpleNamespace(time=lambda: 1000.0, sleep=lambda s: None))
    return mod


class FakePost:
    def __init__(self, answer=None):
        self.calls, self.answer = [], answer if answer is not None else {"ok": True}

    def __call__(self, url, data, headers=None, timeout=20):
        self.calls.append((url, data, headers))
        return self.answer


def test_skill_file_has_the_standard_header():
    text = (SKILL / "SKILL.md").read_text(encoding="utf-8")
    assert text.startswith("---\nname: notify-when-done\ndescription: ")
    assert "scripts/notify.py run" in text and (SKILL / "scripts" / ".env.example").is_file()


def test_a_command_that_works(notify):
    out = io.StringIO()
    result = notify.run_command([sys.executable, "-c", "print('step 1'); print('done')"], echo=out)
    assert result["ok"] and result["exit_code"] == 0 and result["last_output"] == ["step 1", "done"]
    assert out.getvalue().splitlines() == ["step 1", "done"]  # the user still sees the output
    assert notify.report("the build", result).startswith("✅ the build finished successfully in 0 s.")


def test_a_command_that_fails_reports_the_error(notify):
    code = "import sys; print('compiling'); print('ModuleNotFoundError: no module named x'); sys.exit(3)"
    result = notify.run_command([sys.executable, "-c", code], echo=None)
    assert not result["ok"] and result["exit_code"] == 3
    text = notify.report("the tests", result)
    assert "❌ the tests failed (exit code 3)" in text and "ModuleNotFoundError" in text
    assert notify.spoken("the tests", result) == "the tests failed. Check Telegram for the error."


def test_a_command_that_cannot_start(notify):
    result = notify.run_command(["/no/such/program", "x"], echo=None)
    assert result["exit_code"] is None and "couldn't start" in notify.report("x", result)


def test_durations_read_naturally(notify):
    assert notify.took(42) == "42 s" and notify.took(125) == "2 min 5 s" and notify.took(3720) == "1 h 2 min"


def test_telegram_needs_its_settings_and_never_shows_the_token(notify, monkeypatch):
    assert "TELEGRAM_BOT_TOKEN" in notify.send_telegram("hi", post=FakePost())["error"]
    monkeypatch.setenv("TELEGRAM_BOT_TOKEN", "123:SECRET")
    monkeypatch.setenv("TELEGRAM_CHAT_ID", "42")
    post = FakePost()
    notify.send_telegram("done", post=post)
    assert post.calls[0][0].endswith("/sendMessage") and post.calls[0][1] == {"chat_id": "42", "text": "done"}
    failed = notify.send_telegram("done", post=FakePost({"error": "HTTP 401: bot123:SECRET bad"}))
    assert "SECRET" not in failed["error"]


def test_the_call_speaks_telugu_twice_and_escapes_names(notify, monkeypatch):
    twiml = notify.call_twiml("build <main> & tests finished", "te-IN")
    assert "మీ పని అయిపోయింది" in twiml and 'language="te-IN"' in twiml
    assert twiml.count("build &lt;main&gt; &amp; tests finished") == 2 and twiml.endswith("<Hangup/></Response>")
    assert 'language="en-IN"' in notify.call_twiml("x", "fr-FR")  # unknown language: English


def test_phone_call_needs_twilio_and_rings_the_owner(notify, monkeypatch):
    assert "TWILIO_ACCOUNT_SID" in notify.phone_call("done", post=FakePost())["error"]
    for k, v in {"TWILIO_ACCOUNT_SID": "AC1", "TWILIO_AUTH_TOKEN": "tok", "TWILIO_FROM": "+1463",
                 "NOTIFY_PHONE": "+919876543210", "NOTIFY_LANGUAGE": "hi-IN"}.items():
        monkeypatch.setenv(k, v)
    post = FakePost({"sid": "CA1"})
    notify.phone_call("done", post=post)
    url, data, headers = post.calls[0]
    assert url.endswith("/Accounts/AC1/Calls.json") and data["To"] == "+919876543210"
    assert 'language="hi-IN"' in data["Twiml"] and headers["Authorization"].startswith("Basic ")


def test_setup_finds_the_chat_id(notify, monkeypatch):
    assert "@BotFather" in notify.find_chat_id(post=FakePost())
    monkeypatch.setenv("TELEGRAM_BOT_TOKEN", "123:SECRET")
    assert "press Start" in notify.find_chat_id(post=FakePost({"result": []}))
    found = notify.find_chat_id(post=FakePost({"result": [{"message": {"chat": {"id": 777}}}]}))
    assert found == "TELEGRAM_CHAT_ID=777"


def test_run_passes_on_the_commands_exit_code_and_calls_only_when_asked(notify, monkeypatch):
    sent, called = [], []
    monkeypatch.setattr(notify, "send_telegram", lambda text: sent.append(text) or {"ok": True})
    monkeypatch.setattr(notify, "phone_call", lambda text: called.append(text) or {"sid": "CA1"})
    code = notify.main(["run", "--name", "the job", "--", sys.executable, "-c", "import sys; sys.exit(2)"])
    assert code == 2 and "❌ the job failed (exit code 2)" in sent[0] and called == []
    assert notify.main(["run", "--call", "--name", "ok job", "--", sys.executable, "-c", "pass"]) == 0
    assert called == ["ok job finished successfully, in 0 s."]


def test_env_file_is_read_without_overriding_real_settings(notify, tmp_path, monkeypatch):
    spec = importlib.util.spec_from_file_location("notify_env", SKILL / "scripts" / "notify.py")
    mod = importlib.util.module_from_spec(spec)
    spec.loader.exec_module(mod)
    env_file = tmp_path / ".env"
    env_file.write_text("TELEGRAM_CHAT_ID=99  # my chat\n# comment\nNOTIFY_LANGUAGE='te-IN'\n", encoding="utf-8")
    monkeypatch.setenv("NOTIFY_LANGUAGE", "hi-IN")
    mod.load_env(env_file)
    import os

    assert os.environ["TELEGRAM_CHAT_ID"] == "99" and os.environ["NOTIFY_LANGUAGE"] == "hi-IN"
    monkeypatch.delenv("TELEGRAM_CHAT_ID")


def test_one_quoted_string_runs_in_the_shell(notify):
    result = notify.run_command(["echo first && echo second"], echo=None)
    assert result["ok"] and result["last_output"] == ["first", "second"]


def test_certificates_are_always_checked(notify):
    import ssl

    ctx = notify.tls_context()
    assert ctx.verify_mode == ssl.CERT_REQUIRED and ctx.check_hostname
