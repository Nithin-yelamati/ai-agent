"""Telegram voice notes: speak to Jarvis from the phone, get a spoken answer back (Nithin, issue #44).

The owner holds the mic button in the bot chat and says something (Telugu, Hindi or English). Then:

    voice note (OGG/Opus) -> Deepgram (same model and language as the laptop) -> text
    text -> handle_text(text, language)  (the Telegram bot's brain call, Surya's part of #44)
    reply -> ElevenLabs (Jarvis's voice, the model for that language) -> MP3
    -> sent back as a voice note, with the reply as its caption

Plain time/date questions are answered from the clock (app/agents/clock_answers.py) inside
handle_text, like on the laptop. Only the owner's chat is answered: anything else is ignored.
"""

from __future__ import annotations

import asyncio
import logging
from collections.abc import Awaitable, Callable
from dataclasses import dataclass
from typing import ClassVar

from app.tools import telegram
from app.voice.languages import detect_language, looks_garbled

log = logging.getLogger(__name__)

HandleText = Callable[[str, str], Awaitable[str]]  # (text, language) -> reply

LANGUAGES = ["en-IN", "te-IN", "hi-IN"]
DEEPGRAM_URL = "https://api.deepgram.com/v1/listen"
FILE_URL = "https://api.telegram.org/file/bot{token}/{path}"
VOICE_FORMAT = "mp3_22050_32"  # Telegram plays MP3 voice notes; ElevenLabs refused mp3_44100_64 (401) for us
MAX_CAPTION = 1000  # Telegram's caption limit is 1024
MAX_VOICE_BYTES = 20 * 1024 * 1024  # bots can't download bigger files

DIDNT_HEAR = {
    "en-IN": "Sorry, I couldn't hear anything in that voice note.",
    "te-IN": "క్షమించండి, ఆ వాయిస్ నోట్‌లో ఏమీ వినిపించలేదు.",
    "hi-IN": "माफ़ कीजिए, उस वॉइस नोट में कुछ सुनाई नहीं दिया।",
}
NOT_SURE = ("I'm not sure I heard that right (I got: \"{heard}\"), so I didn't do anything. "
            "Please say it again, or type it.\n"
            "సరిగ్గా వినిపించలేదు, అందుకే ఏమీ చేయలేదు. మళ్ళీ చెప్పండి, లేదా టైప్ చేయండి.")
SOMETHING_WRONG = {
    "en-IN": "Sorry, something went wrong. Please try again.",
    "te-IN": "క్షమించండి, ఏదో తప్పు జరిగింది. దయచేసి మళ్ళీ ప్రయత్నించండి.",
    "hi-IN": "माफ़ कीजिए, कुछ गड़बड़ हो गई। कृपया फिर से कोशिश करें।",
}


@dataclass
class VoiceReply:
    heard: str
    language: str
    text: str
    audio: bytes = b""  # MP3; empty if the voice couldn't be made (the text is still sent)


def _client():
    import httpx

    return httpx.AsyncClient(timeout=60)


# ---- speech to text / text to speech ---------------------------------------------------------

def listen_params(language: str = "multi", model: str = "nova-3") -> dict:
    return {"model": model, "language": language, "smart_format": "true", "punctuate": "true"}


def transcript_of(body: dict) -> str:
    """The text from a Deepgram pre-recorded reply ("" if nothing was heard)."""
    try:
        return (body["results"]["channels"][0]["alternatives"][0].get("transcript") or "").strip()
    except (KeyError, IndexError, TypeError):
        return ""


async def transcribe(audio: bytes, api_key: str, *, language: str = "multi", model: str = "nova-3",
                     mime: str = "audio/ogg", client=None) -> str:
    """A whole voice note to text, with Deepgram's pre-recorded API (one request)."""
    own = client is None
    client = client or _client()
    try:
        resp = await client.post(DEEPGRAM_URL, params=listen_params(language, model), content=audio,
                                 headers={"Authorization": f"Token {api_key}", "Content-Type": mime})
        resp.raise_for_status()
        return transcript_of(resp.json())
    finally:
        if own:
            await client.aclose()


async def speak(text: str, language: str, tts) -> bytes:
    """The reply in Jarvis's voice (tts: an ElevenLabsTTS made with output_format=VOICE_FORMAT)."""
    chunks = [chunk async for chunk in tts.stream(text, language)]
    return b"".join(chunks)


# ---- one voice note --------------------------------------------------------------------------

