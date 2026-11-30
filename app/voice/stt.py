"""Streaming speech-to-text (Deepgram). Phone calls send 8 kHz mu-law; the laptop sends 16 kHz PCM."""

from __future__ import annotations

import asyncio
import json
import logging
from dataclasses import dataclass
from typing import Awaitable, Callable, Protocol, Union
from urllib.parse import urlencode

log = logging.getLogger(__name__)


@dataclass
class Transcript:
    text: str
    is_final: bool  # this segment's text won't change any more
    speech_final: bool = False  # caller paused: end of their turn


@dataclass
class UtteranceEnd:
    """Fallback end-of-turn signal when speech_final never arrived."""


STTEvent = Union[Transcript, UtteranceEnd]
OnEvent = Callable[[STTEvent], Awaitable[None]]


class STTSession(Protocol):
    async def send(self, audio: bytes) -> None: ...
    async def close(self) -> None: ...


class STTProvider(Protocol):
    async def open(
        self, language: str, model: str, on_event: OnEvent,
        *, encoding: str = "mulaw", sample_rate: int = 8000,
    ) -> STTSession: ...


class DeepgramSTT:
    URL = "wss://api.deepgram.com/v1/listen"

    def __init__(self, api_key: str) -> None:
        self._key = api_key

    async def open(
        self, language: str, model: str, on_event: OnEvent,
        *, encoding: str = "mulaw", sample_rate: int = 8000,
    ) -> DeepgramSession:
        """'mulaw'/8000 for phone calls (Twilio); 'linear16'/16000 for a laptop mic."""
        from websockets.asyncio.client import connect

        query = urlencode({
            "encoding": encoding,
            "sample_rate": sample_rate,
            "channels": 1,
            "model": model,
            "language": language,
            "interim_results": "true",
            "smart_format": "true",
            "endpointing": 300,  # ms of silence that ends a turn
            "utterance_end_ms": 1000,
            "vad_events": "true",
        })
        ws = await connect(
            f"{self.URL}?{query}", additional_headers={"Authorization": f"Token {self._key}"}
        )
        return DeepgramSession(ws, on_event)


class DeepgramSession:
    def __init__(self, ws, on_event: OnEvent) -> None:
        self._ws = ws
        self._on_event = on_event
        self._reader = asyncio.create_task(self._read())

    async def send(self, audio: bytes) -> None:
        try:
            await self._ws.send(audio)
        except Exception:  # connection gone; reader logs it
            pass

    async def close(self) -> None:
        try:
            await self._ws.send(json.dumps({"type": "CloseStream"}))
            await asyncio.wait_for(self._reader, timeout=3)
        except Exception:
            self._reader.cancel()
        finally:
            await self._ws.close()

    async def _read(self) -> None:
        try:
            async for raw in self._ws:
                event = parse_deepgram_message(raw)
                if event is not None:
                    await self._on_event(event)
        except Exception as exc:  # pragma: no cover - network errors
            log.warning("Deepgram stream ended: %s", exc)


def parse_deepgram_message(raw: str | bytes) -> STTEvent | None:
    msg = json.loads(raw)
    kind = msg.get("type")
    if kind == "Results":
        alts = msg.get("channel", {}).get("alternatives") or [{}]
        return Transcript(
            text=alts[0].get("transcript", ""),
            is_final=bool(msg.get("is_final")),
            speech_final=bool(msg.get("speech_final")),
        )
    if kind == "UtteranceEnd":
        return UtteranceEnd()
    return None
