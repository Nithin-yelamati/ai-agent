"""Keep secrets out of jarvis.log (Jai Surya).

httpx logs every request URL, tracebacks quote URLs and headers, and a tool's error can echo what
it was given. Some of those carry secrets: the Telegram bot token sits inside the API URL, Google
keys travel as ?key=..., OAuth codes as ?code=... The log file is plain text anyone at the laptop
can open (tray -> Open log), so every line written to it goes through redact() first.
"""

from __future__ import annotations

import logging
import re

HIDDEN = "[hidden]"

_PATTERNS = [
    (re.compile(r"(?<!\d)\d{6,12}:[A-Za-z0-9_-]{30,}"), HIDDEN),  # Telegram bot token (also in .../bot<token>/)
    (re.compile(r"\bAIza[0-9A-Za-z_-]{30,}"), HIDDEN),  # Google API key
    (re.compile(r"\b(?:sk|pk|rk)[-_][A-Za-z0-9_-]{20,}"), HIDDEN),  # OpenAI / Stripe / ElevenLabs style keys
    (re.compile(r"\bya29\.[0-9A-Za-z_.-]{20,}"), HIDDEN),  # Google OAuth access token
    (re.compile(r"\b1//0[0-9A-Za-z_-]{20,}"), HIDDEN),  # Google OAuth refresh token
    (re.compile(r"\bAC[0-9a-f]{32}\b"), HIDDEN),  # Twilio account SID
    (re.compile(r"(?i)\b(bearer|basic)\s+[A-Za-z0-9._~+/=-]{12,}"), r"\1 " + HIDDEN),
    # URL / form parameters: ?key=...&token=...&code=...
    (re.compile(r"(?i)([?&;](?:key|api_?key|token|access_token|refresh_token|id_token|code|otp|sig|signature|"
                r"password|secret|client_secret|auth)=)[^&\s'\"#]+"), r"\1" + HIDDEN),
    # named secrets in headers, dicts and messages: password: x, "api_key": "x", client_secret=x
    (re.compile(r"(?i)\b((?:api[_-]?key|access[_-]?token|refresh[_-]?token|client[_-]?secret|auth[_-]?token|"
                r"bot[_-]?token|password|passwd|x-api-key|xi-api-key)['\"]?\s*[:=]\s*['\"]?)[^\s'\",;}]{4,}"),
     r"\1" + HIDDEN),
]


def redact(text: str) -> str:
    for pattern, replacement in _PATTERNS:
        text = pattern.sub(replacement, text)
    return text


class RedactingFormatter(logging.Formatter):
    """A Formatter whose whole output (message, arguments and traceback) has secrets hidden."""

    def format(self, record: logging.LogRecord) -> str:
        return redact(super().format(record))
