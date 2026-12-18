"""AI Lite's brain for simple commands, before Gemini (Jai Surya; AI Lite: jaisuryakunchala/ai-lite).

AI Lite runs a small model on this laptop (Ollama, "ailite-brain") behind POST /v1/brain: "set an alarm for 7",
"రేపు వాతావరణం ఎలా ఉంది" -> one tool call in about a second, with no Gemini request, and it works offline.
This is AI Lite's own BrainFirst (brain/jarvis_client.py) with Jarvis-side checks added:

- It answers only on the laptop, one request at a time, never for a tool that asks first, never while Windows is
  locked, and the tool runs through Jarvis's own runner (argument checks, send limits, activity log).
- Jarvis checks the brain's choice before running it (measured mistakes, 16 Dec): the tool must match what
  was said ("how are you" had opened the browser), and a volume / brightness level must be a number that was
  said ("volume నలభైకి పెట్టు", 40, became 100). Anything else goes to Gemini, as if this step weren't here.
- Online, Gemini goes first while it's healthy (it's faster than the brain); when it hits its limit, fails or is
  slow, the brain answers simple commands first for two minutes. Offline (OfflineFallbackBrain): after the basic
  offline commands, the brain is asked before giving up, and the result is said with a fixed sentence.

Setup: in Jarvis's .env AILITE_URL and AILITE_KEY (a key from AI Lite's API keys page), and AI
Lite's backend folder in AILITE_BACKEND, so Jarvis starts AI Lite's server itself (hidden) when it isn't running.
AILITE_BRAIN=off switches this step off. AI Lite closed or slow: Gemini, at once.
"""

from __future__ import annotations

import asyncio
import json
import logging
import os
import re
import urllib.error
import urllib.request

log = logging.getLogger(__name__)

TIMEOUT = 6.0  # online: Gemini takes ~1-1.5 s, so a slow brain isn't worth waiting for
OFFLINE_TIMEOUT = 15.0  # offline there's nothing faster: allow a cold model load (~6.5 s measured)
# Online, Gemini goes first (warm brain ~2 s vs Gemini ~1-1.5 s, measured 17 Dec). When Gemini struggles (its
# limit, an error, a turn over SLOW_TURN) the brain answers simple commands first for STRUGGLE_FOR seconds.
SLOW_TURN = 8.0
STRUGGLE_FOR = 120.0

