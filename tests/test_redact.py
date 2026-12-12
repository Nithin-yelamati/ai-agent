"""Secrets never reach jarvis.log."""

import logging

import pytest

from app.desktop.redact import HIDDEN, RedactingFormatter, redact

TG = "123456789:AAH" + "x" * 32
GOOGLE = "AIza" + "B" * 35
TWILIO_SID = "AC" + "0123456789abcdef" * 2  # made up; built here so secret scanners skip it


@pytest.mark.parametrize("line,secret", [
    (f"HTTP Request: POST https://api.telegram.org/bot{TG}/sendMessage \"HTTP/1.1 200 OK\"", TG),
    (f"GET https://generativelanguage.googleapis.com/v1/models?key={GOOGLE}&alt=sse", GOOGLE),
    ("GET https://accounts.google.com/o/oauth2/auth?code=4/0AbcDEFghi_jkl&scope=x", "4/0AbcDEFghi_jkl"),
    ("headers: {'Authorization': 'Bearer abcdefghijklmnop123456'}", "abcdefghijklmnop123456"),
    ("{'xi-api-key': 'sk_0123456789abcdef0123456789abcdef'}", "sk_0123456789abcdef0123456789abcdef"),
    ("saved password: hunter2!!", "hunter2!!"),
    ('{"refresh_token": "1//0gAbCdEfGhIjKlMnOpQrStUv"}', "1//0gAbCdEfGhIjKlMnOpQrStUv"),
    (f"twilio {TWILIO_SID} failed", TWILIO_SID),
])
def test_secrets_are_hidden(line, secret):
    out = redact(line)
    assert secret not in out and HIDDEN in out


@pytest.mark.parametrize("line", [
    "2026-12-11 14:52:30,522 INFO jarvis: You: open YouTube",
    "tool agent=coordinator tool=press_shortcut took=0.01s",
    "pressed key: enter",
    "llm call agent=coordinator model=gemini-3.5-flash-lite in=5338 out=25",
    "POST https://api.elevenlabs.io/v1/text-to-speech/cjVigY5qzO86Huf0OWal/stream?output_format=pcm_24000",
    "You: సూర్య కుంచాల జీరో ఫైవ్",
])
def test_ordinary_lines_are_untouched(line):
    assert redact(line) == line


def test_the_formatter_hides_secrets_in_arguments_and_tracebacks():
    fmt = RedactingFormatter("%(message)s")
    try:
        raise RuntimeError(f"bad url https://api.telegram.org/bot{TG}/getUpdates")
    except RuntimeError:
        import sys
        record = logging.LogRecord("x", logging.ERROR, __file__, 1, "token %s", (TG,), sys.exc_info())
    out = fmt.format(record)
    assert TG not in out and out.count(HIDDEN) >= 2 and "RuntimeError" in out
