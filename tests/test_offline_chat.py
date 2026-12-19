"""The laptop's own chat model when no online AI can answer (app/desktop/offline_chat.py). Never the real model."""

from __future__ import annotations

import asyncio
import hashlib
import io
import zipfile

import pytest

from app.desktop import offline_chat


@pytest.fixture
def on(monkeypatch, tmp_path):
    monkeypatch.setenv("OFFLINE_CHAT", "on")
    monkeypatch.setattr(offline_chat, "folder", lambda: tmp_path)
    return tmp_path


def say(text, answer, language="en-IN"):
    asked = []
    got = asyncio.run(offline_chat.reply(text, language, "Jai", ask=lambda s, t: asked.append((s, t)) or answer))
    return got, asked


def test_it_chats_in_three_languages(on):
    got, asked = say("what's up", "All good, sir! \U0001F60A How are you? Third sentence.")
    assert got == "All good, sir! How are you?" and "Jai" in asked[0][0] and "English" in asked[0][0]
    assert say("బాగున్నావా", "అవును, నేను బాగున్నాను. (I am fine.)", "te-IN")[0] == "అవును, నేను బాగున్నాను."
    assert say("कैसे हो", "मैं ठीक हूँ। आप कैसे हैं?", "hi-IN")[0] == "मैं ठीक हूँ। आप कैसे हैं?"
    assert say("బాగున్నావా", "I am fine.", "te-IN")[0] is None  # the wrong language
    assert say("నీకు తెలుగు వచ్చా", "అవును, అర్థమవుతున్నాను.", "te-IN")[0]  # "I understand" isn't a claim
    assert say("హలో", "నేను వాట్సాప్ ఓపెన్ చేశాను.", "te-IN")[0] is None  # this is


@pytest.mark.parametrize("said", [
    "send hi to daddy on whatsapp", "पापा को मैसेज भेजो", "అమ్మకి మెసేజ్ పంపు", "open the file", "delete my photos",
    "call amma", "volume 40", "open daddy chat"])
def test_a_request_to_do_something_never_reaches_it(on, said):
    assert say(said, "Sure!") == (None, [])


@pytest.mark.parametrize("answer", [
    "I have opened WhatsApp.", "I can send that message for you.", "मैं पापा को मैसेज भेज सकता हूँ।",
    "నేను మెసేజ్ పంపుతాను.", "", "   "])
def test_a_reply_that_claims_or_offers_a_deed_is_not_said(on, answer):
    language = "te-IN" if "నే" in answer else "hi-IN" if "मैं" in answer else "en-IN"
    assert say("hello", answer, language)[0] is None


def test_off_not_downloaded_or_failing_is_just_nothing(on, monkeypatch):
    assert asyncio.run(offline_chat.reply("hello", "en-IN")) is None  # not downloaded

    def broken(system, text):
        raise TimeoutError("slow")

    assert asyncio.run(offline_chat.reply("hello", "en-IN", ask=broken)) is None
    monkeypatch.setenv("OFFLINE_CHAT", "off")
    assert say("hello", "Hi!") == (None, [])


def test_a_download_is_checked_and_unpacked_flat(on, monkeypatch):
    archive = io.BytesIO()
    with zipfile.ZipFile(archive, "w") as z:
        for name in ("llama-server.exe", "llama.dll", "llama-cli.exe", "llama-bench-impl.dll", "../../evil.dll"):
            z.writestr(name, name)
    files = {offline_chat.RUNTIME_URL: archive.getvalue(), offline_chat.MODEL_URL: b"model"}
    monkeypatch.setattr(offline_chat.urllib.request, "urlopen", lambda url, timeout=0: io.BytesIO(files[url]))
    assert not offline_chat.download() and not offline_chat.ready()  # not the expected checksums
    assert [p.name for p in on.iterdir()] == []
    monkeypatch.setattr(offline_chat, "RUNTIME_SHA", hashlib.sha256(files[offline_chat.RUNTIME_URL]).hexdigest())
    monkeypatch.setattr(offline_chat, "MODEL_SHA", hashlib.sha256(b"model").hexdigest())
    assert offline_chat.download() and offline_chat.ready()
    kept = {p.name for p in offline_chat.server_file().parent.iterdir()}
    assert kept == {"llama-server.exe", "llama.dll", "evil.dll"}
    assert not (on.parent / "evil.dll").exists()


def test_no_download_when_off_or_there_already(on, monkeypatch):
    started = []
    monkeypatch.setattr("sys.platform", "win32")
    monkeypatch.setattr(offline_chat.threading, "Thread", lambda **k: started.append(k["name"]) or type(
        "T", (), {"start": lambda self: None})())
    offline_chat.download_in_background()
    assert started == ["offline-chat-download"]
    monkeypatch.setenv("OFFLINE_CHAT", "off")
    offline_chat.download_in_background()
    assert len(started) == 1
