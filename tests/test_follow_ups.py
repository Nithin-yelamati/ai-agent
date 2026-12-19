"""Phase 2: "it", "the same", "again" and "the other one" mean what was just done (Jai Surya)."""

import asyncio
from types import SimpleNamespace

import pytest

from app.agents import recent
from app.agents.base import LLMMessage, LLMResponse, Tool, params
from app.agents.coordinator import CoordinatorBrain
from app.agents.tool_search import ToolIndex, choose
from app.brain.memory import InMemoryStore, Memory, memory_tools
from app.contracts import CallContext, Turn
from app.desktop import follow_up, misheard, offline, plainly, whatsapp_local
from app.desktop.offline_brain import LocalFirst
from app.desktop.offline_commands import understand
from app.tools import files, share, whatsapp


class FakeAI:
    def __init__(self):
        self.asked = []

    async def generate(self, *, system, messages, tools):
        self.asked.append((messages[-1].content, {t["name"] for t in tools}))
        return LLMResponse(text="From the AI.")


@pytest.fixture
def jarvis(monkeypatch):
    done = []

    def tool(name, confirm=None, **given):
        async def handler(**kw):
            done.append((name, kw))
            return {"sent_whatsapp_to": kw["name"]} if name.startswith("send") else {"opened_chat": kw.get("name")}

        properties = {k: {"type": "string"} for k in ("name", "text", "file")}
        return Tool(name, f"{name}.", params([], **properties), handler, confirm=confirm)

    tools = {t.name: t for t in (tool("read_whatsapp"), tool("send_whatsapp_to", "Send?"), tool("send_whatsapp_file", "Send?"))}  # noqa: E501
    agent = SimpleNamespace(name="daily", description="", tools=tools)
    ai = FakeAI()
    brain = CoordinatorBrain(llm=ai, agents=[agent], owner_name="Sir", memory=Memory(InMemoryStore()))

    async def run_on_the_brain(call):
        result = await tools[call.name].handler(**call.args)
        recent.note(call.name, call.args, result)
        return result

    async def online():
        return jarvis_.online

    async def volume(by, target=""):
        done.append(("change_volume", by))
        plainly.level_changed("volume", by=by)
        return {"changed_by": by}

    monkeypatch.setattr("app.tools.system.change_volume", volume)
    front = offline.OfflineFallbackBrain(LocalFirst(brain), is_online=online)
    front.whatsapp().find_tool = lambda name: (SimpleNamespace(_execute=run_on_the_brain), tools.get(name))
    history = []

    def say(text, language="en-IN"):
        ctx = CallContext(call_id="c", direction="local", to_number="local", from_number="local", language=language)

        async def go():
            return "".join([str(x) async for x in front.respond(ctx, list(history), text)]).strip()

        out = asyncio.run(go())
        history.extend([Turn(role="user", text=text), Turn(role="assistant", text=out)])
        return out

    jarvis_ = SimpleNamespace(say=say, done=done, ai=ai, online=True, brain=front)
    return jarvis_


def sent(jarvis):
    return [(a.get("name"), a.get("text") or a.get("file")) for n, a in jarvis.done if n.startswith("send")]


# ---- the same, to someone else --------------------


@pytest.mark.parametrize("follow", ["send the same message to daddy", "tell daddy the same", "send it to daddy too",
                                    "also send that to daddy", "same to daddy", "do the same for daddy"])
def test_the_same_message_to_someone_else_is_asked_then_sent(jarvis, follow):
    jarvis.say("send a message to mummy on whatsapp saying I reached")
    jarvis.say("yes")
    assert jarvis.say(follow) == 'Should I send "I reached" to daddy on WhatsApp?'
    assert sent(jarvis) == [("mummy", "I reached")]  # only asked so far
    assert jarvis.say("yes") == "Sent it to daddy."
    assert sent(jarvis) == [("mummy", "I reached"), ("daddy", "I reached")] and jarvis.ai.asked == []


def test_in_telugu_and_hindi(jarvis):
    jarvis.say("అమ్మకి వాట్సాప్‌లో వచ్చేశాను అని పంపు", "te-IN")
    jarvis.say("అవును", "te-IN")
    assert "వచ్చేశాను" in jarvis.say("డాడీకి కూడా అదే పంపు", "te-IN")
    jarvis.say("వద్దు", "te-IN")
    assert "వచ్చేశాను" in jarvis.say("पापा को भी वही भेजो", "hi-IN")
    assert sent(jarvis) == [("అమ్మ", "వచ్చేశాను")]


def test_nothing_was_sent_so_the_ai_is_asked(jarvis):
    assert jarvis.say("send the same to daddy") == "From the AI."
    assert jarvis.say("send it to ravi on whatsapp") == "From the AI."  # the word "it" is never the message
    assert sent(jarvis) == []


def test_offline_nothing_is_sent_or_asked(jarvis):
    recent.note("send_whatsapp_to", {"name": "Mummy", "text": "hi"}, {"sent_whatsapp_to": "Mummy"})
    jarvis.online = False
    assert "no internet" in jarvis.say("send the same to daddy")


