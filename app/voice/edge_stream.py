"""The free voice without the wait for a connection (Jai Surya).

edge-tts connects anew for every sentence: 0.5-0.9 s before the service even gets the words (measured 19 Dec). The same
connection can be opened early and used again, so it is opened when the owner starts talking (warm()) and kept for the
conversation. A sentence then starts in about half a second instead of 0.9-2 s.

It speaks edge-tts's own protocol with edge-tts's own helpers. If anything about it fails before a sound came, the plain
edge-tts way (app/tools/telegram_voice.EdgeVoice) says the sentence instead.
"""

from __future__ import annotations

import asyncio
import logging
import time
from typing import Any

log = logging.getLogger(__name__)

KEEP = 60.0  # seconds an unused connection stays open
FIRST_SOUND = 5.0  # no sound this long after asking: say it the plain way
CONFIG = ('{"context":{"synthesis":{"audio":{"metadataoptions":{"sentenceBoundaryEnabled":"false",'
          '"wordBoundaryEnabled":"false"},"outputFormat":"audio-24khz-48kbitrate-mono-mp3"}}}}\r\n')


async def _connect() -> tuple[Any, Any]:
    """(session, websocket), ready for a sentence."""
    import aiohttp
    from edge_tts import communicate as c

    session = aiohttp.ClientSession(trust_env=True, timeout=aiohttp.ClientTimeout(sock_connect=5))
    try:
        ws = await session.ws_connect(
            f"{c.WSS_URL}&ConnectionId={c.connect_id()}&Sec-MS-GEC={c.DRM.generate_sec_ms_gec()}"
            f"&Sec-MS-GEC-Version={c.SEC_MS_GEC_VERSION}",
            compress=15, headers=c.DRM.headers_with_muid(c.WSS_HEADERS), ssl=c.SSL_CTX)
        await ws.send_str(f"X-Timestamp:{c.date_to_string()}\r\nContent-Type:application/json; charset=utf-8\r\n"
                          f"Path:speech.config\r\n\r\n{CONFIG}")
    except BaseException:
        await session.close()
        raise
    return session, ws


def _request(text: str, voice: str) -> str:
    from edge_tts import communicate as c

    config = c.TTSConfig(voice, "+0%", "+0%", "+0Hz", "SentenceBoundary")
    words = c.escape(c.remove_incompatible_characters(text))
    return c.ssml_headers_plus_data(c.connect_id(), c.date_to_string(), c.mkssml(config, words))


def read_message(kind: str, data: Any) -> tuple[str, bytes]:
    """("audio", mp3) | ("end", b"") | ("gone", b"") | ("", b"") for one websocket message."""
    if kind == "BINARY":
        if len(data) < 2:
            return "", b""
        return "audio", data[2 + int.from_bytes(data[:2], "big"):]
    if kind == "TEXT":
        return ("end", b"") if "Path:turn.end" in data else ("", b"")
    return ("gone", b"") if kind in ("CLOSE", "CLOSING", "CLOSED", "ERROR") else ("", b"")


class EdgeStream:
    """stream(text, language) like EdgeVoice, over one kept connection; warm() opens it ahead of time."""

    def __init__(self, plain=None, connect=_connect, request=_request, clock=time.monotonic) -> None:
        if plain is None:
            from app.tools.telegram_voice import EdgeVoice

            plain = EdgeVoice()
        self.plain, self._connect, self._request, self.clock = plain, connect, request, clock
        self._open: tuple[Any, Any] | None = None
        self._opening: asyncio.Task | None = None
        self._used = 0.0
        self._closer: asyncio.Task | None = None
        self._lock = asyncio.Lock()

    def warm(self) -> None:
        """Connect in the background, if there's no connection yet. Never raises, never waits."""
        self._used = self.clock()
        if self._ready():
            return
        if self._opening is not None:
            if not self._opening.done():
                return
            if not self._opening.cancelled() and self._opening.exception() is None:
                # opened for a reply that never came (woken, then nothing said): still good, or closed properly
                if self._open is None:
                    self._open, self._opening = self._opening.result(), None
                if self._ready():
                    return
                was, self._open = self._open, None
                asyncio.get_running_loop().create_task(was[0].close())
        try:
            self._opening = asyncio.get_running_loop().create_task(self._connect())
        except RuntimeError:
            return
        self._opening.add_done_callback(lambda t: t.cancelled() or t.exception())  # looked at in _take

    def _ready(self) -> bool:
        return self._open is not None and not self._open[1].closed

    async def _take(self) -> Any:
        """A connection to speak on: the kept one, the one being opened, or a new one."""
        if self._ready():
            return self._open[1]
        await self._drop()
        opening, self._opening = self._opening, None
        if opening is not None:
            try:
                self._open = await asyncio.shield(opening)
            except asyncio.CancelledError:  # too slow for this sentence (free_voice.PATIENCE): ready for the next one
                self._opening = opening
                self._close_later()
                raise
            except Exception as exc:
                log.debug("voice: the early connection failed (%s)", exc)
        if not self._ready():
            self._open = await self._connect()
        return self._open[1]

    async def _drop(self) -> None:
        was, self._open = self._open, None
        if was is not None:
            session, ws = was
            for thing in (ws, session):
                try:
                    await thing.close()
                except Exception:
                    log.debug("voice: closing failed", exc_info=True)

    async def close(self) -> None:
        if self._closer is not None:
            self._closer.cancel()
        if self._opening is not None and not self._opening.cancel() and not self._opening.cancelled() \
                and self._opening.exception() is None:
            self._open = self._open or self._opening.result()
        await self._drop()

    def _close_later(self) -> None:
        self._used = self.clock()
        if self._closer is None or self._closer.done():
            self._closer = asyncio.get_running_loop().create_task(self._close_when_unused())

    async def _close_when_unused(self) -> None:
        while (left := self._used + KEEP - self.clock()) > 0:
            await asyncio.sleep(left)
        async with self._lock:
            opening, self._opening = self._opening, None
            if opening is not None and opening.done() and not opening.cancelled() and opening.exception() is None \
                    and self._open is None:
                self._open = opening.result()  # opened, and never spoken on
            await self._drop()

    async def _say(self, text: str, voice: str):
        ws = await self._take()
        await ws.send_str(self._request(text, voice))
        heard, ask_until = False, self.clock() + FIRST_SOUND
        while True:
            message = await asyncio.wait_for(ws.receive(), None if heard else max(0.1, ask_until - self.clock()))
            what, data = read_message(message.type.name, message.data)
            if what == "audio" and data:
                heard = True
                yield data
            elif what == "end":
                return
            elif what == "gone":
                raise ConnectionError("the voice service closed the connection")

    async def stream(self, text: str, language: str):
        voice = self.plain.VOICES.get(language, self.plain.VOICES["en-IN"])
        async with self._lock:
            for attempt in (1, 2):  # a kept connection may have died unnoticed: once more on a fresh one
                spoke = finished = False
                try:
                    async for chunk in self._say(text, voice):
                        spoke = True
                        yield chunk
                    finished = True
                    if spoke:
                        self._close_later()
                        return
                except Exception as exc:
                    if spoke:
                        raise  # half a sentence is out: the caller decides
                    log.debug("voice: attempt %d on the kept connection failed (%s)", attempt, exc)
                finally:
                    if not finished:  # interrupted or broken: its remaining sound must not reach the next sentence
                        await self._drop()
        async for chunk in self.plain.stream(text, language):
            yield chunk
