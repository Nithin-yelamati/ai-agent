"""App settings, read from environment variables (see .env.example)."""

from __future__ import annotations

import os
from dataclasses import dataclass
from functools import lru_cache

try:  # optional in production, handy locally
    from dotenv import load_dotenv

    load_dotenv()
except ImportError:  # pragma: no cover
    pass


def _bool(name: str, default: bool) -> bool:
    value = os.getenv(name)
    if value is None:
        return default
    return value.strip().lower() in {"1", "true", "yes", "on"}


@dataclass(frozen=True)
class Settings:
    # Public URL Twilio can reach (ngrok in dev), no trailing slash
    public_base_url: str = "http://localhost:8000"
    api_key: str = ""  # required in X-API-Key for /calls endpoints

    # Twilio
    twilio_account_sid: str = ""
    twilio_auth_token: str = ""
    twilio_phone_number: str = ""
    validate_twilio_signature: bool = True

    # Voice
    voice_mode: str = "realtime"  # realtime | simple
    # CALL_ENGINE=live: calls Jarvis makes for you ("call Hemanth and ask...") talk through Gemini Live,
    # speech in and speech out in one model (app/voice/live.py): much less delay than STT -> brain -> TTS.
    call_engine: str = ""
    gemini_live_model: str = "gemini-3.8-live"
    default_language: str = "en-IN"
    call_language: str = "te-IN"  # phone calls (to others and reminder calls) are always in this language
    owner_name: str = "Nithin"
    learn_from_conversations: bool = True  # save lasting facts about the owner after each chat
    owner_address: str = "sir"  # how the assistant addresses the owner ("sir"); empty = by name
    owner_phone_number: str = ""
    forward_calls: bool = True  # ring the owner first when available, then take a message
    forward_timeout_seconds: int = 20
    owner_pin: str = ""  # calls from the owner's number must say/type this PIN; empty = take a message

    # Speech providers (realtime mode)
    deepgram_api_key: str = ""
    elevenlabs_api_key: str = ""
    elevenlabs_voice_id: str = ""
    elevenlabs_model: str = "eleven_flash_v2_5"
    elevenlabs_telugu_model: str = "eleven_v3"  # flash v2.5 doesn't speak Telugu

    # Firebase
    use_firestore: bool = False
    firebase_credentials: str = ""  # path to service-account JSON; empty = default credentials
    firebase_project_id: str = ""

    # Brain implementation, "module:Class"
    brain_impl: str = "app.brain.stub:StubBrain"

    # Gemini (app/agents/gemini.py). Each developer uses their own free key while coding.
    gemini_api_key: str = ""
    # More free keys, comma-separated, each from a DIFFERENT Google project (the free limit is per project):
    # used in turn when the key before has used today's free requests.
    gemini_backup_keys: str = ""
    gemini_model: str = "gemini-3.5-flash-lite"  # specialists: cheapest
    gemini_coordinator_model: str = ""  # empty = gemini_model; stronger only if routing is poor
    # comma-separated, tried in order when the main model answers 503 "high demand"; empty = none
    gemini_fallback_models: str = "gemini-3.1-flash-lite"

    # Laptop assistant (python -m app.desktop)
    wake_word: str = "hey_jarvis"  # openWakeWord model name
    wake_threshold: float = 0.5  # 0..1, higher = fewer false wake-ups
    # Voice verifier trained on our own voices (app/desktop/voice_training.py): auto = use it once
    # trained, off = stock model only, or a .pkl path. Lower the threshold if it misses you.
    wake_verifier: str = "auto"
    wake_verifier_threshold: float = 0.3
    local_language: str = ""  # empty or "auto" = English/Telugu/Hindi, reply in the one spoken
    local_stt_language: str = ""  # override the Deepgram language code, e.g. "multi"
    local_stt_model: str = ""  # override the Deepgram model
    local_barge_in: bool = False  # True only with headphones: talk over it to interrupt
    local_followup_seconds: float = 8.0  # keep listening this long after a reply
    local_tts_sample_rate: int = 24000  # ElevenLabs pcm_<rate>
    local_keyterms: str = ""  # extra words to recognise better, comma-separated: "Srikar, Infosys"

    # Daily assistant tools (Jai Surya)
    home_city: str = ""  # default city for weather and the morning briefing

    @property
    def live_calls(self) -> bool:
        """CALL_ENGINE=live and a Gemini key: outbound task calls use Gemini Live."""
        return self.call_engine == "live" and bool(self.gemini_api_key)

    @property
    def realtime_available(self) -> bool:
        return bool(self.deepgram_api_key and self.elevenlabs_api_key and self.elevenlabs_voice_id)

    @property
    def stream_ws_url(self) -> str:
        base = self.public_base_url.rstrip("/")
        if base.startswith("https://"):
            base = "wss://" + base[len("https://") :]
        elif base.startswith("http://"):
            base = "ws://" + base[len("http://") :]
        return base + "/voice/stream"

    @classmethod
    def from_env(cls) -> Settings:
        e = os.getenv
        return cls(
            public_base_url=e("PUBLIC_BASE_URL", cls.public_base_url).rstrip("/"),
            api_key=e("API_KEY", ""),
            twilio_account_sid=e("TWILIO_ACCOUNT_SID", ""),
            twilio_auth_token=e("TWILIO_AUTH_TOKEN", ""),
            twilio_phone_number=e("TWILIO_PHONE_NUMBER", ""),
            validate_twilio_signature=_bool("VALIDATE_TWILIO_SIGNATURE", True),
            voice_mode=e("VOICE_MODE", cls.voice_mode),
            call_engine=e("CALL_ENGINE", "").strip().lower(),
            gemini_live_model=e("GEMINI_LIVE_MODEL", cls.gemini_live_model),
            default_language=e("DEFAULT_LANGUAGE", cls.default_language),
            call_language=e("CALL_LANGUAGE", cls.call_language),
            owner_name=e("OWNER_NAME", cls.owner_name),
            owner_address=e("OWNER_ADDRESS", cls.owner_address).strip(),
            learn_from_conversations=_bool("LEARN_FROM_CONVERSATIONS", True),
            owner_phone_number=e("OWNER_PHONE_NUMBER", ""),
            forward_calls=_bool("FORWARD_CALLS", True),
            forward_timeout_seconds=int(e("FORWARD_TIMEOUT_SECONDS", "20")),
            owner_pin=e("OWNER_PIN", "").strip(),
            deepgram_api_key=e("DEEPGRAM_API_KEY", ""),
            elevenlabs_api_key=e("ELEVENLABS_API_KEY", ""),
            elevenlabs_voice_id=e("ELEVENLABS_VOICE_ID", ""),
            elevenlabs_model=e("ELEVENLABS_MODEL", cls.elevenlabs_model),
            elevenlabs_telugu_model=e("ELEVENLABS_TELUGU_MODEL", cls.elevenlabs_telugu_model),
            use_firestore=_bool("USE_FIRESTORE", False),
            firebase_credentials=e("FIREBASE_CREDENTIALS", ""),
            firebase_project_id=e("FIREBASE_PROJECT_ID", ""),
            brain_impl=e("BRAIN_IMPL", cls.brain_impl),
            gemini_api_key=e("GEMINI_API_KEY", ""),
            gemini_backup_keys=",".join(k for k in (e("GEMINI_BACKUP_KEYS", ""), e("GEMINI_API_KEY_2", ""),
                                                    e("GEMINI_API_KEY_3", "")) if k.strip()),
            gemini_model=e("GEMINI_MODEL", cls.gemini_model),
            gemini_coordinator_model=e("GEMINI_COORDINATOR_MODEL", ""),
            gemini_fallback_models=e("GEMINI_FALLBACK_MODELS", cls.gemini_fallback_models),
            wake_word=e("WAKE_WORD", cls.wake_word),
            wake_threshold=float(e("WAKE_THRESHOLD", str(cls.wake_threshold))),
            wake_verifier=e("WAKE_VERIFIER", cls.wake_verifier) or "auto",
            wake_verifier_threshold=float(e("WAKE_VERIFIER_THRESHOLD", str(cls.wake_verifier_threshold))),
            local_language=e("LOCAL_LANGUAGE", ""),
            local_stt_language=e("LOCAL_STT_LANGUAGE", ""),
            local_stt_model=e("LOCAL_STT_MODEL", ""),
            local_barge_in=_bool("LOCAL_BARGE_IN", True),
            local_followup_seconds=float(e("LOCAL_FOLLOWUP_SECONDS", str(cls.local_followup_seconds))),
            local_tts_sample_rate=int(e("LOCAL_TTS_SAMPLE_RATE", str(cls.local_tts_sample_rate))),
            local_keyterms=e("LOCAL_KEYTERMS", ""),
            home_city=e("HOME_CITY", ""),
        )


@lru_cache
def get_settings() -> Settings:
    return Settings.from_env()


def server_mode() -> bool:
    """JARVIS_ROLE=server: this copy runs on an always-on machine for the phone side only (Telegram,
    calls, reminders, routines), with no laptop to control. Set by `python -m app.server`."""
    return os.environ.get("JARVIS_ROLE", "").strip().lower() == "server"
