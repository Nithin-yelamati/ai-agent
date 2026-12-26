"""Laptop assistant tests: real logic, fake mic/speaker/STT/TTS/brain."""

import asyncio
import threading
import time

from app.brain.stub import StubBrain
from app.contracts import HANGUP, CallResult
from app.db.call_store import MemoryCallStore
from app.desktop.assistant import AssistantOptions, LocalAssistant, State, tone
from app.desktop.audio import SpeakerOutput
from app.voice.languages import get_language
from app.voice.stt import Transcript, UtteranceEnd
from tests.fakes import FakeSTT, FakeTTS

FRAME = b"\x01\x00" * 1280


class FakeOutput:
    sample_rate = 24000
    tail_seconds = 0.0

    def __init__(self) -> None:
        self.played: list[bytes] = []
        self.stops = 0

    def play(self, pcm: bytes) -> None:
        self.played.append(pcm)

    async def drain(self) -> None:
        await asyncio.sleep(0)

    def stop(self) -> None:
        self.stops += 1


class EchoBrain:
    def __init__(self, hang_on: str | None = None) -> None:
        self.calls: list[tuple[list, str]] = []
        self.hang_on = hang_on

    async def opening(self, ctx):
        yield "Hi."

    async def respond(self, ctx, history, user_text):
        self.calls.append((list(history), user_text))
        yield f"Echo {user_text}."
        if self.hang_on and self.hang_on in user_text:
            yield HANGUP

    async def summarize(self, ctx, history):
        return CallResult(summary="")


class SlowBrain(EchoBrain):
    async def respond(self, ctx, history, user_text):
        for i in range(100):
            yield f"Sentence {i}. "
            await asyncio.sleep(0.01)


def make(brain=None, stt=None, keyterm_source=None, **opts):
    stt = stt or FakeSTT()
    tts, out, store = FakeTTS(), FakeOutput(), MemoryCallStore()
    events: list[tuple[str, str]] = []
    settings = {"no_speech_seconds": 0.2, "followup_seconds": 0.2, "max_turn_seconds": 1.0, **opts}
    options = AssistantOptions(stt_language="en-IN", stt_model="nova-3", **settings)
    a = LocalAssistant(brain=brain or EchoBrain(), stt=stt, tts=tts, output=out,
                       language=get_language("en-IN"), options=options, store=store,
                       on_status=lambda k, t: events.append((k, t)), keyterm_source=keyterm_source)
    return a, stt, tts, out, store, events


async def until(condition, limit: float = 3.0) -> None:
    """Wait for something the assistant does on its own timers, without betting on exact timing
    (a fixed sleep failed now and then when the laptop was busy)."""
    deadline = time.monotonic() + limit
    while not condition():
        assert time.monotonic() < deadline, "timed out waiting"
        await asyncio.sleep(0.01)


async def say(stt: FakeSTT, text: str) -> None:
    await stt.session.on_event(Transcript(text, is_final=True, speech_final=True))


def test_wake_listen_reply_followup_then_idle():
    async def scenario():
        # a follow-up window long enough that a busy laptop can't miss "and the date"
        a, stt, tts, out, store, events = make(followup_seconds=1.0)
        await a.on_wake()
        assert a.state is State.LISTENING
        assert stt.open_kwargs == {"encoding": "linear16", "sample_rate": 16000,
                                   "keyterms": a.keyterms()}
        assert out.played[0] == a._beep_on

        await a.on_audio(FRAME)  # during the beep: ignored so it doesn't hear itself
        assert bytes(stt.session.audio) == b""
        # past the beep; the margin is wider than Windows' ~16 ms clock step, by which a sleep can end early
        await asyncio.sleep(a._beep_seconds + 0.05)
        await a.on_audio(FRAME)
        assert bytes(stt.session.audio) == FRAME  # mic audio streamed to STT

        first = stt.session
        await say(stt, "what time is it")
        assert a.state is State.RESPONDING
        await a.wait_idle()
        assert tts.spoken == ["Echo what time is it."]
        await until(lambda: first.closed)  # half-duplex: STT closed while answering (in the background)

        # follow-up: listening again WITHOUT a wake word or beep, on a fresh STT connection
        assert a.state is State.LISTENING
        assert stt.session is not first
        await say(stt, "and the date")
        await a.wait_idle()
        assert tts.spoken[-1] == "Echo and the date."

        # silence -> back to idle, STT closed, low beep
        await until(lambda: a.state is State.IDLE)
        await until(lambda: stt.session.closed)
        assert out.played[-1] == a._beep_off

        async def saved():
            return len(await store.get_turns(a.ctx.call_id)) == 4
        deadline = time.monotonic() + 3
        while not await saved():
            assert time.monotonic() < deadline
            await asyncio.sleep(0.01)
        turns = await store.get_turns(a.ctx.call_id)
        assert [(t.role, t.text) for t in turns] == [
            ("user", "what time is it"), ("assistant", "Echo what time is it."),
            ("user", "and the date"), ("assistant", "Echo and the date."),
        ]
        assert ("user", "what time is it") in events
        await a.close()

    asyncio.run(scenario())


