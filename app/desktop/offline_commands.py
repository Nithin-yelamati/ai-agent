# ruff: noqa: E501  (tables of words)
"""Simple commands understood on the laptop with no AI, in English, Telugu, Hindi and mixed (Jai Surya).

    understand("सुबह छह बजे का alarm set कर दो")  ->  {"tool": "set_alarm", "args": {"time": "06:00"}}
    understand("బాగున్నావా జార్విస్")              ->  {"tool": "none", ...}

Every command whose words are there (command_checks.SAID_FOR) and whose details can be read (command_args) is a
possible meaning; the order below picks between them, and "none" wins whenever two really different actions are left.
Rules, not a model: on 19 Dec two small models (Qwen3 0.6B, Gemma 3 1B) were tried for this and did the wrong thing
about 1 time in 7.
"""

from __future__ import annotations

import re

from app.desktop import command_args, command_checks
from app.desktop.command_args import _W

_I = re.IGNORECASE

# Talk and questions about things, not requests, although a command word is in them.
_JUST_TALK = re.compile(
    r"^(?:why|how (?:do|does|did|can|to|old|far|tall|big|long|is it made)|who|whose|whom|explain|translate|tell me (?:about|a|why|how)|"
    r"i (?:think|saw|like|love|hate|heard|was|am|had|feel|don'?t|want to (?:play|go|be|eat|learn)|closed|opened|turned|switched|muted|"
    r"locked|restarted|already|just)|should i|would you|do you (?:like|know|think|have)|"
    r"are you|were you|did you|have you|which is (?:better|best)|what (?:does|do(?! you (?:remember|know))|did(?! i (?:note|tell|say|write))|if|about|happens|causes|are the symptoms)|what(?:'s| is) (?:a|an|the (?:meaning|difference|use))|"
    r"he|she|they|we|that|this (?:song|video|movie|is)|it was)\b(?!.*\b(?:remember|on my screen|say\b.*\berror|this error)\b)"
    r"|\b(?:means?|meaning|was|were|didn'?t|isn'?t|because|yesterday|ninna|matlab|kyun|kyon|enduku|evaru|evadu|kisne|kaise (?:kaam|hota|karte)|ela pani)\b"
    r"|ఎందుకు|ఎవరు|ఎవరి|అంటే|నిన్న|ఎలా పని|क्यों|किसने|कौन है|मतलब|कैसे काम|क्या होता|क्या होती|होता है", _I)
# These words are about another thing Jarvis can't do with a simple command.
_OTHER = re.compile(
    r"\b(?:light|lights|fan|ac|tv|door|car|whats\s?app (?:chat|message|call)|chat(?!\s?gpt)|video call|first|second|third|next|previous|tab|page|scroll|click|"
    r"delete|remove|rename|move|copy|paste|reply|summari[sz]e|cab|pizza|poem|essay|table|everything)\b|చాట్|మూవ్|కాపీ|లైట్|ఫ్యాన్|డిలీట్|మొదటి|రెండో|చివరి|लाइट|पंखा|पंखे|डिलीट|पहला|दूसरा|चैट", _I)
_ASKS = (r"what|what's|whats|which|show|list|any|do i have|have i|tell|see|check|read|are there|is there|chupinchu|chupin|cheppu|enti|emi|em|unna\w*|dikhao|batao|kya|kaun\w*|konsi|mere|mera|naa|"
         r"ఏ|ఏంటి|ఏమి|ఏమున్నాయి|ఏమైనా|ఏముంది|చూపించు|చెప్పు|ఉన్నాయా|ఉన్నాయి|ఉందా|చూడు|క్యా|क्या|कौन\w*|दिखाओ|बताओ|लगे|कोई|मेरे|मेरा|मेरी")
