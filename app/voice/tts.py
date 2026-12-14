"""Streaming text-to-speech.

Default output is 8 kHz mu-law (ready for Twilio). The laptop assistant uses
raw 16-bit PCM instead, e.g. output_format="pcm_24000".

The fast model (eleven_flash_v2_5) doesn't speak Telugu, so Telugu uses
ELEVENLABS_TELUGU_MODEL (eleven_v3 by default: 70+ languages, a bit slower).
"""

from __future__ import annotations

from typing import AsyncIterator, Protocol


class TTSProvider(Protocol):
    def stream(self, text: str, language: str) -> AsyncIterator[bytes]: ...


class ElevenLabsTTS:
    URL = "https://api.elevenlabs.io/v1/text-to-speech/{voice_id}/stream"

    def __init__(
        self, api_key: str, voice_id: str, model: str, client=None, output_format: str = "ulaw_8000",
        models_by_language: dict[str, str] | None = None,
    ) -> None:
        self._key = api_key
        self._voice = voice_id
        self._model = model
        self._models = dict(models_by_language or {})  # e.g. {"te-IN": "eleven_v3"}
        self._client = client
        self._format = output_format

    def _http(self):
        if self._client is None:
            import httpx

            self._client = httpx.AsyncClient(timeout=30.0)
        return self._client

    def model_for(self, language: str) -> str:
        return self._models.get(language) or self._model

    async def stream(self, text: str, language: str) -> AsyncIterator[bytes]:
        url = self.URL.format(voice_id=self._voice)
        async with self._http().stream(
            "POST",
            url,
            params={"output_format": self._format},
            headers={"xi-api-key": self._key},
            json={"text": text, "model_id": self.model_for(language)},
        ) as resp:
            if getattr(resp, "status_code", 200) >= 400:  # say why: "quota_exceeded" reads better than "401"
                import httpx

                await resp.aread()
                try:
                    detail = resp.json().get("detail") or {}
                except ValueError:
                    detail = {}
                why = f"{detail.get('code') or detail.get('status') or ''}: {detail.get('message') or ''}".strip(": ")
                raise httpx.HTTPStatusError(f"ElevenLabs refused ({resp.status_code}) {why}".strip(),
                                            request=resp.request, response=resp)
            async for chunk in resp.aiter_bytes():
                if chunk:
                    yield chunk


def tts_models_by_language(settings) -> dict[str, str]:
    """Languages whose voice needs a different ElevenLabs model than ELEVENLABS_MODEL."""
    return {"te-IN": settings.elevenlabs_telugu_model} if settings.elevenlabs_telugu_model else {}
