# ruff: noqa: E501  (tables of words and patterns: one entry a line reads better than wrapped ones)
"""The details of a simple command, read from its words by plain rules: names, levels, times, days, and the text of
a reminder, note or search. The small offline brain (offline_brain.py) only says WHICH command it is.

Every reader returns the arguments, or None when a needed one isn't clearly there: then nothing is done.
"""

from __future__ import annotations

import re
import unicodedata

from app.desktop.spoken_numbers import numbers, values, word_value

_I = re.IGNORECASE
_L = r"\w\u0900-\u097F\u0C00-\u0C7F"  # a letter in any of the three scripts (\w misses their vowel signs)


# ---- words around the command ------------------------------------------------------------------------------

_START = re.compile(
    r"^(?:(?:hey|hi|ok|okay|so|now|jarvis|please|pls|plz|kindly|bro|bhai|yaar|ra|arre|arey|sir|just|"
    r"(?:can|could|would|will) you|i want you to|i'd like you to|"
    r"జార్విస్|జార్వీస్|హే|ప్లీజ్|దయచేసి|బ్రో|రా|ఓకే|కాస్త|जार्विस|हे|प्लीज|कृपया|भाई|यार|ओके|अरे|जरा)(?=[\s,!.]|$)[\s,!.]*)+", _I)
_END = re.compile(
    r"(?:[\s,]+(?:please|pls|plz|now|right now|quickly|for me|yaar|ra|bro|bhai|jaldi se|jaldi|sir|jarvis|okay|ok|"
    r"ప్లీజ్|రా|బ్రో|జార్విస్|త్వరగా|ఇప్పుడే|सर|प्लीज|यार|भाई|जल्दी से|जल्दी|जार्विस|अभी))+[\s.!?।,]*$|[\s.!?।,]+$", _I)
_TYPOS = {"teh": "the", "serch": "search", "opne": "open", "crome": "chrome"}


def plain(text: str) -> str:
    """One way to write each letter: no zero-width joiners, no dots under Hindi letters (ज़ = ज)."""
    t = unicodedata.normalize("NFD", text).replace("\u093c", "")
    return unicodedata.normalize("NFC", t).replace("\u200c", "").replace("\u200d", "").replace("’", "'")


def tidy(text: str) -> str:
    """The command without "hey jarvis", "please", "yaar"... and the last full stop. Letters keep their case."""
    t = re.sub(r"[A-Za-z]+", lambda m: _TYPOS.get(m.group(0).lower(), m.group(0)), plain(text))
    t = " ".join(t.split())
    for _ in range(3):
        before = t
        t = _END.sub("", _START.sub("", t)).strip()
        if t == before:
            break
    return t


# ---- names -------------------------------------------------------------------------------------------------

