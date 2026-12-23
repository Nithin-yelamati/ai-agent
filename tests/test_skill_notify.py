"""The notify-when-done agent skill (skills/notify-when-done): its script, with Telegram and Twilio faked."""

import importlib.util
import io
import os
import sys
import types
from pathlib import Path

import pytest

SKILL = Path(__file__).resolve().parents[1] / "skills" / "notify-when-done"
SETTINGS = ("TELEGRAM_BOT_TOKEN", "TELEGRAM_CHAT_ID", "TWILIO_ACCOUNT_SID", "TWILIO_AUTH_TOKEN",
            "TWILIO_FROM", "NOTIFY_PHONE", "NOTIFY_LANGUAGE")


@pytest.fixture
def notify(monkeypatch, tmp_path):
    spec = importlib.util.spec_from_file_location("notify_skill", SKILL / "scripts" / "notify.py")
    mod = importlib.util.module_from_spec(spec)
    spec.loader.exec_module(mod)
    for name in SETTINGS:
        monkeypatch.delenv(name, raising=False)
    monkeypatch.setattr(mod, "ENV_FILE", tmp_path / ".env")  # never touch a real .env in tests
    monkeypatch.setattr(mod, "LOCAL_ENV", tmp_path / "next-to-script.env")
    # a clock that stands still: starting Python takes 1-2 s on some laptops, and "in 0 s" failed there
    monkeypatch.setattr(mod, "time", types.SimpleNamespace(time=lambda: 1000.0, sleep=lambda s: None,
                                                           monotonic=lambda: 1000.0, strftime=mod.time.strftime))
    yield mod
    for name in SETTINGS:  # save_env sets os.environ directly
        os.environ.pop(name, None)


class FakePost:
    """Answers by Telegram/Twilio method name: {"sendMessage": {...}, "getUpdates": [first, second, ...]}."""

    def __init__(self, answers=None):
        self.calls, self.answers = [], answers or {}

    def __call__(self, url, data, headers=None, timeout=20, tries=2):
        self.calls.append((url, data, headers))
        method = url.rsplit("/", 1)[-1]
        answer = self.answers.get(method, {"ok": True})
        if isinstance(answer, list):
            return answer.pop(0) if len(answer) > 1 else answer[0]
        return answer

    def methods(self):
        return [url.rsplit("/", 1)[-1] for url, _, _ in self.calls]


def recorder():
    said = []
    return said, said.append


# ---- the skill folder ----------------------------------------------------------------------------


def test_skill_file_has_the_standard_header():
    text = (SKILL / "SKILL.md").read_text(encoding="utf-8")
    assert text.startswith("---\nname: notify-when-done\ndescription: ")
    assert "scripts/notify.py run" in text and (SKILL / "scripts" / ".env.example").is_file()


# ---- running the command -------------------------------------------------------------------------


def test_a_command_that_works(notify):
    out = io.BytesIO()
    result = notify.run_command([sys.executable, "-c", "print('step 1'); print('done')"], echo=out)
    assert result["ok"] and result["exit_code"] == 0 and result["last_output"] == ["step 1", "done"]
    assert out.getvalue().decode().splitlines() == ["step 1", "done"]  # the user still sees the output
    text = notify.report("the build", result)
    assert text.startswith("✅ the build finished successfully in 0 s (on ") and " in " in text


def test_a_command_that_fails_reports_the_error(notify):
    code = "import sys; print('compiling'); print('ModuleNotFoundError: no module named x'); sys.exit(3)"
    result = notify.run_command([sys.executable, "-c", code], echo=False)
    assert not result["ok"] and result["exit_code"] == 3
    text = notify.report("the tests", result)
    assert "❌ the tests failed (exit code 3)" in text and "ModuleNotFoundError" in text


def test_output_in_another_code_page_and_very_long_lines_are_handled(notify):
    code = "import sys; sys.stdout.buffer.write(b'caf\\xe9 ok\\n' + b'x' * 5000 + b'\\n')"
    result = notify.run_command([sys.executable, "-c", code], echo=False)
    assert result["ok"] and result["last_output"][0].startswith("caf") and len(result["last_output"][1]) == 300


def test_a_command_that_cannot_start(notify):
    result = notify.run_command(["/no/such/program", "x"], echo=False)
    assert result["exit_code"] is None and "couldn't start" in notify.report("x", result)


