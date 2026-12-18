"""Per-language voice settings and the fixed phrases the voice layer itself speaks.

Check provider docs before adding a language:
  - Twilio <Say> voices / <Gather> speech languages (simple mode)
  - Deepgram streaming STT languages (realtime mode)
Set `stt_code=None` when no streaming STT is configured; calls in that
language automatically use simple mode.
"""

from __future__ import annotations

from dataclasses import dataclass


@dataclass(frozen=True)
class Language:
    code: str  # BCP-47, used for Twilio <Gather language=...>
    twilio_voice: str  # Twilio <Say voice=...>
    stt_code: str | None  # Deepgram language code; None = no realtime support yet
    stt_model: str
    greeting: str
    outbound_intro: str  # {owner} is filled in
    thanks_bye: str  # {owner} is filled in
    no_input: str
    goodbye: str
    error: str
    # taking a message when the owner can't answer ({owner} is filled in)
    message_greeting: str
    message_ask_more: str
    message_thanks: str
    # owner calling from their own number must say their PIN first ({owner} is filled in)
    pin_prompt: str
    pin_wrong: str
    pin_ok: str
    pin_locked: str


LANGUAGES: dict[str, Language] = {
    "en-IN": Language(
        code="en-IN",
        twilio_voice="Polly.Kajal-Neural",
        stt_code="en-IN",
        stt_model="nova-3",
        greeting="Hi! I'm your assistant. How can I help you?",
        outbound_intro="Hello! This is an AI assistant calling on behalf of {owner}.",
        thanks_bye="Thank you! I'll let {owner} know. Bye!",
        no_input="Sorry, I couldn't hear you. Could you say that again?",
        goodbye="Okay, I'll call back later. Bye!",
        error="Sorry, something went wrong on my side.",
        message_greeting="Hi, this is {owner}'s assistant. {owner} can't take your call right now. "
                         "Please tell me your name and your message.",
        message_ask_more="Thanks. And what's your message for {owner}?",
        message_thanks="Thank you, I'll pass this on to {owner}. Bye!",
        pin_prompt="Hi {owner}. Please say your PIN, or type it on the keypad.",
        pin_wrong="That's not right. Please try again.",
        pin_ok="Thanks, you're verified. How can I help?",
        pin_locked="Sorry, I can't verify you. Goodbye.",
    ),
    "hi-IN": Language(
        code="hi-IN",
        twilio_voice="Polly.Kajal-Neural",
        stt_code="hi",
        stt_model="nova-3",
        greeting="नमस्ते! मैं आपका असिस्टेंट हूँ। मैं आपकी क्या मदद कर सकता हूँ?",
        outbound_intro="नमस्ते! मैं {owner} की ओर से AI असिस्टेंट बोल रहा हूँ।",
        thanks_bye="धन्यवाद! मैं {owner} को बता दूँगा। नमस्ते।",
        no_input="मुझे आपकी आवाज़ नहीं आ रही। क्या आप दोबारा बोल सकते हैं?",
        goodbye="ठीक है, मैं बाद में फिर कॉल करूँगा। नमस्ते।",
        error="माफ़ कीजिए, कुछ गड़बड़ हो गई।",
        message_greeting="नमस्ते, मैं {owner} का असिस्टेंट हूँ। {owner} अभी कॉल नहीं ले सकते। "
                         "कृपया अपना नाम और संदेश बताइए।",
        message_ask_more="धन्यवाद। {owner} के लिए आपका संदेश क्या है?",
        message_thanks="धन्यवाद, मैं यह संदेश {owner} तक पहुँचा दूँगा। नमस्ते।",
        pin_prompt="नमस्ते {owner}। कृपया अपना पिन बोलिए या कीपैड पर दबाइए।",
        pin_wrong="यह सही नहीं है। कृपया फिर से कोशिश करें।",
        pin_ok="धन्यवाद, आपकी पहचान हो गई। मैं क्या मदद करूँ?",
        pin_locked="माफ़ कीजिए, मैं आपकी पहचान नहीं कर पाया। नमस्ते।",
    ),
    "te-IN": Language(
        code="te-IN",
        twilio_voice="Google.te-IN-Chirp3-HD-Charon",  # Google Chirp 3 HD: clearer, male (was Standard-A)
        stt_code="te",  # Deepgram nova-3 streams Telugu
        stt_model="nova-3",
        greeting="నమస్కారం! నేను మీ అసిస్టెంట్‌ని. మీకు ఎలా సహాయం చేయగలను?",
        outbound_intro="నమస్కారం! నేను {owner} తరఫున మాట్లాడుతున్న AI అసిస్టెంట్‌ని.",
        thanks_bye="ధన్యవాదాలు! నేను {owner} కి తెలియజేస్తాను. ఉంటాను.",
        no_input="మీ మాట వినిపించడం లేదు. మళ్ళీ చెప్పగలరా?",
        goodbye="సరే, తర్వాత మళ్ళీ కాల్ చేస్తాను. ఉంటాను.",
        error="క్షమించండి, ఏదో సమస్య వచ్చింది.",
        message_greeting="నమస్కారం, నేను {owner} గారి అసిస్టెంట్‌ని. {owner} ఇప్పుడు కాల్ తీసుకోలేరు. "
                         "దయచేసి మీ పేరు, మీ సందేశం చెప్పండి.",
        message_ask_more="ధన్యవాదాలు. {owner} కి మీ సందేశం ఏమిటి?",
        message_thanks="ధన్యవాదాలు, మీ సందేశాన్ని {owner} కి తెలియజేస్తాను. ఉంటాను.",
        pin_prompt="నమస్కారం {owner}. దయచేసి మీ పిన్ చెప్పండి, లేదా కీప్యాడ్‌లో నొక్కండి.",
        pin_wrong="అది సరైనది కాదు. దయచేసి మళ్ళీ ప్రయత్నించండి.",
        pin_ok="ధన్యవాదాలు, మీరు ధృవీకరించబడ్డారు. నేను ఎలా సహాయం చేయగలను?",
        pin_locked="క్షమించండి, మిమ్మల్ని ధృవీకరించలేకపోయాను. ఉంటాను.",
    ),
}


