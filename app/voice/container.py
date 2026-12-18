"""Builds the voice layer's shared objects once, from settings."""

from __future__ import annotations

import logging
from dataclasses import dataclass, replace
from functools import lru_cache

from app.brain import load_brain
from app.config import Settings, get_settings
from app.contracts import Brain
from app.db.call_store import CallRecord, CallStore, FirestoreCallStore, MemoryCallStore
from app.voice.calls import CallFinalizer, OutboundRequest, OutboundService, resolve_mode
from app.voice.languages import get_language
from app.voice.messages import Availability, MessageTaker, PinGate, RoutingBrain, same_number, valid_pin
from app.voice.realtime import RealtimeSession, SendJson
from app.voice.security import StreamTokens
from app.voice.simple import SimpleFlow
from app.voice.stt import DeepgramSTT, STTProvider
from app.voice.tts import ElevenLabsTTS, TTSProvider, tts_models_by_language
from app.voice.twilio_rest import Telephony, TwilioRest
from app.voice.twiml import dial_twiml, hangup_twiml, stream_twiml

log = logging.getLogger(__name__)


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
    availability: Availability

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

    async def answer_inbound(self, call_id: str) -> str:
        """Decide what happens when someone calls the assistant's number."""
        rec = await self.store.get_call(call_id)
        if rec is None:
            return await self.answer(call_id)
        s = self.settings
        if same_number(rec.from_number, s.owner_phone_number):
            if s.owner_pin:  # caller ID can be faked: prove it with the PIN first
                await self.store.update_call(call_id, purpose="verify",
                                             report_to=s.owner_phone_number, report_via="sms")
                return await self.answer(call_id)
            log.warning("call from the owner's number but OWNER_PIN is not set: taking a message")
            return await self.take_message(call_id)
        status = await self.availability.get()
        if s.forward_calls and s.owner_phone_number and not status.is_busy():
            await self.store.update_call(call_id, purpose="forwarded")
            return dial_twiml(
                s.owner_phone_number,
                timeout=s.forward_timeout_seconds,
                action_url=f"{s.public_base_url}/voice/dial-result?cid={call_id}",
            )
        return await self.take_message(call_id)

    async def after_dial(self, call_id: str, dial_status: str) -> str:
        """The owner's phone stopped ringing: hang up if they talked, else take a message."""
        if dial_status == "completed":
            return hangup_twiml()
        return await self.take_message(call_id)

    async def take_message(self, call_id: str) -> str:
        await self.store.update_call(
            call_id, purpose="message", report_to=self.settings.owner_phone_number or None, report_via="sms"
        )
        return await self.answer(call_id)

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
    voice_problem=None,
) -> VoiceContainer:
    if store is None:
        if settings.use_firestore:
            from app.db.firebase import get_firestore

            store = FirestoreCallStore(get_firestore(settings))
        else:
            store = MemoryCallStore()
    if settings.owner_pin and not valid_pin(settings.owner_pin):
        log.warning("OWNER_PIN must be 4-8 digits: ignoring it, calls from your number will leave a message")
        settings = replace(settings, owner_pin="")
    # message calls -> MessageTaker, unverified owner calls -> PinGate, the rest -> main brain
    brain = RoutingBrain(
        brain or load_brain(settings),
        MessageTaker(settings.owner_name),
        PinGate(settings.owner_name, settings.owner_pin, store) if settings.owner_pin else None,
    )
    telephony = telephony or TwilioRest(
        settings.twilio_account_sid, settings.twilio_auth_token, settings.twilio_phone_number
    )
    if stt is None and settings.deepgram_api_key:
        stt = DeepgramSTT(settings.deepgram_api_key)
    if tts is None and settings.elevenlabs_api_key:
        tts = ElevenLabsTTS(
            settings.elevenlabs_api_key, settings.elevenlabs_voice_id, settings.elevenlabs_model,
            models_by_language=tts_models_by_language(settings),
        )
    outbound = OutboundService(settings, store, telephony, voice_problem=voice_problem)

    async def retry_call(rec):  # nobody answered: the same call, once more
        return await outbound.place_call(OutboundRequest(
            to=rec.to_number, task=rec.task or "", language=rec.language, report_to=rec.report_to,
            report_via=rec.report_via, attempt=rec.attempt + 1))

    finalizer = CallFinalizer(store, brain, telephony, retry_call=retry_call)
    return VoiceContainer(
        settings=settings, store=store, brain=brain, telephony=telephony, stt=stt, tts=tts,
        tokens=StreamTokens(), finalizer=finalizer,
        simple=SimpleFlow(settings, store, brain),
        outbound=outbound,
        availability=Availability(store),
    )


@lru_cache
def get_container() -> VoiceContainer:
    settings = get_settings()

    async def voice_problem() -> str:  # ~1 ElevenLabs character per call placed
        if not settings.elevenlabs_api_key:
            return ""
        from app.tools.telegram_voice import elevenlabs_reason

        problem = await elevenlabs_reason(settings)
        return "" if problem.startswith("couldn't ask") else problem  # no internet: don't guess

    return build_container(settings, voice_problem=voice_problem)