def test_one_quoted_string_runs_in_the_shell(notify):
    result = notify.run_command(["echo first && echo second"], echo=False)
    assert result["ok"] and result["last_output"] == ["first", "second"]


def test_no_command_goes_through_shell_true(notify):
    source = (SKILL / "scripts" / "notify.py").read_text(encoding="utf-8")
    assert "shell=True" not in source and "shell=" not in source.split("def run_command", 1)[1]


def test_settings_live_in_a_folder_of_your_own(notify, monkeypatch, tmp_path):
    monkeypatch.setenv("APPDATA", str(tmp_path / "Roaming"))  # Windows
    monkeypatch.setenv("XDG_CONFIG_HOME", str(tmp_path / "config"))  # macOS, Linux
    expected = tmp_path / ("Roaming" if os.name == "nt" else "config") / "notify-when-done"
    assert notify.settings_folder("notify-when-done") == expected


def test_saving_makes_the_settings_folder(notify, tmp_path):
    notify.save_env("TELEGRAM_CHAT_ID", "5", path=tmp_path / "new" / ".env")
    assert (tmp_path / "new" / ".env").read_text(encoding="utf-8") == "TELEGRAM_CHAT_ID=5\n"


def test_a_env_next_to_the_script_is_read_too(notify):
    notify.LOCAL_ENV.write_text("TELEGRAM_CHAT_ID=77\n", encoding="utf-8")
    notify.load_env()
    assert notify.env("TELEGRAM_CHAT_ID") == "77"


def test_durations_read_naturally(notify):
    assert notify.took(42) == "42 s" and notify.took(125) == "2 min 5 s" and notify.took(3720) == "1 h 2 min"


def test_the_call_speaks_the_news_in_the_calls_language(notify):
    ok = {"ok": True, "seconds": 125}
    assert notify.spoken("Training", ok, "en-IN") == "Training finished successfully, in 2 minutes 5 seconds."
    assert notify.spoken("Training", ok, "te-IN") == "Training విజయవంతంగా పూర్తయింది, 2 నిమిషాల 5 సెకన్లు పట్టింది."
    assert "सफलतापूर्वक" in notify.spoken("Training", {"ok": True, "seconds": 9}, "hi-IN")
    assert "ఫెయిల్" in notify.spoken("Training", {"ok": False, "seconds": 9}, "te-IN")


# ---- Telegram ------------------------------------------------------------------------------------


def test_telegram_needs_setup_first(notify):
    out = notify.send_telegram("hi", post=FakePost())
    kept = notify.ENV_FILE.parent / "notify.py"
    assert f'"{kept}" setup' in out["problem"]  # a copy that stays
    assert (notify.ENV_FILE.parent / "notify.py").read_bytes() == (SKILL / "scripts" / "notify.py").read_bytes()


def test_telegram_errors_are_explained_and_never_show_the_token(notify, monkeypatch):
    monkeypatch.setenv("TELEGRAM_BOT_TOKEN", "123:SECRET")
    monkeypatch.setenv("TELEGRAM_CHAT_ID", "42")
    post = FakePost()
    notify.send_telegram("done", post=post)
    assert post.calls[0][0].endswith("/sendMessage") and post.calls[0][1] == {"chat_id": "42", "text": "done"}
    cases = {
        401: ({"description": "Unauthorized"}, "bot token is wrong"),
        400: ({"description": "Bad Request: chat not found"}, "chat id is wrong"),
        403: ({"description": "Forbidden: bot was blocked by the user"}, "press Start"),
        409: ({"description": "Conflict"}, "Another program"),
    }
    for status, (detail, words) in cases.items():
        out = notify.send_telegram("x", post=FakePost({"sendMessage": {
            "error": f"HTTP {status}: bot123:SECRET", "status": status, "detail": detail}}))
        assert words in out["problem"] and "SECRET" not in out["error"] + out["problem"]
    offline = notify.send_telegram("x", post=FakePost({"sendMessage": {"error": "no connection (x)", "status": 0}}))
    assert "internet" in offline["problem"]


# ---- phone calls ---------------------------------------------------------------------------------


def test_the_call_speaks_telugu_twice_and_escapes_names(notify):
    twiml = notify.call_twiml("build <main> & tests finished", "te-IN")
    assert "మీ పని అయిపోయింది" in twiml and 'language="te-IN"' in twiml
    assert twiml.count("build &lt;main&gt; &amp; tests finished") == 2 and twiml.endswith("<Hangup/></Response>")
    assert 'language="en-IN"' in notify.call_twiml("x", "fr-FR")  # unknown language: English