_ASK = re.compile(_W % _ASKS, _I)
# A general command needs more than its one word ("alarm" is also in "set an alarm").
_QUESTION = re.compile(_W % r"is|are|am i|check|status|connected|working|unda|undha|hai kya|kya|chal raha|ఉందా|ఉన్నాయా|అయ్యిందా|క్యా|क्या|है", _I)
# Short requests: a long sentence with "volume" or "screenshot" somewhere in it is people talking (or badly heard).
MOST_WORDS = {
    **dict.fromkeys(("set_volume", "change_volume", "set_brightness", "change_brightness"), 9),
    **dict.fromkeys(("toggle_mute", "lock_screen", "take_screenshot", "set_wifi", "set_bluetooth", "open_app", "open_website",
                     "switch_to_app", "close_app", "list_emails", "get_time", "read_screen"), 8),
    **dict.fromkeys(("find_file", "play_youtube"), 12),
}
_VIDEO = re.compile(r"\bvideo|వీడియో|वीडियो", _I)  # the video's own sound and player have their own commands (offline.py)
_PERCENT = re.compile(r"%|percent|పర్సెంట్|శాతం|प्रतिशत|परसेंट", _I)
# Things people "open" that aren't apps.
_NOT_AN_APP = re.compile(r"\b(?:profile|tab|chat|chart|log|logs|folder|file|window|page|door|link|all|the|it|that|this|them|water|preview|account|image|picture|video|"
                         r"report|resume|pdf|sheet|letter|card|photos from|document|my)\b", _I)


def _known_or_plain_name(t: str) -> bool:
    """An app from the list, or "open" + one or two English words that could be an app's name."""
    if re.search(r"[.!?।]\s", t):  # "downloads. Scroll": two sentences are never one name
        return False
    if command_args.find(command_args._APPS, t):
        return True
    m = re.fullmatch(r"(?:open(?: up)?|launch|start)\s+(?:the\s+)?([A-Za-z][\w.+-]*(?:\s+[\w.+-]+)?)(?:\s+app)?|([A-Za-z][\w.+-]*(?:\s+[\w.+-]+)?)\s+(?:app\s+)?"
                     r"(?:(?:open|launch|start)(?:\s+\S+){0,2}|kholo|khol do|teruvu|ఓపెన్ \S+|తెరువు|खोलो|खोल दो|ओपन \S+(?: दो)?)", t, _I)
    return bool(m) and not _NOT_AN_APP.search(m[1] or m[2]) and ((bool(m[1]) and not t.lower().startswith("start")) or bool(m[2]))