def test_no_speech_after_wake_goes_idle():
    async def scenario():
        a, stt, *_ = make()
        await a.on_wake()
        await asyncio.sleep(0.45)  # 0.2 s no-speech timeout + 0.11 s beep
        assert a.state is State.IDLE
        await asyncio.sleep(0)
        assert stt.session.closed
        await a.close()

    asyncio.run(scenario())


def test_audio_during_stt_connect_is_buffered_not_lost():
    async def scenario():
        stt = FakeSTT(connect_delay=0.05)
        a, *_ = make(stt=stt, beeps=False)
        wake = asyncio.create_task(a.on_wake())
        await asyncio.sleep(0.01)
        await a.on_audio(b"AA")
        await a.on_audio(b"BB")
        await wake
        assert bytes(stt.session.audio) == b"AABB"
        await a.close()

    asyncio.run(scenario())


def test_wake_word_interrupts_reply():
    async def scenario():
        a, stt, tts, out, store, events = make(brain=SlowBrain())
        await a.on_wake()
        await say(stt, "tell me a long story")
        await asyncio.sleep(0.05)
        assert a.state is State.RESPONDING
        spoken_before = len(tts.spoken)
        assert spoken_before > 0

        await a.on_wake()  # "hey jarvis" while it is talking
        assert a.state is State.LISTENING
        assert out.stops >= 1
        assert ("info", "interrupted") in events
        await asyncio.sleep(0.05)
        assert len(tts.spoken) == spoken_before  # really stopped
        assert a.history[-1].role == "assistant" and a.history[-1].interrupted
        await a.close()

    asyncio.run(scenario())


def test_barge_in_with_headphones():
    async def scenario():
        a, stt, tts, out, *_ = make(brain=SlowBrain(), barge_in=True, beeps=False)
        await a.on_wake()
        session = stt.session
        await say(stt, "story")
        await asyncio.sleep(0.03)
        assert a.state is State.RESPONDING and not session.closed  # STT stays open
        await a.on_audio(FRAME)
        assert len(session.audio) == len(FRAME)  # mic still streamed while it talks
        await session.on_event(Transcript("stop", is_final=False))
        assert a.state is State.LISTENING
        assert out.stops >= 1
        await a.close()

    asyncio.run(scenario())


def test_half_duplex_ignores_mic_while_speaking():
    async def scenario():
        a, stt, tts, out, *_ = make(brain=SlowBrain(), beeps=False)
        await a.on_wake()
        await say(stt, "story")
        await asyncio.sleep(0.02)
        await a.on_audio(FRAME)  # its own voice coming back through the mic
        assert all(len(s.audio) == 0 for s in stt.sessions)
        await a.close()

    asyncio.run(scenario())


def test_hangup_ends_conversation():
    async def scenario():
        a, stt, *_ = make(brain=EchoBrain(hang_on="bye"))
        await a.on_wake()
        await say(stt, "ok bye")
        await a.wait_idle()
        assert a.state is State.IDLE
        await a.close()

    asyncio.run(scenario())