def twilio(monkeypatch, lang="hi-IN"):
    for k, v in {"TWILIO_ACCOUNT_SID": "AC1", "TWILIO_AUTH_TOKEN": "tok123", "TWILIO_FROM": "+14632822765",
                 "NOTIFY_PHONE": "+919876543210", "NOTIFY_LANGUAGE": lang}.items():
        monkeypatch.setenv(k, v)


def test_phone_call_needs_twilio_and_rings_the_owner(notify, monkeypatch):
    assert "TWILIO_ACCOUNT_SID" in notify.phone_call("done", post=FakePost())["problem"]
    twilio(monkeypatch)
    post = FakePost({"Calls.json": {"sid": "CA1"}})
    notify.phone_call("done", post=post)
    url, data, headers = post.calls[0]
    assert url.endswith("/Accounts/AC1/Calls.json") and data["To"] == "+919876543210"
    assert 'language="hi-IN"' in data["Twiml"] and headers["Authorization"].startswith("Basic ")


def test_twilio_errors_are_explained(notify, monkeypatch):
    twilio(monkeypatch)
    for code, words in {21219: "verified numbers", 21215: "Geo permissions", 20003: "Auth Token is wrong"}.items():
        out = notify.phone_call("x", post=FakePost({"Calls.json": {
            "error": "HTTP 400: tok123", "status": 400, "detail": {"code": code}}}))
        assert words in out["problem"] and "tok123" not in out["error"]


# ---- setup and test ------------------------------------------------------------------------------


def test_setup_waits_for_hi_and_saves_the_chat_id(notify, monkeypatch):
    monkeypatch.setenv("TELEGRAM_BOT_TOKEN", "123:SECRET")
    notify.ENV_FILE.write_text("# my settings\nTELEGRAM_BOT_TOKEN=123:SECRET\nTELEGRAM_CHAT_ID=\n", encoding="utf-8")
    post = FakePost({"getMe": {"result": {"username": "nithin_jobs_bot"}},
                     "getUpdates": [{"result": []}, {"result": [{"message": {"chat": {"id": 777}}}]}]})
    said, say = recorder()
    assert notify.setup(post=post, sleep=lambda s: None, say=say) == 0
    saved = notify.ENV_FILE.read_text()
    assert "TELEGRAM_CHAT_ID=777" in saved and "# my settings" in saved and saved.count("TELEGRAM_CHAT_ID") == 1
    assert post.methods() == ["getMe", "getUpdates", "getUpdates", "sendMessage"]  # hello sent
    assert any("@nithin_jobs_bot" in s for s in said) and "Connected" in said[-1]


def test_setup_explains_a_wrong_token_or_no_message(notify, monkeypatch):
    monkeypatch.setenv("TELEGRAM_BOT_TOKEN", "123:SECRET")
    said, say = recorder()
    bad = FakePost({"getMe": {"error": "HTTP 401", "status": 401, "detail": {}}})
    assert notify.setup(post=bad, say=say) == 1 and "bot token is wrong" in said[-1]
    said, say = recorder()
    quiet = FakePost({"getMe": {"result": {"username": "b"}}, "getUpdates": {"result": []}})
    assert notify.setup(post=quiet, wait_seconds=0, sleep=lambda s: None, say=say) == 1
    assert "Jarvis" in said[-1]


def test_setup_asks_for_the_token_and_saves_it(notify, monkeypatch):
    token = "555555555:AAE" + "N" * 32  # pasted with spaces around it
    monkeypatch.setattr(notify, "ask", lambda prompt, secret=False: f"  {token} ")
    post = FakePost({"getMe": {"result": {"username": "b"}},
                     "getUpdates": {"result": [{"message": {"chat": {"id": 9}}}]}})
    said, say = recorder()
    assert notify.setup(post=post, say=say) == 0
    saved = notify.ENV_FILE.read_text()
    assert f"TELEGRAM_BOT_TOKEN={token}\n" in saved and "TELEGRAM_CHAT_ID=9" in saved
    assert not any("NNNN" in s for s in said)  # the token is never printed


def test_setup_refuses_a_paste_that_is_not_a_token(notify, monkeypatch):
    monkeypatch.setattr(notify, "ask", lambda prompt, secret=False: "python notify.py setup")
    said, say = recorder()
    assert notify.setup(post=FakePost(), say=say) == 1 and "doesn't look like a bot token" in said[-1]
    assert not notify.ENV_FILE.exists()


