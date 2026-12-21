"""Tool search for the laptop Coordinator (Hemanth, GAIA plan #4; Jai Surya since 19 Dec).

The laptop Coordinator has every tool of the laptop, daily and communication agents (~150). Each Gemini call gets:

  core tools      always: confirm_action, find_tool, run_tool, contacts, memory and the plainest commands (CORE_TOOLS)
  hinted tools    the few the owner's words point to, in English, Telugu or Hindi (app/agents/tool_words.py), and with
                  them their know-how (GUIDES), so the instructions stay short
  matched tools   up to three more by plain word matching over names and descriptions, for what the hints don't know
  found tools     tools the model looked up with find_tool (or used) earlier in this request

No AI call is made to choose. find_tool is the fallback: what it finds is declared on the next step. run_tool runs a
found tool by name; a tool that needs the owner's OK is never run through it (the model must call it directly, so the
usual "Should I...?" question still comes first).
"""

from __future__ import annotations

import json
import re
from collections.abc import Callable
from typing import Any

from app.agents import recent
from app.agents.base import LLM, LLMMessage, Tool, ToolCall, params
from app.agents.tool_words import LONG_JOB, guides, hinted

# Always declared. Everything else is matched or looked up.
CORE_TOOLS = frozenset({
    "confirm_action", "find_tool", "run_tool",
    "find_contact", "remember", "recall",
    # the most common one-step commands
    "open_app", "close_app", "switch_to_app", "open_website", "web_search", "play_youtube", "find_file", "open_file",
})
HINTED = 12  # tools the words point to, per step
MATCHED = 3  # more of them by word matching
MATCH_SCORE = 2  # a name word (3) or two description words: one shared word is noise
FOUND = 5  # results of one find_tool call

_WORD = re.compile(r"[a-z0-9]+")
_JOINED = {"wi-fi": "wifi", "to-do": "todo", "to do": "todo", "e-mail": "email", "screen shot": "screenshot",
           "you tube": "youtube", "blue tooth": "bluetooth"}
_SAME = {  # words people say -> the words the descriptions use
    "mail": "email", "mails": "email", "gmail": "email", "inbox": "email",
    "meeting": "calendar", "meetings": "calendar", "schedule": "calendar", "appointment": "calendar",
    "agenda": "calendar", "event": "calendar", "events": "calendar",
    "task": "todo", "tasks": "todo", "todos": "todo", "notes": "note", "jot": "note",
    "dim": "brightness", "brighter": "brightness", "darker": "brightness", "bright": "brightness",
    "unmute": "mute", "silence": "mute", "headlines": "news", "screenshot": "screenshot",
    "capture": "screenshot", "telegram": "phone", "mobile": "phone", "routines": "routine",
    "wireless": "wifi", "internet": "wifi", "reminders": "reminder", "alarms": "alarm",
    "windows": "app", "apps": "app", "files": "file", "folder": "file", "pdf": "file",
}
# Telugu / Hindi: these are mostly English words written in Telugu or Hindi script. Matched as part of
# a word, so "బ్లూటూత్‌ని" still counts. Anything not here falls back to find_tool.
_NATIVE = {
    "బ్లూటూత్": "bluetooth", "వైఫై": "wifi", "వై-ఫై": "wifi", "స్క్రీన్‌షాట్": "screenshot",
    "స్క్రీన్ షాట్": "screenshot", "స్క్రీన్షాట్": "screenshot", "బ్రైట్‌నెస్": "brightness",
    "బ్రైట్నెస్": "brightness", "వెలుతురు": "brightness", "మ్యూట్": "mute", "లాక్": "lock",
    "స్క్రీన్": "screen", "నోట్": "note", "టుడూ": "todo", "టు-డూ": "todo", "న్యూస్": "news",
    "వార్తలు": "news", "ఫోన్": "phone", "క్యాలెండర్": "calendar", "మీటింగ్": "calendar",
    "రొటీన్": "routine", "రిమైండర్": "reminder", "మెయిల్": "email", "ఫైల్": "file",
    "డౌన్‌లోడ్": "download", "డౌన్లోడ్": "download",
    "ब्लूटूथ": "bluetooth", "वाईफाई": "wifi", "वाई-फाई": "wifi", "वाईफ़ाई": "wifi",
    "स्क्रीनशॉट": "screenshot", "स्क्रीन शॉट": "screenshot", "ब्राइटनेस": "brightness",
    "रोशनी": "brightness", "म्यूट": "mute", "लॉक": "lock", "स्क्रीन": "screen", "नोट": "note",
    "टूडू": "todo", "टू-डू": "todo", "न्यूज़": "news", "न्यूज": "news", "खबर": "news",
    "समाचार": "news", "फ़ोन": "phone", "फोन": "phone", "कैलेंडर": "calendar", "मीटिंग": "calendar",
    "रूटीन": "routine", "रिमाइंडर": "reminder", "मेल": "email", "फ़ाइल": "file", "फाइल": "file",
    "डाउनलोड": "download",
}
# Extra words for tools whose description is mostly short words ("Is Wi-Fi on?"): counted 2x.
EXTRA_WORDS = {"radio_status": "wifi bluetooth status connected"}
_STOP = frozenset("""a an the to of and or for in on at by with from my me i you your it its is are be
please can could would will just now some any this that these those what whats which who how do does
did e g eg up down off out into than then so as if when owner owner's assistant use only one all
set get turn time times day days today tomorrow""".split())