async def handle_voice(audio: bytes, handle_text: HandleText, *, transcribe_fn, tts=None,
                       languages: list[str] | None = None) -> VoiceReply:
    """Voice note in, VoiceReply out. transcribe_fn(audio) -> text; tts=None means text only."""
    heard = (await transcribe_fn(audio)).strip()
    language = detect_language(heard, languages or LANGUAGES) if heard else "en-IN"
    if not heard:
        return VoiceReply(heard="", language=language, text=DIDNT_HEAR["en-IN"])
    log.info("telegram voice: %r (%s)", heard, language)
    if looks_garbled(heard, languages or LANGUAGES):
        # Acting on a mishearing is worse than asking: a garbled clip once became a stray reminder.
        log.warning("telegram voice: looks misheard, asking again: %r", heard)
        return VoiceReply(heard=heard, language="en-IN", text=NOT_SURE.format(heard=heard[:60]))
    try:
        reply = (await handle_text(heard, language)).strip()
    except Exception:
        log.exception("telegram voice: the brain failed")
        reply = SOMETHING_WRONG.get(language, SOMETHING_WRONG["en-IN"])
    audio_out = b""
    if tts is not None and reply:
        try:
            audio_out = await speak(reply, language, tts)
        except Exception as exc:  # no voice at all: the text still goes
            log.warning("telegram voice: couldn't make the voice reply: %s", exc)
    return VoiceReply(heard=heard, language=language, text=reply, audio=audio_out)


# ---- Telegram plumbing ----------------------------------------------------------------------

def owner_voice(message: dict, owner_chat: str) -> dict | None:
    """The voice/audio file of a message from the owner's chat, or None (not a voice note, or not the owner)."""
    chat = str(((message or {}).get("chat") or {}).get("id") or "")
    if not owner_chat or chat != str(owner_chat):
        if chat:
            log.warning("telegram voice: ignored a message from chat %s (not the owner)", chat)
        return None
    voice = message.get("voice") or message.get("audio")
    if not voice or not voice.get("file_id"):
        return None
    if (voice.get("file_size") or 0) > MAX_VOICE_BYTES:
        return None
    return voice


async def download(file_id: str, tok: str, client) -> bytes:
    info = await client.post(telegram.API.format(token=tok, method="getFile"), json={"file_id": file_id})
    path = ((info.json() or {}).get("result") or {}).get("file_path")
    if not path:
        raise RuntimeError("Telegram didn't give the voice note's file")
    resp = await client.get(FILE_URL.format(token=tok, path=path))
    resp.raise_for_status()
    return resp.content


async def send_reply(reply: VoiceReply, chat: str, tok: str, client) -> None:
    """The voice note with the text as its caption; a long text (or no voice) goes as a message."""
    caption = reply.text if len(reply.text) <= MAX_CAPTION else ""
    if reply.audio:
        resp = await client.post(
            telegram.API.format(token=tok, method="sendVoice"),
            data={"chat_id": chat, **({"caption": caption} if caption else {})},
            files={"voice": ("jarvis.mp3", reply.audio, "audio/mpeg")},
        )
        resp.raise_for_status()
        if caption:
            return
    await client.post(telegram.API.format(token=tok, method="sendMessage"),
                      json={"chat_id": chat, "text": reply.text[:telegram.MAX_TEXT]})


async def answer_voice_message(message: dict, handle_text: HandleText, *, settings, tts=None,
                               client=None) -> VoiceReply | None:
    """Everything for one incoming Telegram message: None if it isn't the owner's voice note.

    The Telegram bot (issue #44, part 1) calls this for each update that has a voice note.
    """
    tok, owner = telegram.token(), telegram.chat_id()
    voice = owner_voice(message, owner)
    if voice is None or not tok:
        return None
    own = client is None
    client = client or _client()
    try:
        audio = await download(voice["file_id"], tok, client)

        async def hear(data: bytes) -> str:
            return await transcribe(data, settings.deepgram_api_key, client=client,
                                    language=settings.local_stt_language or "multi",
                                    model=settings.local_stt_model or "nova-3",
                                    mime=voice.get("mime_type") or "audio/ogg")

        reply = await handle_voice(audio, handle_text, transcribe_fn=hear, tts=tts)
        await send_reply(reply, owner, tok, client)
        return reply
    finally:
        if own:
            await client.aclose()


