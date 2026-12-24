# ruff: noqa: E501  (PowerShell scripts and tables)
"""The System Doctor (Jai Surya): what diagnostics.py finds, said in English, Telugu or Hindi, and fixed on a yes.

    "check my laptop"  ->  "I found 2 problems. 1: the sound is muted... I can unmute the sound and update the virus
                            definitions. Shall I?"   "yes"  ->  "Done: the sound is on; ..."

- Nothing is changed without a yes to the list that was read out, and only the fixes in FIXES exist: fixed code, never
  something a person, a file or a web page said.
- Every fix looks again afterwards. "Done" is only for what Windows then shows.
- What needs administrator rights goes through Windows' own permission window. If it's refused, that is said.
- What Jarvis can't fix (a failing disk, a driver) it offers to open the right page for.
"""

from __future__ import annotations

import asyncio
import base64
import contextvars
import logging
import os
import tempfile
import time
from collections.abc import Awaitable, Callable
from dataclasses import dataclass
from pathlib import Path

log = logging.getLogger(__name__)

LANGUAGE: contextvars.ContextVar[str] = contextvars.ContextVar("doctor_language", default="en-IN")
ASK_WITHIN = 90.0  # seconds "Shall I?" waits for its yes
REMEMBER = 900.0  # "fix the problems" is about a check this recent


def index(language: str | None = None) -> int:
    return {"te": 1, "hi": 2}.get((language or LANGUAGE.get() or "en")[:2], 0)


# ---- what is wrong, in three languages --------------------------------------------------------------------