def test_him_is_the_last_person(jarvis):
    recent.note("send_whatsapp_to", {"name": "Ravi", "text": "hi"}, {"sent_whatsapp_to": "Ravi"})
    assert jarvis.say("tell him I will be late") == 'Should I send "I will be late" to Ravi on WhatsApp?'
    jarvis.say("no")
    assert jarvis.say("tell him about the meeting") == "From the AI."  # no words of theirs


def test_it_is_forgotten_after_a_while(jarvis, monkeypatch):
    recent.note("send_whatsapp_to", {"name": "Mummy", "text": "hi"}, {"sent_whatsapp_to": "Mummy"})
    later = recent.clock() + recent.REMEMBER + 1
    monkeypatch.setattr(recent, "clock", lambda: later)
    assert jarvis.say("send the same to daddy") == "From the AI."


# ---- files --------------------


@pytest.fixture
def listed(tmp_path, monkeypatch):
    found = [tmp_path / "resume.pdf", tmp_path / "resume old.pdf"]
    for f in found:
        f.write_bytes(b"x")
    opened = []

    async def open_file(path):
        opened.append(path)
        return {"opened": path.rsplit("\\", 1)[-1].rsplit("/", 1)[-1]}

    monkeypatch.setattr(files, "open_file", open_file)
    monkeypatch.setattr(files, "_recent", {"found": found, "last": None})
    recent.look()
    return found, opened


def test_the_second_one_is_the_file_just_listed(jarvis, listed):
    assert jarvis.say("open the second one") == "Opening resume old.pdf." and listed[1] == [str(listed[0][1])]
    assert jarvis.say("open the fourth one") == "I only listed 2."


def test_two_files_fit_so_it_asks_which(jarvis, listed):
    assert jarvis.say("send it to ravi") == "Which file should I send to ravi: resume or resume old?"
    assert "resume old" in jarvis.say("the second one") and sent(jarvis) == []
    jarvis.say("yes")
    assert sent(jarvis) == [("ravi", str(listed[0][1]))]


def test_the_file_just_opened_is_it(jarvis, listed):
    jarvis.say("open the first one")
    files._recent["last"] = listed[0][0]  # (the real open_file does this)
    assert jarvis.say("send it to rahul").startswith("Should I send the PDF resume to rahul")
    assert "to ravi" in jarvis.say("no, not rahul, ravi")
    jarvis.say("yes")
    assert "resume to daddy" in jarvis.say("do the same for daddy") and sent(jarvis) == [("ravi", str(listed[0][0]))]


def test_another_person_while_it_asks_which_file(jarvis, listed):
    jarvis.say("send it to rahul")
    assert jarvis.say("not rahul, ravi").startswith("Which file should I send to ravi")


# ---- corrections --------------------


@pytest.mark.parametrize("said, question", [
    ("no, send it to mummy", 'Should I send "hello" to mummy on WhatsApp?'),
    ("not daddy, nithin home", 'Should I send "hello" to nithin home on WhatsApp?'),
    ("change the message to I will come at 8", 'Should I send "I will come at 8" to daddy on WhatsApp?'),
    ("no, say good night", 'Should I send "good night" to daddy on WhatsApp?'),
    ("not that person", "Okay. Who should I send it to?")])
def test_a_correction_asks_again(jarvis, said, question):
    jarvis.say("send a message to daddy on whatsapp saying hello")
    assert jarvis.say(said) == question and sent(jarvis) == []


def test_after_a_correction_the_yes_is_for_the_new_one(jarvis):
    jarvis.say("send a message to daddy on whatsapp saying hello")
    jarvis.say("not that person")
    jarvis.say("mummy")
    jarvis.say("yes")
    assert sent(jarvis) == [("mummy", "hello")]


@pytest.mark.parametrize("said", ["no", "no, don't send it", "make it louder", "to be honest", "no. send the last video",  # noqa: E501
                                  "yes", "no say nothing"])
def test_not_a_correction(said):
    assert follow_up.correction(said) is None


# ---- stop, again, undo --------------------


@pytest.mark.parametrize("said", ["cancel everything", "stop everything", "అన్నీ ఆపు", "सब कैंसिल करो"])
def test_cancel_everything_really_does(jarvis, said):
    jarvis.say("send a message to daddy on whatsapp saying hello")
    jarvis.say(said)
    assert "not waiting" in jarvis.say("yes") and sent(jarvis) == [] and jarvis.ai.asked == []


def test_again_and_undo(jarvis):
    jarvis.say("volume up")
    jarvis.say("do it again")
    jarvis.say("undo that")
    assert [a for n, a in jarvis.done if n == "change_volume"] == [20, 20, -20]


def test_more_is_for_quick_commands_only(jarvis):
    jarvis.say("volume up")
    jarvis.say("a bit more")
    assert len(jarvis.done) == 2
    jarvis.brain._last_command = ("read me the news", recent.clock())
    assert jarvis.say("more") == "From the AI."