APPS = {
    "Chrome": "chrome|google chrome|క్రోమ్|గూగుల్ క్రోమ్|क्रोम|गूगल क्रोम",
    "VS Code": "vs code|vscode|visual studio code|విఎస్ కోడ్|వీఎస్ కోడ్|వి ఎస్ కోడ్|वीएस कोड|वी एस कोड",
    "Notepad": "notepad|note pad|నోట్ప్యాడ్|నోట్ ప్యాడ్|नोटपैड|नोट पैड",
    "Spotify": "spotify|స్పాటిఫై|स्पॉटिफाई|स्पॉटिफाय|स्पॉटीफाई",
    "WhatsApp": "whatsapp|whats app|what's app|వాట్సాప్|వాట్సప్|व्हाट्सएप|व्हाट्सऐप|वॉट्सऐप|व्हाट्सअप|वाट्सएप",
    "File Explorer": "file explorer|explorer|my files|ఫైల్ ఎక్స్ప్లోరర్|फाइल एक्सप्लोरर",
    "Calculator": "calculator|calc|కాలిక్యులేటర్|క్యాలిక్యులేటర్|కాల్కులేటర్|कैलकुलेटर|कैल्कुलेटर",
    "Settings": "settings|windows settings|సెట్టింగ్స్|सेटिंग्स|सेटिंग",
    "Brave": "brave|brave browser|బ్రేవ్|ब्रेव",
    "Edge": "edge|microsoft edge|ఎడ్జ్|एज",
    "Word": "word|ms word|microsoft word|వర్డ్|वर्ड",
    "Excel": "excel|ms excel|microsoft excel|ఎక్సెల్|एक्सेल",
    "PowerPoint": "powerpoint|power point|ppt|పవర్ పాయింట్|పవర్పాయింట్|पावरपॉइंट|पावर पॉइंट",
    "Telegram": "telegram|టెలిగ్రామ్|टेलीग्राम",
    "Discord": "discord|డిస్కార్డ్|डिस्कॉर्ड",
    "Zoom": "zoom|జూమ్|जूम",
    "Teams": "teams|microsoft teams|టీమ్స్|टीम्स",
    "Camera": "camera|కెమెరా|कैमरा",
    "Paint": "paint|ms paint|పెయింట్|पेंट",
    "Task Manager": "task manager|టాస్క్ మేనేజర్|टास्क मैनेजर",
    "Command Prompt": "command prompt|cmd|కమాండ్ ప్రాంప్ట్|कमांड प्रॉम्प्ट",
    "PowerShell": "powershell|power shell|పవర్ షెల్|पावरशेल",
    "Photos": "photos|ఫోటోస్|ఫొటోస్|फोटोज|फोटो",
    "VLC": "vlc|vlc player|విఎల్సి|वीएलसी",
    "Firefox": "firefox|ఫైర్ఫాక్స్|ఫైర్ ఫాక్స్|फायरफॉक्स",
    "Outlook": "outlook|ఔట్లుక్|అవుట్లుక్|आउटलुक",
    "OneNote": "onenote|one note|వన్ నోట్|वननोट",
    "Steam": "steam|స్టీమ్|स्टीम",
}
SITES = {
    "YouTube": "youtube|you tube|yt|యూట్యూబ్|యూ ట్యూబ్|यूट्यूब|यू ट्यूब",
    "Gmail": "gmail|g mail|జీమెయిల్|जीमेल",
    "Instagram": "instagram|insta|ఇన్స్టాగ్రామ్|ఇన్స్టా|इंस्टाग्राम|इंस्टा",
    "github.com": "github|git hub|గిట్హబ్|गिटहब",
    "irctc.co.in": "irctc|ఐఆర్సీటీసీ|ఐఆర్సిటిసి|आईआरसीटीसी",
    "Google Drive": "google drive|drive|గూగుల్ డ్రైవ్|गूगल ड्राइव",
    "Amazon": "amazon|అమెజాన్|अमेजन|अमेजॉन",
    "Flipkart": "flipkart|ఫ్లిప్కార్ట్|फ्लिपकार्ट",
    "LinkedIn": "linkedin|linked in|లింక్డ్ఇన్|లింక్డిన్|लिंक्डइन",
    "Netflix": "netflix|నెట్ఫ్లిక్స్|नेटफ्लिक्स",
    "ChatGPT": "chatgpt|chat gpt|చాట్ జీపీటీ|చాట్జీపీటీ|चैटजीपीटी|चैट जीपीटी",
    "Twitter": "twitter|x dot com|x.com|ట్విట్టర్|ट्विटर",
    "Facebook": "facebook|fb|ఫేస్బుక్|फेसबुक",
    "Wikipedia": "wikipedia|wiki|వికీపీడియా|विकिपीडिया",
    "Hotstar": "hotstar|jio hotstar|హాట్స్టార్|हॉटस्टार",
    "Swiggy": "swiggy|స్విగ్గీ|స్విగ్గి|स्विगी",
    "Zomato": "zomato|జొమాటో|जोमैटो",
    "Google Maps": "google maps|maps|గూగుల్ మ్యాప్స్|गूगल मैप्स",
    "stackoverflow.com": "stack overflow|stackoverflow|స్టాక్ ఓవర్ఫ్లో",
    "leetcode.com": "leetcode|leet code|లీట్కోడ్",
    "Google": "google|గూగుల్|गूगल",
}
BROWSERS = {k: APPS[k] for k in ("Brave", "Chrome", "Edge", "Firefox")}
CITIES = {
    "Hyderabad": "hyderabad|హైదరాబాద్|हैदराबाद",
    "Vijayawada": "vijayawada|విజయవాడ|विजयवाडा",
    "Bangalore": "bangalore|bengaluru|బెంగళూరు|బెంగుళూరు|बैंगलोर|बेंगलुरु|बंगलौर",
    "Chennai": "chennai|చెన్నై|चेन्नई",
    "Delhi": "delhi|new delhi|ఢిల్లీ|దిల్లీ|दिल्ली",
    "Mumbai": "mumbai|ముంబై|ముంబయి|मुंबई",
    "Visakhapatnam": "visakhapatnam|vizag|విశాఖపట్నం|వైజాగ్|విశాఖ|विशाखापत्तनम|विजाग",
    "Guntur": "guntur|గుంటూరు|गुंटूर",
    "Pune": "pune|పుణె|పూణే|पुणे",
    "Tirupati": "tirupati|తిరుపతి|तिरुपति",
    "Warangal": "warangal|వరంగల్|वारंगल",
    "Kolkata": "kolkata|కోల్కతా|कोलकाता",
    "Rajahmundry": "rajahmundry|రాజమండ్రి",
    "Nellore": "nellore|నెల్లూరు",
    "Kurnool": "kurnool|కర్నూలు",
    "Kakinada": "kakinada|కాకినాడ",
    "Jaipur": "jaipur|जयपुर",
    "Lucknow": "lucknow|लखनऊ",
    "Ahmedabad": "ahmedabad|अहमदाबाद",
    "London": "london|లండన్|लंदन",
    "New York": "new york|న్యూయార్క్|न्यूयॉर्क",
}
TOPICS = {
    "cricket": "cricket|క్రికెట్|क्रिकेट",
    "AI": "ai|artificial intelligence|ఏఐ|एआई",
    "Hyderabad": CITIES["Hyderabad"],
    "technology": "technology|tech|టెక్నాలజీ|टेक्नोलॉजी|टेक",
    "politics": "politics|political|రాజకీయ|రాజకీయాలు|राजनीति|पॉलिटिक्स",
    "stock market": "stock market|share market|స్టాక్ మార్కెట్|शेयर बाजार|स्टॉक मार्केट",
    "movies": "movies|movie|cinema|సినిమా|సినిమాలు|फिल्म|सिनेमा|मूवी",
    "space": "space|అంతరిక్ష|अंतरिक्ष",
    "sports": "sports|sport|క్రీడా|స్పోర్ట్స్|खेल|स्पोर्ट्स",
    "business": "business|బిజినెస్|बिजनेस|व्यापार",
}
DAYS = {
    "today": "today|aaj|ivala|ivaala|eeroju|ee roju|ఈరోజు|ఈ రోజు|ఇవాళ|ఈవేళ|आज",
    "tomorrow": "tomorrow|kal|repu|రేపు|రేపటి|कल",
    "monday": "monday|somvar|సోమవారం|सोमवार",
    "tuesday": "tuesday|mangalvar|మంగళవారం|मंगलवार",
    "wednesday": "wednesday|budhvar|బుధవారం|बुधवार",
    "thursday": "thursday|guruvar|గురువారం|गुरुवार",
    "friday": "friday|shukravar|శుక్రవారం|शुक्रवार",
    "saturday": "saturday|shanivar|శనివారం|शनिवार",
    "sunday": "sunday|ravivar|ఆదివారం|रविवार|इतवार",
}
REPEATS = {
    "weekdays": "every weekday|on weekdays|weekdays",
    "weekly": "every week|weekly|ప్రతి వారం|हर हफ्ते",
    "daily": "every day|everyday|daily|roju|rojoo|roz|har roz|har din|ప్రతి రోజు|ప్రతిరోజు|ప్రతిరోజూ|రోజూ|हर रोज|रोज|हर दिन|रोजाना",
}
FOLDERS = {
    "downloads": "downloads|download|డౌన్లోడ్స్|డౌన్లోడ్|डाउनलोड्स|डाउनलोड",
    "documents": "documents|document|డాక్యుమెంట్స్|डॉक्यूमेंट्स|डॉक्युमेंट्स",
    "desktop": "desktop|డెస్క్టాప్|डेस्कटॉप",
    "pictures": "pictures|పిక్చర్స్|पिक्चर्स",
}


def _pattern(names: str) -> str:
    """Any of a|b|c as whole words; Telugu ones may carry their case ending ("హైదరాబాద్లో")."""
    out = []
    for n in sorted((plain(x) for x in names.split("|")), key=len, reverse=True):
        body = re.escape(n).replace(r"\ ", r"\s+")
        if "\u0c00" <= n[0] <= "\u0c7f":
            out.append(rf"(?<![{_L}]){body}(?:ని|ను|కి|కు|లో|లొ|పై|లోని|కే)?(?![{_L}])")
        else:
            out.append(rf"(?<![{_L}]){body}(?![{_L}])")
    return "|".join(out)


def _table(names: dict[str, str]) -> list[tuple[str, re.Pattern]]:
    return [(k, re.compile(_pattern(v), _I)) for k, v in names.items()]


_APPS, _SITES, _CITIES, _TOPICS = _table(APPS), _table(SITES), _table(CITIES), _table(TOPICS)
_DAYS, _REPEATS, _FOLDERS = _table(DAYS), _table(REPEATS), _table(FOLDERS)


def find(table, text: str) -> tuple[str, int, int] | None:
    """The longest name of the table in text: (its proper name, start, end)."""
    best = None
    for name, pattern in table:
        for m in pattern.finditer(text):
            if best is None or m.end() - m.start() > best[2] - best[1]:
                best = (name, m.start(), m.end())
    return best


def _cut(text: str, start: int, end: int) -> str:
    return " ".join((text[:start] + " " + text[end:]).split())


_IN_BROWSER = [(k, re.compile(
    rf"\b(?:in|on|using|with)\s+(?:the\s+|my\s+)?(?:{_pattern(v)})(?:\s+browser)?"
    rf"|(?:{_pattern(v)})\s+(?:browser\s+)?(?:lo|mein|me|pe|par|లో|में|पर|पे)(?![{_L}])"
    rf"|(?<![{_L}])(?:" + "|".join(re.escape(plain(n)) + "లో" for n in v.split("|") if "\u0c00" <= n[0] <= "\u0c7f") + rf")(?![{_L}])",
    _I)) for k, v in BROWSERS.items()]


