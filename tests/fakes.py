"""Fake providers so voice logic can be tested without Twilio/Deepgram/ElevenLabs."""

from __future__ import annotations

import asyncio

from app.config import Settings
from app.contracts import HANGUP, CallResult
from app.voice.stt import OnEvent

SETTINGS = Settings(
    public_base_url="https://example.ngrok.app",
    api_key="test-key",
    twilio_account_sid="AC123",
    twilio_auth_token="secret",
    twilio_phone_number="+15550001111",
    owner_phone_number="+919999999999",
    deepgram_api_key="dg",
    elevenlabs_api_key="el",
    elevenlabs_voice_id="voice",
    call_language="",  # tests choose the call language per call
)


class FakeTelephony:
    def __init__(self) -> None:
        self.calls: list[dict] = []
        self.hangups: list[str] = []
        self.sms: list[tuple[str, str]] = []

    async def create_call(self, to, *, url=None, twiml=None, status_callback=None) -> str:
        self.calls.append({"to": to, "url": url, "twiml": twiml, "status_callback": status_callback})
        return f"CA{len(self.calls):04d}"

    async def hangup(self, twilio_sid: str) -> None:
        self.hangups.append(twilio_sid)

    async def send_sms(self, to: str, body: str) -> None:
        self.sms.append((to, body))


class FakeSTTSession:
    def __init__(self, on_event: OnEvent) -> None:
        self.on_event = on_event
        self.audio = bytearray()
        self.closed = False

    async def send(self, audio: bytes) -> None:
        self.audio.extend(audio)

    async def close(self) -> None:
        self.closed = True


class FakeSTT:
    def __init__(self, connect_delay: float = 0.0) -> None:
        self.session: FakeSTTSession | None = None
        self.sessions: list[FakeSTTSession] = []
        self.opened_with: tuple[str, str] | None = None
        self.open_kwargs: dict = {}
        self.connect_delay = connect_delay

    async def open(self, language, model, on_event, **kwargs):
        if self.connect_delay:
            await asyncio.sleep(self.connect_delay)
        self.opened_with = (language, model)
        self.open_kwargs = kwargs
        self.session = FakeSTTSession(on_event)
        self.sessions.append(self.session)
        return self.session


class FakeTTS:
    def __init__(self) -> None:
        self.spoken: list[str] = []
        self.languages: list[str] = []

    async def stream(self, text, language):
        self.spoken.append(text)
        self.languages.append(language)
        yield b"\xff" * 160


class SlowBrain:
    """Streams a long reply slowly so the test can interrupt it."""

    def __init__(self) -> None:
        self.started = asyncio.Event()

    async def opening(self, ctx):
        self.started.set()
        for i in range(50):
            yield f"Sentence number {i}. "
            await asyncio.sleep(0.01)

    async def respond(self, ctx, history, user_text):
        yield f"Got it: {user_text}."
        yield HANGUP

    async def summarize(self, ctx, history):
        return CallResult(summary="ok")