class EdgeVoice:
    """Free backup voice (Microsoft's neural voices, the edge-tts package): male Telugu, English, Hindi."""

    VOICES: ClassVar[dict[str, str]] = {
        "te-IN": "te-IN-MohanNeural", "en-IN": "en-IN-PrabhatNeural", "hi-IN": "hi-IN-MadhurNeural",
    }

    async def stream(self, text: str, language: str):
        import edge_tts

        # Sometimes a voice returns no audio for a sentence: try it once more. The same voice, not the language's
        # other one: those are women's voices (Shruti, Neerja, Swara), and Jarvis is a man in every language.
        voice = self.VOICES.get(language, self.VOICES["en-IN"])
        voices = [voice, voice]
        last: Exception | None = None
        for voice in voices:
            try:
                chunks = [chunk["data"] async for chunk in edge_tts.Communicate(text, voice).stream()
                          if chunk.get("type") == "audio" and chunk.get("data")]
            except Exception as exc:
                last = exc
                continue
            if chunks:
                for chunk in chunks:
                    yield chunk
                return
        raise last or RuntimeError("the free voice returned no audio")


async def elevenlabs_reason(settings, client=None) -> str:
    """Why ElevenLabs refuses, in its own words ("quota_exceeded: ..."); "" if it doesn't. Costs ~1 character."""
    own = client is None
    client = client or _client()
    try:
        resp = await client.post(
            f"https://api.elevenlabs.io/v1/text-to-speech/{settings.elevenlabs_voice_id}",
            params={"output_format": VOICE_FORMAT}, headers={"xi-api-key": settings.elevenlabs_api_key},
            json={"text": ".", "model_id": settings.elevenlabs_model})
        if resp.status_code < 400:
            return ""
        try:
            detail = resp.json().get("detail") or {}
        except Exception:
            detail = {}
        if isinstance(detail, dict):
            return f"{detail.get('status') or resp.status_code}: {detail.get('message') or ''}".strip(": ")
        return f"{resp.status_code}: {detail}"
    except Exception as exc:
        return f"couldn't ask ElevenLabs: {exc}"
    finally:
        if own:
            await client.aclose()


class FallbackVoice:
    """ElevenLabs (Jarvis's own voice) first; if it refuses (free credits used up...), the free voice."""

    def __init__(self, primary=None, backup=None, explain=None) -> None:
        self.primary, self.backup, self.explain = primary, backup, explain
        self._explained = False

    async def stream(self, text: str, language: str):
        if self.primary is not None:
            try:
                chunks = [chunk async for chunk in self.primary.stream(text, language)]
                if chunks:
                    for chunk in chunks:
                        yield chunk
                    return
            except Exception as exc:
                reason = ""
                if self.explain is not None and not self._explained:
                    self._explained = True  # ask ElevenLabs why only once
                    reason = await self.explain()
                log.warning("telegram voice: ElevenLabs failed (%s)%s; using the free voice",
                            (str(exc).splitlines() or [type(exc).__name__])[0], f". Reason: {reason}" if reason else "")
        if self.backup is None:
            raise RuntimeError("no voice available (install the free one: pip install edge-tts)")
        async for chunk in self.backup.stream(text, language):
            yield chunk


def make_tts(settings):
    """The voice for voice-note replies: Jarvis's ElevenLabs voice (MP3), with the free voice as backup."""
    primary = None
    if settings.elevenlabs_api_key and settings.elevenlabs_voice_id:
        from app.voice.tts import ElevenLabsTTS, tts_models_by_language

        primary = ElevenLabsTTS(settings.elevenlabs_api_key, settings.elevenlabs_voice_id, settings.elevenlabs_model,
                                output_format=VOICE_FORMAT, models_by_language=tts_models_by_language(settings))
    try:
        import edge_tts  # noqa: F401

        backup = EdgeVoice()
    except ImportError:
        log.warning("telegram voice: no free backup voice (pip install edge-tts)")
        backup = None
    if primary is None and backup is None:
        return None
    return FallbackVoice(primary, backup, explain=(lambda: elevenlabs_reason(settings)) if primary else None)


# ---- the bot: inside Jarvis (app/desktop/__main__.py), or on its own: python -m app.tools.telegram_voice
# Only one of them at a time: two pollers steal each other's messages.

def brain_handle_text(brain) -> HandleText:
    """handle_text on top of a Brain: the owner's own chat, like the laptop (stand-in for part 1)."""
    from app.contracts import HANGUP, CallContext, Turn

    history: list = []

    async def handle_text(text: str, language: str) -> str:
        ctx = CallContext(call_id="telegram", direction="local", language=language,
                          from_number="telegram", to_number="telegram")
        parts = [str(out) async for out in brain.respond(ctx, list(history), text) if out is not HANGUP]
        reply = " ".join(p.strip() for p in parts if p.strip())
        history.extend([Turn(role="user", text=text), Turn(role="assistant", text=reply)])
        del history[:-12]  # the last few exchanges are enough context
        return reply

    return handle_text