def browser_said(text: str) -> tuple[str | None, str]:
    """("Chrome", the rest) for "... in chrome" / "chrome lo ..."; (None, text) otherwise."""
    for name, pattern in _IN_BROWSER:
        if m := pattern.search(text):
            return name, _cut(text, m.start(), m.end())
    return None, text


# ---- when --------------------------------------------------------------------------------------------------

_HOUR_WORDS = {w: word_value(w) for w in (
    "one two three four five six seven eight nine ten eleven twelve rendu moodu mudu naalugu nalugu aidu aaru edu yedu "
    "enimidi thommidi tommidi padi padakondu pannendu teen chaar char paanch panch chhah chhe chah saat aath aat das dus "
    "gyarah barah baarah రెండు మూడు నాలుగు ఐదు అయిదు ఆరు ఏడు ఎనిమిది తొమ్మిది పది పదకొండు పన్నెండు "
    "एक दो तीन चार पांच पाँच छह छः छे सात आठ नौ दस ग्यारह बारह").split()} | {
    "nau": 9, "ek": 1, "okati": 1, "do": 2, "ఒంటి": 1, "ఒకటి": 1, "సాఢే": 0}
_NUM = r"(?:\d{1,2}|" + "|".join(sorted(_HOUR_WORDS, key=len, reverse=True)) + ")"
_AMPM = r"(?:a\.?m\.?|p\.?m\.?)(?![\w])"
_TO = rf"(?:\s*(?:ko|ka|ke|ki|ku|को|का|की|के|కి|కు)(?![{_L}]))?"
_PARTS = [(k, re.compile(rf"(?<![{_L}])(?:{v})(?![{_L}]){_TO}", _I)) for k, v in {
    "am": r"early in the morning|in the morning|early morning|morning|subah|savere|udayam|udayanne|poddunne|poddunna|podduna|ఉదయం|ఉదయాన్నే|పొద్దున్నే|పొద్దున|తెల్లవారుజామున|सुबह|सवेरे",
    "pm": r"in the afternoon|afternoon|in the evening|this evening|evening|dopahar|shaam|sham|sayantram|sayantra|madhyahnam|సాయంత్రం|మధ్యాహ్నం|शाम|दोपहर",
    "night": r"at night|tonight|night|raat|ratri|raatri|రాత్రి|रात",
}.items()]
_AT = r"(?:\b(?:at|by|for|around)\s+)?"
_BAJE = rf"(?:\s*(?:o'?\s?clock|baje|bajey|gantalaku|gantalaki|gantala|gantaki|గంటలకు|గంటలకి|గంటల|గంటకి|గంటకు|बजे)(?![{_L}]))"
_B, _E = rf"(?<![{_L}:.])", rf"(?![{_L}:])"
_CLOCKS = [(re.compile(p, _I), kind) for p, kind in [  # the first that matches wins
    (rf"{_AT}{_B}half\s+past\s+(?P<h>{_NUM}){_E}", "half"),
    (rf"{_AT}{_B}quarter\s+past\s+(?P<h>{_NUM}){_E}", "quarter"),
    (rf"{_AT}{_B}quarter\s+to\s+(?P<h>{_NUM}){_E}", "to"),
    (rf"{_B}(?:saadhe|sadhe|sade|saade|साढे)\s+(?P<h>{_NUM}){_E}{_BAJE}?{_TO}", "half"),
    (rf"{_B}(?:sava|sawa|सवा)\s+(?P<h>{_NUM}){_E}{_BAJE}?{_TO}", "quarter"),
    (rf"{_B}(?:paune|पौने)\s+(?P<h>{_NUM}){_E}{_BAJE}?{_TO}", "to"),
    (rf"{_AT}{_B}(?P<h>\d{{1,2}})[:.](?P<m>[0-5]\d)(?!\d)(?:\s*(?P<ap>{_AMPM}))?{_BAJE}?{_TO}", "hm"),
    (rf"{_AT}{_B}(?P<h>\d{{1,2}})\s(?P<m>[0-5]\d)\s*(?P<ap>{_AMPM}){_TO}", "hm"),
    (rf"{_AT}{_B}(?P<h>{_NUM})\s+(?P<mw>thirty|fifteen|forty five|forty-five)(?:\s*(?P<ap>{_AMPM}))?{_TO}", "hm"),
    (rf"{_AT}{_B}(?P<h>{_NUM})\s*(?P<ap>{_AMPM}){_TO}", "h"),
    (rf"{_B}(?P<te>[\u0C00-\u0C7F]+?)ు?న్నర(?:కి|కు)?{_E}", "te half"),
    (rf"{_AT}{_B}(?P<h>\d{{1,2}})\s(?P<m>[0-5]\d){_E}(?!\s*(?:%|min|percent|నిమి|मिनट)){_BAJE}?{_TO}", "hm"),
    (rf"{_B}(?P<h>\d{{1,2}})(?:న్నర|నర|nnara|nara)(?:కి|కు|ki|ku)?(?:\s*గంటలకు)?{_E}", "half"),
    (rf"{_AT}{_B}(?P<h>{_NUM}){_BAJE}{_TO}", "h"),
    (rf"{_B}(?P<te>[\u0C00-\u0C7F]+)(?:ింటికి|ింటికల్లా){_E}", "te"),
    (rf"{_B}(?P<te>ఒంటిగంట)(?:కి|కు){_E}", "te"),
    (rf"\b(?:at|by|for)\s+(?P<h>{_NUM}){_E}(?!\s*(?:min|hour|hr|%|percent))", "bare"),
    (rf"{_B}(?P<h>\d{{1,2}}|[\u0C00-\u0C7F]+?|[a-z]+)\s*(?:ki|ko|kalla|కి|కు|కల్లా|को){_E}", "bare"),
    (rf"{_B}(?P<h>\d{{1,2}}){_E}(?!\s*(?:%|min|hour|hr|percent|నిమి|గంట|मिनट|घंट))", "bare"),
]]
_MIN = r"(?:minutes?|mins?|min|nimishalu|nimishaalu|nimishala|nimishallo|nimishaallo|నిమిషాలు|నిమిషాల్లో|నిమిషాలలో|నిమిషాల|నిమిషంలో|నిమిషం|మినిట్స్|मिनट|मिनिट)"
_HOUR = r"(?:hours?|hrs?|hr|ghante|ghanta|ghanton|gantallo|gantalu|gantala|gantalo|ganta|గంటల్లో|గంటలలో|గంటల|గంటలు|గంటలో|గంట|घंटे|घंटा|घंटों|घण्टे)"
_LATER = rf"(?:\s*(?:from now|later|ke baad|baad|mein|me|tarvata|tarvatha|taruvata|taruvatha|lo|తర్వాత|తరువాత|లో|के बाद|बाद|में)(?![{_L}]))"
_IN = r"(?:\b(?:in|after)\s+)"
_AMOUNTS = [(n, re.compile(rf"{_IN}?(?<![{_L}])(?:{p})(?![{_L}]){_LATER}?", _I)) for n, p in [  # amounts said in words
    (90, r"an?\s+hour\s+and\s+a\s+half|one\s+and\s+a\s+half\s+hours?|dedh\s+gh?ant[ae]|gantannara(?:lo)?|గంటన్నర(?:లో)?|डेढ\s+घंटे"),
    (150, r"dh?ai\s+gh?ante|ढाई\s+घंटे"),
    (30, r"half\s+an?\s+hour|half\s+hour|aadh?[ae]\s+gh?ant[ae]|ara\s*ganta(?:lo)?|అరగంట(?:లో)?|అర\s+గంట(?:లో)?|आधे\s+घंटे|आधा\s+घंटा|आधे\s+घण्टे"),
    (15, r"(?:a\s+)?quarter\s+(?:of\s+an\s+)?hour|pav[uo]\s*ganta(?:lo)?|పావుగంట(?:లో)?|పావు\s+గంట(?:లో)?"),
    (60, r"an\s+hour|one\s+hour|ek\s+gh?ant[ae]|oka\s+ganta(?:lo)?|ఒక\s+గంట(?:లో)?|గంటలో|గంట(?=\s+(?:తర్వాత|తరువాత))|एक\s+घंटे|एक\s+घंटा"),
]]
_COUNTED = re.compile(rf"(?:(?P<min>{_MIN})|(?P<hour>{_HOUR}))(?![{_L}]){_LATER}?", _I)
_FOR = re.compile(rf"\bfor\s+(?:(?P<n>\d{{1,3}})\s*(?:(?P<min>{_MIN})|(?P<hour>{_HOUR}))|(?P<half>half an hour)|(?P<one>an hour))(?![{_L}])", _I)


