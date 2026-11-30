"""Builds the voice layer's shared objects once, from settings."""

from __future__ import annotations

from dataclasses import dataclass
from functools import lru_cache

from app.brain import load_brain
from app.config import Settings, get_settings
from app.contracts import Brain
from app.db.call_store import CallRecord, CallStore, FirestoreCallStore, MemoryCallStore
from app.voice.calls import CallFinalizer, OutboundService, resolve_mode
from app.voice.languages import get_language
from app.voice.realtime import RealtimeSession, SendJson
from app.voice.security import StreamTokens
from app.voice.simple import SimpleFlow
from app.voice.stt import DeepgramSTT, STTProvider
from app.voice.tts import ElevenLabsTTS, TTSProvider
from app.voice.twilio_rest import Telephony, TwilioRest
from app.voice.twiml import stream_twiml


@dataclass
class VoiceContainer:
    settings: Settings
    store: CallStore
    brain: Brain
    telephony: Telephony
    stt: STTProvider | None
    tts: TTSProvider | None
    tokens: StreamTokens
    finalizer: CallFinalizer
    simple: SimpleFlow
    outbound: OutboundService

    async def answer(self, call_id: str) -> str:
        """TwiML for a call that just connected (inbound or outbound)."""
        rec = await self.store.get_call(call_id)
        if rec is not None and rec.mode == "realtime" and self.stt and self.tts:
            token = self.tokens.issue(call_id)
            return stream_twiml(self.settings.stream_ws_url, {"token": token})
        return await self.simple.start(call_id)

    async def register_inbound(self, twilio_sid: str, from_number: str, to_number: str) -> str:
        lang = get_language(self.settings.default_language)
        rec = CallRecord(
            call_id=twilio_sid, direction="inbound", to_number=to_number,
            from_number=from_number, language=lang.code,
            mode=resolve_mode(self.settings.voice_mode, lang, self.settings),
            twilio_sid=twilio_sid,
        )
        if await self.store.get_call(twilio_sid) is None:
            await self.store.create_call(rec)
        return twilio_sid

    def new_realtime_session(self, send: SendJson) -> RealtimeSession:
        assert self.stt is not None and self.tts is not None, "realtime providers not configured"
        return RealtimeSession(
            brain=self.brain, stt=self.stt, tts=self.tts, store=self.store,
            telephony=self.telephony, tokens=self.tokens, finalizer=self.finalizer, send=send,
        )


def build_container(
    settings: Settings,
    *,
    store: CallStore | None = None,
    brain: Brain | None = None,
    telephony: Telephony | None = None,
    stt: STTProvider | None = None,
    tts: TTSProvider | None = None,
) -> VoiceContainer:
    if store is None:
        if settings.use_firestore:
            from app.db.firebase import get_firestore

            store = FirestoreCallStore(get_firestore(settings))
        else:
            store = MemoryCallStore()
    brain = brain or load_brain(settings)
    telephony = telephony or TwilioRest(
        settings.twilio_account_sid, settings.twilio_auth_token, settings.twilio_phone_number
    )
    if stt is None and settings.deepgram_api_key:
        stt = DeepgramSTT(settings.deepgram_api_key)
    if tts is None and settings.elevenlabs_api_key:
        tts = ElevenLabsTTS(
            settings.elevenlabs_api_key, settings.elevenlabs_voice_id, settings.elevenlabs_model
        )
    finalizer = CallFinalizer(store, brain, telephony)
    return VoiceContainer(
        settings=settings, store=store, brain=brain, telephony=telephony, stt=stt, tts=tts,
        tokens=StreamTokens(), finalizer=finalizer,
        simple=SimpleFlow(settings, store, brain),
        outbound=OutboundService(settings, store, telephony),
    )


@lru_cache
def get_container() -> VoiceContainer:
    return build_container(get_settings())
