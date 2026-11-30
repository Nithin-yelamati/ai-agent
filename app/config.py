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
    default_language: str = "en-IN"
    owner_name: str = "Nithin"
    owner_phone_number: str = ""

    # Speech providers (realtime mode)
    deepgram_api_key: str = ""
    elevenlabs_api_key: str = ""
    elevenlabs_voice_id: str = ""
    elevenlabs_model: str = "eleven_flash_v2_5"

    # Firebase
    use_firestore: bool = False
    firebase_credentials: str = ""  # path to service-account JSON; empty = default credentials
    firebase_project_id: str = ""

    # Brain implementation, "module:Class"
    brain_impl: str = "app.brain.stub:StubBrain"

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
            default_language=e("DEFAULT_LANGUAGE", cls.default_language),
            owner_name=e("OWNER_NAME", cls.owner_name),
            owner_phone_number=e("OWNER_PHONE_NUMBER", ""),
            deepgram_api_key=e("DEEPGRAM_API_KEY", ""),
            elevenlabs_api_key=e("ELEVENLABS_API_KEY", ""),
            elevenlabs_voice_id=e("ELEVENLABS_VOICE_ID", ""),
            elevenlabs_model=e("ELEVENLABS_MODEL", cls.elevenlabs_model),
            use_firestore=_bool("USE_FIRESTORE", False),
            firebase_credentials=e("FIREBASE_CREDENTIALS", ""),
            firebase_project_id=e("FIREBASE_PROJECT_ID", ""),
            brain_impl=e("BRAIN_IMPL", cls.brain_impl),
        )


@lru_cache
def get_settings() -> Settings:
    return Settings.from_env()
