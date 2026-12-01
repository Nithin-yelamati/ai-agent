"""Memory tests: contacts, facts, the Coordinator's memory tools and free context (no API key)."""

import asyncio

from app.agents.base import Task, ToolLoopAgent
from app.agents.tool_contract import check_tools
from app.brain.memory import FirestoreMemoryStore, InMemoryStore, Memory, memory_tools, normalize_phone

U = "owner"


def run(coro):
    return asyncio.run(coro)


def mem() -> Memory:
    return Memory(InMemoryStore())


def tools(memory: Memory) -> dict:
    return {t.name: t.handler for t in memory_tools(memory, U)}


# ---- phone numbers ----------------------------------------------------------------------


def test_normalize_phone():
    assert normalize_phone("+91 98765-43210") == "+919876543210"
    assert normalize_phone("9876543210") == "+919876543210"
    assert normalize_phone("919876543210") == "+919876543210"
    assert normalize_phone("+1 (555) 000-1111") == "+15550001111"
    assert normalize_phone("12345") is None
    assert normalize_phone("0123456789") is None  # not a mobile, don't guess


# ---- contacts ----------------------------------------------------------------------------


def test_save_and_find_contact_by_name_alias_relation():
    m = mem()
    t = tools(m)
    assert run(t["save_contact"](name="Amma", phone="98123 45678", relation="mother",
                                 aliases=["Mom", "అమ్మ"])) == {
        "saved": {"name": "Amma", "phone": "+919812345678", "relation": "mother"}}
    for name in ["amma", "Mom", "అమ్మ", "mother", "Ama"]:  # last one: typo
        assert run(t["find_contact"](name=name))["contacts"][0]["phone"] == "+919812345678", name
    assert "error" in run(t["find_contact"](name="Ravi"))


def test_save_contact_updates_instead_of_duplicating():
    m = mem()
    t = tools(m)
    run(t["save_contact"](name="Ravi", phone="+919000000001", aliases=["Ravi anna"]))
    run(t["save_contact"](name="ravi", phone="+919000000002", relation="friend"))
    (c,) = run(m.store.list_contacts(U))
    assert (c.phone, c.relation, c.aliases) == ("+919000000002", "friend", ["Ravi anna"])


def test_save_contact_rejects_bad_number():
    assert "country code" in run(tools(mem())["save_contact"](name="X", phone="12345"))["error"]


def test_delete_contact_needs_exact_match():
    m = mem()
    t = tools(m)
    run(t["save_contact"](name="Ravi", phone="+919000000001"))
    run(t["save_contact"](name="Ravindra", phone="+919000000002"))
    assert "error" in run(t["delete_contact"](name="Rav"))
    assert run(t["delete_contact"](name="Ravi")) == {"deleted": "Ravi"}
    assert [c.name for c in run(m.store.list_contacts(U))] == ["Ravindra"]


# ---- facts ---------------------------------------------------------------------------------


def test_remember_recall_forget():
    m = mem()
    t = tools(m)
    run(t["remember"](fact="My wifi password is written on the fridge."))
    run(t["remember"](fact="Priya's birthday is on 3 May."))
    assert run(t["recall"](query="what is the wifi password?"))["facts"] == [
        "My wifi password is written on the fridge."]
    assert run(t["recall"](query="when is Priya's birthday"))["facts"][0].startswith("Priya")
    assert run(t["recall"](query="cricket score"))["facts"] == []
    assert len(run(t["recall"]())["facts"]) == 2  # empty query = most recent
    assert run(t["forget"](fact="the wifi password")) == {"forgot": "My wifi password is written on the fridge."}
    assert "error" in run(t["forget"](fact="cricket"))
    assert len(run(m.store.list_facts(U))) == 1


def test_users_are_separate():
    m = mem()
    run(m.remember("alice", "Alice likes tea."))
    assert run(m.recall("bob", "tea")) == []


# ---- free context before each LLM call -----------------------------------------------------


def test_context_finds_mentioned_contacts_and_relevant_facts():
    m = mem()
    t = tools(m)
    run(t["save_contact"](name="Amma", phone="+919812345678", aliases=["అమ్మ"]))
    run(t["save_contact"](name="Ravi", phone="+919000000001"))
    run(t["remember"](fact="Amma takes her evening tablets at 7 pm."))

    ctx = run(m.context_for(U, "Call Amma and ask about her evening tablets"))
    assert ctx["known_contacts"] == [{"name": "Amma", "phone": "+919812345678"}]
    assert ctx["remembered_facts"] == ["Amma takes her evening tablets at 7 pm."]

    assert run(m.context_for(U, "అమ్మకి కాల్ చెయ్యి"))["known_contacts"][0]["name"] == "Amma"  # Telugu suffix
    assert run(m.context_for(U, "What's the weather?")) == {}  # "her" is not "weather"
    assert "known_contacts" not in run(m.context_for(U, "open Ravindra's file"))  # whole words only