def _hour(word: str) -> int | None:
    w = word.lower()
    if w in _HOUR_WORDS:
        return _HOUR_WORDS[w]
    got = numbers(word)
    return got[0][0] if len(got) == 1 else None


def in_minutes(text: str) -> tuple[float, str] | None:
    """(minutes, the rest) for "in 20 minutes", "aadhe ghante baad", "పావుగంటలో"..."""
    for n, pattern in _AMOUNTS:
        if m := pattern.search(text):
            return n, _cut(text, m.start(), m.end())
    for m in _COUNTED.finditer(text):
        head = text[:m.start()]
        if d := re.search(r"(\d+\.\d+)\s*$", head):
            value, start = float(d.group(1)), d.start()
        else:
            said = [x for x in numbers(head) if head[x[2]:].strip() == ""]
            if not said:
                continue
            value, start = said[-1][0], said[-1][1]
        if lead := re.search(_IN + "$", text[:start], _I):
            start = lead.start()
        minutes = value * 60 if m["hour"] else value
        return (int(minutes) if minutes == int(minutes) else minutes), _cut(text, start, m.end())
    return None


def clock(text: str) -> tuple[str, str, bool] | None:
    """("HH:MM", the rest, sure) for a time of day; sure = am/pm or a part of the day was said, or 24-hour."""
    part, rest = None, text
    for name, pattern in _PARTS:
        hits = list(pattern.finditer(rest))
        if len(hits) == 1:
            if part is not None:
                return None  # morning and evening: not clear
            part, rest = name, _cut(rest, hits[0].start(), hits[0].end())
    for pattern, kind in _CLOCKS:
        read = (lambda m: _TE_HOURS.get(m["te"])) if kind.startswith("te") else (lambda m: _hour(m["h"]))
        m = next((m for m in pattern.finditer(rest) if read(m) is not None), None)
        if not m:
            continue
        g, h = m.groupdict(), read(m)
        if h is None or h > 23 or (kind.startswith(("bare", "te")) and not 1 <= h <= 12):
            continue
        minute = int(g.get("m") or 0) or sum(v for v, _, _ in numbers(g.get("mw") or ""))
        if kind.endswith(("half", "quarter")):
            minute = 15 if kind == "quarter" else 30
        elif kind == "to":
            h, minute = (h - 1) or 12, 45
        ap = (g.get("ap") or "").lower().replace(".", "")
        sure = bool(ap or part or h > 12)
        if ap == "pm" or (not ap and part == "pm"):
            h = h + 12 if h < 12 else h
        elif ap == "am" or (not ap and part == "am"):
            h = 0 if h == 12 else h
        elif part == "night":  # 2 at night is 02:00, 10 at night is 22:00
            h = 0 if h == 12 else h + 12 if 5 <= h < 12 else h
        return f"{h:02d}:{minute:02d}", _cut(rest, m.start(), m.end()), sure
    return None


_TE_HOURS = {"ఒంటిగంట": 1, "రెండ": 2, "మూడ": 3, "నాలుగ": 4, "ఐద": 5, "అయిద": 5, "ఆర": 6, "ఏడ": 7, "ఎనిమిద": 8, "తొమ్మిద": 9,
             "పద": 10, "పదకొండ": 11, "పన్నెండ": 12}


def take(table, text: str, before: str = r"(?:\b(?:on|for|this|coming)\s+)",
         after: str = r"(?:\s*(?:ka|ki|ko|ke|को|का|की|के|నాడు))") -> tuple[str | None, str]:
    """(name, the text without it and its "on ...")."""
    got = find(table, text)
    if got is None:
        return None, text
    name, start, end = got
    if before and (m := re.search(before + r"$", text[:start], _I)):
        start = m.start()
    if after and (m := re.match(after + rf"(?![{_L}])", text[end:], _I)):
        end += m.end()
    return name, _cut(text, start, end)


def when(text: str) -> tuple[dict, str, bool]:
    """({"time", "day", "in_minutes", "repeat"} as said, the rest of the words, whether am/pm was clear)."""
    out: dict = {}
    repeat, text = take(_REPEATS, text, before="", after="")
    day, text = take(_DAYS, text)
    sure = True
    if got := in_minutes(text):
        out["in_minutes"], text = got
    elif c := clock(text):
        out["time"], text, sure = c
    if day:
        out["day"] = day
    if repeat:
        out["repeat"] = repeat
    return out, text, sure


# ---- each command's own words, taken away to leave the free text ---------------------------------------------

_V_TE = r"(?:చేయి|చేయండి|చెయ్యి|చెయ్యండి|చెయ్|చేయ్|చేసేయ్|చేయవా|చెయ్యవా|చేస్తావా|పెట్టు|పెట్టండి|పెట్టుకో|చేసుకో)"
_V_TEN = r"(?:cheyyi|cheyi|chey|cheyyandi|cheyandi|cheseyi|chesuko|pettu|pettandi|pettuko)"
_V_HI = r"(?:करो|कर दो|करना|कर लो|कीजिए|कर दीजिए|कर देना|दे दो|दीजिए)"
_V_HIN = r"(?:karo|kar do|kardo|kar dena|karna|kar lo|kijiye|de do|dena)"
_DO = rf"(?:{_V_TE}|{_V_HI}|\b{_V_TEN}\b|\b{_V_HIN}\b)"


def _strip(text: str, *patterns: str) -> str:
    for p in patterns:
        text = " ".join(re.sub(p, " ", text, count=1, flags=_I).split())
    return text.strip(" ,:;-.\"'")


def _first(text: str, *patterns: str) -> str | None:
    """Group 1 of the first pattern matching the whole text."""
    for p in patterns:
        if (m := re.fullmatch(p, text, _I | re.S)) and (got := (m.group(1) or "").strip(" ,:;-\"'")):
            return got
    return None


def _clean_end(text: str) -> str:
    return re.sub(r"(?:^|\s+)(?:ani|that|ki|to|ko|ka|at|on|అని|को|की|का|कि|के लिए)$", "", text.strip(" ,:;-."), flags=_I).strip(" ,:;-.")