NEEDS = {
    "set_reminder": lambda t: re.search(r"remind|yaad dil|yaad kara|gurthu ch|gurtu ch|forget|గుర్తు చ|గుర్తు తె|గుర్తుకు|రిమైండ|याद दि|याद क|रिमाइंड", t, _I),
    "set_wifi": lambda t: not _QUESTION.search(t),
    "set_bluetooth": lambda t: not _QUESTION.search(t),
    "list_routines": lambda t: _ASK.search(t) and not re.search(r"\b(?:run|start|create|make|add|stop)\b", t, _I),
    "open_website": lambda t: not re.search(r"\b(?:play|search|band|close|quit)\b|ప్లే|క్లోజ్|बंद", t, _I),
    "list_reminders": lambda t: _ASK.search(t),
    "list_open_apps": lambda t: re.search(r"\b(?<!whats )apps\b|which app\b|\bwindows\b(?! settings)|programs?\b|running|what'?s open|యాప్|విండో|ऐप|एप|विंडो|चल रहा", t, _I) and (_ASK.search(t) or re.search(r"\b(?:khule|open) ", t, _I)),
    "get_time": lambda t: re.search(_W % r"time|date|day|baj\w*|tareekh|tarikh|din|ganta|teedi|roju|టైమ్|టైం|సమయం|తేదీ|తారీఖు|రోజు|వారం|గంట|बजे?|बज|समय|टाइम|तारीख|दिन", t, _I)
    and (re.search(_W % r"what|what's|whats|which|tell|entha|enti|emi|em|kitn\w+|kya|kaun\w*|cheppu|batao|please|ఎంత|ఏంటి|ఏ|ఏమి|చెప్పు|వాట్|क्या|कितन\w+|कितने|कौन|बताओ", t, _I) or len(t.split()) <= 2),
    "get_weather": lambda t: not re.search(r"\bi\b(?! need)|\bnice\b|\bsun\b|\bmoon\b|oven|\bsounds\b|put on|\bplay\b|సూర్యు|సూర్య|सूरज", t, _I),
    "get_news": lambda t: not re.search(r"\bi\b|\w\.[a-z]{2,}", t, _I),
    "set_alarm": lambda t: not re.search(r"remember|rakhna|pettuko|పెట్టుకో|रखना", t, _I),
    "read_screen": lambda t: re.search(r"screen|error|స్క్రీన్|ఎర్రర్|स्क्रीन|एरर", t, _I) and re.search(_W % rf"{_ASKS}|what does|say|padh\w*|sunao|చదువు|पढो|పదువు|meeda|pe|lo|मीद|పై|మీద|पर", t, _I) and not re.search(r"shot|షాట్|शॉट|lock|bright|లాక్|బ్రైట్|लॉक|ब्राइट|mein code", t, _I),
    "list_emails": lambda t: not re.search(r"డాట్|\bdot\b|@|\b(?:send|write|reply|compose|forward|email (?:my|the|him|her)|open|go to|take me|kholo|teruvu|latest email)\b|పంపు|భేజ్|ఓపెన్|తెరువు|भेजो|खोलो|खोल दो", t, _I),
    "list_todos": lambda t: re.search(r"to\s?-?\s?dos?\b|task|pending|my list|do i have to do|టు\s?డు|టాస్క్|పనులు|పెండింగ్|लिस्ट|टास्क|काम", t, _I) and (_ASK.search(t) or re.search(r"pending|todos\b", t, _I)),
    "list_events": lambda t: _ASK.search(t) or re.search(r"\b(?:free|busy|my schedule)\b", t, _I),
    "find_notes": lambda t: not re.search(r"\bfile\b|note\s?pad|one\s?note|downloads|documents|pictures|desktop|నోట్\s?ప్యాడ్|नोट\s?पैड", t, _I) and (_ASK.search(t) or re.search(r"\b(?:open|find|kholo|notes|note about)\b|ఓపెన్|खोलो", t, _I)),
    "toggle_mute": lambda t: not _VIDEO.search(t) and not re.search(r"yourself|jarvis|\bsounds\b|\bplay\b|put on some", t, _I) and (re.search(r"mute|silent|silence|మ్యూట్|సైలెంట్|म्यूट", t, _I) or (re.search(r"sound|awaaz|volume|speaker|సౌండ్|आवाज|साउंड", t, _I) and (command_args._OFF.search(t) or command_args._ON.search(t) or re.search(r"aapu|ఆపు|back on", t, _I)))),
    "radio_status": lambda t: re.search(r"\b(?:is|check|status|am i|connected|working|unda|undha|hai|chal)\b|ఉందా|అయ్యిందా|పనిచేస్తుందా|है|क्या", t, _I),
    "recall": lambda t: re.search(r"remember|^what|^when|^where|did i tell|enti|kya hai|ఏంటి|ఎప్పుడు|क्या है|कब", t, _I),
    "remember": lambda t: re.search(r"remember|rakhna|rakho|rakh\b|pettuko|gurthunchuko|don'?t forget|keep in mind|పెట్టుకో|గుర్తుంచుకో|ఉంచుకో|रखना|रखो", t, _I) and not re.search(r"^(?:what|do you)", t, _I),
    "shutdown_computer": lambda t: re.search(r"shut\s?down|power off|(?:laptop|computer|system|pc)\b|షట్|లాప్|కంప్యూటర్|సిస్టమ్|लैपटॉप|कंप्यूटर|शट", t, _I),
    "complete_todo": lambda t: not re.search(r"\bemail|\bhow\b|call is", t, _I),
    "cancel_shutdown": lambda t: re.search(r"shut|restart|reboot|షట్|రీస్టార్ట్|शट|रीस्टार्ट", t, _I),
    "send_to_my_phone": lambda t: re.search(r"send|text|message|pampu|bhej|పంపు|भेज", t, _I),
    "find_file": lambda t: not re.search(r"\bi have\b|\buse (?:that|it)\b|whats\s?app|\bsave\b|that's|showing|how many|couldn't|profile|ప్రొఫైల్|^(?:open|start|send|launch)\b|explorer|ఎక్స్ప్లోరర్|ఓపెన్|खोल|internet|online|google|\bweb\b|గూగుల్|ఇంటర్నెట్|गूगल|song|పాట", t, _I) and (
        re.search(r"file|folder|desktop|download|document|pictures?\b|pdf|where|ekkada|kahan|kaha\b|my\b|ఫైల్|ఎక్కడ|डाउनलोड|फाइल|कहाँ|कहां|డౌన్లోడ్|డెస్క్|నా ", t, _I)
        or re.search(r"^(?:find|look for|locate)\b", t, _I)),
    "web_search": lambda t: not re.search(r"^(?:now )?(?:search|google)(?: for)?$|\bsearch (?:bar|box)\b|google account|\b(?:kholo|teruvu|band|close|window|chrome (?:open|kholo)|maps|drive)\b|\bfile\b|ఫైల్|फाइल|\b(?:my|in) (?:downloads|documents|desktop|pictures)|(?:downloads|desktop|documents|pictures) (?:lo|mein|me|for)\b", t, _I) and
    (not re.search(r"^(?:find|look for|where)\b", t, _I) or re.search(r"internet|online|web|google", t, _I)),
    "play_youtube": lambda t: not _VIDEO.search(t) and not re.search(r"padh|padhkar|chadivi|chadivi|చదివి|పఢ|पढ़|पढ|screen|స్క్రీన్|स्क्रीन|\b(?:another|next|different|other) (?:one|song)\b|something else|ఇంకోటి|వేరేది|दूसरा वाला|कुछ और|\bthat\b|\bthis\b|\bopen\b|phone|louder|volume|sound|bright|alarm|calendar|reminder|wi-?fi|bluetooth|\blist\b|shot|note\b|వాల్యూమ్|సౌండ్|బ్రైట్|అలారం|అలార్మ్|క్యాలెండర్|రిమైండర్|వైఫై|బ్లూటూత్|లిస్ట్|షాట్|నోట్|వార్తలు|अलार्म|वॉल्यूम|आवाज|ब्राइट|कैलेंडर|रिमाइंडर|लिस्ट|news|khabar|samachar|briefing|खबर|समाचार|न्यूज|ब्रीफिंग|joke|story|kahani|जोक|చుట|కథ|చుట్|चुटकुला|कहानी", t, _I),
    "switch_to_app": lambda t: command_args.find(command_args._APPS, t) and not re.search(r"website|\bsite\b|\bopen\b(?! window)|ఓపెన్|खोल", t, _I) and not _CLOSE_SAID.search(t),
    "close_app": lambda t: command_args.find(command_args._APPS, t) and not re.search(r"wi-?fi|blue|sound|awaaz|volume|laptop|computer|screen|shut ?down|వైఫై|బ్లూ|సౌండ్|లాప్|वाई|ब्लू|आवाज|साउंड|लैपटॉप|कंप्यूटर|shutdown|restart|షట్|alarm|reminder|everything|all\b", t, _I),
    "open_app": lambda t: _known_or_plain_name(t) and not re.search(
        r"\b(?:which|what|list|apps|windows(?! settings)|programs)\b|wi-?fi|blue\s?tooth|sound|volume|bright|screen|alarm|timer|వైఫై|బ్లూటూత్|సౌండ్|యాప్స్|వాల్యూమ్|బ్రైట్|"
        r"वाई|ब्लूटूथ|आवाज|साउंड|अलार्म|(?<!one )\bnote\b(?! ?pad)|notes\b|\bplay\b|ప్లే|briefing|news|weather|unnay|shut|restart|profile|ప్రొఫైల్|contact|కాంటాక్ట్|చేసిన|browserలో|log\b|chat|చాట్", t, _I),
    "type_text": lambda t: not re.search(r"terminal|టెర్మినల్|vs code|కోడ్|टर्मिनल|^(?:ఇప్పుడు|now|अब)\s+(?:టైప్|type|टाइप)|^(?:write|type)\s+(?:a|an|me)\s+(?:note|poem|story|essay|email|letter|code|program|message)\b|email|poem|write down|రాసుకో|లిఖ్ లో|likh lo|लिख लो", t, _I),
    "add_note": lambda t: not re.search(r"note\s?pad|one\s?note|to-?do|task|list\b", t, _I),
    "add_todo": lambda t: True,
    "set_volume": lambda t: not _VIDEO.search(t) and not re.search(r"\bvolume \w+ of\b|\bof (?:the|a|my|this) (?!laptop|computer|pc|system|song|music|speakers?|sound)", t, _I),
    "change_volume": lambda t: not re.search(r"bright|బ్రైట్|ब्राइट", t, _I) and not _VIDEO.search(t) and not _PERCENT.search(t),
    "change_brightness": lambda t: re.search(r"bright|dim|dark|బ్రైట్|వెలుతురు|ब्राइट|रोशनी", t, _I),
    "set_brightness": lambda t: re.search(r"bright|బ్రైట్|వెలుతురు|ब्राइट|रोशनी", t, _I),
    "find_contact": lambda t: re.search(r"number|nambar|contact|నంబర్|నెంబర్|नंबर|नम्बर|కాంటాక్ట్", t, _I) and not re.search(r"save|yaad|gurthu|note|remember|add|సేవ్|గుర్తు|सेव|याद|locker|bike|house|room|page", t, _I),
    "morning_briefing": lambda t: not re.search(r"everyone|\btype\b|\bsend\b", t, _I),
    "lock_screen": lambda t: not re.search(r"locker|unlock|after|door|clock", t, _I) or (re.search(r"\block\b.*(?:screen|laptop|computer)", t, _I) and not re.search(r"after|unlock", t, _I)),
    "take_screenshot": lambda t: not re.search(r"blurry|folder|open|last|send|sent|paste|cop(?:y|ied)|delete|remove|that screen|\byou(?:'ve| have)\b", t, _I),
}
# When more than one is possible, the first of these is meant.
ORDER = [
    "cancel_shutdown", "set_reminder", "create_event", "add_todo", "send_to_my_phone", "type_text", "add_note", "set_alarm",
    "remember", "complete_todo", "web_search", "set_volume", "set_brightness", "change_volume", "change_brightness", "toggle_mute",
    "set_wifi", "set_bluetooth", "radio_status", "take_screenshot", "lock_screen", "sleep_computer", "restart_computer",
    "shutdown_computer", "switch_to_app", "close_app", "find_notes", "find_file", "find_contact", "list_routines", "morning_briefing",
    "list_emails", "list_events", "list_reminders", "list_todos", "get_news", "get_weather", "recall", "read_screen",
    "play_youtube", "open_website", "list_open_apps", "open_app", "get_time",
]