def test_utterance_end_and_timeout_finish_turn_without_speech_final():
    async def scenario():
        a, stt, tts, *_ = make()
        await a.on_wake()
        await stt.session.on_event(Transcript("open", is_final=True))
        await stt.session.on_event(Transcript("chrome", is_final=True))
        await stt.session.on_event(UtteranceEnd())
        await a.wait_idle()
        assert tts.spoken == ["Echo open chrome."]
        await a.close()

    asyncio.run(scenario())


def test_stale_stt_events_are_ignored():
    async def scenario():
        a, stt, tts, *_ = make()
        await a.on_wake()
        old = stt.session
        await say(stt, "hello")
        await a.wait_idle()
        # the old connection flushes a late result after we moved on
        await old.on_event(Transcript("ghost words", is_final=True, speech_final=True))
        assert all("ghost" not in s for s in tts.spoken)
        await a.close()

    asyncio.run(scenario())


def test_brain_gets_capped_history_and_text_mode():
    async def scenario():
        brain = EchoBrain()
        a, stt, tts, *_ = make(brain=brain, history_turns=2, followup_seconds=0)
        for word in ["one", "two", "three"]:
            await a.handle_text(word)
        assert a.state is State.IDLE  # text mode: no follow-up listening
        history, text = brain.calls[-1]
        assert text == "three"
        assert [t.text for t in history] == ["two", "Echo two."]
        assert tts.spoken == ["Echo one.", "Echo two.", "Echo three."]
        await a.close()

    asyncio.run(scenario())


def test_brain_error_is_spoken_not_crashing():
    class BrokenBrain(EchoBrain):
        async def respond(self, ctx, history, user_text):
            yield "Let me check."
            raise RuntimeError("LLM down")

    async def scenario():
        a, stt, tts, *_ = make(brain=BrokenBrain(), followup_seconds=0)
        await a.handle_text("weather?")
        assert tts.spoken == ["Let me check.", "Sorry, something went wrong on my side."]
        assert a.state is State.IDLE
        await a.close()

    asyncio.run(scenario())


def test_stt_connect_failure_goes_idle_with_error():
    class DownSTT(FakeSTT):
        async def open(self, *args, **kwargs):
            raise ConnectionError("no internet")

    async def scenario():
        a, stt, tts, out, store, events = make(stt=DownSTT())
        await a.on_wake()
        assert a.state is State.IDLE
        assert any(k == "error" and "no internet" in t for k, t in events)
        await a.close()

    asyncio.run(scenario())


def test_stub_brain_works_locally():
    async def scenario():
        a, stt, tts, *_ = make(brain=StubBrain(), followup_seconds=0)
        await a.handle_text("hello")
        assert tts.spoken == ["You said: hello."]
        await a.close()

    asyncio.run(scenario())


# ---- speaker thread --------------------------------------------------------

class FakeStream:
    latency = 0.05

    def __init__(self, delay: float = 0.0) -> None:
        self.written = bytearray()
        self.delay = delay
        self.lock = threading.Lock()

    def write(self, data: bytes) -> None:
        if self.delay:
            time.sleep(self.delay)
        with self.lock:
            self.written.extend(data)

    def stop(self) -> None:
        pass

    def close(self) -> None:
        pass


def test_speaker_plays_in_order_and_drains():
    async def scenario():
        stream = FakeStream()
        spk = SpeakerOutput(24000, stream=stream)
        spk.play(b"\x01\x02\x03")  # odd length: last byte carried to the next chunk
        spk.play(b"\x04" + b"\x05\x06")
        await asyncio.wait_for(spk.drain(), 2)
        assert bytes(stream.written) == b"\x01\x02\x03\x04\x05\x06"
        assert abs(spk.tail_seconds - 0.2) < 1e-9
        spk.close()

    asyncio.run(scenario())


def test_speaker_stop_cuts_playback_quickly():
    async def scenario():
        stream = FakeStream(delay=0.02)
        spk = SpeakerOutput(24000, stream=stream, chunk_ms=10)
        spk.play(b"\x00\x00" * 24000)  # 1 s of audio
        await asyncio.sleep(0.06)
        spk.stop()
        await asyncio.wait_for(spk.drain(), 0.5)
        await asyncio.sleep(0.05)
        assert len(stream.written) < 48000 * 0.5  # stopped well before the end
        spk.close()

    asyncio.run(scenario())


