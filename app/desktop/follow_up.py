# ruff: noqa: E501  (tables of phrases)
"""Follow-ups that need no AI: the words point at something Jarvis just did (Jai Surya).

    "send the same to Daddy"   -> the last message (or file), to Daddy; asked first, as always
    "do it again"              -> the last command once more; what asks first asks again
    "what did you say?"        -> the last reply
    "undo that"                -> the volume, the brightness or the file change of just now
    "open the second one"      -> of the files just listed, not a video
    "cancel everything"        -> no question waits any more and nothing of ours keeps running

parse() only reads the words; what they mean comes from app/agents/recent.py. If it isn't clear what is meant, nothing is
done here and the AI gets the same facts (Context.recent).
"""

from __future__ import annotations

import re
from dataclasses import dataclass

_I = re.IGNORECASE


@dataclass(frozen=True)
class Follow:
    kind: str  # again | say_again | same_to | it_to | link_to | to_them | undo | nth | close_it | search_there | cancel_all | nickname
    name: str = ""
    text: str = ""
    number: int = 0


_LEAD = re.compile(r"^(?:(?:ok|okay|and|now|so|then|also|please|hey|jarvis|yes|yeah|can you|could you|will you|just)\b[,.!? ]*)+", _I)
_LEAD_LOCAL = re.compile(r"^(?:(?:ఇప్పుడు|ఓకే|సరే|జార్విస్|अब|ठीक है|जार्विस|और)[,.!? ]+)+")
_TAIL = re.compile(r"[,.!? ]+(?:please|now|jarvis|sir|too|also|as well)$", _I)
_ON_WA = r"(?:\s+(?:on|in|via)\s+(?:the\s+|my\s+)?whats\s?app)?"
_NAME = r"(?P<name>[^\s,.!?]+(?:\s+[^\s,.!?]+){0,2}?)(?:'s\s+chat)?"
_THING = r"(?:message|msg|thing|text|one|file|photo|picture|video|screenshot|document|pdf)"
_GIVE = r"(?:send|forward|share|give|text|message|pass)"
_TE_GIVE = r"(?:పంపు|పంపండి|పంపించు|పంపించండి|పంపేయ్|(?:సెండ్|షేర్)\s*(?:చేయి|చేయండి|చెయ్యి|చెయ్యండి|చెయ్)|పెట్టు|చెప్పు)"
_HI_GIVE = r"(?:भेजो|भेज\s+दो|भेजिए|भेज\s+देना|(?:सेंड|शेयर)\s*(?:करो|कर\s+दो)|बोलो|बता\s+दो)"


def _all(*patterns: str) -> list[re.Pattern]:
    return [re.compile(rf"^(?:{p})$", _I) for p in patterns]


_SAME_TO = _all(
    rf"{_GIVE}\s+(?:the\s+|that\s+)?(?:exact\s+)?same(?:\s+{_THING})?\s+to\s+{_NAME}{_ON_WA}",
    rf"(?:tell|{_GIVE})\s+{_NAME}\s+the\s+same(?:\s+{_THING})?{_ON_WA}",
    rf"(?:the\s+)?same(?:\s+{_THING})?\s+(?:to|for)\s+{_NAME}{_ON_WA}",
    rf"do\s+(?:the\s+)?same(?:\s+thing)?\s+(?:for|to|with)\s+{_NAME}{_ON_WA}",
    rf"{_NAME}\s?(?:కి|కు)\s+(?:కూడా\s+)?(?:అదే|ఇదే|సేమ్)(?:\s+(?:మెసేజ్|ఫైల్|ఫోటో))?\s+{_TE_GIVE}",
    rf"(?:అదే|ఇదే|సేమ్)(?:\s+(?:మెసేజ్|ఫైల్|ఫోటో))?(?:ని)?\s+{_NAME}\s?(?:కి|కు)(?:\s+కూడా)?\s+{_TE_GIVE}",
    rf"{_NAME}\s+को\s+(?:भी\s+)?(?:वही|यही|सेम)(?:\s+(?:मैसेज|मेसेज|फाइल|फोटो|बात))?\s+{_HI_GIVE}",
    rf"(?:वही|यही|सेम)(?:\s+(?:मैसेज|मेसेज|फाइल|फोटो|बात))?\s+{_NAME}\s+को(?:\s+भी)?\s+{_HI_GIVE}")
