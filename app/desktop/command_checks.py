# ruff: noqa: E501  (tables of words and sentences)
"""Plain rules around Jarvis's small offline brain (Jai Surya): what may reach it, and whether its answer can be
trusted. No model here. A wrong "none" only costs a question to Gemini; a wrong action does the wrong thing, so
whenever the words and the answer don't fit, the answer is "none".

Most rules come from AI Lite's brain.py (same owner; each one fixes a mistake seen in a real test).
"""

from __future__ import annotations

import re

from app.desktop.spoken_numbers import numbers, values

# The one-step commands the small brain knows. Those with Tool.confirm are still left to Gemini, which asks.
BRAIN_TOOLS = frozenset({
    "open_app", "close_app", "switch_to_app", "list_open_apps", "open_website", "web_search", "play_youtube",
    "set_volume", "change_volume", "toggle_mute", "set_brightness", "change_brightness", "set_wifi",
    "set_bluetooth", "radio_status", "lock_screen", "sleep_computer", "shutdown_computer", "restart_computer",
    "cancel_shutdown", "take_screenshot", "read_screen", "type_text", "find_file", "set_reminder", "set_alarm",
    "list_reminders", "get_weather", "get_news", "get_time", "morning_briefing", "list_emails", "list_events",
    "create_event", "add_todo", "list_todos", "complete_todo", "add_note", "find_notes", "remember", "recall",
    "find_contact", "send_to_my_phone", "list_routines",
})
TIME_TOOLS = {"set_alarm", "set_reminder", "create_event"}
DAY_TOOLS = TIME_TOOLS | {"list_events"}
LEVEL_TOOLS = {"set_volume", "set_brightness"}
VOLUME_TOOLS = {"set_volume", "change_volume", "toggle_mute"}


def none(reason: str) -> dict:
    return {"tool": "none", "args": {}, "reason": reason}


# ---- what never reaches the brain -------------------------------------------------------------------------

_ACTION_WORDS = (r"open|close|play|search|set|turn|switch|mute|unmute|lock|send|remind|take|call|"
                 r"start|launch|check|find|show|add|put|make|type|write|volume|brightness|lower|raise|increase|reduce")
# ("tarvata" is left out: "5 minutes tarvata" means "in 5 minutes". "..., open it" is still one step.)
_MULTI_STEP = re.compile(
    r"\b(aur|phir|then|also|after that|and then|mariyu|chesi|kholke)\b"                        # "kholo aur ... search karo"
    r"|\band make it\b|\b(?:cheyyi|chey|pettu|karo|kholo|do)\s+and\b"     # "chrome open cheyyi and ..."
    rf"|\band\s+(?:also\s+)?(?:{_ACTION_WORDS})\b(?!\s+it\b)"              # "open chrome and search ..."
    rf"|(?<!\bloud)(?<!\bhear),\s*(?:then\s+)?(?:{_ACTION_WORDS})\b(?!\s+(?:it|them|volume)\b)",        # "open chrome, play ..."
    re.IGNORECASE)
# No \b for Telugu / Hindi: Python doesn't count their vowel signs as word letters. "X ఓపెన్ చేసి Y" = "open X and
# (then) Y". ("తర్వాత" / "बाद" alone are left out: "10 నిమిషాల తర్వాత" means "in 10 minutes".)
_MULTI_STEP_LOCAL = re.compile(r"మరియు|ఆ తర్వాత|ఆపై|అలాగే|(?:చేసి|పెట్టి|తీసి)\s+(?!పెట్టు|ఇవ్వు)\S|(?:^|\s)(?:और|फिर|उसके बाद)\s")
# Messages and calls to OTHER people need the contacts and a "yes": never the brain's alone.
_MESSAGE_SOMEONE = re.compile(
    r"\b(?:tell|message|text)\s+(?!me\b|myself\b)[\w' ]{2,30}?\s+on\s+whats\s?app\b|"
    r"\b(whatsapp|message|msg|text|sms|tell|email|mail)\s+(?!myself\b|me\b|my\b)[\w']+(\s+[\w']+)?\s+(that|saying|ki)\b",
    re.IGNORECASE)