def test_setup_without_a_token_and_no_keyboard_says_where_to_put_it(notify, monkeypatch):
    monkeypatch.setattr(notify, "ask", lambda prompt, secret=False: "")
    said, say = recorder()
    assert notify.setup(post=FakePost(), say=say) == 1 and "TELEGRAM_BOT_TOKEN" in said[-1]


def test_setup_when_already_connected_just_says_hello(notify, monkeypatch):
    monkeypatch.setenv("TELEGRAM_BOT_TOKEN", "123:SECRET")
    monkeypatch.setenv("TELEGRAM_CHAT_ID", "42")
    post = FakePost({"getMe": {"result": {"username": "b"}}})
    said, say = recorder()
    assert notify.setup(post=post, say=say) == 0 and post.methods() == ["getMe", "sendMessage"]


def test_test_command_checks_messages_and_calls(notify, monkeypatch):
    monkeypatch.setenv("TELEGRAM_BOT_TOKEN", "123:SECRET")
    monkeypatch.setenv("TELEGRAM_CHAT_ID", "42")
    twilio(monkeypatch, lang="te-IN")
    said, say = recorder()
    post = FakePost({"Calls.json": {"sid": "CA1"}})
    assert notify.test(True, post=post, say=say) == 0
    assert said == ["Telegram: ✓ sent", "Call: ✓ ringing +919876543210"]
    assert "విజయవంతంగా" in post.calls[1][1]["Twiml"]


# ---- the command line ----------------------------------------------------------------------------


def test_run_passes_on_the_commands_exit_code_and_calls_only_when_asked(notify, monkeypatch):
    sent, called = [], []
    monkeypatch.setattr(notify, "load_env", lambda path=None: None)
    monkeypatch.setattr(notify, "send_telegram", lambda text: sent.append(text) or {"ok": True})
    monkeypatch.setattr(notify, "phone_call", lambda text: called.append(text) or {"sid": "CA1"})
    code = notify.main(["run", "--name", "the job", "--", sys.executable, "-c", "import sys; sys.exit(2)"])
    assert code == 2 and "❌ the job failed (exit code 2)" in sent[0] and called == []
    assert notify.main(["run", "--call", "--name", "ok job", "--", sys.executable, "-c", "pass"]) == 0
    assert called == ["ok job finished successfully, in 0 seconds."]


def test_quick_successes_can_stay_quiet_but_failures_never_do(notify, monkeypatch):
    sent = []
    monkeypatch.setattr(notify, "load_env", lambda path=None: None)
    monkeypatch.setattr(notify, "send_telegram", lambda text: sent.append(text) or {"ok": True})
    notify.main(["run", "--min-seconds", "60", "--", sys.executable, "-c", "pass"])
    assert sent == []
    notify.main(["run", "--min-seconds", "60", "--", sys.executable, "-c", "import sys; sys.exit(1)"])
    assert len(sent) == 1 and "failed" in sent[0]


def test_env_file_is_read_without_overriding_real_settings(notify, tmp_path, monkeypatch):
    env_file = tmp_path / "other.env"
    env_file.write_text("\ufeffTELEGRAM_CHAT_ID=99  # my chat\n# comment\nNOTIFY_LANGUAGE='te-IN'\nTWILIO_FROM=\n",
                        encoding="utf-8")
    monkeypatch.setenv("NOTIFY_LANGUAGE", "hi-IN")
    notify.load_env(env_file)
    assert os.environ["TELEGRAM_CHAT_ID"] == "99" and os.environ["NOTIFY_LANGUAGE"] == "hi-IN"
    assert "TWILIO_FROM" not in os.environ  # empty values don't count as set


def test_certificates_are_always_checked(notify):
    import ssl

    ctx = notify.tls_context()
    assert ctx.verify_mode == ssl.CERT_REQUIRED and ctx.check_hostname


def test_setup_keeps_only_the_token_from_a_messy_paste(notify):
    messy = "python notify.py setup\x1a\x1a 123456789:AAF" + "x" * 32 + " "
    assert notify.bot_token(messy) == "123456789:AAF" + "x" * 32
    assert notify.bot_token("python notify.py setup") == ""