def test_tone_is_valid_pcm():
    pcm = tone(880, 100, 24000)
    assert len(pcm) == 2400 * 2


# ---- recognising names, goodbye, repeated wake word --------------------------------

def test_contact_names_are_sent_to_speech_to_text():
    async def scenario():
        async def contacts():
            return ["Hemanth", "Jai Surya", "Amma"]

        a, stt, *_ = make(keyterm_source=contacts, keyterms=["Nithin", "VS Code"], beeps=False)
        await a.start()
        await a.on_wake()
        terms = stt.open_kwargs["keyterms"]
        assert terms[:3] == ["Hemanth", "Jai Surya", "Amma"] and "switch tab" in terms and "Nithin" in terms
        await a.close()

    asyncio.run(scenario())


def test_broken_contact_lookup_never_blocks_listening():
    async def scenario():
        async def broken():
            raise ConnectionError("firestore down")

        a, stt, *_ = make(keyterm_source=broken, keyterms=["Nithin"], beeps=False)
        await a.start()
        await a.on_wake()
        assert a.state is State.LISTENING
        assert "Nithin" in stt.open_kwargs["keyterms"] and "switch tab" in stt.open_kwargs["keyterms"]
        await a.close()

    asyncio.run(scenario())


def test_goodbye_ends_the_conversation():
    async def scenario():
        a, stt, tts, *_ = make(beeps=False)
        await a.on_wake()
        await say(stt, "Okay. Bye.")
        await a.wait_idle()
        assert tts.spoken  # it still answers before going quiet
        assert a.state is State.IDLE  # no 8 s follow-up window
        await a.close()

    asyncio.run(scenario())


def test_long_sentence_with_bye_is_not_a_goodbye():
    async def scenario():
        a, stt, *_ = make(beeps=False)
        await a.on_wake()
        await say(stt, "call Ravi and say bye to him")
        await a.wait_idle()
        assert a.state is State.LISTENING
        await a.close()

    asyncio.run(scenario())


def test_repeated_wake_word_is_stripped():
    async def scenario():
        brain = EchoBrain()
        a, stt, tts, *_ = make(brain=brain, wake_phrases=["hey jarvis"], beeps=False)
        await a.on_wake()
        await say(stt, "Hey, Jarvis.")  # only the wake word: ignored, still listening
        assert a.state is State.LISTENING and brain.calls == []
        await say(stt, "Hey Jarvis, what's the time?")
        await a.wait_idle()
        assert brain.calls[-1][1] == "what's the time?"
        await a.close()

    asyncio.run(scenario())


def test_goodbye_detection_languages():
    from app.desktop.assistant import is_goodbye

    assert is_goodbye("Okay. Bye.") and is_goodbye("that's all, thanks") and is_goodbye("bye-bye")
    assert is_goodbye("సరే ఉంటాను") and is_goodbye("अलविदा!")
    assert not is_goodbye("call Ravi and say bye to him") and not is_goodbye("what time is it")
    # short sign-offs speech-to-text mishears ("goodbye" -> "Good.", "bye" -> "By.")
    assert is_goodbye("Good.") and is_goodbye("By.") and is_goodbye("Bye, Jarvis.")
    assert not is_goodbye("good morning") and not is_goodbye("buy milk") and not is_goodbye("ok")


def test_routines_start_and_stop_with_the_laptop_app():
    from app.desktop.__main__ import start_routines, stop_routines
    from app.desktop.offline import OfflineFallbackBrain

    class Scheduler:
        stopped = False

        async def stop(self):
            self.stopped = True

    class Brain(StubBrain):
        def __init__(self):
            super().__init__()
            self.started = 0
            self.scheduler = Scheduler()

        def start_routines(self):
            self.started += 1

    brain = Brain()
    wrapped = OfflineFallbackBrain(brain)
    assert start_routines(wrapped) and brain.started == 1
    asyncio.run(stop_routines(wrapped))
    assert brain.scheduler.stopped

    assert start_routines(StubBrain()) is False  # brains without routines are fine
    asyncio.run(stop_routines(StubBrain()))

    class Broken(Brain):
        def start_routines(self):
            raise RuntimeError("firestore down")

    assert start_routines(Broken()) is False  # never stops the assistant from starting


