# ruff: noqa: E501  (tables of phrases)
"""Tab, window and folder commands as they're said, in English, Telugu, Hindi and mixed (Jai Surya). No AI:

    window_command("switch tab")           -> ("tab", {"action": "next"})
    window_command("టాబ్ క్లోజ్ చెయ్యి")      -> ("tab", {"action": "close"})
    window_command("open downloads")       -> ("folder", {"name": "downloads"})
"""

from __future__ import annotations

import re

from app.desktop.command_args import tidy
from app.desktop.spoken_numbers import values

_I = re.IGNORECASE
_TAB = r"(?:tabs?|ట్యాబ్|టాబ్|ట్యాబ్స్|టాబ్స్|टैब|टॅब)"
_TO = r"(?:\s*(?:ని|ను|కి|కు|లోకి|को|पर|पे|में|ko|ki|ku|pe|ni))?"
_DO = (r"(?:\s*(?:చేయి|చేయండి|చెయ్యి|చెయ్యండి|చెయ్|చేయ్|చేసేయ్|పెట్టు|करो|कर दो|करिए|कीजिए|karo|kar do|kardo|cheyyi|cheyi|chey|cheyandi|cheyyandi|pettu))?")
_GO = r"(?:\s*(?:వెళ్ళు|వెళ్లు|వెళ్ళండి|వెళ్లండి|మారు|మారండి|మార్చు|మార్చండి|పో|పోండి|चलो|जाओ|जाइए|बदलो|jao|chalo|vellu|vellandi|maaru|maru|marchu|maarchu|po))"
_OPEN = r"(?:\s*(?:ఓపెన్|తెరువు|తెరవండి|खोलो|खोल दो|खोलिए|ओपन|open|kholo|khol do|teruvu))"
_CHANGE = r"(?:మార్చు|మార్చండి|మార్చేయ్|స్విచ్|ఛేంజ్|चेंज|स्विच|बदलो|बदल दो|बदलिए|badlo|badal do|switch|change|marchu|maarchu|marchandi)"
_WINDOW = r"(?:windows?|విండో|విండోస్|विंडो)"
_NEXT = r"(?:next|నెక్స్ట్|తర్వాతి|తరువాతి|తర్వాత|अगला|अगली|अगले|नेक्स्ट|agla|agle|tarvati|taruvati)"
_PREVIOUS = r"(?:previous|last|ప్రీవియస్|ముందు|ముందటి|మునుపటి|వెనక|పాత|पिछला|पिछली|पिछले|प्रीवियस|pichla|pichle|mundu|venaka)"
_NEW = r"(?:a new|another|new|కొత్త|న్యూ|ఇంకో|नया|नई|न्यू|एक नया|ek naya|naya|nayi|kotta|kottha|inko)"
_SHUT = r"(?:close|క్లోజ్|మూసెయ్యి|మూసేయ్|మూసేయండి|మూసివేయి|बंद|क्लोज|band|moosey|moosei|museyi)"
_BACK = r"(?:reopen|bring back|restore|మళ్ళీ|తిరిగి|వాపస్|वापस|फिर से|दोबारा|wapas|malli)"
_LEFT = r"(?:left|లెఫ్ట్|ఎడమ|ఎడమవైపు|ఎడమ వైపు|लेफ्ट|बाएं|बाईं तरफ|बाएँ|baayein|edama)"
_RIGHT = r"(?:right|రైట్|కుడి|కుడివైపు|కుడి వైపు|राइट|दाएं|दाईं तरफ|दाएँ|daayein|kudi)"
_THIS = r"(?:(?:this|the|my|current|ఈ|यह|इस|ye|ee)\s+)?"
_ORDER = {"first": 1, "second": 2, "third": 3, "fourth": 4, "fifth": 5, "sixth": 6, "seventh": 7, "eighth": 8,
          "మొదటి": 1, "రెండో": 2, "మూడో": 3, "నాలుగో": 4, "ఐదో": 5, "पहला": 1, "पहले": 1, "दूसरा": 2, "दूसरे": 2, "तीसरा": 3, "तीसरे": 3, "चौथा": 4,
          "pehla": 1, "doosra": 2, "teesra": 3, "modati": 1, "rendo": 2, "moodo": 3}

