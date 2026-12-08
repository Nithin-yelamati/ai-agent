"""Communication agent (Nithin): phone calls, SMS, busy mode, messages.

It wraps the voice layer that already exists (app/voice/*) as tools. Anything that
contacts another person (a call, an SMS) asks the user first.
"""

from __future__ import annotations

from app.agents.base import LLM, Tool, ToolLoopAgent, UsageTracker, params
from app.voice.calls import OutboundRequest

INSTRUCTIONS = """You are the Communication agent of {owner}'s personal assistant.
You handle phone calls, SMS, {owner}'s busy/available status and the messages callers left.

Rules:
- Phone numbers must be in international format, e.g. +919876543210. If you only have a name
  and no number, don't guess: say you need the number.
- For place_call, `task` is exactly what to say or ask the other person, written as you would
  say it to them, in their language.
- Reply in one or two short sentences that can be read aloud. No lists, no markdown.
- Say clearly what you did, or what went wrong."""


class CommunicationAgent(ToolLoopAgent):
    def __init__(self, container, llm: LLM, usage: UsageTracker | None = None) -> None:
        self.c = container
        super().__init__(
            name="communication",
            description="Makes phone calls (and reports back what the person said), sends SMS, "
                        "switches busy mode on/off, and reads the messages callers left.",
            instructions=INSTRUCTIONS.format(owner=container.settings.owner_name),
            tools=self._tools(),
            llm=llm,
            usage=usage,
        )

    def _tools(self) -> list[Tool]:
        return [
            Tool(
                name="place_call",
                description="Phone someone, say or ask `task`, then hang up and report their answer "
                            "to the owner. Returns a call_id to check later with get_call_result.",
                parameters=params(
                    ["to", "task"],
                    to={"type": "string", "description": "number in +country format"},
                    task={"type": "string", "description": "what to say or ask them"},
                    language={"type": "string", "enum": ["en-IN", "hi-IN", "te-IN"]},
                    report_via={"type": "string", "enum": ["telegram", "sms", "call", "none"],
                                "description": "how the owner gets the answer; leave empty for the default "
                                               "(Telegram if it's set up, else SMS)"},
                ),
                handler=self.place_call,
                confirm='Call {to} and ask: "{task}"?',
            ),
            Tool(
                name="send_sms",
                description="Send a text message.",
                parameters=params(["to", "text"], to={"type": "string"}, text={"type": "string"}),
                handler=self.send_sms,
                confirm='Send this SMS to {to}: "{text}"?',
            ),
            Tool(
                name="set_busy",
                description="Turn busy mode on or off. When busy, calls aren't forwarded to the "
                            "owner; the assistant takes a message instead.",
                parameters=params(
                    ["busy"],
                    busy={"type": "boolean"},
                    minutes={"type": "number", "description": "how long; omit = until turned off"},
                    note={"type": "string", "description": "e.g. 'in class'"},
                ),
                handler=self.set_busy,
            ),
            Tool(
                name="get_busy_status",
                description="Is busy mode on, and until when?",
                parameters=params(),
                handler=self.get_busy_status,
            ),
            Tool(
                name="list_messages",
                description="Messages callers left while the owner was busy, newest first.",
                parameters=params(limit={"type": "integer", "description": "default 5"}),
                handler=self.list_messages,
            ),
            Tool(
                name="get_call_result",
                description="Status and outcome of a call placed earlier.",
                parameters=params(["call_id"], call_id={"type": "string"}),
                handler=self.get_call_result,
            ),
        ]

    # ---- tool handlers --------------------------------------------------------

    async def place_call(self, to: str, task: str, language: str | None = None,
                         report_via: str = "") -> dict:
        not_ready = calls_not_ready(self.c.settings)
        if not_ready:
            return {"error": not_ready}
        report_via = report_via or default_report_via()
        rec = await self.c.outbound.place_call(
            OutboundRequest(to=to, task=task, language=language, report_via=report_via)
        )
        return {"call_id": rec.call_id, "status": rec.status, "report_via": report_via}

    async def send_sms(self, to: str, text: str) -> dict:
        await self.c.telephony.send_sms(to, text)
        return {"sent": True, "to": to}

    async def set_busy(self, busy: bool, minutes: float | None = None, note: str = "") -> dict:
        status = await self.c.availability.set(busy, minutes, note)
        return {"busy": status.is_busy(), "until": status.until, "note": status.note}

    async def get_busy_status(self) -> dict:
        status = await self.c.availability.get()
        return {"busy": status.is_busy(), "until": status.until, "note": status.note}

    async def list_messages(self, limit: int = 5) -> dict:
        recs = await self.c.store.list_calls("message", limit=max(1, min(int(limit), 20)))
        return {"messages": [
            {"from": r.from_number, "at": r.created_at, "summary": (r.result or {}).get("summary")}
            for r in recs
        ]}

    async def get_call_result(self, call_id: str) -> dict:
        rec = await self.c.store.get_call(call_id)
        if rec is None:
            return {"error": f"no call {call_id}"}
        return {"status": rec.status, "result": rec.result}


def default_report_via() -> str:
    """Telegram when it's set up (free, and the owner may not be near the laptop), else SMS."""
    from app.tools import telegram

    return "telegram" if telegram.token() and telegram.chat_id() else "sms"


def calls_not_ready(settings) -> str:
    """Why Jarvis can't phone anyone yet ("" if it can): said to the owner instead of a Twilio 400."""
    if not (settings.twilio_account_sid and settings.twilio_auth_token and settings.twilio_phone_number):
        return ("Phone calls aren't set up yet: Jarvis still needs its Twilio phone number "
                "(TWILIO_PHONE_NUMBER in .env).")
    if not settings.public_base_url.startswith("https://"):
        return ("Phone calls only work from the Jarvis app on the laptop (it opens the call tunnel). "
                "Start Jarvis, or set PUBLIC_BASE_URL to the server's https address.")
    return ""