def test_barge_in_ignores_its_own_voice_then_answers_the_interruption():
    async def scenario():
        a, stt, tts, out, *_ = make(brain=SlowBrain(), barge_in=True, beeps=False)
        await a.on_wake()
        session = stt.session
        await say(stt, "story")
        await asyncio.sleep(0.05)
        assert a.state is State.RESPONDING
        # the laptop mic hears our own reply through the speakers: not an interruption
        await session.on_event(Transcript("sentence 2", is_final=True, speech_final=True))
        assert a.state is State.RESPONDING
        # the owner talks over it: stop, listen to the whole request, then answer it
        await session.on_event(Transcript("wait what is the time", is_final=False))
        assert a.state is State.LISTENING and out.stops >= 1
        await session.on_event(Transcript("wait what is the time", is_final=True, speech_final=True))
        await asyncio.sleep(0.02)
        assert a.state is State.RESPONDING
        assert [t.text for t in a.history if t.role == "user"][-1] == "wait what is the time"
        await a.close()

    asyncio.run(scenario())


def test_is_echo():
    from app.desktop.assistant import is_echo

    reply = {"opening", "youtube", "in", "brave", "sir"}
    assert is_echo("Opening YouTube in Brave.", reply)
    assert is_echo("youtube in brave", reply)
    assert not is_echo("stop", reply)
    assert not is_echo("no open Gmail instead", reply)
    assert not is_echo("hello", set())


def test_detect_language_by_script():
    from app.voice.languages import detect_language

    langs = ["en-IN", "te-IN", "hi-IN"]
    assert detect_language("open YouTube", langs) == "en-IN"
    assert detect_language("యూట్యూబ్ ఓపెన్ చెయ్యి", langs) == "te-IN"
    assert detect_language("YouTube ఓపెన్ చెయ్యి", langs) == "te-IN"  # code-mixed
    assert detect_language("यूट्यूब खोलो", langs) == "hi-IN"
    assert detect_language("యూట్యూబ్", ["en-IN"]) == "en-IN"  # Telugu not enabled


def test_auto_language_answers_in_the_language_spoken():
    async def scenario():
        a, stt, tts, out, *_ = make(auto_languages=["en-IN", "te-IN", "hi-IN"], beeps=False)
        await a.on_wake()
        await say(stt, "ఈరోజు వాతావరణం ఎలా ఉంది")
        await a.wait_idle()
        assert a.ctx.language == "te-IN" and a.lang.code == "te-IN"
        assert tts.languages[-1] == "te-IN"  # spoken with the Telugu voice model
        await asyncio.sleep(0.01)
        await say(stt, "and in English please")
        await a.wait_idle()
        assert a.ctx.language == "en-IN" and tts.languages[-1] == "en-IN"
        await a.close()

    asyncio.run(scenario())


def test_announcement_when_idle_is_spoken_then_it_listens_for_a_follow_up():
    async def scenario():
        a, stt, tts, out, *_ = make(beeps=False)
        assert a.state is State.IDLE
        a.announce("The cheapest train is at 8 am. Should I book it?")
        await asyncio.sleep(0.02)
        await a.wait_idle()
        assert tts.spoken == ["The cheapest train is at 8 am.", "Should I book it?"]
        assert a.state is State.LISTENING  # "yes" works without the wake word
        assert a.history[-1].role == "assistant" and "8 am" in a.history[-1].text
        await a.close()

    asyncio.run(scenario())


def test_announcement_task_is_tracked_and_closed_with_the_assistant():
    async def scenario():
        a, stt, tts, out, *_ = make(beeps=False)
        before = len(a._background)
        a.announce("Your download finished.")
        assert len(a._background) == before + 1  # referenced while it speaks
        await asyncio.sleep(0.02)
        await a.wait_idle()
        assert tts.spoken == ["Your download finished."]
        await a.close()

    asyncio.run(scenario())


