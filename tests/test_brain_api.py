"""Brain API tests: /brain/chat, contacts, memories (fake LLM, no keys, no network)."""

import pytest
from fastapi.testclient import TestClient

from app.agents.coordinator import CoordinatorBrain
from app.brain.memory import InMemoryStore, Memory
from app.brain.routes import ChatSessions, get_sessions
from app.brain.stub import StubBrain
from app.contracts import HANGUP
from app.db.call_store import MemoryCallStore
from app.main import app
from app.voice.container import build_container, get_container
from tests.fakes import SETTINGS, FakeSTT, FakeTelephony, FakeTTS
from tests.test_coordinator import FakeAgent, ScriptedLLM, call, say

KEY = {"X-API-Key": SETTINGS.api_key}


def make_client(brain, sessions=None):
    container = build_container(SETTINGS, store=MemoryCallStore(), brain=brain, telephony=FakeTelephony(),
                                stt=FakeSTT(), tts=FakeTTS())
    sessions = sessions or ChatSessions()
    app.dependency_overrides[get_container] = lambda: container
    app.dependency_overrides[get_sessions] = lambda: sessions
    return TestClient(app), sessions


@pytest.fixture(autouse=True)
def clear_overrides():
    yield
    app.dependency_overrides.clear()


def coordinator(*responses, agents=None):
    llm = ScriptedLLM(*responses)
    brain = CoordinatorBrain(llm=llm, agents=agents if agents is not None else [FakeAgent()],
                             owner_name="Hemanth", memory=Memory(InMemoryStore()))
    return brain, llm


# ---- auth ----------------------------------------------------------------------------------


def test_every_endpoint_needs_the_api_key():
    client, _ = make_client(StubBrain())
    for method, path in [("post", "/brain/chat"), ("delete", "/brain/chat/abcdef"), ("get", "/brain/contacts"),
                         ("post", "/brain/contacts"), ("get", "/brain/memories"), ("post", "/brain/memories"),
                         ("delete", "/brain/memories/x"), ("delete", "/brain/contacts/x")]:
        r = getattr(client, method)(path, headers={"X-API-Key": "wrong"})
        assert r.status_code == 401, (method, path)


# ---- chat ------------------------------------------------------------------------------------


def test_chat_creates_session_and_replies():
    client, _ = make_client(StubBrain())
    r = client.post("/brain/chat", json={"text": "hello"}, headers=KEY)
    assert r.status_code == 200
    body = r.json()
    assert body["reply"] == "You said: hello."
    assert body["session_id"].startswith("app_") and body["ended"] is False


def test_confirmation_works_across_requests():
    agent = FakeAgent()
    brain, llm = coordinator(
        call("ask_communication_agent", instruction="Call +919812345678, ask if free at 6"),
        say("Should I call him?"),
        call("confirm_action", confirmation_id="conf1", approved=True),
        say("Calling now."),
        agents=[agent])
    client, sessions = make_client(brain)
    first = client.post("/brain/chat", json={"text": "Ask +919812345678 if he's free at 6"}, headers=KEY).json()
    assert first["reply"] == "Should I call him?"
    second = client.post("/brain/chat", json={"text": "yes", "session_id": first["session_id"]}, headers=KEY).json()
    assert second == {"session_id": first["session_id"], "reply": "Calling now.", "ended": False}
    assert agent.confirmed == [("conf1", True)]
    history = llm.requests[2]["messages"]  # earlier turns were sent with the "yes"
    assert history[0].content == "Ask +919812345678 if he's free at 6"
    assert history[1].content == "Should I call him?"


def test_language_is_kept_per_session():
    brain, llm = coordinator(say("నమస్కారం"), say("సరే"))
    client, _ = make_client(brain)
    sid = client.post("/brain/chat", json={"text": "hi", "language": "te-IN"}, headers=KEY).json()["session_id"]
    client.post("/brain/chat", json={"text": "ok", "session_id": sid}, headers=KEY)
    assert all('"language": "Telugu"' in r["messages"][-1].content for r in llm.requests)


def test_client_session_id_is_validated():
    client, _ = make_client(StubBrain())
    assert client.post("/brain/chat", json={"text": "hi", "session_id": "my-phone-1"}, headers=KEY).json()[
        "session_id"] == "my-phone-1"
    assert client.post("/brain/chat", json={"text": "hi", "session_id": "../etc"}, headers=KEY).status_code == 422
    assert client.post("/brain/chat", json={"text": ""}, headers=KEY).status_code == 422