_IT_TO = _all(
    rf"{_GIVE}\s+(?:it|that|this)(?:\s+(?:message|msg|one|thing))?\s+(?:to|with)\s+{_NAME}{_ON_WA}",
    rf"{_NAME}\s?(?:కి|కు)\s+కూడా\s+{_TE_GIVE}", rf"(?:దాన్ని|అది|దీన్ని|ఇది)\s+{_NAME}\s?(?:కి|కు)(?:\s+కూడా)?\s+{_TE_GIVE}",
    rf"{_NAME}\s+को\s+भी\s+{_HI_GIVE}", rf"(?:इसे|उसे|वो|यह|ये)\s+{_NAME}\s+को(?:\s+भी)?\s+{_HI_GIVE}")
# "Send the link to Nithin in WhatsApp. It has Nithin home." (28 Dec: "the link" was sent as the message)
_LINK_TO = _all(
    rf"{_GIVE}\s+(?:the|that|this|its|a)?\s*(?:youtube\s+|video\s+|song\s+|video's\s+|song's\s+)?(?:link|url)(?:\s+(?:of|for)\s+(?:it|that|this|the\s+(?:video|song)))?\s+(?:to|with)\s+{_NAME}{_ON_WA}"
    r"(?:[,. ]+(?:it\s+has|it's|it\s+is|its|he's|she's|that's|saved\s+as|as|named|called)\s+(?:saved\s+as\s+|named\s+|called\s+)?(?P<really>[^\s,.!?]+(?:\s+[^\s,.!?]+){0,2}))?",
    rf"{_GIVE}\s+{_NAME}\s+the\s+(?:youtube\s+|video\s+|song\s+)?(?:link|url)(?P<really>){_ON_WA}")
_TO_THEM = _all(
    r"(?:send|tell|message|text|write)\s+(?:to\s+)?(?:him|her|them)(?:\s+(?:a|the)\s+message)?(?:\s+(?:saying|that))?[,:]?\s+(?P<text>.+)",
    rf"(?:వాడికి|అతనికి|ఆమెకి|వాళ్ళకి)\s+(?P<text>.+?)\s+అని\s+{_TE_GIVE}", rf"(?:उसे|उसको|उन्हें)\s+(?P<text>.+?)\s+{_HI_GIVE}")
_TO_BE_WRITTEN = re.compile(r"^(?:about|to|an?|some|something|anything|how|why|what|where)\b", _I)  # no words of theirs: the AI's
_AGAIN = _all(
    r"(?:do|try|run)\s+(?:it|that|this|the\s+same(?:\s+thing)?)\s+(?:again|once\s+more|one\s+more\s+time)", r"do\s+the\s+same(?:\s+thing)?",
    r"again|once\s+(?:more|again)|one\s+more\s+time|(?:the\s+)?same(?:\s+thing)?\s+again|a(?:nother)?\s+(?:little\s+)?(?:bit\s+)?more|more",
    r"repeat\s+(?:the\s+)?(?:last|previous)\s+(?:command|action|thing|one)",
    r"(?:మళ్ళీ|మళ్లీ|ఇంకోసారి|మరోసారి)(?:\s+(?:అదే\s+)?(?:చేయి|చేయండి|చెయ్యి|చెయ్యండి|చెయ్))?|అదే\s+(?:మళ్ళీ|మళ్లీ)\s+(?:చేయి|చెయ్యి|చెయ్)|ఇంకా\s+కొంచెం|ఇంకొంచెం",
    r"(?:फिर\s+से|दोबारा|एक\s+बार\s+और)(?:\s+(?:करो|कर\s+दो|कीजिए))?|थोड़ा\s+और|और\s+थोड़ा")