TEXT: dict[str, tuple[str, str, str]] = {
    "no_defender": ("I couldn't read Windows Defender's status", "విండోస్ డిఫెండర్ స్థితి చదవలేకపోయాను", "Windows Defender की स्थिति नहीं पढ़ पाया"),
    "protection_off": ("virus protection is off: open Windows Security and turn on real-time protection", "వైరస్ ప్రొటెక్షన్ ఆఫ్‌లో ఉంది: Windows Security లో ఆన్ చేయండి",
                       "वायरस प्रोटेक्शन बंद है: Windows Security में चालू कीजिए"),
    "signatures": ("the virus definitions are {days} days old: run Windows Update", "వైరస్ డెఫినిషన్స్ {days} రోజుల పాతవి", "वायरस डेफिनिशन {days} दिन पुरानी हैं"),
    "firewall": ("the firewall is off: open Windows Security and turn it on", "ఫైర్‌వాల్ ఆఫ్‌లో ఉంది", "फ़ायरवॉल बंद है"),
    "threat_fixed": ("Defender already dealt with {name} this month", "డిఫెండర్ ఈ నెలలో {name} ని ఇప్పటికే తొలగించింది", "Defender इस महीने {name} को हटा चुका है"),
    "threat": ("Defender found {name} and it isn't fixed: open Windows Security", "డిఫెండర్‌కి {name} దొరికింది, ఇంకా తొలగించలేదు", "Defender को {name} मिला और वह अभी हटा नहीं है"),
    "old_scan": ("the last virus scan was {days} days ago: say 'scan for viruses'", "చివరి వైరస్ స్కాన్ {days} రోజుల క్రితం జరిగింది", "आखिरी वायरस स्कैन {days} दिन पहले हुआ था"),
    "never_scanned": ("the last virus scan was never finished: say 'scan for viruses'", "వైరస్ స్కాన్ ఎప్పుడూ పూర్తి కాలేదు", "वायरस स्कैन कभी पूरा नहीं हुआ"),
    "crash": ("{name} crashed {times} this week: update or reinstall it", "{name} ఈ వారం {n} సార్లు క్రాష్ అయింది: అప్‌డేట్ లేదా రీఇన్‌స్టాల్ చేయండి",
              "{name} इस हफ्ते {n} बार क्रैश हुआ: उसे अपडेट या रीइंस्टॉल कीजिए"),
    "stuck": ("{names} {are} not responding right now", "{names} ఇప్పుడు స్పందించడం లేదు", "{names} अभी जवाब नहीं दे रहा"),
    "blue": ("Windows crashed with a blue screen {times} in the last month: install Windows and driver updates, and tell me if it happens again",
             "గత నెలలో విండోస్ బ్లూ స్క్రీన్‌తో {n} సార్లు క్రాష్ అయింది: విండోస్, డ్రైవర్ అప్‌డేట్స్ చేయండి", "पिछले महीने Windows ब्लू स्क्रीन के साथ {n} बार क्रैश हुआ: Windows और ड्राइवर अपडेट कीजिए"),
    "sudden": ("the laptop switched off suddenly {times} in the last month", "గత నెలలో ల్యాప్‌టాప్ {n} సార్లు సడెన్‌గా ఆఫ్ అయింది", "पिछले महीने लैपटॉप {n} बार अचानक बंद हुआ"),
    "memory": ("memory is {percent}% full{most}: close what you don't need", "మెమరీ {percent}% నిండింది: అవసరం లేనివి మూసేయండి", "मेमोरी {percent}% भरी है: जो ज़रूरी नहीं, बंद कीजिए"),
    "audio_service": ("the Windows service '{name}' isn't running: restart the laptop", "విండోస్ ఆడియో సర్వీస్ ఆగిపోయింది", "Windows की ऑडियो सर्विस बंद है"),
    "audio_driver": ("{name} has a driver problem: open Device Manager", "{name} డ్రైవర్‌లో సమస్య ఉంది", "{name} के ड्राइवर में दिक्कत है"),
    "no_speaker": ("there's no speaker or headphone to play sound on", "సౌండ్ కోసం స్పీకర్ లేదా హెడ్‌ఫోన్ కనిపించడం లేదు", "कोई स्पीकर या हेडफ़ोन नहीं मिला"),
    "speaker_dead": ("Windows can't use the speaker, so no app can play sound", "విండోస్ స్పీకర్‌ని వాడలేకపోతోంది, ఏ యాప్‌లోనూ సౌండ్ రాదు",
                     "Windows स्पीकर इस्तेमाल नहीं कर पा रहा, किसी ऐप में आवाज़ नहीं आएगी"),
    "muted": ("the sound is muted: say 'unmute'", "సౌండ్ మ్యూట్‌లో ఉంది", "आवाज़ म्यूट है"),
    "quiet": ("the volume is only {level}", "వాల్యూమ్ {level} మాత్రమే ఉంది", "वॉल्यूम सिर्फ {level} है"),
    "no_mic": ("there's no microphone", "మైక్ కనిపించడం లేదు", "कोई माइक नहीं मिला"),
    "mic_muted": ("the microphone is muted: open sound settings", "మైక్ మ్యూట్‌లో ఉంది", "माइक म्यूट है"),
    "mic_low": ("the microphone level is only {level}: open sound settings", "మైక్ లెవెల్ {level} మాత్రమే ఉంది", "माइक का लेवल सिर्फ {level} है"),
    "mic_silent": ("{why}", "మైక్ నుంచి సౌండ్ రావడం లేదు", "माइक से आवाज़ नहीं आ रही"),
    "disk": ("the disk {name} reports '{health}': back up your files now", "డిస్క్ {name} పాడవుతున్నట్టుంది: ఫైల్స్ ఇప్పుడే బ్యాకప్ చేయండి", "डिस्क {name} खराब हो सकती है: फाइलों का बैकअप अभी लीजिए"),
    "drive": ("drive {letter} needs checking: open its Properties, Tools, Check", "{letter} డ్రైవ్ చెక్ చేయాలి: Properties, Tools, Check", "ड्राइव {letter} की जाँच चाहिए: Properties, Tools, Check"),
    "full": ("drive {letter} is nearly full, {gb} GB left: ask me for the largest files", "{letter} డ్రైవ్ దాదాపు నిండిపోయింది, {gb} GB మిగిలింది", "ड्राइव {letter} लगभग भर गई है, {gb} GB बची है"),
    "disk_errors": ("Windows logged {n} disk errors this month: back up your important files", "ఈ నెలలో {n} డిస్క్ ఎర్రర్స్ వచ్చాయి: ముఖ్యమైన ఫైల్స్ బ్యాకప్ చేయండి", "इस महीने {n} डिस्क एरर आए: ज़रूरी फाइलों का बैकअप लीजिए"),
    "folder_missing": ("your {name} folder is missing ({path})", "మీ {name} ఫోల్డర్ కనిపించడం లేదు", "आपका {name} फोल्डर नहीं मिल रहा"),
    "folder_closed": ("your {name} folder can't be opened ({path})", "మీ {name} ఫోల్డర్ ఓపెన్ కావడం లేదు", "आपका {name} फोल्डर नहीं खुल रहा"),
    "device": ("{name} isn't working properly: open Device Manager", "{name} సరిగ్గా పనిచేయడం లేదు", "{name} ठीक से काम नहीं कर रहा"),
    "cmd_silent": ("Command Prompt starts but doesn't answer", "కమాండ్ ప్రాంప్ట్ స్పందించడం లేదు", "Command Prompt जवाब नहीं दे रहा"),
    "cmd_dead": ("Command Prompt doesn't start", "కమాండ్ ప్రాంప్ట్ స్టార్ట్ కావడం లేదు", "Command Prompt शुरू नहीं हो रहा"),
    "powershell": ("PowerShell doesn't answer", "పవర్‌షెల్ స్పందించడం లేదు", "PowerShell जवाब नहीं दे रहा"),
    "autorun": ("something runs every time Command Prompt opens: {what}", "కమాండ్ ప్రాంప్ట్ ఓపెన్ అయినప్పుడల్లా ఏదో రన్ అవుతోంది: {what}", "Command Prompt खुलते ही कुछ चलता है: {what}"),
    "restart": ("Windows has updates waiting for a restart", "విండోస్ అప్‌డేట్స్ కోసం రీస్టార్ట్ చేయాలి", "Windows अपडेट के लिए रीस्टार्ट बाकी है"),
    "uptime": ("the laptop hasn't been restarted for {days} days", "ల్యాప్‌టాప్ {days} రోజులుగా రీస్టార్ట్ కాలేదు", "लैपटॉप {days} दिन से रीस्टार्ट नहीं हुआ"),
    "internet": ("{why}", "ఇంటర్నెట్ లేదు", "इंटरनेट नहीं है"),
    "startup": ("{n} apps start with Windows, which slows the start: switch off the ones you don't need",
                "విండోస్‌తో పాటు {n} యాప్స్ స్టార్ట్ అవుతున్నాయి, అందుకే స్టార్ట్ నెమ్మదిగా ఉంది: అవసరం లేనివి ఆఫ్ చేయండి",
                "Windows के साथ {n} ऐप्स शुरू होते हैं, इसलिए शुरू होने में देर लगती है: जो ज़रूरी नहीं उन्हें बंद कीजिए"),
}
PART_NAMES = {
    "virus protection": ("వైరస్ ప్రొటెక్షన్", "वायरस प्रोटेक्शन"), "apps": ("యాప్స్", "ऐप्स"), "audio": ("ఆడియో", "ऑडियो"),
    "files and drives": ("ఫైల్స్, డ్రైవ్స్", "फाइलें और ड्राइव"), "devices": ("డివైసెస్", "डिवाइस"), "command prompt": ("కమాండ్ ప్రాంప్ట్", "कमांड प्रॉम्प्ट"),
    "updates": ("అప్‌డేట్స్", "अपडेट"), "internet": ("ఇంటర్నెట్", "इंटरनेट"), "speed": ("వేగం", "स्पीड"), "security": ("వైరస్ ప్రొటెక్షన్", "वायरस प्रोटेक्शन"), "files": ("ఫైల్స్", "फाइलें"),
}


