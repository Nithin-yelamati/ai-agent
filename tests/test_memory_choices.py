"""Memory can be switched off and on, keeps facts only as long as the owner says, and can be exported."""

import asyncio
import json
import time
from pathlib import Path

import pytest

from app.brain import learning, memory_settings
from app.brain.memory import Fact, InMemoryStore, Memory, memory_tools
from app.tools._shell import data_dir


@pytest.fixture
def tools():
    memory = Memory(InMemoryStore())
    return memory, {t.name: t.handler for t in memory_tools(memory)}


def run(coro):
    return asyncio.run(coro)


def test_off_saves_and_uses_nothing_but_contacts_stay(tools):
    memory, t = tools
    run(t["remember"]("I prefer Telugu"))
    run(t["save_contact"]("Ravi", "+919876543210"))
    assert run(t["memory_choice"](on=False)) == {"memory_on": False, "keep_days": 0}
    assert "switched off" in run(t["remember"]("my office is in Hyderabad"))["error"]
    assert "switched off" in run(t["recall"]())["note"]
    context = run(memory.context_for("owner", "call Ravi in Telugu"))
    assert "remembered_facts" not in context and context["known_contacts"][0]["name"] == "Ravi"
    run(t["memory_choice"](on=True))
    assert run(t["recall"]())["facts"] == ["I prefer Telugu"]  # still there: off isn't forget


def test_env_switch_wins(tools, monkeypatch):
    _, t = tools
    monkeypatch.setenv("MEMORY", "off")
    run(t["memory_choice"](on=True))
    assert memory_settings.is_on() is False


def test_old_facts_go_after_keep_days(tools):
    memory, t = tools
    old = Fact(text="my old phone is a Nokia", created_at=time.time() - 100 * 86400)
    run(memory.store.save_fact("owner", old))
    run(t["remember"]("my new phone is a Pixel"))
    assert len(run(t["recall"]())["facts"]) == 2
    assert run(t["memory_choice"](keep_days=90))["keep_days"] == 90
    assert run(t["recall"]())["facts"] == ["my new phone is a Pixel"]
    assert [f.text for f in run(memory.store.list_facts("owner"))] == ["my new phone is a Pixel"]  # deleted
    assert "error" in run(t["memory_choice"](keep_days=99999))
    assert run(t["memory_choice"]()) == {"memory_on": True, "keep_days": 90}  # just asking


def test_export_to_a_readable_file(tools):
    _, t = tools
    run(t["remember"]("my sister's birthday is 3 May"))
    run(t["save_contact"]("Amma", "+919876543210", relation="mother"))
    out = run(t["export_memory"]())
    assert out["facts"] == 1 and out["contacts"] == 1
    text = Path(out["saved_to"]).read_text(encoding="utf-8")
    assert "my sister's birthday is 3 May" in text and "Amma: +919876543210 (mother)" in text
    assert out["saved_to"].startswith(str(data_dir()))  # stays on the laptop
    js = json.loads(Path(out["saved_to"].replace(".txt", ".json")).read_text(encoding="utf-8"))
    assert js["facts"][0]["text"] == "my sister's birthday is 3 May"


def test_nothing_is_learned_while_off(tools):
    memory, _ = tools
    memory_settings.set_choice(on=False)

    class NoLLM:
        async def generate(self, **_):
            raise AssertionError("not asked while memory is off")

    from app.contracts import Turn
    turns = [Turn(role="user", text="I work at the hospital on night shifts every week from now on")]
    assert run(learning.learn_from_conversation(turns, memory, NoLLM(), owner="Jai")) == []