def is_agent(name: str) -> bool:
    """ask_web_agent, not ask_ai_website (that one was sent with every request, and find_tool couldn't find it)."""
    return name.startswith("ask_") and name.endswith("_agent")


def words(text: str) -> list[str]:
    text = (text or "").lower()
    plain = text.replace("‌", "")  # Telugu/Hindi zero-width joiners vary between keyboards
    native = [en for word, en in _NATIVE.items() if word.replace("‌", "") in plain]
    text = " ".join([text, *native])
    for phrase, joined in _JOINED.items():
        text = text.replace(phrase, joined)
    out = []
    for w in _WORD.findall(text):
        w = _SAME.get(w, w)
        if w in _STOP or len(w) < 2:
            continue
        if len(w) > 4 and w.endswith("s") and not w.endswith("ss"):
            w = _SAME.get(w[:-1], w[:-1])
        out.append(w)
    return out


class ToolIndex:
    """Plain word matching over tool names (counted 3x) and descriptions."""

    def __init__(self, tools: dict[str, Tool], skip: frozenset[str] = CORE_TOOLS,
                 spare: frozenset[str] = frozenset()) -> None:
        self.tools = tools
        self.spare = spare  # ask_..._agent of agents whose tools are all here: shown only for a long job
        self._bags: dict[str, dict[str, int]] = {}
        for name, tool in tools.items():
            if name in skip or is_agent(name):  # agents are always declared
                continue
            bag: dict[str, int] = {}
            for w in words(name.replace("_", " ")):
                bag[w] = bag.get(w, 0) + 3
            for w in set(words(EXTRA_WORDS.get(name, ""))):
                bag[w] = bag.get(w, 0) + 2
            for w in set(words(tool.description)):
                bag[w] = bag.get(w, 0) + 1
            self._bags[name] = bag

    def search(self, query: str, limit: int = FOUND, min_score: int = 1) -> list[str]:
        asked = set(words(query))
        scored = [(sum(bag.get(w, 0) for w in asked), name) for name, bag in self._bags.items()]
        ranked = sorted(scored, key=lambda s: (-s[0], s[1]))
        return [name for score, name in ranked if score >= min_score][:limit]


def _request_text(messages: list[LLMMessage]) -> str:
    """What the owner said in this request: the latest user texts, without the Context JSON."""
    said = [m.content.split("\n\nContext:", 1)[0] for m in messages if m.role == "user" and m.content]
    return " ".join(said[-2:])  # the request, plus an inbox note or a follow-up if there is one


def _used_or_found(messages: list[LLMMessage]) -> set[str]:
    names: set[str] = set()
    for m in messages:
        for call in m.tool_calls:
            names.add(call.name)
            if call.name == "run_tool" and isinstance(call.args.get("name"), str):
                names.add(call.args["name"])
        if m.role == "tool" and m.name == "find_tool":
            try:
                names.update(t["name"] for t in json.loads(m.content).get("tools", []))
            except (ValueError, TypeError, KeyError, AttributeError):
                pass
    return names