def test_a_program_named_by_its_folder_path_is_found_without_exe(notify, monkeypatch, tmp_path):
    exe = tmp_path / ".venv" / "Scripts" / "python.exe"
    exe.parent.mkdir(parents=True)
    exe.write_bytes(b"")
    monkeypatch.chdir(tmp_path)
    monkeypatch.setattr(notify.shutil, "which", lambda name: None)  # like Python 3.10 on Windows
    monkeypatch.setenv("PATHEXT", ".com;.exe;.bat;.cmd")
    assert notify.find_program(".venv/Scripts/python") == str(exe)
    assert notify.find_program(".venv/Scripts/nothing") is None and notify.find_program("nothing") is None


# ---- the first errors, "still running", messages kept when offline ---------------------------------


def test_a_failure_shows_the_first_errors_even_when_they_scrolled_away(notify):
    script = ("import sys\nprint('Traceback (most recent call last):')\n"
              "print('ValueError: the model file is missing')\n"
              "for i in range(20): print('cleaning up', i)\nsys.exit(2)")
    result = notify.run_command([sys.executable, "-c", script], echo=False)
    text = notify.report("training", result)
    assert "First errors:\nTraceback (most recent call last):\nValueError: the model file is missing" in text
    assert text.index("First errors") < text.index("Last lines") and "cleaning up 19" in text


def test_a_success_has_no_error_section_and_harmless_words_are_not_errors(notify):
    result = notify.run_command([sys.executable, "-c", "print('10 passed, 0 failed'); print('no errors found')"],
                                echo=False)
    assert result["error_lines"] == [] and "First errors" not in notify.report("x", result)


def test_offline_messages_are_kept_and_sent_late_with_the_next_one(notify, monkeypatch):
    monkeypatch.setenv("TELEGRAM_BOT_TOKEN", "1:T")
    monkeypatch.setenv("TELEGRAM_CHAT_ID", "42")
    offline = FakePost({"sendMessage": {"error": "no connection (x)", "status": 0}})
    first = notify.deliver("✅ the build finished", post=offline)
    assert "kept" in first["problem"] and notify.outbox().is_file()
    online = FakePost()
    assert "error" not in notify.deliver("✅ the tests finished", post=online)
    texts = [data["text"] for _, data, _ in online.calls]
    assert texts[0].startswith("📬 Sent late") and "the build finished" in texts[0]
    assert texts[1] == "✅ the tests finished"
    assert not notify.outbox().exists()


def test_a_wrong_token_is_not_kept_for_later(notify, monkeypatch):
    monkeypatch.setenv("TELEGRAM_BOT_TOKEN", "1:T")
    monkeypatch.setenv("TELEGRAM_CHAT_ID", "42")
    notify.deliver("x", post=FakePost({"sendMessage": {"error": "HTTP 401", "status": 401, "detail": {}}}))
    assert not notify.outbox().exists()


def test_still_running_messages_come_until_the_job_ends(notify, monkeypatch):
    import threading as real_threading

    monkeypatch.setenv("TELEGRAM_BOT_TOKEN", "1:T")
    monkeypatch.setenv("TELEGRAM_CHAT_ID", "42")
    post = FakePost()
    stop = notify.start_pings("training", 30, post=post, unit=0.002)  # 30 "minutes" of 2 ms
    real_threading.Event().wait(0.3)
    stop.set()
    count = len(post.calls)
    real_threading.Event().wait(0.1)
    assert count >= 2 and len(post.calls) <= count + 1
    assert post.calls[0][1]["text"].startswith("⏳ training is still running: 30 min so far")


def test_setup_input_that_ends_at_once_is_no_crash(notify, monkeypatch):
    """On Windows an empty input (an agent running setup) says it's a keyboard, then ends at once."""
    monkeypatch.setattr(notify, "can_type", lambda: True)  # it looked like a keyboard
    monkeypatch.setattr("builtins.input", lambda prompt="": (_ for _ in ()).throw(EOFError))
    monkeypatch.setattr(notify.getpass, "getpass", lambda prompt="": (_ for _ in ()).throw(EOFError))
    assert notify.ask("token: ", secret=True) == "" and notify.ask("number: ") == ""


def test_nobody_at_the_keyboard_means_no_question_is_asked(notify, monkeypatch):
    monkeypatch.setattr(notify, "can_type", lambda: False)
    monkeypatch.setattr(notify.getpass, "getpass", lambda prompt="": pytest.fail("it would wait forever"))
    assert notify.ask("token: ", secret=True) == ""