def _app(text: str, verbs: str) -> dict | None:
    if got := find(_APPS, text):
        return {"name": got[0]}
    name = re.sub(verbs, " ", text, flags=_I)
    name = _strip(re.sub(rf"(?<![{_L}])(?:the|my|up|app|application|window|ko|ni|ని|ను|को|ऐप|యాప్)(?![{_L}])", " ", name, flags=_I))
    name = re.sub(r"(?<=[\u0C00-\u0C7F])(?:ని|ను|కి)$", "", name)
    return {"name": name} if name and len(name.split()) <= 3 and not values(name) and len(name) > 1 else None


_W = rf"(?<![{_L}])(?:%s)(?![{_L}])"  # whole words
_OPEN_WORDS = _W % rf"open up|open|launch|start|fire up|run|load|get|running|kholo|khol do|kholdo|khol|teruvu|teravu|teravandi|chalu|on|ఓపెన్|తెరువు|తెరవండి|తెరవు|खोलो|खोल दो|खोलिए|खोल|ओपन|चालू|{_V_TE}|{_V_TEN}|{_V_HI}|{_V_HIN}"
_CLOSE_WORDS = _W % rf"close|quit|shut down|shut|exit|kill|stop|band|moseyi|moosey|moseyyi|musey|moosesey|క్లోజ్|మూసెయ్యి|మూసేయి|మూసేయ్|మూసివేయి|మూసెయ్|बंद|क्लोज|{_V_TE}|{_V_TEN}|{_V_HI}|{_V_HIN}"
_SWITCH_WORDS = _W % rf"switch over to|switch to|switch|go back to|go to|take me back to|take me to|bring|to the front|show me the|show me|show|window|vellu|velli|pe|jao|par|maaru|chupinchu|ki|కి|మారు|మార్చు|వెళ్ళు|వెళ్లు|చూపించు|విండో|पर|पे|जाओ|दिखाओ|विंडो|स्विच|{_V_TE}|{_V_TEN}|{_V_HI}|{_V_HIN}"


def _open(text: str) -> dict | None:
    """open_app / open_website share one reading: {"tool", "args"}."""
    from app.desktop.window_words import window_command

    if (known := window_command(text)) and known[0] == "folder":
        return None  # "open downloads": a folder, never an app called Downloads
    browser, rest = browser_said(text)
    named = {"browser": browser} if browser else {}
    if m := re.search(r"(?<![\w.])([\w-]+(?:\.[\w-]+)*\.(?:com|in|org|net|io|co|gov|edu|ai|dev))\b", rest, _I):
        site = find(_SITES, m.group(1))
        return {"tool": "open_website", "args": {"site": site[0] if site else m.group(1).lower(), **named}}
    site, app = find(_SITES, rest), find(_APPS, rest)
    if site and (app is None or site[2] - site[1] > app[2] - app[1]):
        return {"tool": "open_website", "args": {"site": site[0], **named}}
    if app and re.search(r"\byou\s?tube\b", rest, _I) and site:
        return {"tool": "open_website", "args": {"site": site[0], **named}}
    page = r"website|web site|site|వెబ్సైట్|वेबसाइट|साइट"
    if app is None and (browser or re.search(_W % page, rest, _I)):
        name = _strip(re.sub(_W % rf"{page}|the|my|go to|take me to|visit", " ", re.sub(_OPEN_WORDS, " ", rest, flags=_I), flags=_I))
        return {"tool": "open_website", "args": {"site": name, **named}} if name and len(name.split()) <= 3 else None
    args = _app(text, _OPEN_WORDS)
    return {"tool": "open_app", "args": args} if args else None


def _search(text: str) -> dict | None:
    browser, rest = browser_said(text)
    web = r"(?:the\s+)?(?:google|internet|web|net|online|chrome)"
    q = _first(
        rest,
        rf"(?:search|look)\s+(?:(?:on|in)\s+)?{web}\s+(?:for|about)\s+(.+)",
        rf"(?:search for|search about|google search|google for|search|google|look up|find out about)\s+(.+?)(?:\s+(?:on|in)\s+{web}|\s+online)?",
        rf"(?:find|look for)\s+(.+?)\s+(?:(?:on|in)\s+{web}|online)",
        rf"(?:(?:google|internet|net|web)\s*(?:lo|mein|me|pe|par)\s+)?(.+?)\s+(?:gurinchi\s+|ke baare mein\s+|ke bare me\s+|kosam\s+)?(?:search|google|dhundo|dhoondo|vetuku|vethuku|vetakandi)(?:\s+{_DO})?",
        rf"(?:(?:గూగుల్|ఇంటర్నెట్|నెట్|వెబ్)\s?లో\s+)?(.+?)\s+(?:గురించి\s+|కోసం\s+)?(?:(?:సెర్చ్|గూగుల్)\s+{_V_TE}|వెతుకు|వెతకండి|వెతికి పెట్టు)",
        rf"(?:(?:गूगल|इंटरनेट|नेट)\s*(?:पर|पे|में)\s+)?(.+?)\s+(?:के बारे में\s+)?(?:(?:सर्च|गूगल|खोज)\s*{_V_HI}|सर्च|खोजो|ढूंढो|ढूंढ दो|ढूँढो)")
    if not q:
        return None
    q = re.sub(r"^(?:for|about)\s+", "", q, flags=_I)
    return {"query": q, **({"browser": browser} if browser else {})}


_NO_SONG = re.compile(r"(?:(?:the|a|some|this|that|my|any|first|second|last|next|previous|koi|edaina|కొన్ని|ఏదైనా|कोई|कुछ)\s*)*"
                      r"(?:music|song|songs|video|videos|it|something|again|paata|paatalu|gaana|gaane|పాట|పాటలు|వీడియో|गाना|गाने|वीडियो)?", _I)


def _play(text: str) -> dict | None:
    browser, rest = browser_said(text)
    rest = _strip(rest, rf"\b(?:on|from|in)\s+(?:you\s?tube|yt)\b|\b(?:you\s?tube|yt)\s+(?:lo|pe|par|mein|me)\b|యూట్యూబ్\s?లో|यूट्यूब\s+(?:पर|पे|में)(?![{_L}])")
    q = _first(
        rest,
        r"(?:i want to|i wanna|let me|let's)\s+(?:listen to|hear|watch)\s+(.+)",
        r"(?:start playing|play me|play|put on|put|watch|listen to)\s+(.+)",
        rf"(.+?)\s+(?:play\s+{_DO}|bajao|baja do|chalao|chala do|laga do|lagao|sunao|suna do|sunna hai|vinipinchu|vinipinchandi|pettu|pettandi|veyyi|veyi)",
        rf"(.+?)\s+(?:ప్లే\s+{_V_TE}|పెట్టు|పెట్టండి|వినిపించు|వినిపించండి|వేయి|వెయ్యి|చూపించు)",
        rf"(.+?)\s+(?:प्ले\s+{_V_HI}|बजाओ|बजा दो|चलाओ|चला दो|लगाओ|लगा दो|सुनाओ|सुना दो)")
    if not q or _NO_SONG.fullmatch(q):
        return None
    return {"query": q, **({"browser": browser} if browser else {})}