_TABLE: list[tuple[str, tuple[str, dict]]] = [
    # tabs (before windows: "new tab" isn't "new window")
    (rf"{_BACK}\s+(?:the\s+|my\s+)?(?:last\s+|closed\s+)*{_TAB}|(?:మూసిన|క్లోజ్ చేసిన|बंद किया हुआ|बंद)\s+{_TAB}{_TO}\s*{_BACK}{_OPEN}?{_DO}|{_TAB}{_TO}\s*{_BACK}{_OPEN}{_DO}", ("tab", {"action": "reopen"})),
    (rf"(?:open\s+)?{_NEW}\s+{_TAB}{_TO}{_OPEN}?{_DO}", ("tab", {"action": "new"})),
    (rf"{_SHUT}\s+{_THIS}{_TAB}|{_THIS}{_TAB}{_TO}\s*{_SHUT}{_DO}", ("tab", {"action": "close"})),
    (rf"(?:(?:go|switch|move|change)\s+to\s+)?(?:the\s+)?{_PREVIOUS}\s+{_TAB}{_TO}{_GO}?{_DO}", ("tab", {"action": "previous"})),
    (rf"(?:(?:go|switch|move|change)\s+to\s+)?(?:the\s+)?(?:{_NEXT}|other)\s+{_TAB}{_TO}{_GO}?{_DO}", ("tab", {"action": "next"})),
    (rf"switch\s+(?:the\s+|my\s+)?(?:cap|tap|tape|top)|{_CHANGE}\s+(?:the\s+|my\s+)?{_TAB}|{_TAB}{_TO}\s*{_CHANGE}{_DO}", ("tab", {"action": "next"})),
    # windows
    (rf"{_CHANGE}\s+(?:the\s+)?{_WINDOW}|{_WINDOW}{_TO}\s*{_CHANGE}{_DO}|switch back|(?:go to\s+)?(?:the\s+)?(?:{_NEXT}|{_PREVIOUS}|other)\s+{_WINDOW}{_TO}{_GO}?{_DO}|alt\s*\+?\s*tab",
     ("window", {"action": "switch"})),
    (rf"(?:minimi[sz]e|మినిమైజ్|మినిమైస్|मिनिमाइज)(?:\s+(?:it|{_THIS}{_WINDOW}|this))?{_DO}|{_THIS}{_WINDOW}{_TO}\s*(?:minimi[sz]e|మినిమైజ్|మినిమైస్|मिनिमाइज){_DO}", ("window", {"action": "minimize"})),
    (rf"(?:maximi[sz]e|మాక్సిమైజ్|మ్యాక్సిమైజ్|मैक्सिमाइज)(?:\s+(?:it|{_THIS}{_WINDOW}|this))?{_DO}|{_THIS}{_WINDOW}{_TO}\s*(?:maximi[sz]e|మాక్సిమైజ్|మ్యాక్సిమైజ్|मैक्सिमाइज|పెద్దది|बड़ा|बडा){_DO}", ("window", {"action": "maximize"})),
    (rf"(?:restore|రీస్టోర్|रिस्टोर)(?:\s+(?:it|{_THIS}{_WINDOW}|this))?{_DO}|{_THIS}{_WINDOW}{_TO}\s*(?:restore|రీస్టోర్|रिस्टोर){_DO}", ("window", {"action": "restore"})),
    (rf"(?:snap|move|put)\s+(?:(?:it|{_THIS}{_WINDOW}|this)\s+)?(?:to\s+)?(?:the\s+)?{_LEFT}(?:\s+side)?|{_THIS}{_WINDOW}{_TO}\s*{_LEFT}{_TO}(?:\s*(?:కి))?{_DO}(?:\s*(?:लगाओ|रखो|rakho))?|snap{_DO}\s+{_LEFT}|(?:స్నాప్|स्नैप)\s+{_LEFT}{_DO}", ("window", {"action": "snap_left"})),
    (rf"(?:snap|move|put)\s+(?:(?:it|{_THIS}{_WINDOW}|this)\s+)?(?:to\s+)?(?:the\s+)?{_RIGHT}(?:\s+side)?|{_THIS}{_WINDOW}{_TO}\s*{_RIGHT}{_TO}(?:\s*(?:కి))?{_DO}(?:\s*(?:लगाओ|रखो|rakho))?|(?:స్నాప్|स्नैप)\s+{_RIGHT}{_DO}", ("window", {"action": "snap_right"})),
    (rf"(?:show|go to)\s+(?:me\s+)?(?:the\s+|my\s+)?desktop(?:\s+screen)?|(?:minimi[sz]e|hide)\s+(?:all|everything)(?:\s+(?:the\s+)?windows)?|(?:డెస్క్టాప్|डेस्कटॉप|desktop){_TO}\s*(?:చూపించు|చూపించండి|दिखाओ|दिखा दो|dikhao|chupinchu)|"
     rf"(?:అన్ని|सारी|सभी)\s+{_WINDOW}\s*(?:మినిమైజ్|मिनिमाइज){_DO}", ("window", {"action": "show_desktop"})),
    (rf"(?:(?:open|show)\s+)?(?:me\s+)?(?:the\s+)?(?:task view|టాస్క్ వ్యూ|टास्क व्यू)(?:{_OPEN}|\s*(?:చూపించు|दिखाओ))?{_DO}|show (?:me )?all (?:the |my )?(?:open )?windows", ("window", {"action": "task_view"})),
    (rf"(?:open\s+|create\s+|make\s+)?{_NEW}\s+(?:virtual\s+|వర్చువల్\s+|वर्चुअल\s+)?(?:desktop|డెస్క్టాప్|डेस्कटॉप){_OPEN}?{_DO}(?:\s*(?:बनाओ|తయారు చెయ్యి))?", ("window", {"action": "new_desktop"})),
    (rf"(?:(?:go|switch)\s+to\s+)?(?:the\s+)?{_NEXT}\s+(?:virtual\s+)?(?:desktop|డెస్క్టాప్|डेस्कटॉप){_TO}{_GO}?{_DO}", ("window", {"action": "next_desktop"})),
    (rf"(?:(?:go|switch)\s+to\s+)?(?:the\s+)?{_PREVIOUS}\s+(?:virtual\s+)?(?:desktop|డెస్క్టాప్|डेस्कटॉप){_TO}{_GO}?{_DO}", ("window", {"action": "previous_desktop"})),
]
_FIXED = [(re.compile(rf"(?:{p})", _I), what) for p, what in _TABLE]
_NUMBERED = re.compile(rf"(?:(?:go|switch|move|change)\s+(?:to\s+)?|open\s+)?(?:the\s+)?(?:{_TAB}\s*(?:number\s+|నంబర్\s+|नंबर\s+)?(?P<a>\w+|[\u0C00-\u0C7F]+|[\u0900-\u097F]+)|"
                       rf"(?P<b>{'|'.join(_ORDER)}|\d)(?:st|nd|rd|th)?\s+{_TAB}){_TO}{_GO}?{_OPEN}?{_DO}", _I)
