"""Tiny TwiML builders (no twilio SDK needed)."""

from __future__ import annotations

from xml.sax.saxutils import escape, quoteattr

_HEADER = '<?xml version="1.0" encoding="UTF-8"?>'


def _attrs(attrs: dict[str, object]) -> str:
    parts = [f"{k}={quoteattr(str(v))}" for k, v in attrs.items() if v is not None]
    return (" " + " ".join(parts)) if parts else ""


def _say(text: str, voice: str, language: str) -> str:
    return f"<Say{_attrs({'voice': voice, 'language': language})}>{escape(text)}</Say>"


def stream_twiml(ws_url: str, parameters: dict[str, str], fallback_url: str | None = None) -> str:
    """Connect the call audio to our WebSocket (bidirectional Media Stream). With `fallback_url`, Twilio
    goes there if the stream ends while the call is still up (Gemini Live couldn't start, say)."""
    params = "".join(
        f"<Parameter{_attrs({'name': k, 'value': v})}/>" for k, v in parameters.items()
    )
    after = f'<Redirect method="POST">{escape(fallback_url)}</Redirect>' if fallback_url else ""
    return (f"{_HEADER}<Response><Connect><Stream{_attrs({'url': ws_url})}>{params}</Stream></Connect>"
            f"{after}</Response>")


def gather_twiml(
    prompt: str, *, voice: str, language: str, action_url: str, no_input_url: str, keypad: bool = False,
    speech_timeout: str = "auto", hints: str = "",
) -> str:
    """Speak `prompt`, then listen for speech (and keypad digits if `keypad`) and POST to `action_url`.

    speech_timeout: "auto" answers fastest but can cut a long reply at a pause; a number of seconds
    (e.g. "2") waits for that much silence. hints: names/words Twilio should expect ("Nithin, Hemanth")."""
    gather_attrs = {
        "input": "dtmf speech" if keypad else "speech",
        "language": language,
        "action": action_url,
        "method": "POST",
        "speechTimeout": speech_timeout or "auto",
        "hints": hints or None,
    }
    if keypad:
        gather_attrs["finishOnKey"] = "#"
    return (
        f"{_HEADER}<Response>"
        f"<Gather{_attrs(gather_attrs)}>{_say(prompt, voice, language)}</Gather>"
        f"<Redirect{_attrs({'method': 'POST'})}>{escape(no_input_url)}</Redirect>"
        f"</Response>"
    )


def say_hangup_twiml(text: str, *, voice: str, language: str) -> str:
    return f"{_HEADER}<Response>{_say(text, voice, language)}<Hangup/></Response>"


def dial_twiml(number: str, *, timeout: int, action_url: str) -> str:
    """Ring `number`; when that leg ends Twilio POSTs DialCallStatus to `action_url`."""
    attrs = {"timeout": timeout, "action": action_url, "method": "POST"}
    return f"{_HEADER}<Response><Dial{_attrs(attrs)}><Number>{escape(number)}</Number></Dial></Response>"


def hangup_twiml() -> str:
    return f"{_HEADER}<Response><Hangup/></Response>"


def say_redirect_twiml(text: str, *, voice: str, language: str, url: str) -> str:
    """Say something short now ("సరే..."), then fetch the next TwiML from `url`."""
    return (f"{_HEADER}<Response>{_say(text, voice, language)}"
            f"<Redirect{_attrs({'method': 'POST'})}>{escape(url)}</Redirect></Response>")


def say_lines_twiml(lines: list[str], *, voice: str, language: str, pause: int = 1) -> str:
    """Several sentences with a short pause between, then hang up (the reminder call)."""
    gap = f'<Pause length="{pause}"/>'
    said = gap.join(_say(line, voice, language) for line in lines if line.strip())
    return f"{_HEADER}<Response>{said}<Hangup/></Response>"
