"""ai-phone-caller skill (Nithin): conversation, TwiML, signed webhooks, Twilio calls, dry run."""

import importlib.util
import io
import json
import sys
import threading
import urllib.parse
import urllib.request
from pathlib import Path

import pytest

SCRIPT = Path(__file__).resolve().parents[1] / "skills" / "ai-phone-caller" / "scripts" / "caller.py"
spec = importlib.util.spec_from_file_location("caller", SCRIPT)
caller = importlib.util.module_from_spec(spec)
sys.modules["caller"] = caller
spec.loader.exec_module(caller)


@pytest.fixture(autouse=True)
def clean_env(monkeypatch, tmp_path):
    for key in ("TWILIO_ACCOUNT_SID", "TWILIO_AUTH_TOKEN", "TWILIO_FROM", "CALLER_OWNER_NAME", "CALLER_LANGUAGE",
                "REMIND_FROM_NAME", "GEMINI_API_KEY", "GEMINI_MODEL", "PUBLIC_URL", "TELEGRAM_BOT_TOKEN",
                "TELEGRAM_CHAT_ID"):
        monkeypatch.delenv(key, raising=False)
    monkeypatch.setattr(caller, "ENV_FILE", tmp_path / ".env")
    monkeypatch.setattr(caller, "RESULTS", tmp_path / "calls")


def convo(questions=("Did you eat?", "Did you reach home?"), language="en-IN", llm=None, task=""):
    return caller.Conversation(task, list(questions), language, "Nithin", llm=llm)


# ---- conversation ----

def test_fixed_questions_flow():
    c = convo()
    assert c.opening() == "Hello! This is an AI assistant calling on behalf of Nithin. Did you eat?"
    assert c.hear("yes, rice") == ("Did you reach home?", False)
    text, end = c.hear(" reached   home ")
    assert end and text == "Thank you! I'll let Nithin know. Bye!"
    assert c.answers == {"Did you eat?": "yes, rice", "Did you reach home?": "reached home"}


def test_silence_asks_once_more_then_gives_up():
    c = convo(["Did you eat?"])
    c.opening()
    text, end = c.silence()
    assert not end and text == "Sorry, I couldn't hear you. Did you eat?"
    text, end = c.silence()
    assert end and "busy" in text and c.turns[-2] == {"role": "person", "text": "(no answer)"}


def test_an_answer_after_a_retry_resets_the_retry():
    c = convo()
    c.opening()
    c.silence()
    c.hear("yes")
    assert not c.silence()[1]  # the next question gets its own second chance


def test_task_alone_becomes_the_question_and_telugu_words():
    c = caller.Conversation("మందులు వేసుకున్నారా?", [], "te-IN", "నితిన్")
    assert c.opening().startswith("నమస్కారం! నేను నితిన్ తరఫున")
    assert c.hear("వేసుకున్నాను")[1] and c.answers == {"మందులు వేసుకున్నారా?": "వేసుకున్నాను"}


def test_at_most_six_questions():
    assert len(convo([f"q{i}" for i in range(9)]).questions) == 6


def test_ai_mode_follows_the_model_and_ends_when_done():
    replies = iter([
        json.dumps({"say": "Are you free at 6 today?", "done": False}),
        json.dumps({"say": "Great, I'll tell Nithin. Bye!", "done": True, "answers": {"free at 6": "yes"}}),
    ])
    prompts = []

    def llm(prompt):
        prompts.append(prompt)
        return next(replies)

    c = convo([], llm=llm, task="Ask Hemanth if he is free at 6")
    assert c.opening().endswith("Are you free at 6 today?")
    text, end = c.hear("who is this?")
    assert end and text == "Great, I'll tell Nithin. Bye!" and c.answers == {"free at 6": "yes"}
    assert "Ask Hemanth if he is free at 6" in prompts[1] and "Them: who is this?" in prompts[1]
    assert "Speak English only" in prompts[0] and "OTP" in prompts[0]


def test_ai_mode_bad_reply_ends_politely():
    c = convo([], llm=lambda p: "not json", task="anything")
    text = c.opening()
    assert c.done and "went wrong" in text