# Doing something to a file, or sending it: never just finding it.
_FIRST_WORD = re.compile(r"^(?:move|rename|copy|delete|remove|send|forward|share|upload|print|edit|reply|write (?:a|an|me)|call|email)\b", _I)


def _without_own_words(call: dict, text: str) -> str:
    """The command without its free text: "add buy milk to my list" isn't about buying."""
    for key in ("text", "title", "query", "fact", "item", "site", "name"):
        value = call["args"].get(key)
        if isinstance(value, str) and value:
            text = re.sub(re.escape(command_args.plain(value)), " ", text, flags=_I)
    return " ".join(text.split())


def meanings(text: str) -> list[dict]:
    """Every command these words could be, the likeliest first."""
    plain = command_args.plain(text)
    t = command_args.tidy(text)
    if not t or command_checks.why_not_the_brain(plain) or len(t.split()) > 30:
        return []
    found = []
    for tool in ORDER:
        if len(t.split()) > MOST_WORDS.get(tool, 30) or command_checks.said_problem(tool, plain) or (tool in NEEDS and not NEEDS[tool](t)):
            continue
        call = command_args.extract(tool, text)
        if call is None or call["tool"] != tool:
            continue
        if _FIRST_WORD.search(t) and tool != "send_to_my_phone":
            continue
        rest = _without_own_words(call, t)
        if _JUST_TALK.search(rest) or _OTHER.search(rest):
            continue
        call = command_checks.fix_call(call, plain)
        if call["tool"] != "none" and call not in found:
            found.append(call)
    return found