_NAMED = re.compile(rf"(?:switch|change|go|move|jump)\s+(?:the\s+)?(?:{_TAB}\s+)?to\s+(?:the\s+|my\s+)?(?P<a>.+?)(?:\s+{_TAB})?|(?P<b>.+?)\s+{_TAB}{_TO}{_GO}{_DO}|(?:open|show)\s+(?:me\s+)?(?:the\s+|my\s+)?(?P<c>.+?)\s+{_TAB}", _I)
_HAS_TAB = re.compile(_TAB, _I)

_FOLDERS = {
    "downloads": "downloads?|డౌన్లోడ్స్|డౌన్లోడ్|डाउनलोड्स|डाउनलोड", "documents": "documents?|డాక్యుమెంట్స్|డాక్యుమెంట్|डॉक्यूमेंट्स|डॉक्युमेंट्स|डॉक्यूमेंट",
    "desktop": "desktop|డెస్క్టాప్|डेस्कटॉप", "pictures": "pictures|photos folder|పిక్చర్స్|ఫోటోస్ ఫోల్డర్|पिक्चर्स", "music": "music folder|మ్యూజిక్ ఫోల్డర్|म्यूजिक फोल्डर",
    "videos": "(?:my )?videos|videos folder|వీడియోస్ ఫోల్డర్|वीडियोज फोल्डर|वीडियो फोल्डर",
}
_FOLDER = r"(?:\s*(?:folder|ఫోల్డర్|फोल्डर)(?:ని|ను)?)?"
_FOLDER_SAID = [(name, re.compile(rf"(?:open|show|go to)\s+(?:me\s+)?(?:up\s+)?(?:the\s+|my\s+|naa\s+)?(?:{words}){_FOLDER}|"
                                  rf"(?:నా\s+|मेरा\s+|मेरे\s+|naa\s+|mera\s+)?(?:{words}){_FOLDER}{_TO}{_OPEN}{_DO}", _I)) for name, words in _FOLDERS.items()]