_SAY_AGAIN = _all(
    r"(?:say|repeat|tell\s+me)\s+(?:it|that|this)(?:\s+(?:again|once\s+more|one\s+more\s+time))|repeat\s+(?:that|it|yourself|what\s+you\s+said)|say\s+again|come\s+again|pardon(?:\s+me)?",
    r"what\s+did\s+you\s+(?:just\s+)?say|what\s+was\s+that|i\s+(?:didn'?t|did\s+not|couldn'?t)\s+(?:hear|catch|get)\s+(?:you|that|it)",
    r"(?:మళ్ళీ|మళ్లీ|ఇంకోసారి)\s+(?:చెప్పు|చెప్పండి)|ఏం?\s*(?:అన్నావ్|అన్నావు|చెప్పావ్|చెప్పావు)|ఏమన్నావ్|ఏమన్నావు", r"(?:फिर\s+से|दोबारा)\s+(?:बोलो|बोलिए|कहो)|क्या\s+(?:कहा|बोला|बोले)")
_UNDO = _all(
    r"undo(?:\s+(?:it|that|this|the\s+(?:last|previous)\s+(?:action|thing|change|one|command|step)|what\s+you\s+(?:just\s+)?did))?",
    r"(?:take|put|change|turn)\s+(?:it|that)\s+back(?:\s+(?:to\s+)?(?:how|as|what|the\s+way)\s+it\s+was)?|reverse\s+(?:it|that)",
    r"(?:అది|దాన్ని)\s+అన్డూ\s+(?:చేయి|చెయ్యి|చెయ్)|మునుపటిలా\s+(?:పెట్టు|చెయ్యి)", r"(?:उसे|इसे)?\s*अनडू\s+(?:करो|कर\s+दो)|पहले\s+जैसा\s+(?:करो|कर\s+दो)")
_CANCEL_ALL = _all(
    r"(?:no\s+)?(?:cancel|stop|forget|drop|abort|leave)\s+(?:everything|all(?:\s+of\s+(?:it|this|that|them))?|all\s+(?:the\s+)?(?:tasks?|jobs?|work|that|this)|every\s?thing\s+you(?:'re|\s+are)\s+doing)",
    r"(?:అన్నీ|అంతా|మొత్తం)\s+(?:ఆపు|ఆపండి|ఆపేయ్|(?:క్యాన్సిల్|స్టాప్)\s*(?:చేయి|చెయ్యి|చేయండి|చెయ్))", r"(?:सब\s?कुछ|सब)\s+(?:रोको|रोक\s+दो|कैंसिल\s+(?:करो|कर\s+दो)|रहने\s+दो)")
_NUMBERS = {"first": 1, "1st": 1, "second": 2, "2nd": 2, "third": 3, "3rd": 3, "fourth": 4, "4th": 4, "fifth": 5, "5th": 5,
            "మొదటి": 1, "మొదటిది": 1, "రెండో": 2, "రెండోది": 2, "మూడో": 3, "మూడోది": 3, "ఫస్ట్": 1, "సెకండ్": 2,
            "पहला": 1, "पहली": 1, "पहले": 1, "दूसरा": 2, "दूसरी": 2, "तीसरा": 3, "तीसरी": 3}
_NTH_WORD = "(?P<n>" + "|".join(sorted(_NUMBERS, key=len, reverse=True)) + ")"
_NTH = _all(rf"(?:open|show|use|choose|pick)\s+(?:me\s+)?(?:the\s+)?{_NTH_WORD}(?:\s+(?:one|file|document|result|pdf|photo|folder))?",
            rf"(?:the\s+)?{_NTH_WORD}\s+(?:one|file|document|pdf)",
            rf"{_NTH_WORD}(?:\s+(?:ఫైల్|డాక్యుమెంట్))?(?:ని|ను)?\s+(?:ఓపెన్\s+(?:చేయి|చెయ్యి|చేయండి|చెయ్)|తెరువు)", rf"{_NTH_WORD}(?:\s+(?:फाइल|फ़ाइल|वाला|वाली))?\s+(?:खोलो|खोल\s+दो)")
