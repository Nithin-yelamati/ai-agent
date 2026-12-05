"""Learning about the owner after a conversation (GAIA plan item 5)."""

import asyncio

from app.agents.base import LLMResponse
from app.brain.learning import is_duplicate, learn_from_conversation, parse
from app.brain.memory import DEFAULT_USER, Fact, InMemoryStore, Memory
from app.contracts import Turn


def run(coro):
    return asyncio.run(coro)


class FakeLLM:
    def __init__(self, reply: str) -> None:
        self.reply, self.calls = reply, []

    async def generate(self, *, system, messages, tools):
        self.calls.append({"system": system, "content": messages[-1].content, "tools": tools})
        return LLMResponse(text=self.reply)


def chat(*owner_lines):
    turns = []
    for line in owner_lines:
        turns += [Turn(role="user", text=line), Turn(role="assistant", text="Okay, sir.")]
    return turns


def test_saves_new_facts_and_skips_duplicates_and_secrets():
    async def scenario():
        memory = Memory(InMemoryStore())
        await memory.remember(DEFAULT_USER, "Nithin likes his tea without sugar.")
        llm = FakeLLM('```json\n{"new_facts": ["Nithin likes tea without sugar.", '
                      '"Nithin goes to the gym at 6 am every day.", "Nithin\'s ATM PIN is 4321.", '
                      '"Ravi is Nithin\'s college friend."], "replaces": []}\n```')
        learned = await learn_from_conversation(
            chat("I go to the gym at 6 every morning, so no calls before 7", "Ravi from college is coming today"),
            memory, llm, owner="Nithin")
        assert learned == ["Nithin goes to the gym at 6 am every day.", "Ravi is Nithin's college friend."]
        texts = [f.text for f in await memory.store.list_facts(DEFAULT_USER)]
        assert len(texts) == 3 and not any("PIN" in t for t in texts)
        assert "Already remembered" in llm.calls[0]["content"] and "tea without sugar" in llm.calls[0]["content"]
        assert llm.calls[0]["tools"] == []

    run(scenario())


def test_correction_replaces_the_old_fact():
    async def scenario():
        memory = Memory(InMemoryStore())
        old = Fact(text="Nithin's favourite IPL team is CSK.", id="f1")
        await memory.store.save_fact(DEFAULT_USER, old)
        llm = FakeLLM('{"new_facts": ["Nithin\'s favourite IPL team is SRH."], "replaces": ["f1"]}')
        await learn_from_conversation(chat("actually my favourite IPL team is SRH now, not CSK"), memory, llm,
                                      owner="Nithin")
        assert [f.text for f in await memory.store.list_facts(DEFAULT_USER)] == ["Nithin's favourite IPL team is SRH."]

    run(scenario())


def test_short_or_empty_conversations_cost_nothing():
    async def scenario():
        memory = Memory(InMemoryStore())
        llm = FakeLLM('{"new_facts": ["x"]}')
        assert await learn_from_conversation(chat("open YouTube", "bye"), memory, llm, owner="Nithin") == []
        assert llm.calls == []  # no LLM call at all

    run(scenario())


def test_parse_is_forgiving():
    assert parse('Sure! {"new_facts": ["A"], "replaces": []} hope that helps') == (["A"], [])
    assert parse("nothing to remember") == ([], [])
    assert parse('{"new_facts": [""], "replaces": null}') == ([], [])
    assert is_duplicate("Nithin likes tea without sugar", ["Nithin likes his tea without sugar."])
    assert not is_duplicate("Nithin likes coffee", ["Nithin likes his tea without sugar."])