_CAMERA_ROLL = re.compile(r"(?:open|show|go to)\s+(?:me\s+)?(?:the\s+|my\s+)?camera\s+roll(?:[\s.]+folder)?", _I)


_PRIVATE_WINDOW = re.compile(r"(?:(?:open|start|launch|go to)\s+)?(?:(?:a|the|my)\s+)?(?:(?P<a>brave|chrome|edge|firefox)(?:\s+browser)?(?:'s)?\s+)?(?:(?:a|in)\s+)?(?:new\s+)?"
                             r"(?:private|incognito|in\s?private|secret)(?:\s+(?:tab|window|mode|browsing|browser))*(?:\s+(?:in|on)\s+(?P<b>brave|chrome|edge|firefox))?", _I)


def window_command(text: str) -> tuple[str, dict] | None:
    """("tab" | "tab_to" | "window" | "folder" | "private" | "keys", its arguments), or None if it isn't one of these."""
    from app.tools.keyboard import said_keys

    if (keys := said_keys(text)) and keys != ["enter"]:  # (Enter has its own way: offline._submit)
        return "keys", {"keys": " ".join(keys)}
    t = tidy(text)
    if not t or len(t.split()) > 9:
        return None
    if (m := _PRIVATE_WINDOW.fullmatch(t)) and len(t.split()) > 1:
        return "private", {"browser": (m["a"] or m["b"] or "").lower()}
    for pattern, (kind, args) in _FIXED:
        if pattern.fullmatch(t):
            return kind, dict(args)
    for name, pattern in _FOLDER_SAID:
        if pattern.fullmatch(t):
            return "folder", {"name": name}
    if _CAMERA_ROLL.fullmatch(t):
        return "folder", {"name": "camera roll"}
    if not _HAS_TAB.search(t):
        return None
    if m := _NUMBERED.fullmatch(t):
        said = (m["a"] or m["b"]).lower()
        number = _ORDER.get(said) or next(iter(values(said)), 0) if len(values(said)) <= 1 else 0
        if 1 <= number <= 8:
            return "tab", {"action": "go_to", "number": number}
    if (m := _NAMED.fullmatch(t)) and (name := (m["a"] or m["b"] or m["c"] or "").strip()):
        if re.fullmatch(rf"(?:(?:the|this|that|other|another)\s+)*{_TAB}", name, _I):
            return "tab", {"action": "next"}  # "switch to the tab"
        return "tab_to", {"name": name}
    return None


