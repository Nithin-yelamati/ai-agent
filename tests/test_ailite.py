"""AI Lite's brain before Gemini: what it may run, what it hands to Gemini, and offline."""

import asyncio
import types

import pytest

from app.agents.base import Tool, params
from app.contracts import CallContext
from app.desktop import ailite


@pytest.fixture(autouse=True)
def key(monkeypatch):
    monkeypatch.setenv("AILITE_KEY", "ailite-test")
    monkeypatch.delenv("AILITE_BRAIN", raising=False)
    monkeypatch.setattr("app.tools._shell.session_locked", lambda: False)
    monkeypatch.setattr(ailite, "ask_local_chat", lambda *a, **k: None)  # never the real laptop model


class Runner:
    def __init__(self, *names, confirm=()):
        self.tools = {n: Tool(n, "t", params(), lambda **kw: {}, confirm="Sure?" if n in confirm else None)
                      for n in names}
        self.ran = []

    async def _execute(self, call):
        self.ran.append((call.name, call.args))
        return {"when": "7:00 AM tomorrow"} if call.name == "set_alarm" else {"ok": True}


def primary(runner):
    async def respond(ctx, history, text):
        yield "(Gemini)"

    return types.SimpleNamespace(coordinator=runner, respond=respond, _get_pending=lambda cid: None, _inboxes={},
                                 call_llm=None, llm=None)


def struggling(brain):
    """As if Gemini just hit its limit: the brain goes first (online it otherwise waits behind Gemini)."""
    brain._struggling_until = brain.clock() + 60
    return brain


def ctx(language="en-IN", **kw):
    return CallContext(call_id="c1", direction="local", language=language, from_number="local", to_number="local",
                       **kw)


def say(brain, text, c=None):
    return asyncio.run(_collect(brain.respond(c or ctx(), [], text)))


async def _collect(gen):
    return [x async for x in gen]


@pytest.mark.parametrize("call, said, ok", [
    ({"tool": "set_alarm", "args": {"time": "07:00"}}, "set an alarm for 7 am", True),
    ({"tool": "set_volume", "args": {"level": 40}}, "volume 40 pe set karo", True),
    ({"tool": "get_weather", "args": {}}, "రేపు వాతావరణం ఎలా ఉంది", True),
    ({"tool": "change_volume", "args": {"by": -10}}, "volume thoda kam karo", True),
    ({"tool": "set_volume", "args": {"level": 100}}, "volume నలభైకి పెట్టు", False),  # 40 said in words
    ({"tool": "open_app", "args": {"name": "Browser"}}, "బాగున్నావా జార్విస్", False),  # "how are you"
    ({"tool": "get_weather", "args": {}}, "సూర్యుడు ఎంత దూరంలో ఉన్నాడు", False),  # a question
    ({"tool": "get_news", "args": {"topic": "world cup"}}, "who won the last world cup", False),
    ({"tool": "change_volume", "args": {"by": 20}}, "volume up by 10", False),  # not the step that was said
    ({"tool": "set_volume", "args": {"level": 40}}, "volume నలభైకి పెట్టు", True),  # 40 in Telugu words
    ({"tool": "set_volume", "args": {"level": 50}}, "set the volume to half", True),
    ({"tool": "set_volume", "args": {"level": 0}}, "volume zero karo", True),
    ({"tool": "get_news", "args": {}}, "aaj ki khabar sunao", True),
    ({"tool": "set_alarm", "args": {"time": "05:00"}}, "repu 5 ki nannu lepu", True),
    ({"tool": "open_app", "args": {"name": "Discord"}}, "fire up discord", True),
    ({"tool": "send_whatsapp", "args": {}}, "message amma", False),  # never the brain's alone
])
def test_believable(call, said, ok):
    assert (ailite.believable(call, said) is None) is ok


def test_simple_command_runs_through_jarvis_without_gemini():
    runner = Runner("set_alarm")
    brain = struggling(ailite.AILiteFirst(primary(runner),
                                          ask=lambda t, timeout: {"tool": "set_alarm", "args": {"time": "07:00"}}))
    assert say(brain, "set an alarm for 7 am") == ["Alarm set for 7:00 AM tomorrow."]
    assert runner.ran == [("set_alarm", {"time": "07:00"})]


