"""Hearing with no internet: Vosk takes over when Deepgram can't be reached (fake recognizer, no model)."""

import asyncio
import json
import sys
import types

import pytest

from app.tools._shell import data_dir
from app.voice import offline_stt
from app.voice.stt import Transcript


def run(coro):
    return asyncio.run(coro)


def install_model(name="en"):
    (data_dir() / "vosk" / name / "am").mkdir(parents=True)


class FakeRecognizer:
    """Says "volume" while audio comes in, then "volume forty" when a frame marked END arrives."""

    def __init__(self, model, rate, words=""):
        self.model, self.rate, self.words, self.heard = model, rate, words, b""

    def AcceptWaveform(self, audio):
        self.heard += audio
        return audio == b"END"

    def Result(self):
        return json.dumps({"text": "volume forty"})

    def FinalResult(self):  # the command recognizer
        return json.dumps({"text": "[unk] volume 40"})

    def Reset(self):
        self.heard = b""

    def PartialResult(self):
        return json.dumps({"partial": "volume" if self.heard else ""})


def vosk(loads):
    return offline_stt.VoskSTT(load_model=lambda path: loads.append(path) or "model",
                               make_recognizer=FakeRecognizer)


def test_vosk_session_turns_audio_into_transcripts():
    install_model()
    events, loads = [], []

    async def on_event(e):
        events.append(e)

    async def go():
        stt = vosk(loads)
        session = await stt.open("en-IN", "", on_event, encoding="linear16", sample_rate=16000)
        for frame in (b"a", b"b", b"END"):
            await session.send(frame)
        await session.close()
        await session.send(b"after close")  # ignored
        await stt.open("en-IN", "", on_event)  # the model is loaded once
    run(go())
    assert events == [Transcript("volume", is_final=False), Transcript("volume forty", True, True)]
    assert loads == [data_dir() / "vosk" / "en"]


def test_model_for_the_language_else_english():
    assert offline_stt.model_dir("te-IN") is None
    install_model("en")
    assert offline_stt.model_dir("te-IN").name == "en"
    assert offline_stt.model_dir("multi").name == "en"
    install_model("te")
    assert offline_stt.model_dir("te-IN").name == "te"
    assert offline_stt.installed_models() == ["en", "te"]


def test_no_model_is_a_clear_error():
    async def on_event(e):
        pass

    with pytest.raises(RuntimeError, match="no offline speech model"):
        run(vosk([]).open("en-IN", "", on_event))
    install_model()
    with pytest.raises(ValueError):  # phone calls send mu-law: not for Vosk
        run(vosk([]).open("en-IN", "", on_event, encoding="mulaw", sample_rate=8000))


class Deepgram:
    def __init__(self, fail=None, hang=False):
        self.fail, self.hang, self.opened = fail, hang, 0

    async def open(self, language, model, on_event, **kwargs):
        self.opened += 1
        if self.hang:
            await asyncio.sleep(30)
        if self.fail:
            raise OSError(self.fail)
        return "deepgram session"


class Offline:
    def __init__(self):
        self.opened = 0

    async def open(self, language, model, on_event, **kwargs):
        self.opened += 1
        return "vosk session"


def test_deepgram_first_then_vosk_when_it_cant_be_reached(monkeypatch):
    clock = [0.0]
    deepgram, offline = Deepgram(fail="getaddrinfo failed"), Offline()
    stt = offline_stt.FallbackSTT(deepgram, offline, clock=lambda: clock[0])
    assert run(stt.open("en-IN", "nova-3", None)) == "vosk session"
    assert run(stt.open("en-IN", "nova-3", None)) == "vosk session"
    assert deepgram.opened == 1  # skipped for a while: no waiting for another failure on each wake
    clock[0] += offline_stt.RETRY_AFTER + 1
    deepgram.fail = None
    assert run(stt.open("en-IN", "nova-3", None)) == "deepgram session"

    monkeypatch.setattr(offline_stt, "CONNECT_TIMEOUT", 0.05)
    hanging = offline_stt.FallbackSTT(Deepgram(hang=True), Offline())
    assert run(hanging.open("en-IN", "nova-3", None)) == "vosk session"