# "...ఫోన్ చెయ్యాలి అని గుర్తు చెయ్యి" ("remind me I must call ...") is a reminder: "must" forms are skipped.
_MESSAGE_SOMEONE_LOCAL = re.compile(
    r"(?i:\b(?:phone|call)\s+(?:lagao|laga do|milao|mila do|karo|cheyyi|chey|cheyandi)\b)|(?:फोन|कॉल)\s+(?:लगाओ|मिलाओ)|"
    r"(?:ఫోన్|కాల్|మెసేజ్)\s*(?:చెయ్|చేయ|పంపు|పెట్టు)(?!్?యాలి|ాలి)|వాట్సాప్‌?లో"
    r"|\S+\s+को\s+(?:.*\s)?(?:फोन|फ़ोन|कॉल|मैसेज|मेसेज|व्हाट्सएप)\s+(?:करो|कर दो|भेजो|भेज दो)")


def looks_multi_step(text: str) -> bool:
    return bool(_MULTI_STEP.search(text) or _MULTI_STEP_LOCAL.search(text))


def messages_someone(text: str) -> bool:
    return bool(_MESSAGE_SOMEONE.search(text) or _MESSAGE_SOMEONE_LOCAL.search(text))


# ---- the tool must fit the words ---------------------------------------------------------------------------