class Problem(str):
    """What's wrong, as English text, that can also be said in Telugu and Hindi and knows its fix."""

    key: str
    words: dict

    def __new__(cls, key: str, **words) -> Problem:
        out = super().__new__(cls, TEXT[key][0].format(**words))
        out.key, out.words = key, words
        return out

    def said(self, language: str | None = None) -> str:
        return TEXT[self.key][index(language)].format(**self.words)


def said(problem: str) -> str:
    return problem.said() if isinstance(problem, Problem) else problem


def part_name(name: str) -> str:
    i = index()
    return PART_NAMES[name][i - 1] if i and name in PART_NAMES else name


# ---- the fixes ----------------------------------------------------------------------------------------------

OK, FAILED, REFUSED = "ok", "failed", "refused"


@dataclass(frozen=True)
class Fix:
    do: tuple[str, str, str]  # "unmute the sound" (te / hi: as a noun, "సౌండ్ ఆన్ చేయడం")
    done: tuple[str, str, str]  # "the sound is on"
    run: Callable[[dict], Awaitable[str]]
    admin: bool = False  # Windows asks for permission first
    opens: bool = False  # only opens the right page


async def _powershell(script: str, timeout: float = 60, **args) -> str:
    from app.tools._shell import powershell

    try:
        return (await powershell("$ErrorActionPreference='SilentlyContinue';" + script, timeout=timeout, **args)).stdout.strip()
    except (TimeoutError, OSError):
        return ""