# What must be said for the brain's tool to be believed (lower-case; English, Telugu, Hindi, Hinglish).
SAID_FOR = {
    "open_app": r"open|launch|start|fire up|run |ఓపెన్|తెరువు|खोल|ओपन|chalu|kholo|khol",
    "open_website": r"open|go to|ఓపెన్|खोल|ओपन|\.com|\.in|site|website",
    "switch_to_app": r"switch|go to|show|మార్చు|स्विच",
    "close_app": r"close|quit|exit|క్లోజ్|మూసి|बंद",
    "play_youtube": (r"play|youtube|song|video|put on|listen|vinipinchu|bajao|baja|lagao|chalao|watch|pettu|sunao"
                    r"|పెట్టు|ప్లే|పాట|వినిపించు|चला|गाना|बजा|सुना|लगा"),
    "web_search": r"search|serch|google|find|look up|dhundo|vethuku|వెతుకు|సెర్చ్|खोज|सर्च",
    "get_weather": (r"weather|rain|temperature|hot|cold|humid|umbrella|forecast|mausam|baarish|barish|garmi|thand"
                   r"|వెదర్|వాతావరణ|వర్షం|వాన|ఎండ|చలి|ఉక్క|మౌసమ|मौसम|बारिश|गर्मी|ठंड"),
    "get_news": r"news|headlines|happening|khabar|khabr|samachar|varthalu|vartalu|వార్త|న్యూస్|खबर|समाचार|न्यूज़",
    "set_alarm": r"alarm|wake|lepu|utha|jaga|అలార|లేపు|अलार्म|जगा|उठा",
    "set_reminder": r"remind|reminder|గుర్తు|రిమైండ్|याद|रिमाइंड",
    "list_reminders": r"remind|alarm|గుర్తు|రిమైండ|అలార|याद|रिमाइंड|अलार्म",
    "set_volume": r"volume|sound|వాల్యూమ్|సౌండ్|आवाज|वॉल्यूम|साउंड",
    "change_volume": r"volume|sound|louder|quieter|loud|వాల్యూమ్|సౌండ్|आवाज|वॉल्यूम|साउंड",
    "toggle_mute": r"mute|మ్యూట్|म्यूट",
    "set_brightness": r"bright|screen|బ్రైట్|ब्राइट|रोशनी",
    "change_brightness": r"bright|dim|screen|బ్రైట్|ब्राइट|रोशनी",
    "add_note": r"note|నోట్|नोट|write down|రాసుకో",
    "add_todo": r"to ?do|task|list|టు ?డు|टू ?डू|काम",
    "list_todos": r"to ?do|task|టు ?డు|टू ?डू",
    "take_screenshot": r"screenshot|screen ?shot|స్క్రీన్‌?షాట్|स्क्रीनशॉट",
    "lock_screen": r"lock|లాక్|लॉक",
    "set_bluetooth": r"bluetooth|బ్లూటూత్|ब्लूटूथ",
    "find_file": r"find|file|folder|search|ఫైల్|వెతుకు|फ़ाइल|फाइल|खोज",
    "remember": r"remember|గుర్తుంచు|याद रख",
    "recall": r"remember|what did i|నేను చెప్పిన|याद",
}
LEVEL_ARGS = {"set_volume": "level", "set_brightness": "level", "change_volume": "by", "change_brightness": "by"}
# Numbers said as words (kept the same as AI Lite's brain.py): "volume నలభైకి పెట్టు" is 40.
LEVEL_WORDS = {
    "ten": 10, "twenty": 20, "thirty": 30, "forty": 40, "fifty": 50, "sixty": 60, "seventy": 70, "eighty": 80,
    "ninety": 90, "hundred": 100, "half": 50, "zero": 0,
    "పది": 10, "ఇరవై": 20, "ముప్పై": 30, "ముప్ఫై": 30, "నలభై": 40, "యాభై": 50, "అరవై": 60, "డెబ్బై": 70,
    "ఎనభై": 80, "తొంభై": 90, "వంద": 100, "నూరు": 100, "సగం": 50, "సున్నా": 0,
    "दस": 10, "बीस": 20, "तीस": 30, "चालीस": 40, "पचास": 50, "साठ": 60, "सत्तर": 70, "अस्सी": 80, "नब्बे": 90,
    "सौ": 100, "आधा": 50, "das": 10, "bees": 20, "tees": 30, "chalis": 40, "pachas": 50, "pachaas": 50, "sau": 100,
    "aadha": 50, "sagam": 50,
}
FULL = r"\b(?:full|max|maximum|fullu)\b|పూర్తి|ఫుల్|फुल|पूरा"


def levels_said(text: str) -> set[int]:
    said = {int(n) for n in re.findall(r"\d+", text)}
    for word in re.findall(r"[\w\u0C00-\u0C7F\u0900-\u097F]+", text.lower()):
        said.update(v for name, v in LEVEL_WORDS.items() if word.startswith(name))
    if re.search(FULL, text, re.IGNORECASE):
        said.add(100)
    return {n for n in said if 0 <= n <= 100}


def brain_enabled() -> bool:
    return bool(os.environ.get("AILITE_KEY")) and os.environ.get("AILITE_BRAIN", "on").strip().lower() not in (
        "off", "0", "false", "no")


