"""Without Firestore, contacts, memories and routines are kept in files and survive a restart."""

import asyncio

from app.brain.memory import Contact, Fact, FileMemoryStore, Memory
from app.brain.routines import FileRoutineStore, Routine


def run(coro):
    return asyncio.run(coro)


def test_contacts_and_facts_survive_a_restart():
    store = FileMemoryStore()
    memory = Memory(store)
    run(memory.save_contact("owner", "Amma", "+919800000000", relation="mother"))
    run(memory.remember("owner", "my resume is in Documents"))

    again = Memory(FileMemoryStore())  # a new Jarvis reads the same files
    assert [c.phone for c in run(again.find_contacts("owner", "Amma"))] == ["+919800000000"]
    assert [f.text for f in run(again.recall("owner", "resume"))] == ["my resume is in Documents"]


def test_deletes_are_kept_too():
    store = FileMemoryStore()
    contact, fact = Contact(name="Ravi", phone="+911"), Fact(text="the wifi router is in the hall")
    run(store.save_contact("owner", contact))
    run(store.save_fact("owner", fact))
    run(store.delete_contact("owner", contact.id))
    run(store.delete_fact("owner", fact.id))
    fresh = FileMemoryStore()
    assert run(fresh.list_contacts("owner")) == [] and run(fresh.list_facts("owner")) == []


def test_a_damaged_file_is_set_aside_not_lost(tmp_path, monkeypatch):
    from app.tools._shell import data_dir

    (data_dir() / "memory.json").write_text("{not json", encoding="utf-8")
    store = FileMemoryStore()
    assert run(store.list_facts("owner")) == []
    assert list(data_dir().glob("memory.json.broken-*"))


def test_routines_survive_a_restart_with_their_last_run():
    store = FileRoutineStore()
    routine = Routine(name="night", time="22:00", days=["mon"], steps="lock the laptop")
    run(store.save("owner", routine))
    routine.last_run = "2026-12-13"
    run(store.save("owner", routine))
    [back] = run(FileRoutineStore().list("owner"))
    assert (back.name, back.steps, back.last_run) == ("night", "lock the laptop", "2026-12-13")
    run(store.delete("owner", routine.id))
    assert run(FileRoutineStore().list("owner")) == []
