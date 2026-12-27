"""Shared contracts between the three tracks.

Voice (Nithin)  <->  Brain (Hemanth)  <->  Tools (Jai Surya)

Change these only after agreeing as a team: every module depends on them.
"""

from __future__ import annotations

import time
from dataclasses import dataclass, field
from typing import AsyncIterator, Literal, Protocol, Union

Role = Literal["user", "assistant"]
Direction = Literal["inbound", "outbound", "local"]  # local = talking to the laptop


@dataclass
class Turn:
    """One utterance in a call (or chat)."""

    role: Role
    text: str
    ts: float = field(default_factory=time.time)
    interrupted: bool = False  # True if the user cut the assistant off mid-sentence
    delay: float | None = None  # assistant turns: seconds from the caller's last words to Jarvis's first sound


@dataclass
class CallContext:
    """Everything the brain needs to know about the current call."""

    call_id: str
    direction: Direction
    language: str  # BCP-47 code, e.g. "en-IN", "hi-IN", "te-IN"
    from_number: str
    to_number: str
    task: str | None = None  # outbound only: what this call should find out / say
    user_id: str | None = None  # owner of the assistant, once auth exists
    purpose: str = "assistant"  # "assistant" = normal; "message" = owner unavailable, take a message


@dataclass
class CallResult:
    """What the brain concluded once the call ended."""

    summary: str
    outcome: str = "completed"  # completed | no_answer | failed | ...
    data: dict = field(default_factory=dict)  # structured answer, e.g. {"took_tablets": True}


class _Hangup:
    """Sentinel the brain yields to end the call after the current reply is spoken."""

    _instance: _Hangup | None = None

    def __new__(cls) -> _Hangup:
        if cls._instance is None:
            cls._instance = super().__new__(cls)
        return cls._instance

    def __repr__(self) -> str:
        return "HANGUP"


HANGUP = _Hangup()

BrainOutput = Union[str, _Hangup]


class Brain(Protocol):
    """Implemented by the Brain track (app/brain/).

    Replies are *streamed* as text chunks so the voice layer can start speaking
    the first sentence while the rest is still being generated. Yield HANGUP
    (anywhere) to end the call once the reply has been spoken.
    """

    def opening(self, ctx: CallContext) -> AsyncIterator[BrainOutput]:
        """First thing said when the call connects."""
        ...

    def respond(
        self, ctx: CallContext, history: list[Turn], user_text: str
    ) -> AsyncIterator[BrainOutput]:
        """Reply to `user_text`. `history` holds earlier turns, not `user_text` itself."""
        ...

    async def summarize(self, ctx: CallContext, history: list[Turn]) -> CallResult:
        """Called once after the call ends."""
        ...
