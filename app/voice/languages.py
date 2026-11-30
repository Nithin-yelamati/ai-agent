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
    ),
    "hi-IN": Language(
        code="hi-IN",
        twilio_voice="Polly.Kajal-Neural",
        stt_code="hi",
        stt_model="nova-2",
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
    ),
    "te-IN": Language(
        code="te-IN",
        twilio_voice="Google.te-IN-Standard-A",
        stt_code=None,  # no streaming STT configured yet -> simple mode
        stt_model="",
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
    ),
}


def get_language(code: str | None, default: str = "en-IN") -> Language:
    if code and code in LANGUAGES:
        return LANGUAGES[code]
    return LANGUAGES.get(default, LANGUAGES["en-IN"])