def test_ai_mode_stops_after_the_turn_limit():
    more = json.dumps({"say": "more?", "done": False})
    c = caller.Conversation("t", [], "en-IN", "N", llm=lambda p: more, max_turns=2)
    c.opening()
    text, end = c.hear("a")
    assert not end
    text, end = c.hear("b")
    assert end and text == "Thank you! I'll let N know. Bye!"


@pytest.mark.parametrize("raw, ok", [('{"say": "hi", "done": false}', True), ('```json\n{"say":"x"}\n```', True),
                                     ("{}", False), ("", False), ("{broken", False)])
def test_parse_json_reply(raw, ok):
    assert (caller.parse_json_reply(raw) is not None) == ok


# ---- TwiML ----

def test_gather_and_hangup_xml_escape_and_use_the_language():
    xml = caller.gather_xml("Tom & Jerry?", "hi-IN", "https://x/answer?k=a&b", "https://x/silence?k=a")
    assert 'language="hi-IN"' in xml and "Google.hi-IN-Chirp3-HD-Charon" in xml
    assert "Tom &amp; Jerry?" in xml and 'action="https://x/answer?k=a&amp;b"' in xml
    assert xml.endswith('<Redirect method="POST">https://x/silence?k=a</Redirect></Response>')
    assert caller.hangup_xml("Bye", "en-IN").endswith("</Say><Hangup/></Response>")


# ---- small helpers ----

@pytest.mark.parametrize("raw, out", [("+91 98765 43210", "+919876543210"), ("9876543210", None), ("+0123", None)])
def test_phone_number(raw, out):
    assert caller.phone_number(raw) == out


@pytest.mark.parametrize("raw, out", [("te", "te-IN"), ("Hindi", "hi-IN"), ("en-IN", "en-IN"), ("fr-FR", "en-IN")])
def test_language_aliases(raw, out):
    assert caller.language_or_default(raw) == out


def test_tunnel_url_pattern():
    line = "2026-12-28 INF |  https://quiet-river-1234.trycloudflare.com  |"
    assert caller.TUNNEL_URL.search(line).group(0) == "https://quiet-river-1234.trycloudflare.com"


# ---- signed webhooks ----

def test_signature_matches_twilios_published_example():
    # From Twilio's security docs ("Validating Requests are coming from Twilio").
    params = {"CallSid": "CA1234567890ABCDE", "Caller": "+12349013030", "Digits": "1234",
              "From": "+12349013030", "To": "+18005551212"}
    sig = caller.twilio_signature("12345", "https://mycompany.com/myapp.php?foo=1&bar=2", params)
    assert sig == "0/KCTR6DLpKmkAf8muzZqo1nDgQ="
    assert sig != caller.twilio_signature("12345", "https://mycompany.com/myapp.php?foo=1&bar=3", params)
    assert sig != caller.twilio_signature("54321", "https://mycompany.com/myapp.php?foo=1&bar=2", params)


def server_for(c, token="tok"):
    s = caller.CallServer(c, token)
    s.base = "https://abc.trycloudflare.com"
    return s


def signed(s, step, params):
    path = f"/{step}?k={s.key}"
    return path, params, caller.twilio_signature(s.auth_token, s.base + path, params)


def test_call_server_runs_a_whole_call():
    s = server_for(convo())
    code, body = s.respond(*signed(s, "start", {"CallSid": "CA1"}))
    assert code == 200 and "Did you eat?" in body and "<Gather" in body and f"/answer?k={s.key}" in body
    code, body = s.respond(*signed(s, "answer", {"SpeechResult": "yes", "Confidence": "0.9"}))
    assert "Did you reach home?" in body
    code, body = s.respond(*signed(s, "answer", {"SpeechResult": ""}))  # empty speech = silence
    assert "couldn't hear" in body
    code, body = s.respond(*signed(s, "answer", {"SpeechResult": "yes, home"}))
    assert "<Hangup/>" in body
    code, _ = s.respond(*signed(s, "status", {"CallStatus": "completed"}))
    assert code == 200 and s.finished.is_set() and s.status == "completed"