def _in_a_site(text: str) -> dict | None:
    """"Search for video songs in YouTube": that site's own search, not Google (app/desktop/site_search.py)."""
    from app.agents import recent
    from app.desktop import site_search

    if (found := site_search.parse(text, str(recent.last("site") or ""))) is None:
        return None
    site, words, browser = found
    if site == "google":
        return None  # an ordinary search
    named = {"browser": browser.title()} if browser else {}
    if not words:
        return {"tool": "open_website", "args": {"site": site.title().replace("Youtube", "YouTube"), **named}}
    return {"tool": "search_site", "args": {"site": site, "query": words, **named}}


# "Don't open Notepad", "నోట్‌ప్యాడ్ ఓపెన్ చేయకు", "क्रोम बंद मत करो": the opposite of the command in it (held_out_2.jsonl,
# 24 Dec: all of these were done). Left to the AI, which can ask. "Don't forget ..." is a reminder, not a no.
# "close the settings window": closing, never switching to it (24 Dec)
_CLOSE_SAID = re.compile(r"\b(?:close|quit|exit|kill|shut)\b|క్లోజ్|మూసెయ్|మూసేయ్|क्लोज|बंद कर", _I)
# "doesn't / didn't ..." tells what went wrong: never a command (24 Dec: "It doesn't close the settings" asked
# "Close Settings?" again)
_NOT_THAT = re.compile(
    r"\b(?:doesn'?t|does not|didn'?t|did not|isn'?t|wasn'?t|won'?t|don'?t|do not|dont|never|not|no need to|stop (?:opening|closing|playing)|mat (?=kar|kholo|band|chala)|nahi|nahin|na karo|"
    r"vaddu|vaddhu|chey+aku|chey+akandi|cheyakandi|cheyyakandi|chey+akura|ap+aku)\b(?! forget| let me forget| only| sure)"
    r"|(?:చేయ|చెయ్య|చెయ|మూసేయ|తెరవ|ఆప|పెట్ట|తీయ)(?:కు|కండి|కూడదు)|వద్దు|వొద్దు|\bमत\b|नहीं|ना करो", _I)


_NO_SHUTDOWN = re.compile(r"\b(?:don'?t|do not|dont)\s+(?:shut\s?down|restart|reboot)\b", _I)  # = cancel the shutdown


_A_PROFILE = re.compile(r"\bprofiles?\b|ప్రొఫైల్|प्रोफ़ाइल|प्रोफाइल", _I)  # 26 Dec: the profile was ignored


def understand(text: str) -> dict:
    """The one command meant, or {"tool": "none", "reason": ...}."""
    if _NO_SHUTDOWN.search(text or "") and not re.search(r"\b(?:if|when|until|before|after)\b", text, _I):
        return {"tool": "cancel_shutdown", "args": {}}  # never the shutdown itself
    if _NOT_THAT.search(text or ""):
        return command_checks.none("it says not to")
    if _A_PROFILE.search(text or ""):  # "open Gmail in Surya profile": which profile is the AI's (open_browser_profile)
        return command_checks.none("a browser profile is named")
    if inside := _in_a_site(text):
        return inside
    found = meanings(text)
    return found[0] if found else command_checks.none("not a simple command")