_AS_ADMIN = ("try { $p = Start-Process powershell -Verb RunAs -WindowStyle Hidden -Wait -PassThru -ErrorAction Stop "
             "-ArgumentList '-NoProfile','-NonInteractive','-EncodedCommand',$env:ARG_CODE; 'ran' } catch { 'refused' }")


async def _as_admin(script: str) -> bool:
    """Run one of this file's own scripts after Windows' permission window; False if it was refused."""
    code = base64.b64encode(script.encode("utf-16-le")).decode()
    return await _powershell(_AS_ADMIN, timeout=120, code=code) == "ran"


def _set_level(key: str, level: int | None) -> None:
    """Unmute the speaker or microphone; with `level`, also set it."""
    from comtypes import CLSCTX_ALL
    from pycaw.pycaw import IAudioEndpointVolume

    from app.desktop.app_volume import _com

    device = getattr(_com(), "GetSpeakers" if key == "speaker" else "GetMicrophone")()
    volume = getattr(device, "EndpointVolume", None)
    if volume is None:
        volume = device.Activate(IAudioEndpointVolume._iid_, CLSCTX_ALL, None).QueryInterface(IAudioEndpointVolume)
    volume.SetMute(0, None)
    if level is not None:
        volume.SetMasterVolumeLevelScalar(level / 100, None)


def _sound(key: str, level: int | None) -> Callable[[dict], Awaitable[str]]:
    async def run(words: dict) -> str:
        from app.tools import diagnostics

        await asyncio.to_thread(_set_level, key, level)
        now = (await asyncio.to_thread(diagnostics._levels)).get(key)
        return OK if now and not now["muted"] and (level is None or abs(now["level"] - level) <= 3) else FAILED
    return run


async def _definitions(words: dict) -> str:
    from app.tools import diagnostics

    exe = diagnostics._scanner()
    if exe is None:
        return FAILED
    await _powershell("& $env:ARG_EXE -SignatureUpdate | Out-Null", timeout=90, exe=str(exe))
    age = await _powershell("(Get-MpComputerStatus).AntivirusSignatureAge")
    return OK if age.isdigit() and int(age) <= 1 else FAILED


async def _scan(words: dict) -> str:
    from app.tools import diagnostics

    return OK if (await diagnostics.scan_for_viruses()).get("scanning") else FAILED


async def _close_stuck(words: dict) -> str:
    """Only programs that still don't respond: one that woke up meanwhile keeps its work."""
    left = await _powershell("$n = $env:ARG_NAMES -split '\\|'; $s = @(Get-Process -Name $n | ? { $_.MainWindowHandle -ne 0 -and -not $_.Responding });"
                             "$s | Stop-Process -Force; Start-Sleep -Milliseconds 1500;"
                             "@($s | ? { Get-Process -Id $_.Id }).Count", names="|".join(words.get("list", [])))
    return OK if left == "0" else FAILED


async def _dns(words: dict) -> str:
    from app.tools import health

    await _powershell("Clear-DnsClientCache; ipconfig /flushdns | Out-Null")
    await asyncio.sleep(2)
    got = await health._internet()
    return OK if got and got[1] else FAILED


async def _firewall(words: dict) -> str:
    if not await _as_admin("Set-NetFirewallProfile -All -Enabled True"):
        return REFUSED
    off = await _powershell("@(Get-NetFirewallProfile | ? { \"$($_.Enabled)\" -eq 'False' }).Count")
    return OK if off == "0" else FAILED


async def _audio_service(words: dict) -> str:
    if not await _as_admin("Start-Service AudioEndpointBuilder; Restart-Service Audiosrv -Force"):
        return REFUSED
    return OK if await _powershell("\"$((Get-Service Audiosrv).Status)\"") == "Running" else FAILED


async def _speaker_again(words: dict) -> str:
    from app.desktop import audio

    if not await _as_admin("Stop-Service Audiosrv -Force; Restart-Service AudioEndpointBuilder -Force; Start-Service Audiosrv"):
        return REFUSED
    for _ in range(5):
        await asyncio.sleep(SPEAKER_SETTLE)
        if await asyncio.to_thread(audio.speaker_works):
            return OK
    return FAILED


