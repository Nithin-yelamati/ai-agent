# ruff: noqa: E501  (patterns)
"""How "check my laptop", "any virus?", "open sound settings"... are said (offline.py uses them; app/tools/diagnostics.py
does the work)."""

from __future__ import annotations

import re

CHECK_ALL = (
    r"(?:now )?(?:laptop|computer|system) (?:check|checkup|health)(?: check)*(?: up)?|"
    r"(?:(?:is|are) there )?any (?:problems?|issues?|errors?)(?: (?:in|with|on) (?:my |the |this )?(?:laptop|computer|pc|system))?|"
    r"(?:check|do|start) (?:the |my )?diagnostics?|"
    r"(?:run |start |do )?(?:a |the |full |complete )*(?:diagnostics?|diagnosis)(?: test| check)?(?: (?:on|of|for) (?:my |the |this )?"
        r"(?P<part>laptop|computer|pc|system|audio|apps|files|drives))?|"
        r"(?:check|diagnose|test|scan)(?: up)?(?: on)? (?:my |the |this )(?:whole |entire )?(?:laptop|computer|pc|system|device)"
        r"(?: for (?:any )?(?:problems?|issues?|errors?))?|"
        r"(?:is|are) (?:there )?(?:anything wrong|any (?:problems?|issues?)|something wrong) (?:with|in|on) (?:my |the |this )?(?:laptop|computer|pc|system)")
CHECK_PART = (
    r"(?:check|diagnose|test|check for (?:any )?(?:problems?|issues?|errors?) (?:in|with|on))(?: up)?(?: on)? (?:my |the |all |if )*"
        r"(?P<part>(?:audio|sound|speakers?|headphones?|headset|mic(?:rophone)?|apps|programs|command prompt|cmd|powershell|drivers?|devices|hardware|"
        r"files|folders|disks?|drives?|hard disk|storage|security|antivirus|firewall|updates|internet connection|"
        r"speed|startup apps)(?: (?:and|inputs?|outputs?|folders|files|the|problems?))*)"
        r"(?: for (?:any )?(?:problems?|issues?|errors?))?")
ANY_PROBLEM = (
    r"(?:is|are) (?:there )?any (?:problems?|issues?|errors?) (?:with|in|on) (?:my |the |this )?"
        r"(?P<part>audio|sound|speakers?|headphones?|mic(?:rophone)?|apps|programs|command prompt|cmd|drivers?|devices|files|folders|drives?|disk|storage)")
ANY_VIRUS = (
    r"(?:do i have|is there|are there|check for|have i got|any) (?:a |any )?(?P<part>virus(?:es)?|malware)(?: (?:on|in) (?:my |the |this )?(?:laptop|computer|pc|system))?")
SCAN = (
    r"(?:(?:scan|run a scan|search)(?: (?:my |the |this )?(?:laptop|computer|pc|system))? for (?:any )?(?:virus(?:es)?|malware)|"
        r"(?:run|start|do) (?:a |the )?(?:quick )?(?:virus|antivirus|malware|security) scan|scan (?:my )?(?P<folder>downloads|desktop|documents|pictures)"
        r"(?: folder)?(?: for (?:any )?(?:virus(?:es)?|malware))?)(?: (?:on|in) (?:my |the |this )?(?:laptop|computer|pc))?")
SETTINGS = (
    r"(?:open|show|go to)(?: me)? (?:the |my )?(?:(?P<page>(?:[a-z-]+ ){0,3})settings(?: page)?|(?P<tool>device manager|control panel|disk cleanup|"
        r"windows security|windows update|event viewer|volume mixer))")