_LITTLE = re.compile(_W % r"a little|a bit|little|bit|slightly|thoda|thodi|koncham|konchem|kasta|కొంచెం|కొద్దిగా|కాస్త|थोडा|थोडी|जरा", _I)
_MUCH = re.compile(_W % r"much|a lot|way|chala|bahut|bohot|baaga|చాలా|బాగా|बहुत", _I)
_UP = re.compile(_W % r"up|increase|raise|louder|higher|brighter|more|badhao|badha|badhana|badhaiye|penchu|penchandi|pencheyi|ekkuva|zyada|jyada|tez|tej"
                 + r"|పెంచ|ఎక్కువ|बढा|तेज|ज्यादा|ऊपर", _I)
_DOWN = re.compile(_W % r"down|decrease|reduce|lower|quieter|softer|dim|dimmer|darker|less|kam|ghatao|ghata|th?agginchu|th?agginchandi|th?aggincheyi|th?aggiy+i|th?aggiyandi|takkuva|dheere|dheema"
                   + r"|తగ్గి|తక్కువ|कम|घटा|धीमा|धीमी|धीरे|नीचे", _I)
_TOO = re.compile(r"\b(?:too|very|so)\s+(?:loud|bright)\b|(?:చాలా\s+)?గట్టిగా ఉంది|\bbahut (?:tez|tej|loud)(?: hai)?\b|बहुत तेज(?: है)?", _I)


def _step(text: str) -> dict | None:
    said = _TOO.sub(" ", text)
    up, down = bool(_UP.search(said)), bool(_DOWN.search(said))
    if up == down:
        return None
    amounts = [v for v in values(said) if 1 <= v <= 100]
    if len(amounts) > 1:
        return None
    by = amounts[0] if amounts else 10 if _LITTLE.search(said) else 40 if _MUCH.search(said) else 20
    return {"by": by if up else -by}


def _level(text: str) -> dict | None:
    from app.desktop.command_checks import levels_said

    said = levels_said(text)
    return {"level": said.pop()} if len(said) == 1 else None


_ON = re.compile(_W % r"on|enable|start|activate|chalu|chaalu|ఆన్|ऑन|आन|चालू|शुरू", _I)
_UNMUTE = re.compile(r"\bun-?\s?mute|అన్‌?\s?మ్యూట్|अन\s?म्यूट|\b(?:sound|volume|audio|speakers?) (?:back )?on\b|\bback on\b"
                     r"|\bturn on (?:the )?(?:sound|volume|audio|speakers?)\b|సౌండ్ ఆన్|आवाज़? (?:चालू|ऑन)", re.I)
_OFF = re.compile(_W % r"off|disable|stop|deactivate|band|bandh|aapu|aapey|ఆఫ్|ఆపు|ఆపేయ్|ఆపేయి|ऑफ|आफ|बंद", _I)


def _switch_on(text: str) -> dict | None:
    on, off = bool(_ON.search(text)), bool(_OFF.search(text))
    return {"on": on} if on != off else None


_REMIND = re.compile("|".join([
    r"\b(?:set|create|add|make|put)\s+(?:a\s+|an\s+|me\s+a\s+)?reminder\b", r"\bdon'?t\s+let\s+me\s+forget\b", r"\bremind\s+me\b",
    r"\b(?:mujhe|mereko|mujhko|naaku|naku)\b", r"\byaad\s+(?:dilana|dila\s+dena|dila\s+do|dilao|dilaana|dilaiye|kara\s+dena|kara\s+do|karana)\b",
    rf"\b(?:gurthu|gurtu)\s+{_V_TEN}\b", rf"\breminder\s+(?:set\s+)?(?:laga do|lagao|{_V_TEN}|{_V_HIN})\b", r"^reminder\s*:?",
    rf"(?:గుర్తుకు|గుర్తు)\s+(?:{_V_TE}|తెప్పించు)", rf"(?:రిమైండర్|రిమైండ్)\s+(?:సెట్\s+)?{_V_TE}", rf"(?<![{_L}])నాకు(?![{_L}])",
    rf"(?<![{_L}])(?:मुझे|मुझको|हमें)(?![{_L}])", r"याद\s+(?:दिलाना|दिला देना|दिला दो|दिलाओ|दिला दीजिए|दिलाइए|करा देना|करा दो)",
    rf"रिमाइंडर\s+(?:सेट\s+)?(?:लगा दो|लगाओ|{_V_HI})"]), _I)


def _reminder(text: str) -> dict | None:
    got, rest, sure = when(text)
    if not ({"time", "in_minutes"} & set(got)) or ("time" in got and not sure):
        return None  # no time, or "at 5": morning or evening? Gemini asks
    rest = " ".join(_REMIND.sub(" ", rest).split())
    for _ in range(2):
        rest = re.sub(r"^(?:to|about|that|ki|for|at|in|on|कि|అని)(?:\s+|$)|^[,:\s]+", "", rest, flags=_I)
        rest = _clean_end(rest)
    return {"text": rest, **got} if rest else None


def _alarm(text: str) -> dict | None:
    got, _, _ = when(text)
    return got if {"time", "in_minutes"} & set(got) else None


def _event(text: str) -> dict | None:
    minutes = None
    if m := _FOR.search(text):
        minutes = 30 if m["half"] else 60 if m["one"] else int(m["n"]) * (60 if m["hour"] else 1)
        text = _cut(text, m.start(), m.end())
    got, rest, sure = when(text)
    calendar = rf"\b(?:to|on|in)\s+(?:my\s+|the\s+)?calendar\b|(?:\b(?:ki|ko)\s+)?\bcalendar\s+(?:lo|mein|me|pe)\s+(?:add\s+)?(?:daalo|daal do|veyyi|{_V_TEN}|{_V_HIN})" \
               rf"|క్యాలెండర్\s?లో\s+(?:యాడ్\s+)?(?:{_V_TE}|వేయి)|कैलेंडर\s+(?:में|पर)\s+(?:डालो|डाल दो|जोडो|जोड दो|ऐड\s*{_V_HI}|लिखो)"
    title = _strip(rest, calendar, r"^(?:create|add|make|schedule|put|set up|set|book)\s+(?:an?\s+)?(?:new\s+)?(?:(?:calendar\s+)?(?:event|entry)\b\s*(?:for|called|named)?)?")
    title = _clean_end(title)
    if not title or "time" not in got or "day" not in got or not sure:
        return None
    return {"title": title, "time": got["time"], "day": got["day"], **({"duration_minutes": minutes} if minutes else {})}


_SENDERS = r"amazon|flipkart|linkedin|hdfc|icici|sbi|google|github|netflix|paytm|swiggy|zomato|irctc|boss|axis|naukri|indeed|uber|ola"


def _emails(text: str) -> dict | None:
    if (m := re.search(r"\b(?:last|latest|recent|first)\s+(\w+)\s+(?:e?mails?|messages)\b", text, _I)) and (n := values(m.group(1))):
        return {"limit": n.pop(), "unread_only": False}
    if m := re.search(r"\b(?:e?mails?|anything)\s+from\s+(.+)$|\bfrom\s+(.+?)\s+e?mails?\b|^(.+?)\s+(?:se|nunchi)\s+(?:koi\s+)?mails?\b", text, _I):
        who = re.sub(r"^(?:my|the)\s+|\s+bank$", "", next(g for g in m.groups() if g).strip(), flags=_I).lower()
        return {"query": f"from:{who}"} if re.fullmatch(_SENDERS, who) else {"query": who}
    if re.search(r"\bunread\b|చదవని|अनरीड|बिना पढे", text, _I):
        return {"unread_only": True}
    return {}