def test_a_wrong_or_risky_choice_goes_to_gemini():
    runner = Runner("open_app", "shutdown_computer", confirm=("shutdown_computer",))
    wrong = struggling(ailite.AILiteFirst(primary(runner),
                                          ask=lambda t, timeout: {"tool": "open_app", "args": {"name": "x"}}))
    assert say(wrong, "బాగున్నావా జార్విస్") == ["(Gemini)"] and runner.ran == []
    asks = struggling(ailite.AILiteFirst(primary(runner),
                                         ask=lambda t, timeout: {"tool": "shutdown_computer", "args": {}}))
    assert say(asks, "shut down the laptop") == ["(Gemini)"] and runner.ran == []  # needs a yes: Gemini asks
    several = struggling(ailite.AILiteFirst(primary(runner), ask=lambda t, timeout: pytest.fail("brain asked")))
    assert say(several, "open youtube and then play music") == ["(Gemini)"]


def test_ai_lite_closed_or_switched_off_is_just_gemini(monkeypatch):
    runner = Runner("set_alarm")
    closed = struggling(ailite.AILiteFirst(primary(runner), ask=lambda t, timeout: None))
    assert say(closed, "set an alarm for 7 am") == ["(Gemini)"]
    monkeypatch.setenv("AILITE_BRAIN", "off")
    off = struggling(ailite.AILiteFirst(primary(runner), ask=lambda t, timeout: pytest.fail("brain asked")))
    assert say(off, "set an alarm for 7 am") == ["(Gemini)"]
    monkeypatch.delenv("AILITE_KEY")
    assert not ailite.brain_enabled()


def test_offline_the_brain_answers_with_a_fixed_sentence(monkeypatch):
    from app.desktop.offline import OfflineFallbackBrain

    runner = Runner("get_weather")
    brain = ailite.AILiteFirst(primary(runner), ask=lambda t, timeout: {"tool": "get_weather", "args": {}})

    async def offline():
        return False

    wrapped = OfflineFallbackBrain(brain, is_online=offline)
    out = asyncio.run(_collect(wrapped.respond(ctx("te-IN"), [], "రేపు వాతావరణం ఎలా ఉంది")))
    assert out == ["సరే, అయిపోయింది."] and runner.ran == [("get_weather", {})]  # no Gemini needed


def test_ask_brain_without_a_key_or_server_is_none(monkeypatch):
    monkeypatch.delenv("AILITE_KEY")
    assert ailite.ask_brain("set an alarm") is None
    monkeypatch.setenv("AILITE_KEY", "ailite-x")
    monkeypatch.setenv("AILITE_URL", "http://127.0.0.1:9")  # nothing listens there
    assert ailite.ask_brain("set an alarm", timeout=1) is None


def test_online_gemini_goes_first_until_it_struggles():
    from app.agents.coordinator import RATE_LIMITED

    runner = Runner("set_alarm")
    now = [100.0]
    replies = iter([RATE_LIMITED["en-IN"], "(Gemini)"])
    asked = []

    async def respond(ctx, history, text):
        yield next(replies)

    p = primary(runner)
    p.respond = respond
    brain = ailite.AILiteFirst(p, ask=lambda t, timeout: asked.append(t) or {"tool": "set_alarm",
                                                                             "args": {"time": "07:00"}},
                               clock=lambda: now[0])
    # Gemini first; it says "too many requests", so the brain does this same command at once
    assert say(brain, "set an alarm for 7 am") == ["Alarm set for 7:00 AM tomorrow."]
    assert asked == ["set an alarm for 7 am"]
    assert say(brain, "set an alarm for 7 am") == ["Alarm set for 7:00 AM tomorrow."]  # struggling: brain first
    now[0] += ailite.STRUGGLE_FOR + 1
    assert say(brain, "set an alarm for 7 am") == ["(Gemini)"]  # two minutes later: Gemini first again


