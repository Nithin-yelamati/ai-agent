"""Split streamed LLM text into sentences so TTS can start early."""

from __future__ import annotations

import re

# sentence end: . ! ? or Devanagari danda, followed by whitespace; or a newline
_BOUNDARY = re.compile(r"(?<=[.!?।])\s+|\n+")


class SentenceChunker:
    def __init__(self, min_chars: int = 2) -> None:
        self._buf = ""
        self._min = min_chars

    def feed(self, text: str) -> list[str]:
        self._buf += text
        parts = _BOUNDARY.split(self._buf)
        # last part may be an unfinished sentence
        self._buf = parts.pop()
        return [p.strip() for p in parts if len(p.strip()) >= self._min]

    def flush(self) -> str:
        rest, self._buf = self._buf.strip(), ""
        return rest