SPEAKER_SETTLE = 2.0
OLD_TEMP_DAYS = 7


def old_temp(delete: bool = False, folder: Path | None = None, now: float | None = None) -> int:
    """Bytes in files in Windows' temporary folder that nobody touched for a week; delete=True removes them (files in
    use stay)."""
    root, before, total = folder or Path(tempfile.gettempdir()), (now or time.time()) - OLD_TEMP_DAYS * 86400, 0
    for place, _dirs, names in os.walk(root, followlinks=False):
        for name in names:
            path = os.path.join(place, name)
            try:
                info = os.lstat(path)
                if max(info.st_mtime, info.st_ctime) >= before or os.path.islink(path):
                    continue
                if delete:
                    os.remove(path)
                total += info.st_size
            except OSError:
                continue
    return total


async def _temp(words: dict) -> str:
    return OK if await asyncio.to_thread(old_temp, True) > 0 else FAILED


def _page(page: str) -> Callable[[dict], Awaitable[str]]:
    async def run(words: dict) -> str:
        from app.tools import diagnostics

        return OK if (await diagnostics.open_settings(page)).get("opened") else FAILED
    return run


def _open(page: str, en: str) -> Fix:
    return Fix((f"open {en}", f"{en} ఓపెన్ చేయడం", f"{en} खोलना"), (f"opened {en}", f"{en} ఓపెన్ చేశాను", f"{en} खोल दिया"), _page(page), opens=True)


FIXES: dict[str, Fix] = {
    "muted": Fix(("unmute the sound", "సౌండ్ ఆన్ చేయడం", "आवाज़ चालू करना"), ("the sound is on", "సౌండ్ ఆన్ అయింది", "आवाज़ चालू है"), _sound("speaker", None)),
    "quiet": Fix(("set the volume to 40", "వాల్యూమ్ 40 చేయడం", "वॉल्यूम 40 करना"), ("the volume is 40", "వాల్యూమ్ 40 అయింది", "वॉल्यूम 40 है"), _sound("speaker", 40)),
    "mic_muted": Fix(("unmute the microphone", "మైక్ ఆన్ చేయడం", "माइक चालू करना"), ("the microphone is on", "మైక్ ఆన్ అయింది", "माइक चालू है"), _sound("microphone", None)),
    "mic_low": Fix(("turn the microphone up to 80", "మైక్ లెవెల్ 80 చేయడం", "माइक का लेवल 80 करना"), ("the microphone is at 80", "మైక్ లెవెల్ 80 అయింది", "माइक का लेवल 80 है"), _sound("microphone", 80)),
    "signatures": Fix(("update the virus definitions", "వైరస్ డెఫినిషన్స్ అప్‌డేట్ చేయడం", "वायरस डेफिनिशन अपडेट करना"),
                      ("the virus definitions are up to date", "వైరస్ డెఫినిషన్స్ అప్‌డేట్ అయ్యాయి", "वायरस डेफिनिशन अपडेट हो गई"), _definitions),
    "old_scan": Fix(("start a virus scan", "వైరస్ స్కాన్ స్టార్ట్ చేయడం", "वायरस स्कैन शुरू करना"),
                    ("the virus scan is running, I'll tell you the result", "వైరస్ స్కాన్ నడుస్తోంది, రిజల్ట్ చెప్తాను", "वायरस स्कैन चल रहा है, नतीजा बताऊँगा"), _scan),
    "stuck": Fix(("close {names}, where unsaved work is lost", "{names} మూసేయడం, సేవ్ చేయనిది పోతుంది", "{names} बंद करना, बिना सेव किया काम चला जाएगा"),
                 ("closed {names}", "{names} మూసేశాను", "{names} बंद कर दिया"), _close_stuck),
    "internet": Fix(("refresh the internet connection", "ఇంటర్నెట్ కనెక్షన్ రిఫ్రెష్ చేయడం", "इंटरनेट कनेक्शन रिफ्रेश करना"), ("the internet works again", "ఇంటర్నెట్ వచ్చింది", "इंटरनेट आ गया"), _dns),
    "full": Fix(("clear {temp} GB of old temporary files", "{temp} GB పాత టెంపరరీ ఫైల్స్ తీసేయడం", "{temp} GB पुरानी टेम्पररी फाइलें हटाना"),
                ("cleared the old temporary files", "పాత టెంపరరీ ఫైల్స్ తీసేశాను", "पुरानी टेम्पररी फाइलें हटा दीं"), _temp),
    "firewall": Fix(("turn the firewall on", "ఫైర్‌వాల్ ఆన్ చేయడం", "फ़ायरवॉल चालू करना"), ("the firewall is on", "ఫైర్‌వాల్ ఆన్ అయింది", "फ़ायरवॉल चालू है"), _firewall, admin=True),
    "audio_service": Fix(("restart the Windows audio service", "ఆడియో సర్వీస్ రీస్టార్ట్ చేయడం", "ऑडियो सर्विस रीस्टार्ट करना"),
                         ("the audio service is running", "ఆడియో సర్వీస్ నడుస్తోంది", "ऑडियो सर्विस चल रही है"), _audio_service, admin=True),
    "speaker_dead": Fix(("restart Windows' sound system", "విండోస్ సౌండ్ సిస్టమ్ రీస్టార్ట్ చేయడం", "Windows का साउंड सिस्टम रीस्टार्ट करना"),
                        ("the speaker works again", "స్పీకర్ మళ్ళీ పనిచేస్తోంది", "स्पीकर फिर से काम कर रहा है"), _speaker_again, admin=True),
    "protection_off": _open("virus", "Windows Security"), "threat": _open("virus", "Windows Security"),
    "audio_driver": _open("device manager", "Device Manager"), "device": _open("device manager", "Device Manager"),
    "mic_silent": _open("sound", "Sound settings"), "no_mic": _open("sound", "Sound settings"), "no_speaker": _open("sound", "Sound settings"),
    "restart": _open("update", "Windows Update"), "blue": _open("update", "Windows Update"), "crash": _open("apps", "Apps settings"),
    "startup": _open("startup apps", "Startup apps settings"),
}
FIXES["never_scanned"] = FIXES["old_scan"]
FIX_AT_MOST = 4