def test_announcement_while_answering_comes_right_after_the_reply():
    async def scenario():
        a, stt, tts, out, *_ = make(beeps=False)
        await a.on_wake()
        await say(stt, "what time is it")
        await asyncio.sleep(0)
        assert a.state is State.RESPONDING
        a.announce("Your Amazon search is done.")
        await a.wait_idle()
        assert tts.spoken[-1] == "Your Amazon search is done."
        assert tts.spoken.index("Your Amazon search is done.") > 0  # after the reply itself
        await a.close()

    asyncio.run(scenario())


def test_announcement_switches_to_its_language():
    async def scenario():
        a, stt, tts, out, *_ = make(beeps=False, auto_languages=["en-IN", "te-IN"])
        a.announce("అయిపోయింది", "te-IN")
        await asyncio.sleep(0.02)
        await a.wait_idle()
        assert tts.languages[-1] == "te-IN" and a.ctx.language == "te-IN"
        await a.close()

    asyncio.run(scenario())


def test_announcement_during_silent_follow_up_is_spoken_at_once():
    async def scenario():
        a, stt, tts, out, *_ = make(beeps=False, followup_seconds=5)
        await a.on_wake()
        await say(stt, "hello")
        await a.wait_idle()
        assert a.state is State.LISTENING  # waiting for a follow-up, nobody talking
        a.announce("Your download finished.")
        await asyncio.sleep(0.02)
        await a.wait_idle()
        assert tts.spoken[-1] == "Your download finished."
        await a.close()

    asyncio.run(scenario())


def test_conversation_end_hands_its_turns_to_the_learner_once():
    async def scenario():
        seen = []
        a, stt, *_ = make(beeps=False)
        a.on_conversation_end = lambda turns: seen.append([t.text for t in turns])
        await a.on_wake()
        await say(stt, "I go to the gym at six")
        await a.wait_idle()
        await asyncio.sleep(0.3)  # follow-up window ends -> idle
        assert a.state is State.IDLE
        assert seen == [["I go to the gym at six", "Echo I go to the gym at six."]]
        await a.on_wake()
        await asyncio.sleep(0.3)  # woke but said nothing: nothing to learn
        assert len(seen) == 1
        await a.close()

    asyncio.run(scenario())


def test_barge_in_rules_from_a_real_log():
    from app.desktop.assistant import is_barge_in

    just_said = {"okay,", "okay", "sir", "i'll", "do", "that", "too"}
    assert not is_barge_in("Okay, sir.", just_said)  # our previous reply, heard back
    assert not is_barge_in("Babu.", set(), "te-IN")  # our Telugu voice heard as a stray word
    assert not is_barge_in("Babu stuck.", set(), "te-IN")  # still too short while speaking Telugu
    assert is_barge_in("stop", just_said)
    assert is_barge_in("ఆగు", set(), "te-IN")
    assert is_barge_in("no, open Gmail instead", just_said)
    assert is_barge_in("what's the time now", set(), "te-IN")


def test_echo_of_the_previous_reply_does_not_interrupt_the_next_one():
    async def scenario():
        a, stt, tts, out, *_ = make(brain=SlowBrain(), barge_in=True, beeps=False)
        a._said.append((time.monotonic(), ["okay,", "sir,", "i'll", "do", "that", "too."]))
        await a.on_wake()
        session = stt.session
        await say(stt, "story")
        await asyncio.sleep(0.05)
        assert a.state is State.RESPONDING
        await session.on_event(Transcript("Okay, sir.", is_final=True, speech_final=True))
        await session.on_event(Transcript("Babu.", is_final=True, speech_final=True))
        assert a.state is State.RESPONDING  # neither cut the reply off
        await a.close()

    asyncio.run(scenario())