def test_call_server_refuses_strangers():
    s = server_for(convo())
    path, params, sig = signed(s, "start", {"CallSid": "CA1"})
    assert s.respond(path, params, "forged")[0] == 403
    assert s.respond("/start?k=wrong", params, sig)[0] == 404
    assert s.respond(path, {"CallSid": "CA2"}, sig)[0] == 403  # fields changed after signing
    assert s.respond(f"/nope?k={s.key}", {}, caller.twilio_signature("tok", s.base + f"/nope?k={s.key}", {}))[0] == 404


def test_call_server_over_real_http():
    s = server_for(convo(["Did you eat?"]))
    port = s.serve()
    try:
        path, params, sig = signed(s, "start", {"CallSid": "CA1"})
        req = urllib.request.Request(f"http://127.0.0.1:{port}{path}", data=urllib.parse.urlencode(params).encode(),
                                     headers={"X-Twilio-Signature": sig})
        with urllib.request.urlopen(req, timeout=5) as resp:
            assert resp.status == 200 and resp.headers["Content-Type"].startswith("text/xml")
            assert "Did you eat?" in resp.read().decode()
    finally:
        s.stop()


# ---- Twilio REST, results ----

def test_start_call_sends_the_webhooks_and_limits(monkeypatch):
    monkeypatch.setenv("TWILIO_ACCOUNT_SID", "AC1")
    monkeypatch.setenv("TWILIO_AUTH_TOKEN", "secret")
    monkeypatch.setenv("TWILIO_FROM", "+15550001111")
    seen = {}

    def request(url, data=None, headers=None, json_body=None):
        seen.update(url=url, data=data, headers=headers)
        return {"sid": "CA9", "status": "queued"}

    out = caller.start_call("+919876543210", "https://t/start?k=1", "https://t/status?k=1", request)
    assert out == {"sid": "CA9", "status": "queued"}
    assert seen["url"].endswith("/Accounts/AC1/Calls.json") and seen["data"]["Url"] == "https://t/start?k=1"
    assert seen["data"]["TimeLimit"] == str(caller.CALL_LIMIT) and seen["headers"]["Authorization"].startswith("Basic ")


def test_start_call_explains_twilio_errors_without_leaking_the_token(monkeypatch):
    monkeypatch.setenv("TWILIO_AUTH_TOKEN", "supersecret")
    out = caller.start_call("+91", "u", "s", lambda *a, **k: {"error": "HTTP 400", "status": 400,
                                                               "detail": {"code": 21219}})
    assert "verified numbers" in out["error"]
    out = caller.start_call("+91", "u", "s", lambda *a, **k: {"error": "HTTP 500 supersecret", "status": 500})
    assert "supersecret" not in out["error"]


def test_gemini_reads_the_text(monkeypatch):
    monkeypatch.setenv("GEMINI_API_KEY", "k")
    seen = {}

    def request(url, json_body=None, headers=None, **kw):
        seen.update(url=url, body=json_body, headers=headers)
        return {"candidates": [{"content": {"parts": [{"text": '{"say":"hi"}'}]}}]}

    assert caller.gemini("hello", request) == '{"say":"hi"}'
    assert seen["url"].endswith(":generateContent") and "key" not in seen["url"]  # never in the URL
    assert seen["headers"] == {"x-goog-api-key": "k"} and seen["body"]["contents"][0]["parts"][0]["text"] == "hello"
    assert caller.gemini("x", lambda *a, **k: {"error": "boom"}) == ""


def test_summary_save_and_telegram(monkeypatch):
    c = convo(["Did you eat?"])
    c.opening()
    c.hear("yes")
    text = caller.summary_text("+919876543210", "completed", c, "Did you eat?")
    assert text.splitlines()[0] == "📞 Call to +91••••••3210: completed" and "• Did you eat?: yes" in text
    path = caller.save_result("+919876543210", "completed", c, "Did you eat?")
    data = json.loads(path.read_text(encoding="utf-8"))
    assert data["to"] == "+91••••••3210" and data["answers"] == {"Did you eat?": "yes"}
    assert caller.send_telegram("x") is False
    monkeypatch.setenv("TELEGRAM_BOT_TOKEN", "t")
    monkeypatch.setenv("TELEGRAM_CHAT_ID", "1")
    assert caller.send_telegram("x", lambda url, data=None, **k: {"ok": True}) is True


