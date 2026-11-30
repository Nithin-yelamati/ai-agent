"""Placeholder brain so the voice layer works before the real one exists.

- Inbound: greets, then echoes what the caller says.
- Outbound: introduces itself, speaks `task` as-is (so write the task as the
  question to ask, e.g. "Did you take your evening tablets?"), waits for one
  answer, thanks them and hangs up. The answer becomes the call summary.
"""

from __future__ import annotations

from typing import AsyncIterator

from app.config import Settings
from app.contracts import HANGUP, BrainOutput, CallContext, CallResult, Turn
from app.voice.languages import get_language


class StubBrain:
    def __init__(self, owner_name: str = "Nithin") -> None:
        self.owner_name = owner_name

    @classmethod
    def from_settings(cls, settings: Settings) -> StubBrain:
        return cls(owner_name=settings.owner_name)

    async def opening(self, ctx: CallContext) -> AsyncIterator[BrainOutput]:
        lang = get_language(ctx.language)
        if ctx.direction == "outbound" and ctx.task:
            yield lang.outbound_intro.format(owner=self.owner_name) + " "
            yield ctx.task
        else:
            yield lang.greeting

    async def respond(
        self, ctx: CallContext, history: list[Turn], user_text: str
    ) -> AsyncIterator[BrainOutput]:
        lang = get_language(ctx.language)
        if ctx.direction == "outbound":
            yield lang.thanks_bye.format(owner=self.owner_name)
            yield HANGUP
        else:
            yield f"You said: {user_text}."

    async def summarize(self, ctx: CallContext, history: list[Turn]) -> CallResult:
        answers = [t.text for t in history if t.role == "user"]
        if not answers:
            return CallResult(summary=f"No answer from {ctx.to_number}.", outcome="no_answer")
        if ctx.direction == "outbound":
            return CallResult(
                summary=f"Asked {ctx.to_number}: {ctx.task} Reply: {' '.join(answers)}",
                data={"reply": " ".join(answers)},
            )
        return CallResult(summary=f"Caller {ctx.from_number} said: {' '.join(answers)}")