_CLOSE_IT = _all(r"(?:close|quit|exit)\s+(?:it|that|this(?:\s+app)?|that\s+app|the\s+app)", r"(?:దాన్ని|అది|ఆ\s+యాప్)\s+(?:క్లోజ్\s+(?:చేయి|చెయ్యి|చెయ్)|మూసేయ్|మూసెయ్)",
                 r"(?:उसे|इसे|वो\s+ऐप)\s+(?:बंद|क्लोज)\s+(?:करो|कर\s+दो)")
_SEARCH_THERE = _all(r"search\s+(?:it|there|here|that|in\s+it|on\s+it)\s+for\s+(?P<text>.+)", r"search\s+for\s+(?P<text>.+?)\s+(?:there|here|on\s+it|in\s+it)")
_MEANS = _all(r"(?:remember\s+(?:that\s+)?)(?:when\s+i\s+say\s+)?(?P<nick>\S+(?:\s\S+)?)[,]?\s+(?:means|is)\s+(?P<chat>.+?)(?:'s)?\s+(?:chat|contact|(?:chat\s+)?(?:on|in)\s+whats\s?app|whats\s?app\s+(?:chat|contact))",
              r"(?:remember\s+(?:that\s+)?)?when\s+i\s+say\s+(?P<nick>\S+(?:\s\S+)?)[,]?\s+(?:i\s+mean|it\s+means|open)\s+(?P<chat>.+?)(?:'s)?\s+(?:chat|contact|(?:chat\s+)?(?:on|in)\s+whats\s?app)")
# Not a person, or another way of sending: the AI's.
_NOT_A_NAME = re.compile(r"^(?:me|him|her|them|it|that|this|you|everyone|everybody|all|both|my|the|a|an|another|other|whats\s?app|chat|phone|mobile|"
                         r"e-?mail|gmail|telegram|instagram|desktop|documents|downloads|pictures|folder|drive|usb|pdf|word|jarvis|chatgpt|gemini|అందరి|సబ్|सब)$", _I)
_ELSEWHERE = re.compile(r"\b(?:e-?mail|gmail|mail|telegram|instagram|sms|call|my\s+(?:phone|mobile)|folder|drive|chatgpt|gemini|tomorrow|later|tonight|at\s+\d)\b|మెయిల్|రేపు|ईमेल|कल", _I)


def tidy(text: str) -> str:
    t = " ".join((text or "").replace("’", "'").replace("\u200c", "").split()).strip(" .!?।,")
    t = _LEAD_LOCAL.sub("", _LEAD.sub("", t)).strip()
    for _ in range(2):
        t = _TAIL.sub("", t).strip()
    return t


def _match(patterns: list[re.Pattern], t: str) -> re.Match | None:
    return next((m for p in patterns if (m := p.match(t))), None)


def parse(text: str) -> Follow | None:
    """What the words point back at, or None."""
    t = tidy(text)
    if not t:  # "again, please" is never empty; "okay" is
        return None
    for kind, patterns in (("cancel_all", _CANCEL_ALL), ("say_again", _SAY_AGAIN), ("again", _AGAIN), ("undo", _UNDO), ("close_it", _CLOSE_IT)):
        if _match(patterns, t):
            return Follow(kind)
    if m := _match(_SEARCH_THERE, t):
        return Follow("search_there", text=m["text"])
    if m := _match(_NTH, t):
        return Follow("nth", number=_NUMBERS[m["n"].lower()])
    if m := _match(_MEANS, t):
        return Follow("nickname", m["nick"].strip(), m["chat"].strip())
    if _ELSEWHERE.search(t):
        return None
    for kind, patterns in (("same_to", _SAME_TO), ("it_to", _IT_TO), ("link_to", _LINK_TO)):
        if m := _match(patterns, t):
            said = (m["really"] if kind == "link_to" else "") or m["name"]  # "... It has Nithin home": the chat's own name
            name = re.sub(r"^(?:my|the)\s+", "", said.strip(), flags=_I)
            return None if any(_NOT_A_NAME.match(w) for w in name.split()) else Follow(kind, name)
    if (m := _match(_TO_THEM, t)) and not _TO_BE_WRITTEN.match(m["text"]):
        return Follow("to_them", text=m["text"].strip(" \"'"))
    return None