def choose(declarations: list[dict], messages: list[LLMMessage], index: ToolIndex) -> list[dict]:
    """The declarations to send on this step: core + matched + found/used in this request."""
    said = _request_text(messages)
    hints = [n for n in hinted(said, _working_in(messages)) if n in index.tools][:HINTED]
    used = _used_or_found(messages)
    asked = next((m.content for m in reversed(messages) if m.role == "assistant" and m.content), "").rstrip()
    if recent.points_back(said) or asked.endswith(("?", "？")):  # (an answer, as in a quiz)
        # "do the same for Ravi", "make it 7": the tools of just now
        used |= set(recent.tools())
    keep = set(CORE_TOOLS) | set(hints) | set(index.search(said, MATCHED, MATCH_SCORE)) | used
    if LONG_JOB.search(said):
        keep |= index.spare
    return [d for d in declarations if d["name"] in keep
            or (is_agent(d["name"]) and d["name"] not in index.spare)]


def _working_in(messages: list[LLMMessage]) -> str:
    """The window the owner is in, from this request's Context."""
    last = next((m.content for m in reversed(messages) if m.role == "user" and "\n\nContext:" in (m.content or "")), "")
    found = re.search(r'"working_in": "([^"]*)"', last)
    return found[1] if found else ""


class ToolSearchLLM:
    """Wraps the Coordinator's LLM: each step gets only the tools that step can need."""

    def __init__(self, inner: LLM, index: ToolIndex) -> None:
        self.inner, self.index = inner, index

    def __getattr__(self, name):
        return getattr(self.inner, name)

    async def generate(self, *, system: str, messages: list[LLMMessage], tools: list[dict]):
        chosen = choose(tools, messages, self.index)
        return await self.inner.generate(system=system + guides({d["name"] for d in chosen} - CORE_TOOLS),
                                         messages=messages, tools=chosen)


TOOL_SEARCH_RULE = """
- To do something, call its tool now, in this reply. Saying "opening it" without calling the tool
  does nothing. If no tool you have fits, call find_tool (in English, e.g. "turn on bluetooth")."""


def search_tools(index: ToolIndex, execute: Callable[[ToolCall], Any]) -> list[Tool]:
    """find_tool + run_tool. `execute` runs a ToolCall like the agent loop does (checks arguments)."""

    async def find_tool(query: str = "") -> dict:
        from app.agents.base import SAID

        # some models call it with no query (qwen, 19 Dec log: the provider refused the whole answer for that)
        asked = query or SAID.get()
        pointed = [n for n in hinted(asked) if n in index.tools]
        found = list(dict.fromkeys([*index.search(asked, FOUND), *pointed]))[:FOUND]
        if not found:
            return {"tools": [], "note": "Nothing matched. Try other words, or ask one of the agents."}
        return {"tools": [{"name": n, "description": index.tools[n].description,
                           "parameters": index.tools[n].parameters.get("properties", {})} for n in found]}

    async def run_tool(name: str, arguments: str = "{}") -> dict:
        tool = index.tools.get(name)
        if tool is None or name in ("find_tool", "run_tool"):
            return {"error": f"No tool called {name!r}. Use find_tool first."}
        if tool.confirm:
            return {"error": f"{name} needs the owner's OK first: call {name} directly (it is available now)."}
        try:
            args = json.loads(arguments or "{}")
        except ValueError:
            return {"error": "arguments must be a JSON object, e.g. {\"on\": true}"}
        if not isinstance(args, dict):
            return {"error": "arguments must be a JSON object, e.g. {\"on\": true}"}
        return await execute(ToolCall(id=f"run_{name}", name=name, args=args))

    return [
        Tool("find_tool", "Look up more tools by what they do, when none of the tools you see fits. "
             "Returns their names, descriptions and parameters; call the one you need next.",
             params(query={"type": "string", "description": "what's needed, in English, e.g. 'turn on bluetooth'"}),
             find_tool),
        Tool("run_tool", "Run a tool found with find_tool by its name, if you can't call it directly.",
             params(["name"], name={"type": "string"},
                    arguments={"type": "string", "description": "its arguments as a JSON object, e.g. {\"on\": true}"}),
             run_tool),
    ]