def ask_brain(text: str, timeout: float = TIMEOUT) -> dict | None:
    """{"tool": ..., "args": {...}} for a simple command, or None (not simple, AI Lite closed, no key)."""
    url = os.environ.get("AILITE_URL", "http://127.0.0.1:8000").rstrip("/") + "/v1/brain"
    key = os.environ.get("AILITE_KEY", "")
    if not key or not text.strip() or not url.startswith(("http://", "https://")):
        return None
    req = urllib.request.Request(  # noqa: S310 (http(s) only, checked above)
        url, data=json.dumps({"text": text[:500]}).encode(),
        headers={"Authorization": f"Bearer {key}", "Content-Type": "application/json"})
    try:
        with urllib.request.urlopen(req, timeout=timeout) as r:  # noqa: S310
            data = json.loads(r.read())
    except (urllib.error.URLError, TimeoutError, ValueError, OSError):
        return None
    if not isinstance(data, dict) or data.get("tool") in (None, "none"):
        return None
    args = data.get("args") or {}
    return {"tool": data["tool"], "args": args if isinstance(args, dict) else {}}


CHAT_TIMEOUT = 25.0  # the laptop's model, maybe loading cold (~6.5 s) before a short answer
# Languages the laptop's model speaks well enough (18 Dec, qwen3.5:4b: English and Hindi fine in ~9-12 s; its Telugu
# was words that meant nothing, so Telugu keeps the plain "the online AI is out" message).
LOCAL_CHAT_LANGUAGES = {"en", "hi"}
LOCAL_MODEL = os.environ.get("AILITE_LOCAL_MODEL", "ollama")  # AI Lite's provider on this laptop
CHAT_RULES = ("You are Jarvis, {owner}'s voice assistant on their laptop. The online AI is out right now (no internet "
              "or today's free limit used up), so you are the small model on the laptop. Reply in {language}, in one "
              "or two short spoken sentences, no markdown, no lists. You can't do anything on the laptop now: if "
              "asked to, never say it is done; say quick commands still work and the rest will after the online AI "
              "is back.")


def ask_local_chat(text: str, language: str = "English", owner: str = "the owner",
                   timeout: float = CHAT_TIMEOUT) -> str | None:
    """A short spoken answer from AI Lite's model on this laptop (no tools), or None."""
    url = os.environ.get("AILITE_URL", "http://127.0.0.1:8000").rstrip("/") + "/v1/chat/completions"
    key = os.environ.get("AILITE_KEY", "")
    if not key or not text.strip() or not url.startswith(("http://", "https://")):
        return None
    body = {"model": LOCAL_MODEL, "max_tokens": 60, "messages": [  # ~3 words a second on the laptop: keep it short
        {"role": "system", "content": CHAT_RULES.format(owner=owner, language=language)},
        {"role": "user", "content": text[:500]}]}
    req = urllib.request.Request(  # noqa: S310 (http(s) only, checked above)
        url, data=json.dumps(body).encode(),
        headers={"Authorization": f"Bearer {key}", "Content-Type": "application/json"})
    try:
        with urllib.request.urlopen(req, timeout=timeout) as r:  # noqa: S310
            data = json.loads(r.read())
        reply = (data["choices"][0]["message"].get("content") or "").strip()
    except (urllib.error.URLError, TimeoutError, ValueError, OSError, KeyError, IndexError, TypeError):
        return None
    reply = re.sub(r"<think>.*?</think>", "", reply, flags=re.S).strip()  # thinking models: only the answer
    return reply[:400] or None


def server_up(timeout: float = 2.0) -> bool:
    url = os.environ.get("AILITE_URL", "http://127.0.0.1:8000").rstrip("/") + "/health"
    try:
        with urllib.request.urlopen(url, timeout=timeout) as r:  # noqa: S310 (our own setting)
            return r.status == 200
    except (urllib.error.URLError, TimeoutError, OSError):
        return False


def server_env() -> dict[str, str]:
    """The environment for AI Lite's server: Jarvis's without Jarvis's own .env settings. AI Lite reads its own
    settings, and names like AILITE_HOME (its data folder) or GEMINI_API_KEY (Jarvis's key and quota) would
    otherwise override them: started with AILITE_HOME set, it used an empty database and refused Jarvis's key."""
    try:
        from dotenv import dotenv_values

        mine = set(dotenv_values(".env"))
    except Exception:
        mine = set()
    return {k: v for k, v in os.environ.items() if k not in mine and not k.startswith("AILITE_")}


