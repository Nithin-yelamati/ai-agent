"""Request verification.

- Twilio webhooks are checked with the X-Twilio-Signature header.
- The media WebSocket is checked with a single-use token that we put into the
  (already signature-verified) TwiML response.
"""

from __future__ import annotations

import base64
import hashlib
import hmac
import secrets
import time


def compute_twilio_signature(auth_token: str, url: str, params: dict[str, str]) -> str:
    payload = url + "".join(f"{k}{params[k]}" for k in sorted(params))
    digest = hmac.new(auth_token.encode(), payload.encode(), hashlib.sha1).digest()
    return base64.b64encode(digest).decode()


def is_valid_twilio_request(
    auth_token: str, url: str, params: dict[str, str], signature: str | None
) -> bool:
    if not auth_token or not signature:
        return False
    expected = compute_twilio_signature(auth_token, url, params)
    return hmac.compare_digest(expected, signature)


class StreamTokens:
    """Single-use tokens linking a Media Stream WebSocket to a call.

    In-memory: fine for one server process. With several instances behind a
    load balancer, move this to Firestore or Redis.
    """

    def __init__(self, ttl_seconds: float = 120.0) -> None:
        self._ttl = ttl_seconds
        self._tokens: dict[str, tuple[str, float]] = {}

    def issue(self, call_id: str) -> str:
        self._purge()
        token = secrets.token_urlsafe(24)
        self._tokens[token] = (call_id, time.monotonic() + self._ttl)
        return token

    def consume(self, token: str | None) -> str | None:
        """Return the call_id for a valid token (and invalidate it), else None."""
        if not token:
            return None
        entry = self._tokens.pop(token, None)
        if entry is None or entry[1] < time.monotonic():
            return None
        return entry[0]

    def _purge(self) -> None:
        now = time.monotonic()
        for t in [t for t, (_, exp) in self._tokens.items() if exp < now]:
            del self._tokens[t]