def test_a_conversation_heard_offline_goes_back_to_deepgram():
    clock = [0.0]
    deepgram = Deepgram(fail="TimeoutError")
    stt = offline_stt.FallbackSTT(deepgram, Offline(), clock=lambda: clock[0])
    session = run(stt.open("en-IN", "nova-3", None))
    assert not stt.should_reopen(session)  # only just failed
    clock[0] += offline_stt.BACK_ONLINE_AFTER + 1
    assert not stt.should_reopen("deepgram session")  # a good session is never dropped
    deepgram.fail = None
    assert stt.should_reopen(session) and run(stt.open("en-IN", "nova-3", None)) == "deepgram session"


def test_only_switched_on_when_vosk_and_a_model_are_there(monkeypatch):
    deepgram = Deepgram()
    monkeypatch.setitem(sys.modules, "vosk", None)  # not installed
    assert offline_stt.with_offline_stt(deepgram) is deepgram
    monkeypatch.setitem(sys.modules, "vosk", types.ModuleType("vosk"))
    assert offline_stt.with_offline_stt(deepgram) is deepgram  # no model yet
    install_model()
    wrapped = offline_stt.with_offline_stt(deepgram)
    assert isinstance(wrapped, offline_stt.FallbackSTT) and wrapped.primary is deepgram


def test_the_command_recognizer_wins_only_with_a_command_the_open_one_missed():
    pick = offline_stt.pick_text
    assert pick("said the volume three forty four day", "set the volume to forty") == "set the volume to forty"
    assert pick("what time is it", "[unk] what time is it") == "what time is it"
    assert pick("open youtube", "open you") == "open youtube"  # the open one is a command already
    # not a command either way: the open words, not the forced-in ones
    assert pick("remind me to call mother at five", "remind me to copy louder at five") == \
        "remind me to call mother at five"
    assert pick("remind me to call amma", "remind me to [unk]") == "remind me to call amma"
    assert pick("hello there", "[unk]") == "hello there"
    assert pick("", "") == ""


def test_english_sessions_also_run_the_command_recognizer():
    install_model("en")
    install_model("hi")
    made = []

    def make(model, rate, words=""):
        made.append(bool(words))
        return FakeRecognizer(model, rate, words)

    events = []

    async def on_event(e):
        events.append(e)

    async def go():
        stt = offline_stt.VoskSTT(load_model=lambda p: "m", make_recognizer=make)
        session = await stt.open("en-IN", "", on_event)
        await session.send(b"END")
        await stt.open("hi-IN", "", on_event)
    run(go())
    assert made == [False, True, True]  # Hindi: one recognizer, limited to its offline commands' words
    assert events[-1] == Transcript("volume forty", True, True)  # the open words: already a command


# ---- Telugu / Hindi offline: every installed language listens in auto mode ----------------------------------


def test_telugu_and_hindi_command_words_come_from_their_offline_commands():
    te, hi = offline_stt.command_words("te").split(), offline_stt.command_words("hi").split()
    assert {"వాల్యూమ్", "పెంచు", "చెయ్యి", "బ్యాటరీ", "వినడం", "ఆపు"} <= set(te)
    assert {"आवाज़", "बढ़ाओ", "करो", "अगला", "गाना", "सुनना"} <= set(hi)
    assert not any("‌" in w or len(w) < 2 for w in te + hi)  # no regex fragments
    assert offline_stt.command_words("ta") is None


@pytest.mark.parametrize("finals, heard", [
    ({"en": "when i do", "te": "వెనక్కి వెళ్ళు", "hi": "विनय की केवल"}, "వెనక్కి వెళ్ళు"),  # Telugu command
    ({"en": "ghana", "te": "పిచ్", "hi": "पिछला गाना"}, "पिछला गाना"),  # Hindi command
    ({"en": "how much battery", "te": "మార్చ్ బ్యాటరీ", "hi": "बैटरी"}, "how much battery"),  # English first
    ({"en": "call mother", "te": "కాల్", "hi": "कॉल"}, "call mother"),  # nobody's command: the English words
    ({"te": "వాల్యూమ్ పెంచు"}, "వాల్యూమ్ పెంచు"),  # only one model heard anything
])
def test_the_language_whose_words_are_a_command_wins(finals, heard):
    assert offline_stt.choose(finals, ["en", "te", "hi"]) == heard