def ensure_server(wait: float = 30.0) -> bool:
    """AI Lite's server running? If not and AILITE_BACKEND names its backend folder, start it hidden (no window, its
    output in <data dir>/ailite-server.log) and wait for it. Returns whether it's up."""
    import subprocess
    import sys
    import time
    from pathlib import Path

    if server_up():
        return True
    folder = os.environ.get("AILITE_BACKEND", "").strip()
    if not folder:
        return False
    backend = Path(folder)
    python = backend / ".venv" / ("Scripts/python.exe" if sys.platform == "win32" else "bin/python")
    if not (backend / "app" / "main.py").exists() or not python.exists():
        log.warning("AILITE_BACKEND %s isn't AI Lite's backend folder (app/main.py and .venv)", backend)
        return False
    from urllib.parse import urlparse

    from app.tools._shell import data_dir

    port = str(urlparse(os.environ.get("AILITE_URL", "http://127.0.0.1:8000")).port or 8000)
    out = open(data_dir() / "ailite-server.log", "ab")  # noqa: SIM115 (the server keeps it)
    subprocess.Popen([str(python), "-m", "uvicorn", "app.main:app", "--host", "127.0.0.1", "--port", port],
                     cwd=backend, stdout=out, stderr=subprocess.STDOUT, stdin=subprocess.DEVNULL,
                     env=server_env(), creationflags=getattr(subprocess, "CREATE_NO_WINDOW", 0))
    log.info("started AI Lite's server from %s", backend)
    deadline = time.monotonic() + wait
    while time.monotonic() < deadline:
        if server_up():
            return True
        time.sleep(1)
    log.warning("AI Lite's server didn't answer within %.0f s (see ailite-server.log)", wait)
    return False


def believable(call: dict, text: str) -> str | None:
    """None if the brain's choice fits what was said; else why not (then Gemini decides)."""
    tool, args, said = call["tool"], call.get("args") or {}, text.lower()
    need = SAID_FOR.get(tool)
    if need is None:
        return f"{tool} isn't one the brain answers alone"
    if not re.search(need, said):
        return f"{tool} doesn't fit what was said"
    if tool in LEVEL_ARGS:  # a level must be a number that was said ("నలభై" -> 100 happened)
        value = args.get(LEVEL_ARGS[tool])
        numbers = levels_said(said)
        if tool.startswith("set_") and (not isinstance(value, (int, float)) or int(value) not in numbers):
            return f"the level {value!r} isn't a number that was said"
        stepped = isinstance(value, (int, float)) and abs(int(value)) in numbers
        if tool.startswith("change_") and numbers and not stepped:
            return f"the step {value!r} isn't the number that was said"
    return None


