"""Dialog buttons by voice (Jai Surya): "click yes", "press continue", "అవును నొక్కు", "कैंसल दबाओ".

A window asking "Save changes? / Yes No Cancel", "Continue / Cancel", "Allow / Deny", an installer's "Next" or
"Finish": the button is found by its name (Windows UI Automation, as screen readers do) in the window in front and
pressed; if it has no name, by its words on screen (OCR).

A verb is required ("click", "press", "నొక్కు", "दबाओ"): a bare "yes" / "no" stays an answer to Jarvis's own
question ("Should I call Amma?").

Not possible: the administrator prompt ("Do you want to allow this app to make changes to your device?", UAC).
Windows shows it on a separate secure desktop exactly so that no program can press Yes on it.
"""

from __future__ import annotations

import re

from app.agents.base import Tool, params
from app.tools._shell import NOT_WINDOWS, is_windows

# canonical button -> (what may be said, in any of the owner's languages; the names windows give it)
BUTTONS: dict[str, tuple[tuple[str, ...], tuple[str, ...]]] = {
    "yes": (("yes", "yeah", "అవును", "ఔను", "యెస్", "हाँ", "हां", "हा", "यस", "haan", "avunu"), ("yes",)),
    "no": (("no", "కాదు", "వద్దు", "నో", "नहीं", "नो", "nahi", "vaddu"), ("no",)),
    "ok": (("ok", "okay", "సరే", "ఓకే", "ओके", "ठीक है", "theek hai"), ("ok", "okay")),
    "cancel": (("cancel", "రద్దు", "కాన్సిల్", "క్యాన్సిల్", "रद्द", "कैंसल", "कैंसिल"), ("cancel",)),
    "continue": (("continue", "కంటిన్యూ", "కొనసాగించు", "कंटिन्यू", "जारी"), ("continue",)),
    "dont_save": (("don't save", "dont save", "do not save", "డోంట్ సేవ్", "సేవ్ చేయొద్దు", "సేవ్ వద్దు",
                   "डोंट सेव", "सेव मत करो"),
                  ("don't save", "don’t save", "do not save", "dont save")),
    "save": (("save", "సేవ్", "सेव"), ("save",)),
    "allow": (("allow", "అనుమతించు", "అలౌ", "अनुमति", "अलाउ"), ("allow", "allow access")),
    "deny": (("deny", "block", "don't allow", "నిరాకరించు", "ब्लॉक"), ("deny", "block", "don't allow")),
    "next": (("next", "నెక్స్ట్", "నెక్స్ట", "नेक्स्ट", "अगला"), ("next", "next >")),
    "back": (("back", "బ్యాక్", "बैक"), ("back", "< back")),
    "finish": (("finish", "ఫినిష్", "फिनिश"), ("finish",)),
    "install": (("install", "ఇన్‌స్టాల్", "ఇన్స్టాల్", "इंस्टॉल"), ("install",)),
    "retry": (("retry", "try again", "రీట్రై", "रीट्राई"), ("retry", "try again")),
    "skip": (("skip", "స్కిప్", "स्किप"), ("skip",)),
    "close": (("close", "క్లోజ్", "क्लोज़", "क्लोज"), ("close",)),
    "accept": (("accept", "agree", "i agree", "ఒప్పుకో", "स्वीकार"), ("accept", "i agree", "agree", "i accept")),
    "replace": (("replace", "రీప్లేస్", "रिप्लेस"), ("replace", "replace the file in the destination")),
    "open": (("open", "ఓపెన్", "ओपन"), ("open",)),
}
VERBS_BEFORE = r"(?:click|press|select|choose|tap|hit|push)(?: on)?(?: the)?"
VERBS_AFTER = (r"(?:button)?\s*(?:నొక్కు|నొక్కండి|క్లిక్ చెయ్యి|క్లిక్ చేయి|క్లిక్ చేయండి|ప్రెస్ చెయ్యి|"
               r"दबाओ|दबा दो|दबाइए|क्लिक करो|क्लिक कर दो|प्रेस करो|"
               r"nokku|nokkandi|click cheyyi|click chey|click cheyandi|press cheyyi|"
               r"dabao|daba do|click karo|press karo)")


def _norm(s: str) -> str:
    s = s.lower().replace("&", "").replace("’", "'")
    return " ".join(re.sub(r"[^\w' \u0C00-\u0C7F\u0900-\u097F>]+", " ", s).split())


def button_said(text: str) -> str | None:
    """'click yes' / 'అవును నొక్కు' / 'कैंसल दबाओ' -> 'yes' / 'cancel'; None without a verb or a known button."""
    t = _norm(text).removesuffix(" button")
    for canonical, (spoken, _names) in BUTTONS.items():
        words = "|".join(re.escape(_norm(w)) for w in sorted(spoken, key=len, reverse=True))
        if re.fullmatch(rf"{VERBS_BEFORE}\s*(?:{words})(?: button)?", t) or \
                re.fullmatch(rf"(?:{words})\s*{VERBS_AFTER}", t):
            return canonical
    return None


def matching(elements, canonical: str) -> list:
    names = {_norm(n) for n in BUTTONS[canonical][1]}
    return [e for e in elements if e.type == "Button" and e.on_screen and _norm(e.name) in names]


async def press_dialog_button(button: str) -> dict:
    """Press a dialog button (Yes, No, OK, Cancel, Continue, Don't Save, Allow, Next, ...) in the window in front."""
    if not is_windows():
        return NOT_WINDOWS
    canonical = button if button in BUTTONS else (button_said(f"click {button}") or "")
    if not canonical:
        return {"error": f"I don't know a {button!r} button.", "can_press": sorted(BUTTONS)}
    from app.tools import uia

    got = await uia.window_elements()
    if not isinstance(got, dict):
        title, elements = got
        found = matching(elements, canonical)
        if len(found) == 1:
            result = await uia.press(found[0])
            if result.did != "gone":
                return {"pressed": found[0].name, "window": title[:80]}
        if len(found) > 1:
            return {"error": f"There are {len(found)} {canonical} buttons here; say which, or click it on screen."}
    from app.tools.screen import _click_text  # no named button: its words on screen

    shown = BUTTONS[canonical][1][0].title()
    out = await _click_text(shown, 0, prefer_button=True)
    if isinstance(out, dict) and not out.get("error"):
        out.setdefault("pressed", shown)
    return out


def get_tools() -> list[Tool]:
    return [Tool("press_dialog_button",
                 "Press a button in the dialog or window in front: Yes, No, OK, Cancel, Continue, Don't Save, Save, "
                 "Allow, Deny, Next, Back, Finish, Install, Retry, Skip, Close, Accept, Replace, Open ('click yes', "
                 "'press continue', 'don't save it'). Not the Windows administrator prompt (UAC): no program can "
                 "press that one, the owner must.",
                 params(["button"], button={"type": "string", "enum": sorted(BUTTONS)}),
                 press_dialog_button, timeout=40)]