ASK = {
    "fix": ("I can {what}. Shall I?", "నేను చేయగలిగినవి: {what}. చేయమంటారా?", "मैं यह कर सकता हूँ: {what}. कर दूँ?"),
    "admin": ("Windows will ask for your permission.", "విండోస్ మీ పర్మిషన్ అడుగుతుంది.", "Windows आपकी अनुमति माँगेगा।"),
    "fixing": ("Fixing it now.", "ఇప్పుడే సరిచేస్తున్నాను.", "अभी ठीक करता हूँ।"), "done": ("Done: {what}.", "అయింది: {what}.", "हो गया: {what}."),
    "failed": ("This didn't work: {what}.", "ఇది కుదరలేదు: {what}.", "यह नहीं हो पाया: {what}."),
    "refused": ("Permission wasn't given, so I didn't: {what}.", "పర్మిషన్ ఇవ్వలేదు, కాబట్టి చేయలేదు: {what}.", "अनुमति नहीं मिली, इसलिए नहीं किया: {what}."),
    "left": ("Okay, I changed nothing.", "సరే, ఏమీ మార్చలేదు.", "ठीक है, कुछ नहीं बदला।"),
    "nothing": ("There's nothing I can fix by myself right now.", "ఇప్పుడు నేను సరిచేయగలిగింది ఏమీ లేదు.", "अभी ऐसा कुछ नहीं है जो मैं खुद ठीक कर सकूँ।"),
    "checking": ("Checking. This takes a few seconds.", "చెక్ చేస్తున్నాను, కొన్ని సెకన్లు పడుతుంది.", "देख रहा हूँ, कुछ सेकंड लगेंगे।"),
    "fine": ("Your laptop looks fine: {what}.", "మీ ల్యాప్‌టాప్ బాగుంది: {what}.", "आपका लैपटॉप ठीक है: {what}."),
    "part_fine": ("No problems with {what}.", "{what} లో సమస్యలు లేవు.", "{what} में कोई दिक्कत नहीं।"),
    "one": ("I found one problem:", "ఒక సమస్య ఉంది:", "एक दिक्कत मिली:"), "many": ("I found {n} problems.", "{n} సమస్యలు ఉన్నాయి.", "{n} दिक्कतें मिलीं।"),
    "more": ("And {n} more: ask me for the rest.", "ఇంకా {n} ఉన్నాయి.", "और {n} हैं।"), "also": ("Also, {what}.", "ఇంకా, {what}.", "और, {what}."),
    "unchecked": ("I couldn't check {what}.", "{what} చెక్ చేయలేకపోయాను.", "{what} नहीं देख पाया।"),
    "score": ("Health score: {score} out of 100.", "హెల్త్ స్కోర్: 100 కి {score}.", "हेल्थ स्कोर: 100 में से {score}।"), "others_fine": ("{what} {are} fine.", "మిగతావి బాగున్నాయి: {what}.", "बाकी ठीक हैं: {what}."),
}
JOIN = (" and ", ", ", " और ")