class AILiteFirst:
    """Jarvis brain wrapper: AI Lite's brain for a simple command, the real brain (Gemini) otherwise."""

    def __init__(self, primary, ask=None, clock=None, chat=None) -> None:
        import time

        self.primary = primary
        self.ask = ask or ask_brain
        self.chat = chat or ask_local_chat
        self.clock = clock or time.monotonic
        self._struggling_until = 0.0

    def gemini_struggling(self) -> bool:
        try:
            from app.agents.gemini import out_for_now

            if out_for_now():  # today's free requests used up: the brain first for as long as that lasts
                return True
        except Exception:
            pass
        return self.clock() < self._struggling_until

    def warm_up(self) -> None:
        """Start AI Lite if it isn't running (AILITE_HOME), then load the brain model, in a thread, so the first
        real command doesn't wait for either."""
        import threading

        def go() -> None:
            ensure_server()
            self.ask("hello", OFFLINE_TIMEOUT)

        threading.Thread(target=go, name="ailite-warm", daemon=True).start()

    def __getattr__(self, name: str):  # memory, llm, announce, stop_background, ... stay the real brain's
        return getattr(self.primary, name)

    def opening(self, ctx):
        return self.primary.opening(ctx)

    async def summarize(self, ctx, history):
        return await self.primary.summarize(ctx, history)

    async def respond(self, ctx, history, user_text: str):
        if self.gemini_struggling():  # Gemini at its limit / failing / slow lately: the brain first
            reply = None
            try:
                reply = await self._brain_reply(ctx, user_text, online=True)
            except Exception:
                log.exception("AI Lite brain step failed; using Gemini")
            if reply:
                yield reply
                return
        started, first = self.clock(), True
        async for out in self.primary.respond(ctx, history, user_text):
            if first and isinstance(out, str):
                first = False
                down = self._note_gemini(out, self.clock() - started)
                if down:  # "too many requests" for THIS command too: the brain may still do it
                    try:
                        rescued = await self._brain_reply(ctx, user_text, online=False)
                    except Exception:
                        log.exception("AI Lite brain step failed")
                        rescued = None
                    rescued = rescued or await self._chat_reply(ctx, user_text)  # not a command: it talks
                    if rescued:
                        yield rescued
                        return
            yield out

    def _note_gemini(self, first_reply: str, seconds: float) -> bool:
        """Remember a struggling Gemini; True when this reply was 'too many requests' / 'can't reach the AI'."""
        try:
            from app.desktop.offline import _ai_down_messages

            down = first_reply.strip() in _ai_down_messages()
        except Exception:
            down = False
        if down or seconds > SLOW_TURN:
            if not self.gemini_struggling():
                log.info("Gemini %s: AI Lite's brain goes first for %.0f s", "is down / at its limit" if down
                         else f"took {seconds:.0f} s", STRUGGLE_FOR)
            self._struggling_until = self.clock() + STRUGGLE_FOR
        return down

    async def offline_reply(self, ctx, user_text: str) -> str | None:
        """No internet: the brain on this laptop, said with a fixed sentence (no Gemini)."""
        try:
            reply = await self._brain_reply(ctx, user_text, online=False)
        except Exception:
            log.exception("AI Lite brain step failed offline")
            reply = None
        return reply or await self._chat_reply(ctx, user_text)

    async def _chat_reply(self, ctx, user_text: str) -> str | None:
        """No online AI (no internet, or its free limit used up) and not a command the brain can run: the laptop's
        model answers in words, so Jarvis still talks instead of only saying the AI is out. Never a claim of an
        action: nothing was done."""
        if not brain_enabled() or ctx.direction != "local" or getattr(ctx, "task", None):
            return None
        if (ctx.language or "en-IN")[:2] not in LOCAL_CHAT_LANGUAGES:
            return None
        from app.desktop import offline, whatsapp_local

        if whatsapp_local.parse(user_text) or offline.understands(user_text):
            return None  # Jarvis can do this one without any AI (OfflineFallbackBrain): don't say it can't
        from app.agents.coordinator import LANGUAGE_NAMES, bare_ok_to_a_request, claims_action

        language = LANGUAGE_NAMES.get(ctx.language or "en-IN", "English")
        owner = getattr(self.primary, "owner_name", "") or "the owner"
        reply = await asyncio.to_thread(self.chat, user_text, language, owner)
        if not reply:
            return None
        if claims_action(reply) or bare_ok_to_a_request(reply, user_text):
            log.info("AI Lite local model: %r -> %r not used (claims something was done)", user_text, reply[:80])
            return None
        log.info("AI Lite local model answered: %s", user_text)
        return reply

    # -- when the brain may answer ------------------------------------------------------------------------

    def _may_answer(self, ctx, user_text: str) -> bool:
        if not brain_enabled() or ctx.direction != "local" or getattr(ctx, "task", None):
            return False
        from app.agents.instant import single_request

        if not single_request(user_text):  # several steps: Gemini plans them
            return False
        p = self.primary
        get_pending = getattr(p, "_get_pending", None)
        if callable(get_pending) and get_pending(ctx.call_id):  # "yes" to a question Gemini asked
            return False
        inbox = getattr(p, "_inboxes", {}).get(ctx.call_id)
        if inbox is not None and not inbox.closed:  # a request is still running: it joins that one
            return False
        try:
            from app.agents.clock_answers import clock_answer

            clock = p.clock() if callable(getattr(p, "clock", None)) else None
            if clock and clock_answer(user_text, ctx.language, clock, getattr(p, "owner_address", None)):
                return False  # "what's the time": Jarvis answers that itself
        except Exception:
            log.debug("clock check skipped", exc_info=True)
        return True

    def _find_tool(self, name: str):
        p = self.primary
        coordinator = getattr(p, "coordinator", None)
        if coordinator is not None and name in getattr(coordinator, "tools", {}) and not name.startswith("ask_"):
            return coordinator, coordinator.tools[name]
        all_agents = getattr(p, "_all_agents", None)
        for agent in (all_agents() if callable(all_agents) else []):
            tools = getattr(agent, "tools", {})
            if name in tools and callable(getattr(agent, "_execute", None)):
                return agent, tools[name]
        return None, None

    @staticmethod
    async def _laptop_locked(ctx) -> bool:
        if getattr(ctx, "from_number", None) != "local":
            return False
        try:
            from app.tools._shell import session_locked

            return bool(await asyncio.to_thread(session_locked))
        except Exception:
            return True

    async def _brain_reply(self, ctx, user_text: str, *, online: bool) -> str | None:
        if not self._may_answer(ctx, user_text) or await self._laptop_locked(ctx):
            return None
        limit = TIMEOUT if online else OFFLINE_TIMEOUT
        try:
            call = await asyncio.wait_for(asyncio.to_thread(self.ask, user_text, limit), timeout=limit + 1)
        except TimeoutError:
            return None
        if not call:
            return None
        why_not = believable(call, user_text)
        if why_not:
            log.info("AI Lite brain: %s -> %s %s not used (%s)", user_text, call["tool"], call.get("args"), why_not)
            return None
        runner, tool = self._find_tool(call["tool"])
        if tool is None or getattr(tool, "confirm", None):  # unknown here, or needs a yes: Gemini asks
            return None
        from app.agents.base import ToolCall

        tool_call = ToolCall(id="ailite-brain", name=call["tool"], args=dict(call["args"]))
        log.info("AI Lite brain, no Gemini call for choosing: %s -> %s %s", user_text, tool_call.name, tool_call.args)
        result = await runner._execute(tool_call)
        if online and isinstance(result, dict) and result.get("error"):
            # 18 Dec: "Now open chat." -> open_app 'Chat' -> "Sorry, that didn't work". The main AI may know better.
            log.info("AI Lite brain: %s failed (%s); the main AI tries", tool_call.name, str(result["error"])[:80])
            return None
        return await self._say(ctx, user_text, tool_call, result, online=online)

    async def _say(self, ctx, user_text: str, tool_call, result, *, online: bool) -> str:
        from app.agents.instant import DONE, instant_reply

        language = ctx.language or "en-IN"
        fixed = instant_reply([(tool_call, result)], language)
        if fixed:
            return fixed
        if isinstance(result, dict) and result.get("error"):
            return f"Sorry, that didn't work: {result['error']}"
        llm = (getattr(self.primary, "call_llm", None) or getattr(self.primary, "llm", None)) if online else None
        if llm is not None:
            try:
                from app.agents.base import LLMMessage
                from app.agents.coordinator import LANGUAGE_NAMES

                prompt = (f"You are Jarvis, a voice assistant. The user said: {user_text!r}. The {tool_call.name} "
                          f"tool was run and returned:\n{json.dumps(result, ensure_ascii=False, default=str)[:4000]}"
                          f"\n\nTell the user the outcome in one or two short spoken sentences in "
                          f"{LANGUAGE_NAMES.get(language, 'English')}. No markdown. Don't mention tools.")
                response = await llm.generate(system="Reply as Jarvis.",
                                              messages=[LLMMessage(role="user", content=prompt)], tools=[])
                if response.text.strip():
                    return response.text.strip()
            except Exception:
                log.debug("wording the brain's result failed", exc_info=True)
        return DONE.get(language, "Done.")