def test_echo_with_numbers_and_short_scraps_from_a_real_log():
    from app.desktop.assistant import _spoken_words, is_barge_in, is_echo

    said = _spoken_words("It is 4:47 PM, sir.") | _spoken_words("On it, sir. I'll tell you when it's done.")
    for heard in ["It is four forty seven p", "On a", "It is 04:47PM."]:
        assert is_echo(heard, said) and not is_barge_in(heard, said)
    said = _spoken_words("Yes, sir, it is Saturday, 5 December 2026, 4:48 PM.")
    assert is_echo("five december twenty twenty six", said)
    for heard in ["open spotify", "stop", "Jarvis, what's the weather", "no, open youtube"]:
        assert not is_echo(heard, said) and is_barge_in(heard, said)
    # talk in the room is not the owner interrupting (the real log of 16 Dec: these cut Jarvis off)
    for heard in ["what's the weather like there", "అరేయ్ అది ఇది వేసుందిరా", "ಹ್ಮ್ ಕೈಂದ್ರು ಅಂತಂಗೆ ಕ್ಲಿಕ್"]:
        assert not is_barge_in(heard, said)
    assert is_barge_in("వాల్యూమ్ తగ్గించు", said, "te-IN")  # a command still is


def test_without_the_wake_word_long_room_talk_is_not_a_command():
    from app.desktop.assistant import addressed_to_jarvis

    room = "పిఆర్ వచ్చినా నువ్వు పెట్టిన ఇచ్చింది ఫస్ట్ పిఆర్ నేను ఫెయిల్ అయ్యాను అందుకే"
    assert not addressed_to_jarvis(room)  # this muted the laptop
    for meant in ("yes", "no, the other one", "play the video", "Jarvis, open the PR page in Chrome please now",
                  "set the volume to forty", "అవును"):
        assert addressed_to_jarvis(meant), meant


def test_follow_up_room_talk_is_ignored_but_a_wake_word_turn_is_not():
    async def scenario():
        a, stt, tts, out, store, events = make(followup_seconds=1.0, max_turn_seconds=3.0)
        await a.on_wake()
        await asyncio.sleep(a._beep_seconds + 0.05)
        long_question = "what do you think about the new phone that my cousin bought last week in the city"
        await say(stt, long_question)  # after the wake word: it counts, however long
        await a.wait_idle()
        assert tts.spoken == [f"Echo {long_question}."]
        await until(lambda: a.state is State.LISTENING)  # the follow-up window
        await say(stt, "and then he said the screen broke on the second day and nobody would fix it")
        await until(lambda: a.state is State.IDLE)
        assert len(tts.spoken) == 1  # people talking: ignored, nothing done
        await a.close()

    asyncio.run(scenario())


# ---- half a sentence: "open VS Code and..." waits for the rest ---------------------------------------------


def test_sounds_unfinished():
    from app.desktop.assistant import sounds_unfinished

    for said in ("open VS Code and", "Jarvis VS Code window open చేసి", "पहले YouTube खोलो फिर", "set an alarm for"):
        assert sounds_unfinished(said), said
    for said in ("open VS Code", "వాల్యూమ్ పెంచు", "अगला गाना चलाओ", "what's the time?", ""):
        assert not sounds_unfinished(said), said


def test_a_pause_after_and_waits_for_the_rest_then_answers_once(monkeypatch):
    from app.desktop import assistant as module

    monkeypatch.setattr(module, "MORE_WORDS_SECONDS", 0.3)

    async def scenario():
        a, stt, tts, out, store, events = make(followup_seconds=1.0, max_turn_seconds=3.0)
        await a.on_wake()
        await asyncio.sleep(a._beep_seconds + 0.05)
        await say(stt, "open VS Code and")
        assert a.state is State.LISTENING  # not answered yet: it's waiting for the rest
        await asyncio.sleep(0.1)
        await say(stt, "the ai-agent folder")
        await a.wait_idle()
        assert tts.spoken == ["Echo open VS Code and the ai-agent folder."]  # one request, the whole sentence
        await a.close()

    asyncio.run(scenario())


def test_after_the_pause_half_a_sentence_is_still_answered(monkeypatch):
    from app.desktop import assistant as module

    monkeypatch.setattr(module, "MORE_WORDS_SECONDS", 0.1)

    async def scenario():
        a, stt, tts, out, store, events = make(followup_seconds=1.0, max_turn_seconds=3.0)
        await a.on_wake()
        await asyncio.sleep(a._beep_seconds + 0.05)
        await say(stt, "open YouTube and")
        await until(lambda: tts.spoken)
        assert tts.spoken == ["Echo open YouTube and."]
        await a.close()

    asyncio.run(scenario())