def _file(text: str) -> dict | None:
    folder = None
    if got := find(_FOLDERS, text):
        folder, start, end = got
        if m := re.search(r"\b(?:in|from|inside)\s+(?:my\s+|the\s+)?$", text[:start], _I):
            start = m.start()
        elif m := re.search(r"\b(?:search|check)\s+(?:my\s+)?$", text[:start], _I):
            start, end = m.start(), end + len(re.match(r"(?:\s+folder)?(?:\s+for)?", text[end:], _I).group(0))
        if m := re.match(rf"\s*(?:folder\s*)?(?:lo|mein|me|లో|में)(?![{_L}])", text[end:], _I):
            end += m.end()
        text = _cut(text, start, end)
    q = _strip(text, r"^(?:find|search for|search|look for|locate|where is|where's|where did i (?:save|put|keep))\s+",
               rf"(?:\b(?:dhundo|dhoondo|dhundh do|vetuku|vethuku|ekkada undi|ekkada|kahan hai|kaha hai|search\s+{_V_HIN})\b|వెతుకు|వెతకండి|ఎక్కడ ఉంది|ఎక్కడుంది|ఎక్కడ|ढूंढो|ढूँढो|ढूंढ दो|खोजो|कहाँ है|कहां है)$",
               r"^(?:the|my|a|naa|mera|meri|నా|मेरा|मेरी)\s+", r"\s+(?:file|ఫైల్|फाइल)(?:ని|ను|\s+को|\s+ko|\s+ni)?$", r"^(?:file|ఫైల్)\s+")
    return {"query": q, **({"folder": folder} if folder else {})} if q else None


def _note_about(text: str) -> dict | None:
    if re.search(r"\b(?:latest|recent|all|last)\b|అన్ని|सारे|सभी", text, _I) or re.fullmatch(r"(?:(?:show|read|open|find|see|list)\s+)?(?:me\s+)?(?:my\s+)?notes", text, _I):
        return {"query": ""}
    q = _first(text, r".*\bnotes?\s+(?:about|on|for|regarding)\s+(.+)", r".*\b(?:did i note|did i write|i noted|i wrote)(?:\s+down)?\s+about\s+(.+)",
               r"(?:show|read|open|find|see|get)\s+(?:me\s+)?(?:my\s+|the\s+)?(.+?)\s+notes?", r"what did i note (?:down )?about\s+(.+)",
               rf"(?:naa\s+|mera\s+|meri\s+)?(.+?)\s+(?:wala\s+|wali\s+)?notes?\s+(?:dikhao|kholo|chupinchu|chadhuvu|padho|{_DO})",
               rf"(?:నా\s+)?(.+?)\s+నోట్స్?(?:ని)?\s+(?:చూపించు|చదువు|ఓపెన్\s+{_V_TE}|తెరువు)",
               r"(?:मेरा\s+|मेरे\s+)?(.+?)\s+(?:वाला\s+|वाले\s+)?नोट्?स?\s+(?:दिखाओ|खोलो|पढो|दिखा दो)")
    return {"query": q} if q else None


def _todo(text: str) -> str | None:
    put = rf"(?:daalo|daal do|likho|veyyi|jodo|(?:add\s+)?{_DO}|యాడ్\s+{_V_TE}|डालो|डाल दो|जोडो|जोड दो|ऐड\s*{_V_HI}|लिखो|लिख दो)"
    return _first(text, r"remind me to (.+?) later,? (?:and )?add it to my .*",
                  r"(?:add|put)\s+(.+?)\s+(?:to|on|in)\s+(?:my\s+|the\s+)?(?:to\s?-?\s?dos?(?:\s+list)?|todos?|task\s*list|tasks|list)",
                  r"(?:to\s?-?do|new task|task)\s*:\s*(.+)", r"(?:add|create|make)\s+(?:a\s+)?(?:new\s+)?(?:task|to\s?-?do)(?:\s+(?:to|for|called))?\s*:?\s+(.+)",
                  rf"(.+?)\s+(?:ko\s+|ni\s+|ani\s+|అని\s+|को\s+)?(?:(?:naa|meri|mera|నా|मेरी)\s+)?(?:(?:to\s?-?do|task|టు\s?డు|టాస్క్|टू\s?डू|टास्क)\s*(?:list|లిస్ట్|लिस्ट)?|list|లిస్ట్|लिस्ट)\s?(?:mein|me|lo|pe|లో|में)\s+{put}")


def _done(text: str) -> dict | None:
    got = _first(text, r"(?:mark|set)\s+(.+?)\s+(?:as\s+)?(?:done|complete|completed|finished)", r"(?:tick|check)\s+(?:off\s+)?(.+?)(?:\s+off)?",
                 r"(?:cross|strike)\s+(?:off\s+)?(.+?)(?:\s+off)?(?:\s+(?:my|the)\s+list)?", r"(?:i\s+)?(?:have\s+|'ve\s+)?(?:finished|completed|done with|did)\s+(.+)", r"complete\s+(.+)",
                 rf"(.+?)\s+(?:ko\s+)?(?:done|complete)\s+(?:mark\s+)?(?:{_DO}|ayindi|ayyindi|ho gaya|hogaya|aipoyindi)", r"(.+?)\s+(?:ho gaya|ho gayi|hogaya|ayipoyindi|aipoyindi)(?:,?\s*tick it off)?",
                 r"(.+?)\s+(?:is\s+)?(?:done|completed|finished)", r"(.+?)\s+(?:పూర్తి\s+|కంప్లీట్\s+)?(?:అయిపోయింది|పూర్తయింది|అయింది)", r"(.+?)\s+(?:(?:पूरा|पूरी)\s+)?(?:हो गया|हो गई|कर लिया|कर ली)")
    return {"item": re.sub(r"^(?:the|my|task)\s+|\s+(?:task|పని)$", "", got, flags=_I)} if got else None


_NOTE = (r"(?:take|make|save|add|write|create)\s+(?:down\s+)?(?:a\s+)?(?:quick\s+)?note(?:\s+(?:that|saying|of))?\s*:?\s*(.+)", r"note(?:\s+(?:down|that|karo|cheyyi|chesuko|kar lo))*\s*:?\s+(.+)", r"note\s*:\s*(.+)",
         r"(?:likh lo|likh lena|raasuko|rasuko|write down|jot down)(?:\s+(?:ki|that))?\s*:?\s*(.+)", rf"(.+?)\s+(?:ani\s+)?(?:note\s+{_DO}|raasuko|rasuko|likh lo)",
         rf"(.+?)\s+(?:అని\s+)?(?:నోట్\s+{_V_TE}|రాసుకో|రాసి పెట్టు)", r"नोट\s+(?:करो|कर लो)\s*:?\s*(?:कि\s+)?(.+)", r"(.+?)\s+(?:नोट\s+(?:करो|कर लो)|लिख लो)")
_TYPE = (r"(?:type out|type this|write this|type in|type|write|likho|टाइप करो|लिखो)\s*:?\s*(.+)", rf"(.+?)\s+(?:ani\s+)?(?:type\s+{_DO}|likho|likh do|raayi|rayi)",
         rf"(.+?)\s+(?:అని\s+)?(?:టైప్\s+{_V_TE}|రాయి|రాయండి)", rf"(.+?)\s+(?:टाइप\s+{_V_HI}|लिखो|लिख दो)")