# ---- corrections of a question that waits ("Should I send "hello" to Daddy?") ---------------------------------------------

_NO = r"(?:no|nope|wait|sorry|not\s+that|actually|కాదు|వద్దు|नहीं|अरे)"
_OTHER_NAME = _all(
    rf"(?:{_NO}[,. ]+)?not\s+(?:to\s+)?(?:\S+)(?:\s\S+)?[,.]\s*(?:but\s+)?(?:to\s+|send\s+(?:it\s+)?to\s+)?{_NAME}",
    rf"(?:{_NO}[,. ]+)?(?:i\s+(?:said|meant)\s+|send\s+(?:it|that|this)\s+|change\s+(?:it|the\s+name)\s+)?to\s+{_NAME}(?:\s+instead)?",
    rf"{_NO}[,. ]+(?:i\s+(?:said|meant)\s+)?{_NAME}\s+(?:chat|instead)",
    rf"(?:{_NO}[,. ]+){_NAME}\s?(?:కి|కు)(?:\s+{_TE_GIVE})?", rf"(?:{_NO}[,. ]+){_NAME}\s+को(?:\s+{_HI_GIVE})?")
_OTHER_WORDS = _all(
    rf"(?:{_NO}[,. ]+)?(?:change|make)\s+(?:it|that|the\s+(?:message|text|words?))\s+(?:to\s+say|to|as|into|say)[,:]?\s+(?P<text>.+)",
    rf"{_NO}[,. ]+(?:(?:just\s+)?(?:say|write|send|type)|i\s+said)(?:\s+(?:that|like))?[,:]?\s+(?P<text>.+)",
    rf"(?:{_NO}[,. ]+)(?P<text>.+?)\s+అని\s+(?:{_TE_GIVE}|రాయి|రాయండి)", rf"(?:{_NO}[,. ]+)(?P<text>.+?)\s+(?:लिखो|लिख\s+दो|बोलो)")
_WRONG_PERSON = _all(rf"(?:{_NO}[,. ]+)?(?:not\s+(?:him|her|them|that\s+(?:person|one|chat|contact))|wrong\s+(?:person|chat|contact|one|name)|(?:to\s+)?someone\s+else|(?:a\s+)?different\s+(?:person|chat))",
                     r"(?:ఆ\s+)?(?:అతను|ఆమె|అతనికి|ఆమెకి|వాళ్ళకి)\s+కాదు|వేరే\s+వాళ్ళకి", r"(?:उसे|उसको|वो)\s+नहीं|किसी\s+और\s+को")


def correction(text: str) -> tuple[str, str] | None:
    """("name", "Mummy") | ("text", "I will come at 8") | ("who", ""), or None if this isn't a correction."""
    t = " ".join((text or "").replace("’", "'").split()).strip(" .!?।,")
    if _match(_WRONG_PERSON, t):
        return "who", ""
    if m := _match(_OTHER_NAME, t):
        name = re.sub(r"^(?:my|the)\s+", "", m["name"].strip(), flags=_I)
        if not any(_NOT_A_NAME.match(w) for w in name.split()) and not re.match(r"(?:send|say|open|close|do|type|write|be|go|get|see|tell|make|have)\b", name, _I):
            return "name", name
    from app.tools.share import kind_said

    if (m := _match(_OTHER_WORDS, t)) and not kind_said(m["text"]) and not re.match(r"(?:it|that|this|to|anything|nothing|him|her|them)\b(?!\s+\w+\s+\w+)", m["text"], _I):
        return "text", m["text"].strip(" \"'")
    return None