HELLO = "Hello sir, I'm Jarvis. Type or send a voice note: questions, reminders, emails, calls..."


def owner_text(message: dict, owner_chat: str) -> str:
    """The text of a message from the owner's chat ("" for anything else)."""
    chat = str(((message or {}).get("chat") or {}).get("id") or "")
    if not owner_chat or chat != str(owner_chat):
        return ""
    return (message.get("text") or "").strip()


async def answer_text_message(message: dict, handle_text: HandleText, *, client=None) -> str | None:
    """A typed message from the owner: answered in text. None if it isn't the owner's text."""
    tok, owner = telegram.token(), telegram.chat_id()
    text = owner_text(message, owner)
    if not text or not tok:
        return None
    from app.tools import telegram_commands, telegram_files

    if (with_buttons := await telegram_files.on_text(text)) is not None:  # /files, /find: answered with buttons
        await telegram_files.reply(*with_buttons)
        return with_buttons[0]
    quick = await telegram_commands.run(text)  # /status, /reminders, /help: no AI call needed
    if quick is not None:
        reply = quick
    else:
        language = detect_language(text, LANGUAGES)
        log.info("telegram text: %r (%s)", text, language)
        try:
            reply = (await handle_text(text, language)).strip() or "Done, sir."
        except Exception:
            log.exception("telegram text: the brain failed")
            reply = SOMETHING_WRONG.get(language, SOMETHING_WRONG["en-IN"])
    own = client is None
    client = client or _client()
    try:
        await client.post(telegram.API.format(token=tok, method="sendMessage"),
                          json={"chat_id": owner, "text": reply[:telegram.MAX_TEXT]})
    finally:
        if own:
            await client.aclose()
    return reply


async def handle_update(update: dict, handle_text: HandleText, *, settings, tts=None):
    """One Telegram update: a voice note gets a voice reply, typed text a text reply, a tapped button its action."""
    if update.get("callback_query"):  # a folder or file button from /files or /find (app/tools/telegram_files.py)
        from app.tools import telegram_files

        return await telegram_files.on_button(update["callback_query"])
    message = update.get("message") or {}
    if message.get("voice") or message.get("audio"):
        return await answer_voice_message(message, handle_text, settings=settings, tts=tts)
    if message.get("text"):
        return await answer_text_message(message, handle_text)
    return None


async def serve(settings, handle_text: HandleText, *, polls: int | None = None) -> None:
    """Answer the owner's Telegram messages until cancelled (inside Jarvis, or on its own)."""
    tok = telegram.token()
    if not tok or not telegram.chat_id():
        log.warning("telegram bot: not set up (python -m app.tools.telegram)")
        return
    tts, offset = make_tts(settings), 0
    log.info("telegram bot: answering your messages")
    while polls is None or polls > 0:
        polls = None if polls is None else polls - 1
        try:
            # long poll shorter than the HTTP client's 15 s timeout, or every quiet poll "fails"
            updates = await telegram._call("getUpdates", tok, offset=offset, timeout=10,
                                           allowed_updates=["message", "callback_query"])
        except asyncio.CancelledError:
            raise
        except Exception as exc:
            log.warning("telegram poll failed: %s", telegram.hide_token(exc) or type(exc).__name__)
            await asyncio.sleep(5)
            continue
        for update in updates.get("result") or []:
            offset = max(offset, update["update_id"] + 1)
            try:
                reply = await handle_update(update, handle_text, settings=settings, tts=tts)
            except asyncio.CancelledError:
                raise
            except Exception as exc:
                log.warning("telegram: that message failed: %s", telegram.hide_token(exc))
                continue
            if isinstance(reply, VoiceReply):
                print(f"You: {reply.heard}\nJarvis: {reply.text}")


async def run(settings, brain, *, polls: int | None = None) -> None:  # pragma: no cover - network loop
    print("Send Jarvis a message or a voice note in Telegram (Ctrl+C to stop).")
    await serve(settings, brain_handle_text(brain), polls=polls)


if __name__ == "__main__":  # pragma: no cover
    from app.agents.coordinator import CoordinatorBrain
    from app.config import get_settings

    logging.basicConfig(level=logging.INFO)
    settings = get_settings()
    asyncio.run(run(settings, CoordinatorBrain.from_settings(settings)))