_OPEN = r"open|running|launch|start|fire up|run\b|ఓపెన్|తెరు|తెరవ|खोल|ओपन|चालू|chalu|kholo|khol|teruvu|teravu|\bneed\b|\bwant\b"
_REMIND = r"remind|alarm|wake|yaad|gurthu|gurtu|గుర్తు|రిమైండ|అలార|లేపు|याद|रिमाइंड|अलार्म|जगा"
# What must be said for a tool to be believed (lower-case). "బాగున్నావా జార్విస్" (how are you) once opened a browser.
SAID_FOR = {
    "open_app": _OPEN,
    "close_app": r"close|quit|exit|kill|stop|band|moose|moosi|mosey|shut|క్లోజ్|మూసి|మూసె|మూసే|మూయి|बंद|क्लोज",
    "switch_to_app": r"switch|go to|take me|back to|bring|show|window|vellu|maaru|jao|మార్చు|మారు|వెళ్|చూపించు|విండో|स्विच|जाओ|दिखाओ",
    "list_open_apps": r"open|running|windows|apps|yaps|ఓపెన్|యాప్|నడుస్తున్న|ऐप|खुल|चल",
    "open_website": _OPEN + r"|go to|take me|load|\.com|\.in|site|website|visit|వెబ్|साइट",
    "web_search": r"search|serch|google|find|look up|dhundo|dhoondo|vethuku|vetuku|వెతుకు|వెతక|సెర్చ్|గూగుల్|खोज|सर्च|ढूंढ|गूगल",
    "play_youtube": (r"play|youtube|song|video|put on|listen|vinipinchu|bajao|baja|lagao|chalao|watch|pettu|sunao"
                     r"|పెట్టు|ప్లే|పాట|వినిపించు|యూట్యూబ్|చూపించు|चला|गाना|गाने|बजा|सुना|लगा|प्ले"),
    "set_volume": r"volume|sound|awaaz|aawaz|వ[ాొో]ల్య|సౌండ్|आवाज|[वव][ॉो]ल्य|साउंड",
    "change_volume": r"volume|sound|turn it (?:up|down)|louder|quieter|loud|hear|awaaz|aawaz|వ[ాొో]ల్య|సౌండ్|शोर|आवाज|[वव][ॉो]ल्य|साउंड|వినపడ|వినిపించడం",
    "toggle_mute": r"mute|sound|silent|silence|quiet|awaaz|volume|మ్యూట్|సౌండ్|సైలెంట్|म्यूट|आवाज|साउंड",
    "set_brightness": r"bright|screen|roshni|బ్రైట్|వెలుతురు|స్క్రీన్|ब्राइट|रोशनी|स्क्रीन",
    "change_brightness": r"bright|dim|screen|dark|roshni|బ్రైట్|వెలుతురు|స్క్రీన్|ब्राइट|रोशनी|स्क्रीन",
    "set_wifi": r"wi-?\s?fi|internet|వైఫై|ఇంటర్నెట్|वाई-?\s?फाई|वाईफ|इंटरनेट",
    "set_bluetooth": r"blue\s?tooth|బ్లూటూత్|ब्लूटूथ",
    "radio_status": r"wi-?\s?fi|blue\s?tooth|internet|network|radio|వైఫై|బ్లూటూత్|ఇంటర్నెట్|वाई-?\s?फाई|ब्लूटूथ|इंटरनेट",
    "lock_screen": r"\block|(?<![\u0C00-\u0C7F])లాక్|लॉक",
    "sleep_computer": r"sleep|sula|nidra|hibernate|suspend|స్లీప్|నిద్ర|स्लीप|सुला",
    "shutdown_computer": r"shut|power off|turn off|switch off|band|షట్|ఆఫ్|आफ|ऑफ|बंद|शट",
    "restart_computer": r"restart|reboot|రీస్టార్ట్|రీబూట్|रीस्टार्ट|रिस्टार्ट|रीबूट",
    "cancel_shutdown": r"cancel|stop|abort|don'?t|roko|aapu|క్యాన్సిల్|ఆపు|రద్దు|कैंसल|रोक|रद्द",
    "take_screenshot": r"screen\s?shot|capture|snap|స్క్రీన్\u200c?\s?షాట్|स्क्रीन\s?शॉट",
    "read_screen": r"screen|error|see|read|స్క్రీన్|ఎర్రర్|చదువు|स्क्रीन|एरर|पढ़",
    "type_text": r"type|write|likh|రాయ|టైప్|రాయి|टाइप|लिख",
    "find_file": r"find|\bfiles?\b|folder|ekkada|kaha|search|look|where|pdf|dhundo|dhoondo|vetuku|vethuku|desktop|download|document|picture"
                 r"|(?<![\u0C00-\u0C7F])ఫైల్|వెతుకు|వెతక|ఫోల్డర్|ఎక్కడ|फ़ाइल|(?<![\u0900-\u097F])फाइल|खोज|ढूंढ|फोल्डर|कहा",
    "set_reminder": _REMIND + r"|forget|bhool|marchipo|మర్చిపో|भूल",
    "set_alarm": r"alarm|wake|lepu|utha|jaga|అలార|లేపు|अलार्म|जगा|उठा",
    "list_reminders": r"remind|alarm|గుర్తు|రిమైండ|అలార|याद|रिमाइंड|अलार्म",
    "get_weather": (r"weather|\brain|temperature|\bhot\b|\bcold\b|humid|umbrella|forecast|mausam|baarish|barish|garmi|thand|varsham"
                    r"|vaana|vatavaran|వెదర్|వాతావరణ|వర్షం|వాన|ఎండ|చలి|ఉక్క|మౌసమ|ఉష్ణోగ్రత|मौसम|बारिश|गर्मी|ठंड|वेदर|तापमान"),
    "get_news": r"news|headlines|happening|khabar|khabr|samachar|varthalu|vartalu|వార్త|న్యూస్|खबर|ख़बर|समाचार|न्यूज",
    "get_time": (r"time|date|day\b|today|baj|tareekh|tarikh|din\b|ganta|teedi|roju|టైమ్|టైం|సమయం|తేదీ|తారీఖు|రోజు|వారం|గంట"
                 r"|बज|समय|टाइम|तारीख|दिन"),
    "morning_briefing": r"brief|my day|good morning|గుడ్ మార్నింగ్|गुड मॉर्निंग|బ్రీఫింగ్|బ్రీఫ్|ब्रीफ",
    "list_emails": r"mail|inbox|మెయిల్|ఇన్‌?బాక్స్|मेल|इनबॉक्स",
    "list_events": (r"calendar|event|meeting|schedule|agenda|plan|free\b|busy|క్యాలెండర్|మీటింగ్|షెడ్యూల్|ఈవెంట్|कैलेंडर|मीटिंग"
                    r"|शेड्यूल|इवेंट"),
    "create_event": r"calendar|event|schedule|meeting|క్యాలెండర్|ఈవెంట్|షెడ్యూల్|మీటింగ్|कैलेंडर|इवेंट|शेड्यूल|मीटिंग",
    "add_todo": r"to\s?-?do|task|list|టు\s?డు|టాస్క్|లిస్ట్|टू\s?डू|काम|टास्क|लिस्ट",
    "list_todos": r"to\s?-?do|task|pending|list|టు\s?డు|టాస్క్|పనులు|పెండింగ్|टू\s?डू|टास्क|काम",
    "complete_todo": r"done|complete|finish|cross|tick|ho gaya|ayindi|ayipoyindi|mark|అయిపోయింది|పూర్తి|అయింది|हो गया|पूरा|हो गई",
    "add_note": r"note|likh lo|raasuko|rasuko|write down|నోట్|రాసుకో|नोट|लिख लो",
    "find_notes": r"note|నోట్|नोट",
    "remember": r"remember|yaad|gurthu|gurtu|don'?t forget|keep in mind|గుర్తు|याद",
    "recall": r"remember|what is my|what'?s my|where|when|who|did i|my\b|naa\b|mera|meri|నా |గుర్తు|మర్చి|मेरा|मेरी|याद",
    "find_contact": r"number|contact|phone|nambar|నంబర్|నెంబర్|కాంటాక్ట్|ఫోన్|नंबर|नम्बर|कॉन्टैक्ट",
    "send_to_my_phone": r"phone|mobile|myself|me\b|ఫోన్|మొబైల్|फोन|फ़ोन|मोबाइल",
    "list_routines": r"routine|రొటీన్|రూటీన్|रूटीन",
}
# A command word in a question is still a question ("who won the last world cup" is not "news: world cup").
_REMOVE = re.compile(
    r"\b(?:delete|remove|cancel|clear|stop|snooze|dismiss|turn\s+off|switch\s+off|hatao|hata\s+do|"
    r"mita\s+do|band\s+(?:karo|kar\s+do|cheyyi)|tiseyi|teeseyi|teesey|tisey|aapu|cancel\s+cheyyi)\b"
    r"|తీసేయ్|తీసెయ్|తీసేయి|తీసివేయ్|తీసెయ్యి|తీసేయండి|డిలీట్|క్యాన్సిల్|ఆపు|ఆపేయ్|ఆఫ్"
    r"|हटा|मिटा|कैंसल|कैंसिल|रद्द|बंद|डिलीट",
    re.IGNORECASE)