def test_a_slow_gemini_turn_also_hands_over():
    runner = Runner("set_alarm")
    now = [0.0]

    async def respond(ctx, history, text):
        now[0] += ailite.SLOW_TURN + 1  # Gemini took 9 s
        yield "(Gemini)"

    p = primary(runner)
    p.respond = respond
    brain = ailite.AILiteFirst(p, ask=lambda t, timeout: None, clock=lambda: now[0])
    say(brain, "set an alarm for 7 am")
    assert brain.gemini_struggling()


def test_offline_allows_a_cold_brain():
    seen = []
    runner = Runner("set_alarm")
    brain = ailite.AILiteFirst(primary(runner), ask=lambda t, timeout: seen.append(timeout) or None)
    asyncio.run(brain.offline_reply(ctx(), "set an alarm for 7 am"))
    assert seen == [ailite.OFFLINE_TIMEOUT]  # 15 s: a cold model load (~6.5 s) still answers


def test_ai_lite_server_gets_its_own_settings_not_jarviss(monkeypatch, tmp_path):
    monkeypatch.chdir(tmp_path)
    (tmp_path / ".env").write_text("GEMINI_API_KEY=jarvis-key\nAILITE_KEY=ailite-x\n", encoding="utf-8")
    monkeypatch.setenv("GEMINI_API_KEY", "jarvis-key")
    monkeypatch.setenv("AILITE_HOME", "C:/somewhere")  # AI Lite reads this as ITS data folder
    monkeypatch.setenv("PATH", "C:/Windows")
    env = ailite.server_env()
    assert "GEMINI_API_KEY" not in env and "AILITE_HOME" not in env and "AILITE_KEY" not in env
    assert env["PATH"] == "C:/Windows"  # the rest of the environment stays


def test_ensure_server_starts_ai_lite_hidden_once(monkeypatch, tmp_path):
    import subprocess

    backend = tmp_path / "backend"
    (backend / "app").mkdir(parents=True)
    (backend / "app" / "main.py").write_text("")
    py = backend / ".venv" / "Scripts" / "python.exe"
    py.parent.mkdir(parents=True)
    py.write_text("")
    monkeypatch.setenv("AILITE_BACKEND", str(backend))
    monkeypatch.setattr("sys.platform", "win32")
    started = []
    up = iter([False, False, True])
    monkeypatch.setattr(ailite, "server_up", lambda timeout=2.0: next(up))
    monkeypatch.setattr(subprocess, "Popen", lambda cmd, **kw: started.append((cmd, kw)))
    monkeypatch.setattr("time.sleep", lambda s: None)
    assert ailite.ensure_server(wait=5)
    (cmd, kw), = started
    assert cmd[1:4] == ["-m", "uvicorn", "app.main:app"] and kw["cwd"] == backend
    assert kw["creationflags"] == getattr(subprocess, "CREATE_NO_WINDOW", 0) and "AILITE_KEY" not in kw["env"]


def test_ensure_server_does_nothing_without_a_backend_folder(monkeypatch):
    monkeypatch.delenv("AILITE_BACKEND", raising=False)
    monkeypatch.setattr(ailite, "server_up", lambda timeout=2.0: False)
    assert ailite.ensure_server() is False


def test_when_neither_can_do_it_gemini_says_why():
    from app.agents.coordinator import RATE_LIMITED

    async def respond(ctx, history, text):
        yield RATE_LIMITED["en-IN"]

    p = primary(Runner("set_alarm"))
    p.respond = respond
    brain = ailite.AILiteFirst(p, ask=lambda t, timeout: None)
    assert say(brain, "who won the last world cup") == [RATE_LIMITED["en-IN"]]


def test_the_brains_tool_failing_goes_to_the_main_ai_not_sorry():
    """18 Dec: 'Now open chat.' -> open_app 'Chat' -> 'Sorry, that didn't work'. The main AI tries instead."""
    runner = Runner("open_app")

    async def no_such_app(call):
        runner.ran.append((call.name, call.args))
        return {"error": "I couldn't find an app called 'Chat' on this laptop."}

    runner._execute = no_such_app
    brain = struggling(ailite.AILiteFirst(primary(runner),
                                          ask=lambda t, timeout: {"tool": "open_app", "args": {"name": "Chat"}}))
    assert say(brain, "open chat") == ["(Gemini)"] and runner.ran == [("open_app", {"name": "Chat"})]