_PHONE = (r"send\s+to\s+my\s+(?:phone|mobile)\s*:?\s*(.+)", r"(?:send|forward)\s+(.+?)\s+to\s+my\s+(?:phone|mobile)", r"(?:text|message|send)\s+(?:myself|me)\s*:?\s+(.+)",
          r"(.+?)\s+(?:mere|naa|na)\s+(?:phone|mobile)\s+(?:pe|par|ko|ki|lo)\s+(?:bhejo|bhej do|pampu|pampinchu|pampandi)",
          r"(.+?)\s+(?:అని\s+)?నా\s+(?:ఫోన్|మొబైల్)\s?(?:కి|కు|లో)\s+(?:పంపు|పంపించు|పంపండి)", r"(.+?)\s+मेरे\s+(?:फोन|मोबाइल)\s+(?:पर|पे|में)\s+(?:भेजो|भेज दो)")
_REMEMBER = (r"(?:remember|don'?t forget|keep in mind)(?:\s+that)?\s+(.+)", r"(?:yaad rakhna|yaad rakho|yaad rakh|gurthu pettuko|gurtu pettuko|gurthunchuko)(?:\s+(?:ki|ani))?\s*:?\s+(.+)",
             r"(.+?)\s+(?:ani\s+|ye\s+|yeh\s+)?(?:yaad rakhna|yaad rakho|gurthu pettuko|gurtu pettuko|gurthunchuko)", r"(.+?)\s+(?:అని\s+)?(?:గుర్తు పెట్టుకో|గుర్తుపెట్టుకో|గుర్తుంచుకో|గుర్తు ఉంచుకో)",
             r"(?:याद रखना|याद रखो)\s+(?:कि\s+)?(.+)", r"(.+?)\s+(?:याद रखना|याद रखो)")


def _recall(text: str) -> dict | None:
    if re.fullmatch(r"what do you (?:remember|know) about me", text, _I):
        return {"query": ""}
    got = _first(text, r"(?:what do you|do you)\s+(?:remember|know)\s+about\s+(.+)", r"what did i (?:tell you|say)\s+about\s+(.+)", r"(?:what is|what's|whats|when is|when's|where is|where's)\s+(my .+)",
                 r"(naa .+?|mera .+?|meri .+?)\s+(?:enti|emiti|kya hai|eppudu|kab hai)", r"(నా .+?)\s+(?:ఏంటి|ఏమిటి|ఎప్పుడు)", r"((?:मेरा|मेरी) .+?)\s+(?:क्या है|कब है)")
    return {"query": got} if got else None


def _contact(text: str) -> dict | None:
    got = _first(text, r"(?:what's|what is|whats|give me|tell me|show me|show|find|get|do you have)\s+(.+?)(?:'s|s')?\s+(?:phone\s+|mobile\s+|contact\s+)?(?:number|contact)",
                 r"(.+?)\s+(?:ka\s+|ki\s+|yokka\s+)?(?:phone\s+|mobile\s+)?(?:number|nambar|contact)(?:\s+(?:kya hai|batao|bata do|do|cheppu|entha|enti|ivvu|chupinchu|dikhao))?",
                 r"(.+?)\s+(?:ఫోన్\s+|మొబైల్\s+)?(?:నంబర్|నెంబర్)\s*(?:ఎంత|ఏంటి|చెప్పు|ఇవ్వు|చూపించు)?", r"(.+?)\s+(?:का|की)\s+(?:फोन\s+|मोबाइल\s+)?(?:नंबर|नम्बर)\s*(?:क्या है|बताओ|दो|बता दो|दिखाओ)?")
    return {"name": got} if got and len(got.split()) <= 3 and not re.fullmatch(r"(?:my|the|your|a|what|whose|naa|mera)", got, _I) else None


def _weather(text: str) -> dict | None:
    city, day = find(_CITIES, text), find(_DAYS, text)
    if city is None and re.search(r"\b(?:in|at|for)\s+(?!the\b|my\b|today\b|tomorrow\b|this\b|on\b|[a-z]+day\b)[A-Za-z]{3,}", text, _I):
        return None  # a place this list doesn't have: better asked of Gemini than answered for home
    return {**({"city": city[0]} if city else {}), **({"day": day[0]} if day and day[0] != "today" else {})}


def _news(text: str) -> dict:
    if got := find(_TOPICS, text):
        return {"topic": got[0]}
    if m := re.search(r"\bnews\s+(?:about|on|regarding)\s+(.+?)(?:\s+in\s+(?:telugu|hindi|english))?$", text, _I):
        return {"topic": m.group(1)}
    return {}


def _only(table, key: str, text: str) -> dict:
    got = find(table, text)
    return {key: got[0]} if got else {}


def _text(key: str, text: str, patterns) -> dict | None:
    got = _first(text, *patterns)
    return {key: got} if got else None


_NOTHING = frozenset({
    "radio_status", "lock_screen", "sleep_computer", "shutdown_computer", "restart_computer",
    "cancel_shutdown", "take_screenshot", "read_screen", "list_reminders", "get_time", "list_open_apps", "list_routines"})
_READERS = {
    "close_app": lambda t: _app(t, _CLOSE_WORDS), "switch_to_app": lambda t: _app(t, _SWITCH_WORDS),
    "web_search": _search, "play_youtube": _play, "set_volume": _level, "set_brightness": _level,
    "toggle_mute": lambda t: {"mute": False} if _UNMUTE.search(t) else {}, "change_volume": _step, "change_brightness": _step, "set_wifi": _switch_on, "set_bluetooth": _switch_on,
    "type_text": lambda t: _text("text", t, _TYPE), "find_file": _file, "set_reminder": _reminder, "set_alarm": _alarm,
    "get_weather": _weather, "get_news": _news, "morning_briefing": lambda t: _only(_CITIES, "city", t),
    "list_emails": _emails, "list_events": lambda t: _only(_DAYS, "day", t), "create_event": _event,
    "add_todo": lambda t: {"text": got} if (got := _todo(t)) else None, "complete_todo": _done,
    "list_todos": lambda t: {"include_done": True} if re.search(r"\b(?:all|completed|done|finished)\b|అన్ని|सारे|सभी", t, _I) else {},
    "add_note": lambda t: _text("text", t, _NOTE), "find_notes": _note_about, "remember": lambda t: _text("fact", t, _REMEMBER),
    "recall": _recall, "find_contact": _contact, "send_to_my_phone": lambda t: _text("text", t, _PHONE),
}


def extract(tool: str, text: str) -> dict | None:
    """The call {"tool", "args"} for this command said in these words, or None if something needed isn't clear.
    open_app and open_website are told apart here, by the name."""
    t = tidy(text)
    if not t:
        return None
    if tool in ("open_app", "open_website"):
        return _open(t)
    if tool in _NOTHING:
        return {"tool": tool, "args": {}}
    reader = _READERS.get(tool)
    args = reader(t) if reader else None
    return None if args is None else {"tool": tool, "args": {k: _as_said(v, text) for k, v in args.items()}}


def _as_said(value, text: str):
    """The words with the joiners they were written with ("లాప్‌టాప్"), which plain() took away for matching."""
    if not isinstance(value, str) or ("\u200c" not in text and "\u200d" not in text):
        return value
    m = re.search("[\u200c\u200d]*".join(re.escape(c) for c in value), text)
    return m.group(0).strip("\u200c\u200d") if m else value