_VOLUME = re.compile(r"\b(?:volume|sound|awaaz|aawaz|speaker)\b|వ[ాొో]ల్య[ూు]|సౌండ్|[वव][ॉो]ल्य[ूु]म|आवाज|साउंड",
                     re.IGNORECASE)
_BRIGHTNESS = re.compile(r"\b(?:brightness|bright|brighter|dim|dimmer|roshni)\b|బ్రైట్|వెలుతురు|ब्राइट|रोशनी",
                         re.IGNORECASE)
_REMINDER_WORDS = re.compile(r"\b(?:remind|reminder|alarm|wake|yaad|gurthu|meeting|event|schedule|calendar)\b"
                             r"|గుర్తు|రిమైండ్|అలార్మ్|అలారం|లేపు|క్యాలెండర్|मीटिंग|याद|रिमाइंड|अलार्म|जगा|कैलेंडर",
                             re.IGNORECASE)


def said_problem(tool: str, text: str) -> str | None:
    need = SAID_FOR.get(tool)
    if need is None:
        return f"{tool} isn't one the brain answers alone"
    return None if re.search(need, text.lower()) else f"{tool} doesn't fit what was said"


def device_problem(tool: str, text: str) -> str | None:
    """The tool controls something other than what was named (volume / brightness / a reminder)."""
    volume, brightness = bool(_VOLUME.search(text)), bool(_BRIGHTNESS.search(text))
    if tool in VOLUME_TOOLS and brightness and not volume:
        return "brightness was asked for, not volume"
    if tool in ("set_brightness", "change_brightness") and volume and not brightness:
        return "volume was asked for, not brightness"
    if tool in TIME_TOOLS and (volume or brightness) and not _REMINDER_WORDS.search(text):
        return "volume or brightness was asked for, not a reminder"
    return None


# "save Akka's number" with no number in it: nothing to save (once, the words "Akka's number" became the fact).
_NUMBER_WORD = re.compile(r"\b(?:number|nambar|no\.)(?=\W|$)|నంబర్|నెంబర్|नंबर|नम्बर", re.IGNORECASE)


def saves_a_missing_number(tool: str, text: str) -> bool:
    return tool in {"remember", "add_note"} and bool(_NUMBER_WORD.search(text)) and not re.search(r"\d", text)


# ---- levels ----------------------------------------------------------------------------------------------

_FULL = re.compile(r"\b(?:full|max|maximum|fullu|poorthi)\b|పూర్తి|ఫుల్|फुल|पूरा|पूरी", re.IGNORECASE)
_HALF = re.compile(r"\b(?:half|aadha|aadhi|sagam|sagaaniki)\b|సగం|సగాని|आधा|आधी", re.IGNORECASE)


