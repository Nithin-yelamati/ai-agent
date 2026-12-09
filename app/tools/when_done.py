"""'Call me when it's done' (Nithin): watch a job on the laptop and tell the owner when it finishes.

    "call me when the download is done"            -> watch the Downloads folder
    "call me when the render is done / VLC closes"  -> watch a running program until it exits
    "run train.py and call me when it's done"       -> run a command, report success or the error

When the job ends the owner gets a Telegram message and (if Twilio is set up and they asked for a
call) a phone call in CALL_LANGUAGE (Telugu by default) that reads it out. Watches run inside Jarvis,
so they stop if Jarvis is closed.
"""

from __future__ import annotations

import logging
from xml.sax.saxutils import escape, quoteattr

log = logging.getLogger(__name__)

DONE_WORDS = {  # what the call says: intro, the news, "once again", the news
    "te-IN": ("సార్, మీ ల్యాప్‌టాప్‌లో పని అయిపోయింది.", "మళ్ళీ చెప్తున్నాను."),
    "hi-IN": ("सर, आपके लैपटॉप पर काम पूरा हो गया।", "फिर से।"),
    "en-IN": ("Sir, the work on your laptop is done.", "Once again."),
}


def call_twiml(text: str, language: str | None = None) -> str:
    """The call that reads `text` out twice in CALL_LANGUAGE, then hangs up (no web server needed)."""
    from app.config import get_settings
    from app.voice.languages import get_language

    lang = get_language(language or get_settings().call_language or "te-IN")
    intro, again = DONE_WORDS.get(lang.code, DONE_WORDS["en-IN"])
    say = "".join(f"<Say voice={quoteattr(lang.twilio_voice)} language={quoteattr(lang.code)}>{escape(line)}</Say>"
                  '<Pause length="1"/>' for line in (intro, text, again, text))
    return f'<?xml version="1.0" encoding="UTF-8"?><Response>{say}<Hangup/></Response>'


async def notify_owner(text: str, call: bool = True) -> dict:
    """Telegram message always (if set up); a phone call too when `call` and Twilio is set up."""
    from app.tools import telegram
    from app.tools.reminders import calls_ready

    out: dict = {"message": text}
    sent = await telegram.send_text(f"✅ {text}")
    out["telegram"] = "error" not in sent
    if call and calls_ready():
        from app.config import get_settings
        from app.voice.twilio_rest import TwilioRest

        s = get_settings()
        try:
            await TwilioRest(s.twilio_account_sid, s.twilio_auth_token, s.twilio_phone_number).create_call(
                s.owner_phone_number, twiml=call_twiml(text))
            out["called"] = True
        except Exception as exc:  # no credit, no internet...
            log.warning("when_done: call failed: %s", exc)
            out["called"] = False
    return out