def test_hangup_ends_the_session():
    class ByeBrain(StubBrain):
        async def respond(self, ctx, history, user_text):
            yield "Bye!"
            yield HANGUP

    client, sessions = make_client(ByeBrain())
    body = client.post("/brain/chat", json={"text": "goodbye"}, headers=KEY).json()
    assert body["ended"] is True and body["reply"] == "Bye!"
    assert sessions._sessions == {}


def test_end_chat_and_session_limits():
    client, sessions = make_client(StubBrain())
    sid = client.post("/brain/chat", json={"text": "hi"}, headers=KEY).json()["session_id"]
    assert client.delete(f"/brain/chat/{sid}", headers=KEY).json() == {"ended": True}
    assert client.delete(f"/brain/chat/{sid}", headers=KEY).json() == {"ended": False}

    sessions.max_turns = 4
    sid = client.post("/brain/chat", json={"text": "1"}, headers=KEY).json()["session_id"]
    for t in "234":
        client.post("/brain/chat", json={"text": t, "session_id": sid}, headers=KEY)
    assert [t.text for t in sessions._sessions[sid].history] == ["3", "You said: 3.", "4", "You said: 4."]

    sessions.max_sessions = 2
    for _ in range(3):
        client.post("/brain/chat", json={"text": "x"}, headers=KEY)
    assert len(sessions._sessions) <= 2


# ---- contacts and memories ---------------------------------------------------------------


def test_contacts_crud():
    brain, _ = coordinator()
    client, _ = make_client(brain)
    r = client.post("/brain/contacts", json={"name": "Amma", "phone": "98123 45678", "relation": "mother",
                                             "aliases": ["అమ్మ"]}, headers=KEY)
    assert r.status_code == 200
    contact = r.json()["contact"]
    assert contact["phone"] == "+919812345678" and contact["aliases"] == ["అమ్మ"]
    client.post("/brain/contacts", json={"name": "Ravi", "phone": "+919000000001"}, headers=KEY)
    assert [x["name"] for x in client.get("/brain/contacts", headers=KEY).json()["contacts"]] == ["Amma", "Ravi"]

    assert client.post("/brain/contacts", json={"name": "X", "phone": "12345"}, headers=KEY).status_code == 422
    assert client.delete(f"/brain/contacts/{contact['id']}", headers=KEY).json() == {"deleted": contact["id"]}
    assert client.delete(f"/brain/contacts/{contact['id']}", headers=KEY).status_code == 404
    assert [x["name"] for x in client.get("/brain/contacts", headers=KEY).json()["contacts"]] == ["Ravi"]


def test_memories_crud_and_used_by_chat():
    brain, llm = coordinator(say("At 7 pm."))
    client, _ = make_client(brain)
    fact = client.post("/brain/memories", json={"text": "Amma takes her tablets at 7 pm."}, headers=KEY).json()[
        "memory"]
    assert [m["text"] for m in client.get("/brain/memories", headers=KEY).json()["memories"]] == [fact["text"]]

    client.post("/brain/chat", json={"text": "When does Amma take her tablets?"}, headers=KEY)
    assert "Amma takes her tablets at 7 pm." in llm.requests[0]["messages"][-1].content  # memory in context

    assert client.delete(f"/brain/memories/{fact['id']}", headers=KEY).json() == {"deleted": fact["id"]}
    assert client.delete(f"/brain/memories/{fact['id']}", headers=KEY).status_code == 404


def test_memory_endpoints_need_the_coordinator_brain():
    client, _ = make_client(StubBrain())
    r = client.get("/brain/contacts", headers=KEY)
    assert r.status_code == 501 and "CoordinatorBrain" in r.json()["detail"]


def test_api_key_check_is_constant_time_and_exact():
    """Same answer for a key that's almost right, empty, or not text the server expected."""
    import inspect

    from app.voice import routes

    assert "compare_digest" in inspect.getsource(routes.require_api_key)

    class S:
        api_key = "s3cret-key"

    class C:
        settings = S()

    routes.require_api_key("s3cret-key", C())  # the right key passes
    for wrong in ("s3cret-ke", "s3cret-keyy", "", "S3CRET-KEY", "s3cret-kéy"):
        with pytest.raises(routes.HTTPException):
            routes.require_api_key(wrong, C())
    S.api_key = ""  # no key configured: nothing gets in
    with pytest.raises(routes.HTTPException):
        routes.require_api_key("", C())