# ---- Telugu, Hindi and mixed, and "fix it" ----------------------------------------------------------------------
_LAPTOP = r"(?:లాప్\s?టాప్|ల్యాప్\s?టాప్|లాప్టాప్|ల్యాప్టాప్|కంప్యూటర్|సిస్టమ్|సిస్టం|लैपटॉप|लैप\s?टॉप|कंप्यूटर|कम्प्यूटर|सिस्टम|laptop|computer|system|pc)"
_CHECK = r"(?:చెక్|టెస్ట్|డయాగ్నోస్టిక్(?:స్)?|చూడు|చూడండి|चेक|टेस्ट|जाँच|जांच|डायग्नोस्टिक(?:्स)?|check|diagnostics?|test)"
_WRONG = r"(?:ప్రాబ్లమ్(?:స్)?|ప్రాబ్లం|సమస్యలు|సమస్య|ఇష్యూ(?:స్)?|ఎర్రర్(?:స్)?|प्रॉब्लम|प्रोब्लम|दिक्कत|समस्या|खराबी|गड़बड़|problems?|issues?|samasya|dikkat)"
_LOCAL = re.compile(r"[\u0900-\u097F\u0C00-\u0C7F]|\b(?:cheyyi|cheyi|chey|cheyandi|karo|kar do|undha|unda|hai kya|hai|naa|mera|lo|mein)\b", re.I)
_LOCAL_PARTS = [
    ("security", r"వైరస్|సెక్యూరిటీ|యాంటీవైరస్|ఫైర్\s?వాల్|वायरस|सिक्योरिटी|एंटीवायरस|virus|security|firewall"),
    ("audio", r"ఆడియో|సౌండ్|స్పీకర్|మైక్|హెడ్\s?ఫోన్|హెడ్\s?సెట్|ऑडियो|साउंड|आवाज|स्पीकर|माइक|हेडफोन|audio|sound|speaker|mic\b|microphone|headphone"),
    ("internet", r"ఇంటర్నెట్|నెట్\s?వర్క్|వైఫై|इंटरनेट|नेटवर्क|वाईफाई|वाई-फाई|internet|network|wi-?fi"), ("apps", r"(?<![\u0c00-\u0c7f])యాప్(?:స్)?|ప్రోగ్రామ్|ऐप(?:्स)?|प्रोग्राम|\bapps?\b|programs?"),
    ("files", r"ఫైల్|ఫోల్డర్|డ్రైవ్|డిస్క్|స్టోరేజ్|फाइल|फोल्डर|ड्राइव|डिस्क|स्टोरेज|files?|folders?|drives?|disk|storage"),
    ("devices", r"డివైస్|డ్రైవర్|डिवाइस|ड्राइवर|devices?|drivers?"), ("command prompt", r"కమాండ్\s?ప్రాంప్ట్|कमांड\s?प्रॉम्प्ट|command prompt"),
    ("updates", r"అప్\s?డేట్|अपडेट|updates?"),
    ("speed", r"స్పీడ్|వేగం|స్టార్టప్|स्पीड|स्टार्टअप|\bspeed\b|startup")]
_FIX = re.compile(
    r"^(?:please |can you |now |ok |okay )*(?:fix|repair|solve|resolve) (?:it|that|them|this|those|these|all(?: of (?:it|them))?|everything|(?:all |the |these |those |my )*(?:problems?|issues?|errors?|laptop|computer))"
    r"(?: (?:in|on|with) (?:my |the |this )?(?:laptop|computer|pc))?(?: please| now)?$"
    r"|(?:ప్రాబ్లమ్(?:స్)?|ప్రాబ్లం|సమస్యలు|సమస్య|ల్యాప్\s?టాప్|లాప్\s?టాప్|అది|అవి|వాటిని|దాన్ని)(?:ని|ను)?\s+(?:ఫిక్స్|రిపేర్|సాల్వ్|బాగు|సరి)\s*(?:చేయి|చేయండి|చెయ్యి|చెయ్|చేయ్)$"
    r"|(?:प्रॉब्लम|प्रोब्लम|दिक्कतें?|दिक्कत|समस्या|लैपटॉप|इसे|उसे|सब)(?: को)?\s+(?:ठीक|फिक्स|रिपेयर|सही)\s*(?:करो|कर दो|कीजिए)$", re.I)
# Their emails, a person, the weather...: not the laptop.
_NOT_THIS = re.compile(r"మెయిల్|ఈమెయిల్|మెసేజ్|వాతావరణం|న్యూస్|బ్యాటరీ|ईमेल|मेल|मैसेज|मौसम|खबर|बैटरी|email|mail|message|weather|news|battery|calendar|whats", re.I)


def local(text: str) -> tuple[str, str] | None:
    """("check", part) | ("scan", "") | ("fix", "all"), or None. English checks are in the patterns above."""
    t = " ".join(re.sub(r"[.,!?।\u200c]+", lambda m: "" if m[0] == "\u200c" else " ", text or "").split())
    t = re.sub(r"^(?:(?:ok|okay|hey|jarvis|sir|please|ఓకే|సరే|జార్విస్|ఇప్పుడు|ठीक है|जार्विस|अब) )+", "", t, flags=re.I)
    if not t or len(t.split()) > 10:
        return None
    if _FIX.search(t):  # "fix it" alone is the laptop only right after a check
        return "fix", "all" if re.search(_WRONG, t, re.I) or re.search(_LAPTOP, t, re.I) else "it"
    if not _LOCAL.search(t) or _NOT_THIS.search(t):
        return None
    virus = re.search(r"వైరస్|वायरस|virus", t, re.I)
    if virus and re.search(r"స్కాన్|स्कैन|scan", t, re.I):
        return "scan", ""
    asks = re.search(_CHECK, t, re.I) or re.search(_WRONG, t, re.I)
    there = re.search(r"ఉందా|ఉన్నాయా|ఉన్నదా|है क्या|है$|हैं क्या|तो नहीं|unda|undha|hai kya", t, re.I)
    part = next((name for name, words in _LOCAL_PARTS if re.search(words, t, re.I)), None)
    if virus and there:
        return "check", "security"
    if not asks:
        return None
    if part:
        return "check", part
    if re.search(_LAPTOP, t, re.I) or re.search(r"డయాగ్నోస్టిక్|डायग्नोस्टिक|diagnostic", t, re.I):
        return "check", "all"
    return None