def test_nobody_talked_summary():
    c = convo()
    c.opening()
    assert "Nobody talked." in caller.summary_text("+919876543210", "no-answer", c, "")


# ---- commands ----

def run(argv, stdin=""):
    out = io.StringIO()
    old_in, old_out = sys.stdin, sys.stdout
    sys.stdin, sys.stdout = io.StringIO(stdin), out
    try:
        code = caller.main(argv)
    finally:
        sys.stdin, sys.stdout = old_in, old_out
    return code, out.getvalue()


def test_dry_run_plays_the_call_in_the_terminal(monkeypatch):
    monkeypatch.setattr(caller, "load_env", lambda paths=None: None)
    monkeypatch.setenv("CALLER_OWNER_NAME", "Nithin")
    code, out = run(["call", "--to", "+919876543210", "--question", "Did you eat?", "--language", "en",
                     "--dry-run"], stdin="\nyes\n")
    assert code == 0
    assert "AI: Hello! This is an AI assistant calling on behalf of Nithin. Did you eat?" in out
    assert "Them: (silence)" in out and "couldn't hear" in out and "• Did you eat?: yes" in out


def test_call_needs_a_reason_numbers_and_limits(monkeypatch):
    monkeypatch.setattr(caller, "load_env", lambda paths=None: None)
    assert run(["call", "--to", "98765", "--task", "x", "--dry-run"])[0] == 2
    many = sum((["--to", f"+9198765432{i:02d}"] for i in range(6)), [])
    code, out = run(["call", *many, "--task", "x"])
    assert code == 2 and "not for campaigns" in out
    code, out = run(["call", "--to", "+919876543210", "--dry-run"])
    assert code == 2 and "--task" in out
    code, out = run(["call", "--to", "+919876543210", "--task", "x", "--ai", "--dry-run"])
    assert code == 2 and "GEMINI_API_KEY" in out


def test_real_call_stops_when_not_set_up(monkeypatch):
    monkeypatch.setattr(caller, "load_env", lambda paths=None: None)
    monkeypatch.setattr(caller, "find_cloudflared", lambda: None)
    code, out = run(["call", "--to", "+919876543210", "--task", "x"])
    assert code == 1 and "TWILIO_ACCOUNT_SID isn't set" in out and "cloudflared" in out


def test_one_call_end_to_end_with_fake_twilio(monkeypatch):
    """The whole real-call path with Twilio faked: webhooks hit our server as Twilio would."""
    monkeypatch.setenv("TWILIO_ACCOUNT_SID", "AC1")
    monkeypatch.setenv("TWILIO_AUTH_TOKEN", "tok")
    monkeypatch.setenv("TWILIO_FROM", "+15550001111")
    monkeypatch.setenv("PUBLIC_URL", "https://example.test")
    c = convo(["Did you eat?"])

    def fake_twilio(url, data=None, headers=None, json_body=None):
        if url.endswith("/Calls.json"):
            def play():
                start, status = data["Url"], data["StatusCallback"]
                server = caller_server[0]
                for step_url, params in ((start, {"CallSid": "CA1"}),
                                         (start.replace("/start", "/answer"), {"SpeechResult": "yes"}),
                                         (status, {"CallStatus": "completed"})):
                    path = step_url.replace("https://example.test", "")
                    server.respond(path, params, caller.twilio_signature("tok", step_url, params))
            threading.Timer(0.1, play).start()
            return {"sid": "CA1", "status": "queued"}
        return {"status": "in-progress"}

    caller_server = []
    real_init = caller.CallServer.__init__

    def remember(self, *a, **k):
        real_init(self, *a, **k)
        caller_server.append(self)

    monkeypatch.setattr(caller.CallServer, "__init__", remember)
    out = io.StringIO()
    monkeypatch.setattr(sys, "stdout", out)
    assert caller.one_call("+919876543210", c, "Did you eat?", fake_twilio) == 0
    assert "completed" in out.getvalue() and "• Did you eat?: yes" in out.getvalue()
    assert list(caller.RESULTS.glob("*.json"))