def get_language(code: str | None, default: str = "en-IN") -> Language:
    if code and code in LANGUAGES:
        return LANGUAGES[code]
    return LANGUAGES.get(default, LANGUAGES["en-IN"])


# Script ranges for telling languages apart in a transcript (Deepgram "multi" writes each in its script).
_SCRIPTS = {"te-IN": ("\u0c00", "\u0c7f"), "hi-IN": ("\u0900", "\u097f")}


def looks_garbled(text: str, allowed: list[str]) -> bool:
    """True when speech-to-text clearly misheard: most letters are in a script none of the allowed
    languages use (a short Telugu clip coming back as Arabic or Cyrillic), or there are no letters.

    English (Latin letters) is always allowed, since people mix it into Telugu and Hindi."""
    letters = [ch for ch in text if ch.isalpha()]
    if not letters:
        return True
    ranges = [_SCRIPTS[code] for code in allowed if code in _SCRIPTS]
    def known(ch: str) -> bool:
        return ch.isascii() or "\u00c0" <= ch <= "\u024f" or any(lo <= ch <= hi for lo, hi in ranges)
    strange = sum(1 for ch in letters if not known(ch))
    return strange / len(letters) > 0.3


def detect_language(text: str, allowed: list[str], default: str = "en-IN") -> str:
    """The language of one utterance: the Indic script it is mostly written in, else `default`.

    Code-mixed speech ("YouTube ఓపెన్ చెయ్యి") counts as Telugu: any Telugu letters mean Telugu.
    """
    counts = {code: sum(1 for ch in text if lo <= ch <= hi) for code, (lo, hi) in _SCRIPTS.items()
              if code in allowed}
    best = max(counts, key=counts.get, default=None)
    if best and counts[best] > 0:
        return best
    return default if default in allowed or not allowed else allowed[0]
