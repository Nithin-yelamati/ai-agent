# ruff: noqa: E501  (patterns and prompts)
"""Never say something was done when nothing was (Jai Surya).

19 Dec log: "switch tab" -> "Okay, I’ve switched tabs", "check diagnostics" -> "Okay, I’m running diagnostics now".
No tool had run. honest() is the last look at every reply of the coordinator; the laptop's small chat model is held to
the same claims() (app/desktop/offline_chat.py).
"""

from __future__ import annotations

import re

_I = re.IGNORECASE
_DEEDS = (r"opened|closed|switched|sent|deleted|removed|moved|renamed|copied|created|made|set|turned|started|stopped|launched|"
          r"played|paused|resumed|muted|unmuted|searched|saved|added|cancelled|canceled|cleared|changed|reduced|lowered|increased|"
          r"raised|minimi[sz]ed|maximi[sz]ed|restarted|installed|uninstalled|scanned|checked|fixed|called|messaged|replied|typed|"
          r"pressed|clicked|scrolled|locked|posted|downloaded|uploaded|booked|ordered|scheduled|forwarded|connected|disconnected")
_DOING = (r"opening|closing|switching|sending|deleting|removing|moving|renaming|copying|creating|setting|turning|starting|stopping|"
          r"launching|playing|pausing|muting|searching|saving|adding|cancelling|running|scanning|checking|restarting|installing|"
          r"fixing|calling|typing|pressing|clicking|scrolling|locking|posting|downloading|booking")
_CLAIMS = re.compile(
    rf"\bI(?:'ve| have)(?: just| now| already| also)* (?:{_DEEDS})\b|\bI(?: just| also| already)? (?:{_DEEDS})\b"
    rf"|\bI(?:'m| am)(?: just| now| already)* (?:{_DOING})\b|\b(?:is|are|it's|has been|have been|was|were)(?: now)? (?:{_DEEDS})\b"
    rf"|(?:^|[.!?]\s+|,\s*)(?:(?:ok(?:ay)?|sure|alright|right|done|yes|got it)[,.!]?\s+)*(?:{_DEEDS}|{_DOING})\b|^\s*(?:all )?done\b", _I)
# "Did you open Chrome?", "what did you do?": telling what was done earlier is an answer, not a claim.
_ABOUT_EARLIER = re.compile(r"\b(?:did you|have you|what did|when did|did i|do you remember|last time|earlier|yesterday|already)\b"
                            r"|చేశావా|చేసావా|పంపావా|తెరిచావా|ఏం చేశావ|నిన్న|किया था|किया क्या|भेजा क्या|क्या किया|कल क्या", _I)

NOT_DONE = {
    "en-IN": "I didn't do that, sir: nothing actually ran. Please say it again.",
    "te-IN": "అది జరగలేదు సర్, ఏమీ రన్ కాలేదు. దయచేసి మళ్ళీ చెప్పండి.",
    "hi-IN": "वह नहीं हुआ सर, कुछ चला ही नहीं। कृपया फिर से कहिए।",
}
AT_LIMIT = {  # a request, and no online AI to do it
    "en-IN": "I couldn't do that right now, sir: my online AI is at its limit. Quick commands still work.",
    "te-IN": "అది ఇప్పుడు చేయలేకపోయాను సర్: నా ఆన్‌లైన్ AI పరిమితి అయిపోయింది. చిన్న కమాండ్స్ పనిచేస్తాయి.",
    "hi-IN": "वह अभी नहीं कर पाया सर: मेरी ऑनलाइन AI की सीमा खत्म है। छोटे कमांड अब भी चलेंगे।",
}


def straight(text: str) -> str:
    """Curly quotes as plain ones: the models write "I’ve", and the check once only knew "I've"."""
    return (text or "").replace("’", "'").replace("‘", "'")


def claims(text: str) -> bool:
    """Does this reply say that something was done, or is being done?"""
    from app.agents.coordinator import claims_action

    text = straight(text)
    return bool(text) and (bool(_CLAIMS.search(text)) or claims_action(text))


def something_ran(data: dict) -> bool:
    """Did a tool succeed in this turn? (Looking for tools, or only asking "Should I...?", isn't doing.)"""
    for name, result in (data or {}).items():
        if name in ("find_tool", "reply"):
            continue
        if not isinstance(result, dict):
            return True
        if result.get("error") or result.get("needs_confirmation") or result.get("ok") is False:
            continue
        return True
    return False


def honest(reply: str, said: str, data: dict, language: str) -> str:
    """The reply, or an honest "it didn't happen" if it claims a deed and no tool succeeded in this turn."""
    if not claims(reply) or something_ran(data) or _ABOUT_EARLIER.search(said or ""):
        return reply
    if straight(reply).rstrip().endswith(("?", "？")):  # "Should I send ...?", "which one do you want opened?"
        return reply
    return NOT_DONE.get(language, NOT_DONE["en-IN"])