def levels_said(text: str) -> set[int]:
    said = {n for n in values(text) if 0 <= n <= 100}
    if _FULL.search(text):
        said.add(100)
    if _HALF.search(text):
        said.add(50)
    return said


def level_fix(call: dict, text: str) -> dict:
    """The level said wins ("volume నలభైకి పెట్టు" is 40, not 100); with no clear number, give up."""
    tool, args = call["tool"], call["args"]
    said = levels_said(text)
    if tool in LEVEL_TOOLS:
        if args.get("level") in said:
            return call
        if len(said) == 1:
            return {**call, "args": {**args, "level": next(iter(said))}}
        return none("the level isn't a number that was said")
    if tool in ("change_volume", "change_brightness"):
        by = args.get("by")
        steps = values(text)
        if isinstance(by, bool) or not isinstance(by, (int, float)) or not 1 <= abs(by) <= 100:
            return none("the step isn't a number")
        if steps and abs(int(by)) not in steps:
            return none(f"the step {by!r} isn't the number that was said")
    return call


# ---- times ------------------------------------------------------------------------------------------------

_AM = re.compile(r"\b(?:am|a\.m\.?|morning|subah|savere|udayam|udayanne|poddunna|podduna)\b|ఉదయం|పొద్దున|తెల్లవారు|सुबह|सवेरे",
                 re.IGNORECASE)
_PM = re.compile(r"\b(?:pm|p\.m\.?|evening|night|afternoon|tonight|noon|shaam|sham|raat|dopahar|sayantram|sayantra|"
                 r"ratri|raatri|madhyahnam)\b|సాయంత్రం|రాత్రి|మధ్యాహ్నం|शाम|रात|दोपहर", re.IGNORECASE)
_TO_THE_HOUR = re.compile(r"\b(?:quarter|ten|five|twenty|10|5|20|15) to\b|\bpaune\b|पौने", re.IGNORECASE)
_TOMORROW = re.compile(r"\b(?:tomorrow|kal|repu|repati)\b|రేపు|రేపటి|(?<![\u0900-\u097F])कल(?![\u0900-\u097F])", re.IGNORECASE)
_AFTER_TOMORROW = re.compile(r"day after tomorrow|\bellundi\b|\bparso\b|ఎల్లుండి|परसों", re.IGNORECASE)
_WORD_AMOUNTS = [  # (pattern, minutes) for amounts said in words
    (r"half\s+an?\s+hour|half\s+hour|aadh?[ae]\s+gh?ant[ae]|adh?[ae]\s+gh?ant[ae]|ara\s*gant[ae]|అరగంట|అర\s+గంట"
     r"|आधा\s+घंट|आधे\s+घंट|आधा\s+घण्ट|आधे\s+घण्ट", 30),
    (r"quarter\s+(?:of\s+an\s+)?hour|pav[uo]\s*gant[ae]|పావుగంట|పావు\s+గంట|पौन\s+घंट|पंद्रह\s+मिनट", 15),
    (r"an?\s+hour\s+and\s+a\s+half|one\s+and\s+a\s+half\s+hours?|dedh\s+gh?ant[ae]|gantann?ara|గంటన్నర"
     r"|डेढ़\s+घंट", 90),
    (r"dh?ai\s+gh?ant[ae]|ढाई\s+घंट", 150),
    (r"\b(?:an|one)\s+hour\b|\bek\s+gh?ant[ae]\b|\boka\s+gant[ae]\b|एक\s+घंट"
     r"|(?<!\d\s)(?<!\d)(?<!అర)(?<!పావు)(?<!అర\s)(?<!పావు\s)గంట(?!న్నర)", 60),
]
_HOURS_UNIT = re.compile(r"\s*(?:hours?|hrs?|gh?ante|gh?anta|gh?ant[ae]l[ua]|గంట|घंट|घण्ट)", re.IGNORECASE)


def minutes_said(text: str) -> set[float]:
    """Every "in N minutes" amount the command could mean (empty if it names none we can read)."""
    amounts = {n for pattern, n in _WORD_AMOUNTS if re.search(pattern, text, re.IGNORECASE)}
    for m in re.finditer(r"\d+\.\d+", text):
        if _HOURS_UNIT.match(text, m.end()):
            amounts.add(round(float(m.group(0)) * 60))
    for value, _, end in numbers(re.sub(r"\d+\.\d+", lambda m: "x" * len(m.group(0)), text)):
        amounts.add(value * 60 if _HOURS_UNIT.match(text, end) else value)
    return amounts