def text(key: str, **words) -> str:
    return ASK[key][index()].format(**words)


def joined(items: list[str]) -> str:
    if len(items) > 1 and not index():
        return ", ".join(items[:-1]) + " and " + items[-1]
    return ", ".join(items)


FOUND: dict = {"at": 0.0, "problems": []}  # of the last check, for "fix the problems"
WAITING: dict = {"at": 0.0, "asked": "", "fixes": []}  # "Shall I?", until the answer


def fixable(problems: list[str]) -> list[tuple[str, dict]]:
    """The fixes for these, the real ones; only when there is none, the first page worth opening."""
    real: dict[str, dict] = {}
    pages: dict[str, dict] = {}
    for p in problems:
        if not isinstance(p, Problem) or p.key not in FIXES or (p.key == "full" and not p.words.get("temp")):
            continue
        (pages if FIXES[p.key].opens else real).setdefault(p.key, p.words)
    return list(real.items())[:FIX_AT_MOST] or list(pages.items())[:1]


def ask(problems: list[str]) -> str:
    """Remember the fixes and the question for them ('' when there's nothing to offer)."""
    FOUND.update(at=time.monotonic(), problems=list(problems))
    fixes = fixable(problems)
    if not fixes:
        WAITING.update(at=0.0, asked="", fixes=[])
        return ""
    what = joined([FIXES[key].do[index()].format(**words) for key, words in fixes])
    question = text("fix", what=what)
    if any(FIXES[key].admin for key, _ in fixes):
        question = f"{text('admin')} {question}"
    WAITING.update(at=time.monotonic(), asked=question, fixes=fixes)
    return question


def waiting(last_said: str) -> bool:
    """Was the question just asked? Only then is "yes" for it."""
    return bool(WAITING["fixes"]) and time.monotonic() - WAITING["at"] <= ASK_WITHIN and WAITING["asked"] in (last_said or "")


def ask_again() -> str | None:
    """"Fix the problems": the question for what the last check found; None if there was no check lately."""
    if time.monotonic() - FOUND["at"] > REMEMBER or not FOUND["at"]:
        return None
    return ask(FOUND["problems"]) or text("nothing")


async def fix(fixes: list[tuple[str, dict]] | None = None) -> dict:
    """Do the fixes that were agreed to, look again, and say what really happened."""
    todo = WAITING["fixes"] if fixes is None else fixes
    WAITING.update(at=0.0, asked="", fixes=[])
    if not todo:
        return {"summary": text("nothing"), "fixed": [], "not_fixed": []}
    i, results = index(), {OK: [], FAILED: [], REFUSED: []}
    for key, words in todo:  # one after the other: two permission windows at once would confuse
        try:
            got = await FIXES[key].run(words)
        except Exception:
            log.exception("the fix for %s failed", key)
            got = FAILED
        log.info("fix %s: %s", key, got)
        results[got].append((FIXES[key].done if got == OK else FIXES[key].do)[i].format(**words))
    said_parts = [text(name, what="; ".join(results[got])) for got, name in ((OK, "done"), (FAILED, "failed"), (REFUSED, "refused"))
                  if results[got]]
    return {"summary": " ".join(said_parts), "fixed": results[OK], "not_fixed": results[FAILED] + results[REFUSED]}


async def fix_laptop() -> dict:
    """For the AI's tool: after its own yes, the fixes for what the last check found."""
    if time.monotonic() - FOUND["at"] > REMEMBER or not FOUND["at"]:
        return {"error": "Nothing was checked yet. Use check_laptop first, then ask about its fixes."}
    return await fix(fixable(FOUND["problems"]))