def test_transcripts_in_a_script_the_owner_doesnt_speak_are_noise():
    from app.desktop.assistant import _foreign

    for noise in ("ಹ್ಮ್ ಕೈಂದ್ರು ಅಂತಂಗೆ ಕ್ಲಿಕ್", "Привет мир"):  # Kannada / Cyrillic: from room noise in the log
        assert _foreign(noise)
    for said in ("వాల్యూమ్ పెంచు", "आवाज़ बढ़ाओ", "open YouTube", "Play Бутта song", "pi r či na", "123"):
        assert not _foreign(said), said


def test_noise_in_another_script_neither_interrupts_nor_becomes_a_command():
    async def scenario():
        a, stt, tts, out, store, events = make(followup_seconds=1.0, max_turn_seconds=2.0)
        await a.on_wake()
        await asyncio.sleep(a._beep_seconds + 0.05)
        await say(stt, "ಹ್ಮ್ ಕೈಂದ್ರು ಅಂತಂಗೆ ಕ್ಲಿಕ್")
        await asyncio.sleep(0.1)
        assert tts.spoken == [] and a.state is State.LISTENING  # ignored: still waiting for the owner
        await say(stt, "what time is it")
        await a.wait_idle()
        assert tts.spoken == ["Echo what time is it."]
        await a.close()

    asyncio.run(scenario())


def test_an_answer_to_jarvis_question_is_never_room_talk():
    class AskBrain:
        def __init__(self):
            self.heard = []

        def opening(self, ctx):
            return _nothing()

        async def respond(self, ctx, history, text):
            self.heard.append(text)
            yield "Which video should I play, sir?" if len(self.heard) == 1 else "Playing it."

        async def summarize(self, ctx, history):
            return None

    async def scenario():
        brain = AskBrain()
        a, stt, tts, out, store, events = make(brain=brain, followup_seconds=1.0, max_turn_seconds=3.0)
        await a.on_wake()
        await asyncio.sleep(a._beep_seconds + 0.05)
        await say(stt, "play the second video on youtube")
        await a.wait_idle()
        await until(lambda: a.state is State.LISTENING)
        await say(stt, "the second video that's showing on the home page right now")  # 11 words, no "Jarvis"
        await a.wait_idle()
        assert brain.heard[-1] == "the second video that's showing on the home page right now"
        await a.close()

    asyncio.run(scenario())


async def _nothing():
    return
    yield


def test_a_lost_speaker_is_noticed_once_and_restarts_the_audio(monkeypatch, caplog):
    """18 Dec 22:05: 'There is no driver installed' for every sentence, and every reply silent."""
    import argparse

    import pytest

    from app.desktop import __main__ as desktop
    from app.desktop import audio

    class Gone(FakeStream):
        def write(self, data):
            raise OSError("There is no driver installed on your system.")

    class Mic:
        def __init__(self, loop, device):
            self.queue = asyncio.Queue()
            self.queue.put_nowait(b"frame")

        def start(self):
            pass

        def close(self):
            pass

    monkeypatch.setattr(audio, "MicInput", Mic)

    async def scenario():
        spk = SpeakerOutput(24000, stream=Gone())
        assert not spk.broken
        spk.play(b"\x00\x00" * 5000)
        spk.play(b"\x00\x00" * 5000)
        await asyncio.wait_for(spk.drain(), 2)  # never hangs on a dead speaker
        assert spk.broken and caplog.text.count("the speaker stopped working") == 1
        args = argparse.Namespace(input_device=None, mode="push-none")
        with pytest.raises(desktop.MicStopped):  # the quiet restart that re-reads the devices
            await desktop._voice_loop(argparse.Namespace(output=spk), args, None, detector=object())
        spk.close()

    asyncio.run(scenario())


def test_the_next_turn_is_heard_by_deepgram_again_after_an_offline_spell():
    async def scenario():
        stt = FakeSTT()
        a, *_ = make(stt=stt, barge_in=True, beeps=False, followup_seconds=5)
        await a.on_wake()
        first = a._stt
        stt.should_reopen = lambda session: session is first
        a._words.append("hello there")
        await a._end_user_turn()
        await until(lambda: a._stt is not None)
        assert a._stt is not first
        await a.close()

    asyncio.run(scenario())