def minutes_problem(call: dict, text: str) -> str | None:
    """Why the "in N minutes" can't be trusted, or None if it matches what was said."""
    value = call["args"].get("in_minutes")
    if value is None:
        return None
    if isinstance(value, bool) or not isinstance(value, (int, float)) or value <= 0:
        return "the minutes aren't a number"
    said = minutes_said(text)
    if said and value not in said:
        return f"{value:g} minutes isn't the amount that was said"
    return None


def time_problem(call: dict, text: str) -> str | None:
    """Why the time in an alarm/reminder/event can't be trusted, or None if it looks right."""
    value = call["args"].get("time")
    if value is None:
        return None
    m = re.match(r"\s*(\d{1,2})(?::(\d{2}))?\s*$", value) if isinstance(value, str) else None
    if not m or int(m.group(1)) > 23:
        return "the time isn't a clock time"
    hour = int(m.group(1))
    said_hours = [n for n in values(text) if 0 <= n <= 24]
    if _TO_THE_HOUR.search(text):  # "quarter to seven" is 6:45
        said_hours = [n - 1 for n in said_hours if n] + said_hours
    if said_hours and not any(n % 12 == hour % 12 for n in said_hours):
        return f"{value} isn't the hour that was said"
    am, pm = bool(_AM.search(text)), bool(_PM.search(text))
    if am and not pm and hour >= 12 and hour != 12:
        return f"{value} is not in the morning"
    if pm and not am and 1 <= hour < 12:
        return f"{value} is not in the afternoon or night"
    return None


def without_free_text(call: dict, text: str) -> str:
    """The command minus the reminder/event wording ("remind me to switch off the geyser at 7")."""
    for key in ("text", "title", "label"):
        value = call["args"].get(key)
        if isinstance(value, str) and value.strip():
            text = re.sub(re.escape(value.strip()), " ", text, flags=re.IGNORECASE)
    return text


# ---- the language of the news -----------------------------------------------------------------------------

_LANGUAGE_TOOLS = {"get_news", "morning_briefing"}


def language_from_words(text: str) -> str | None:
    if re.search(r"\bhindi\b|हिंदी|हिन्दी|హిందీ", text, re.IGNORECASE):
        return "hi-IN"
    if re.search(r"\btelugu\b|[\u0C00-\u0C7F]|\b(?:varthalu|vartalu|vaarthalu)\b", text, re.IGNORECASE):
        return "te-IN"
    if re.search(r"[\u0900-\u097F]|\b(?:khabar\w*|khabr\w*|samachar|samaachar)\b", text, re.IGNORECASE):
        return "hi-IN"
    return None


# ---- all of them ------------------------------------------------------------------------------------------

def fix_call(call: dict, text: str) -> dict:
    """The brain's answer after every rule: the same, corrected, or {"tool": "none", "reason": ...}."""
    tool = call["tool"]
    if tool == "none":
        return call
    if saves_a_missing_number(tool, text):
        return none("no number was given to save")
    if problem := device_problem(tool, text) or said_problem(tool, text):
        return none(problem)
    call = level_fix(call, text)
    if call["tool"] == "none":
        return call
    if tool in TIME_TOOLS:
        rest = without_free_text(call, text)
        if _REMOVE.search(rest):
            return none("removing or stopping an alarm, reminder or event")
        if problem := time_problem(call, rest) or minutes_problem(call, rest):
            return none(problem)
    if tool in DAY_TOOLS and "day" not in call["args"] and "in_minutes" not in call["args"]:
        rest = without_free_text(call, text)
        if _AFTER_TOMORROW.search(rest):
            return none("the day after tomorrow was said")
        if _TOMORROW.search(rest):
            call = {**call, "args": {**call["args"], "day": "tomorrow"}}
    if tool in _LANGUAGE_TOOLS and not call["args"].get("language"):
        if lang := language_from_words(text):
            call = {**call, "args": {**call["args"], "language": lang}}
    return call


def why_not_the_brain(text: str) -> str | None:
    """Why these words are never the small brain's to answer, or None."""
    if looks_multi_step(text):
        return "more than one step"
    if messages_someone(text):
        return "a message or call to someone else"
    return None