SAYS = {  # en, te, hi
    ("tab", "next"): ("Switched the tab.", "టాబ్ మార్చాను.", "टैब बदल दिया।"),
    ("tab", "previous"): ("Previous tab.", "ముందు టాబ్‌కి వెళ్ళాను.", "पिछले टैब पर आ गया।"),
    ("tab", "new"): ("New tab open.", "కొత్త టాబ్ ఓపెన్ చేశాను.", "नया टैब खोल दिया।"),
    ("tab", "close"): ("Closed the tab.", "టాబ్ మూసేశాను.", "टैब बंद कर दिया।"),
    ("tab", "reopen"): ("Brought the tab back.", "టాబ్ మళ్ళీ ఓపెన్ చేశాను.", "टैब वापस खोल दिया।"),
    ("tab", "go_to"): ("Tab {number}.", "టాబ్ {number} కి వెళ్ళాను.", "टैब {number} पर आ गया।"),
    ("tab_to", ""): ("Switched to {name}.", "{name} కి మారాను.", "{name} पर आ गया।"),
    ("window", "switch"): ("Switched the window.", "విండో మార్చాను.", "विंडो बदल दी।"),
    ("window", "minimize"): ("Minimised it.", "మినిమైజ్ చేశాను.", "मिनिमाइज कर दिया।"),
    ("window", "maximize"): ("Maximised it.", "మాక్సిమైజ్ చేశాను.", "मैक्सिमाइज कर दिया।"),
    ("window", "restore"): ("Restored it.", "విండోని మామూలు సైజుకి తెచ్చాను.", "विंडो पहले जैसी कर दी।"),
    ("window", "snap_left"): ("It's on the left.", "విండోని ఎడమ వైపు పెట్టాను.", "विंडो बाईं तरफ लगा दी।"),
    ("window", "snap_right"): ("It's on the right.", "విండోని కుడి వైపు పెట్టాను.", "विंडो दाईं तरफ लगा दी।"),
    ("window", "show_desktop"): ("Here's the desktop.", "డెస్క్‌టాప్ చూపించాను.", "यह रहा डेस्कटॉप।"),
    ("window", "task_view"): ("Here are your windows.", "మీ విండోస్ ఇవి.", "ये रहीं आपकी विंडो।"),
    ("window", "new_desktop"): ("New desktop open.", "కొత్త డెస్క్‌టాప్ ఓపెన్ చేశాను.", "नया डेस्कटॉप खोल दिया।"),
    ("window", "next_desktop"): ("Next desktop.", "తర్వాతి డెస్క్‌టాప్‌కి వెళ్ళాను.", "अगले डेस्कटॉप पर आ गया।"),
    ("window", "previous_desktop"): ("Previous desktop.", "ముందు డెస్క్‌టాప్‌కి వెళ్ళాను.", "पिछले डेस्कटॉप पर आ गया।"),
    ("private", ""): ("Opened a private window in {browser}.", "{browser} లో ప్రైవేట్ విండో ఓపెన్ చేశాను.", "{browser} में प्राइवेट विंडो खोल दी।"),
    ("keys", ""): ("Pressed {keys}.", "{keys} నొక్కాను.", "{keys} दबा दिया।"),
    ("folder", ""): ("Opened {name}.", "{name} ఓపెన్ చేశాను.", "{name} खोल दिया।"),
}
CLOSE_TAB = ("Close this tab?", "ఈ టాబ్ మూసేయమంటారా?", "यह टैब बंद कर दूँ?")
KEPT = ("Okay, I left it open.", "సరే, అలాగే ఉంచాను.", "ठीक है, खुला रहने दिया।")


def index(language: str) -> int:
    return {"te": 1, "hi": 2}.get((language or "en")[:2], 0)


def reply(kind: str, args: dict, result: dict, language: str) -> str:
    """What to say: only what the result shows really happened, or its problem."""
    if result.get("error"):
        return str(result["error"])
    said = SAYS.get((kind, args.get("action", ""))) or SAYS[(kind, "")]
    name = str(args.get("name", ""))
    return said[index(language)].format(browser=result.get("private_window", ""), keys=result.get("pressed_keys", ""), number=args.get("number", ""), name=name.title() if kind == "folder" else name)


async def run(kind: str, args: dict) -> dict:
    from app.tools import files, windows

    if kind == "private":
        from app.tools import browser

        return await browser.private_window(args["browser"])
    if kind == "keys":
        from app.tools import keyboard

        return await keyboard.press_keys(args["keys"])
    if kind == "tab":
        return await windows.tab_control(args["action"], args.get("number", 0))
    if kind == "tab_to":
        return await windows.switch_tab_to(args["name"])
    if kind == "window":
        return await windows.window_control(args["action"])
    return await files.open_folder(args["name"])