class SaysPerModel(FakeRecognizer):
    """Each language's model hears something different; the command-word recognizer hears nothing useful."""

    TEXT = {"en": "when i do", "te": "వెనక్కి వెళ్ళు", "hi": "विनय की केवल"}

    def Result(self):
        return json.dumps({"text": self.TEXT[self.model]})

    def FinalResult(self):
        return json.dumps({"text": "[unk]"})

    def PartialResult(self):
        return json.dumps({"partial": f"{self.model}…" if self.heard else ""})


def test_auto_mode_listens_in_every_installed_language_and_reports_one_sentence(monkeypatch):
    for lang in ("en", "te", "hi"):
        install_model(lang)
    events = []

    async def on_event(e):
        events.append(e)

    async def go():
        stt = offline_stt.VoskSTT(load_model=lambda path: path.name, make_recognizer=SaysPerModel)
        session = await stt.open("multi", "", on_event)
        assert isinstance(session, offline_stt.MultiSession) and session.languages == ["en", "te", "hi"]
        await session.send(b"vol")
        await session.send(b"END")
        await session.close()
    run(go())
    partials = [e.text for e in events if not e.is_final]
    finals = [e.text for e in events if e.is_final]
    assert partials == ["en…"]  # partial words from the first language only
    assert finals == ["వెనక్కి వెళ్ళు"]  # one sentence: the one that is a command


def test_a_model_that_heard_nothing_doesnt_hold_up_the_answer(monkeypatch):
    install_model("en")
    install_model("te")
    monkeypatch.setattr(offline_stt, "MULTI_GRACE", 0.05)
    events = []

    class TeluguOnly(SaysPerModel):
        TEXT = {"en": "", "te": "వాల్యూమ్ పెంచు"}

    async def on_event(e):
        events.append(e)

    async def go():
        stt = offline_stt.VoskSTT(load_model=lambda path: path.name, make_recognizer=TeluguOnly)
        session = await stt.open("multi", "", on_event)
        await session.send(b"END")
        await asyncio.sleep(0.2)
        await session.close()
    run(go())
    assert [e.text for e in events if e.is_final] == ["వాల్యూమ్ పెంచు"]


def test_telugu_listens_only_for_its_command_words_and_drops_unknown_speech():
    install_model("te")
    made, events = [], []

    class Heard(FakeRecognizer):
        def Result(self):
            return json.dumps({"text": "[unk] వాల్యూమ్ పెంచు [unk]"})

    def make(model, rate, words=""):
        made.append(words)
        return Heard(model, rate, words)

    async def on_event(e):
        events.append(e)

    async def go():
        stt = offline_stt.VoskSTT(load_model=lambda p: "m", make_recognizer=make)
        session = await stt.open("te-IN", "", on_event)
        await session.send(b"END")
    run(go())
    assert len(made) == 1 and "వాల్యూమ్" in made[0]  # only the command-word recognizer
    assert events[-1] == Transcript("వాల్యూమ్ పెంచు", True, True)


def test_command_words_reach_vosk_unescaped(monkeypatch):
    seen = {}

    class FakeVosk:
        @staticmethod
        def KaldiRecognizer(model, rate, grammar=None):
            seen["grammar"] = grammar

    monkeypatch.setitem(sys.modules, "vosk", FakeVosk)
    offline_stt._vosk_recognizer("m", 16000, "వాల్యూమ్ पेंचु")
    assert "వాల్యూమ్" in seen["grammar"] and "\\u" not in seen["grammar"]  # Vosk can't read "\u0c35" escapes


def test_a_fixed_language_or_one_model_still_uses_a_single_session():
    install_model("en")

    async def go():
        stt = offline_stt.VoskSTT(load_model=lambda path: path.name, make_recognizer=FakeRecognizer)
        assert isinstance(await stt.open("multi", "", lambda e: None), offline_stt.VoskSession)  # only English
        install_model("te")
        assert isinstance(await stt.open("te-IN", "", lambda e: None), offline_stt.VoskSession)
    run(go())