def test_with_no_online_ai_the_laptops_model_talks_but_never_claims_a_deed():
    """The owner: 'it should use ailite brain when there is no online or free limit is used'. Not a command the
    brain can run: the local model answers in words instead of only 'today's free limit is used up'."""
    from app.agents.coordinator import OUT_FOR_TODAY

    runner = Runner("open_app")

    def down():
        async def respond(ctx, history, text):
            yield OUT_FOR_TODAY["en-IN"]

        return types.SimpleNamespace(coordinator=runner, respond=respond, _get_pending=lambda cid: None,
                                     _inboxes={}, call_llm=None, llm=None, owner_name="Jai")

    asked = []
    chat = lambda text, language, owner: asked.append((text, language, owner)) or "All good, sir. How can I help?"  # noqa: E731
    brain = ailite.AILiteFirst(down(), ask=lambda t, timeout: None, chat=chat)
    assert say(brain, "what's up") == ["All good, sir. How can I help?"]
    assert asked == [("what's up", "English", "Jai")]
    hindi = ailite.AILiteFirst(down(), ask=lambda t, timeout: None, chat=lambda *a: "मैं ठीक हूँ, सर।")
    assert say(hindi, "आप कैसे हो", ctx("hi-IN")) == ["मैं ठीक हूँ, सर।"]
    # Telugu: the laptop's model makes up words, so the plain message stays
    telugu = ailite.AILiteFirst(down(), ask=lambda t, timeout: None, chat=lambda *a: pytest.fail("asked"))
    assert say(telugu, "ఎలా ఉన్నావు", ctx("te-IN")) == [OUT_FOR_TODAY["en-IN"]]
    # a reply that claims something was done is never said: nothing was done
    liar = ailite.AILiteFirst(down(), ask=lambda t, timeout: None, chat=lambda *a: "I have opened WhatsApp.")
    assert say(liar, "open whatsapp chat") == [OUT_FOR_TODAY["en-IN"]]
    # no internet at all: the same
    offline = ailite.AILiteFirst(down(), ask=lambda t, timeout: None, chat=lambda *a: "I'm here, sir.")
    assert asyncio.run(offline.offline_reply(ctx(), "are you there")) == "I'm here, sir."
    # the brain's command still comes first
    runner2 = Runner("set_alarm")
    both = ailite.AILiteFirst(primary(runner2), ask=lambda t, timeout: {"tool": "set_alarm", "args": {"time": "07:00"}},
                              chat=lambda *a: pytest.fail("chat asked"))
    assert asyncio.run(both.offline_reply(ctx(), "set an alarm for 7 am")) == "Alarm set for 7:00 AM tomorrow."


def test_ask_local_chat_sends_a_short_request_to_the_laptops_model(monkeypatch):
    import json as js

    sent = {}

    class Reply:
        def __init__(self, data):
            self.data = data

        def read(self):
            return js.dumps(self.data).encode()

        def __enter__(self):
            return self

        def __exit__(self, *a):
            return False

    def urlopen(req, timeout):
        sent.update(url=req.full_url, body=js.loads(req.data), auth=req.headers["Authorization"], timeout=timeout)
        return Reply({"choices": [{"message": {"content": "<think>hmm</think> Hello sir."}}]})

    monkeypatch.undo()  # the real ask_local_chat (the fixture stubbed it)
    monkeypatch.setenv("AILITE_KEY", "ailite-test")
    monkeypatch.setattr(ailite.urllib.request, "urlopen", urlopen)
    assert ailite.ask_local_chat("hi", "Telugu", "Jai") == "Hello sir."
    assert sent["url"].endswith("/v1/chat/completions") and sent["body"]["model"] == "ollama"
    assert "Telugu" in sent["body"]["messages"][0]["content"] and sent["body"]["messages"][1]["content"] == "hi"
    assert sent["auth"] == "Bearer ailite-test"
    monkeypatch.delenv("AILITE_KEY")
    assert ailite.ask_local_chat("hi") is None