def test_memory_tools_follow_contract_3():
    assert check_tools(memory_tools(mem(), U)) == []


def test_tools_work_inside_a_tool_loop():
    from app.agents.base import LLMResponse, ToolCall
    from tests.test_coordinator import ScriptedLLM, say

    m = mem()
    save = ToolCall(id="c1", name="save_contact", args={"name": "Amma", "phone": "9812345678", "relation": "mother"})
    llm = ScriptedLLM(LLMResponse(tool_calls=[save]), say("Saved."))
    agent = ToolLoopAgent(name="t", description="t", instructions="", tools=memory_tools(m, U), llm=llm)
    assert run(agent.run(Task("save amma"))).summary == "Saved."
    assert run(m.find_contacts(U, "Amma"))[0].phone == "+919812345678"


# ---- Firestore store against a tiny fake client --------------------------------------------


class FakeDoc:
    def __init__(self, col, id):
        self.col, self.id = col, id

    def set(self, data):
        self.col.docs[self.id] = dict(data)

    def delete(self):
        self.col.docs.pop(self.id, None)


class FakeSnap:
    def __init__(self, data):
        self._data = data

    def to_dict(self):
        return dict(self._data)


class FakeCol:
    def __init__(self, db, path):
        self.db, self.path = db, path
        self.docs = db.data.setdefault(path, {})

    def document(self, id):
        return FakeDocRef(self.db, f"{self.path}/{id}", self, id)

    def limit(self, n):
        return self

    def stream(self):
        return [FakeSnap(d) for d in self.docs.values()]


class FakeDocRef(FakeDoc):
    def __init__(self, db, path, col, id):
        super().__init__(col, id)
        self.db, self.path = db, path

    def collection(self, name):
        return FakeCol(self.db, f"{self.path}/{name}")


class FakeDB:
    def __init__(self):
        self.data: dict = {}

    def collection(self, name):
        return FakeCol(self, name)


def test_firestore_store_layout():
    db = FakeDB()
    m = Memory(FirestoreMemoryStore(db))
    c = run(m.save_contact(U, "Amma", "+919812345678"))
    f = run(m.remember(U, "Amma likes jasmine."))
    assert set(db.data["users/owner/contacts"]) == {c.id}
    assert db.data["users/owner/memories"][f.id]["text"] == "Amma likes jasmine."
    assert run(m.find_contacts(U, "amma"))[0].phone == "+919812345678"
    run(m.store.delete_fact(U, f.id))
    assert run(m.recall(U, "jasmine")) == []


def test_context_finds_names_with_endings_typed_in_english():
    m = mem()
    run(m.save_contact(U, "Amma", "+919812345678", aliases=["Mummy"]))
    run(m.save_contact(U, "Ravi", "+919000000001"))
    for text in ["Ammaki phone chey", "Ammaku cheppu", "Ravitho matladali", "Mummyko call karo",
                 "Amma garu ki call chey", "Raviki message pampu"]:
        assert run(m.context_for(U, text)).get("known_contacts"), text
    for text in ["Ravindra file open chey", "Ammayi ni adugu", "Ravish ko bolo"]:  # different names
        assert "known_contacts" not in run(m.context_for(U, text)), text


def test_context_finds_names_misheard_by_speech_to_text():
    m = mem()
    for name in ["Hemanth", "Sunitha", "Rahul", "Arjun", "Ramesh", "Kiran"]:
        run(m.save_contact(U, name, "+919000000001"))

    def found(text):
        return [c["name"] for c in run(m.context_for(U, text)).get("known_contacts", [])]

    assert found("call Hemant") == ["Hemanth"]  # the case from the real-mic test
    assert found("Hemantki call chey") == ["Hemanth"]
    assert found("ask Sunita if she is free") == ["Sunitha"]
    assert found("message Raghul") == ["Rahul"]
    # different people, or names too short to guess: no match
    for text in ["call Arun", "call Rajesh", "call Karan", "Ravish ko bolo"]:
        assert found(text) == [], text