def test_again_after_a_message_asks_again(jarvis):
    jarvis.say("send a message to mummy on whatsapp saying hi")
    jarvis.say("yes")
    assert jarvis.say("again") == 'Should I send "hi" to mummy on WhatsApp?' and len(sent(jarvis)) == 1


def test_a_level_that_was_set_goes_back_to_what_it_was():
    plainly.level_changed("volume", value=30)
    plainly.level_changed("volume", value=80)
    assert plainly.put_back()[0] == "volume to 30"
    plainly.level_changed("brightness", value=10)
    assert plainly.put_back()[0] == ""  # not known: said, never guessed


def test_what_did_you_say(jarvis):
    jarvis.say("volume up")
    assert jarvis.say("what did you say?") == "Turned it up."


def test_saying_it_again_keeps_the_question(jarvis):
    jarvis.say("send a message to daddy on whatsapp saying hello")
    assert jarvis.say("say that again") == 'Should I send "hello" to daddy on WhatsApp?'
    jarvis.say("yes")
    assert sent(jarvis) == [("daddy", "hello")]


# ---- what the AI gets --------------------


def test_the_ai_gets_the_facts_and_the_tools_of_just_now():
    recent.note("set_reminder", {"text": "drink water", "time": "18:00"}, {"when": "today 18:00"})
    assert recent.context("make it 7 pm instead")["did"] == [{"tool": "set_reminder", "text": "drink water", "time": "18:00"}]  # noqa: E501
    assert recent.context("what is the population of india right now") == {}
    tools = {n: Tool(n, n, params(), lambda: {}) for n in ("set_reminder", "get_news")}
    shown = [t.declaration() for t in tools.values()]
    names = {d["name"] for d in choose(shown, [LLMMessage(role="user", content="make it 7 pm instead")], ToolIndex(tools))}  # noqa: E501
    assert names == {"set_reminder"}


def test_what_failed_is_not_what_was_done():
    recent.note("send_whatsapp_to", {"name": "Ravi", "text": "hi"}, {"error": "no chat"})
    recent.note("send_whatsapp_to", {"name": "Ravi", "text": "hi"}, {"did_you_mean": ["Ravi Kumar"]})
    assert recent.last("message") is None and recent.context("send it again") == {}


# ---- names, and songs --------------------


def test_daddy_is_never_a_misheard_mummy():
    assert misheard.meant("open daddy chat", ["mummy"], lambda n: False) is None


def test_the_words_on_whatsapp_are_not_the_message():
    assert whatsapp_local.parse("డాడీకి వాట్సాప్‌లో లేట్ అవుతుంది అని పంపు").text == "లేట్ అవుతుంది"
    assert whatsapp_local.parse("रवि को व्हाट्सएप पर कल मिलते हैं भेजो").text == "कल मिलते हैं"


def test_another_one_is_not_a_song():
    assert understand("play another one")["tool"] == "none"


def test_a_nickname_is_used_for_the_chat(jarvis):
    assert jarvis.say("remember that boss means Ravi Kumar chat") == "Okay, boss is the chat Ravi Kumar."
    assert whatsapp.nickname("Boss") == "Ravi Kumar" and whatsapp.nickname("Amma") == "Amma"


def test_this_screenshot_is_left_to_the_file_rules():
    assert follow_up.parse("send this screenshot to daddy") is None and share.parse("send this screenshot to daddy")


# ---- long-term memory --------------------


def test_remember_update_list_and_forget_everything():
    memory = Memory(InMemoryStore())
    tools = {t.name: t for t in memory_tools(memory)}

    async def go():
        await tools["remember"].handler(fact="My project folder is D:\\work")
        await tools["remember"].handler(fact="I prefer Python for coding")
        changed = await tools["remember"].handler(fact="My project folder is now D:\\new")
        listed = await tools["recall"].handler()
        gone = await tools["forget_everything"].handler()
        return changed, listed, gone, await tools["recall"].handler()

    changed, listed, gone, after = asyncio.run(go())
    assert changed["instead_of"] == "My project folder is D:\\work"
    assert set(listed["facts"]) == {"My project folder is now D:\\new", "I prefer Python for coding"}
    assert listed["remembered_in_all"] == 2 and gone["forgot_facts"] == 2 and after["facts"] == []
    assert tools["forget_everything"].confirm


# ---- found in the review after Phase 2 --------------------


def test_again_is_never_an_older_command(jarvis, monkeypatch):
    typed = []

    async def type_text(text):
        typed.append(text)
        return {"typed_characters": len(text)}

    monkeypatch.setattr("app.tools.keyboard.type_text", type_text)
    jarvis.say("volume up")
    jarvis.say("type hello")
    jarvis.say("again")
    assert typed == ["hello", "hello"] and len(jarvis.done) == 1
    jarvis.say("what is the capital of france")
    jarvis.say("again")
    assert len(typed) == 2 and len(jarvis.done) == 1 and len(jarvis.ai.asked) == 2


def test_the_words_of_a_message_are_never_reworded(jarvis):
    jarvis.say("open mummy chat and send a message")
    words = "Okay. Now volume up volume up"
    assert jarvis.say(words) == f'Should I send "{words}" to mummy on WhatsApp?'
