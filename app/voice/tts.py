"""Streaming text-to-speech. Audio out: 8 kHz mu-law, ready to send to Twilio."""

from __future__ import annotations

from typing import AsyncIterator, Protocol


class TTSProvider(Protocol):
    def stream(self, text: str, language: str) -> AsyncIterator[bytes]: ...


class ElevenLabsTTS:
    URL = "https://api.elevenlabs.io/v1/text-to-speech/{voice_id}/stream"

    def __init__(self, api_key: str, voice_id: str, model: str, client=None) -> None:
        self._key = api_key
        self._voice = voice_id
        self._model = model
        self._client = client

    def _http(self):
        if self._client is None:
            import httpx

            self._client = httpx.AsyncClient(timeout=30.0)
        return self._client

    async def stream(self, text: str, language: str) -> AsyncIterator[bytes]:
        url = self.URL.format(voice_id=self._voice)
        async with self._http().stream(
            "POST",
            url,
            params={"output_format": "ulaw_8000"},
            headers={"xi-api-key": self._key},
            json={"text": text, "model_id": self._model},
        ) as resp:
            resp.raise_for_status()
            async for chunk in resp.aiter_bytes():
                if chunk:
                    yield chunk
