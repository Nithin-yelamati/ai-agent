"""Long-term memory (Hemanth): the owner's contacts and the facts they asked it to remember.

Firestore layout (one owner per uid; "owner" until Firebase Auth exists):
    users/{uid}/contacts/{id}   -> Contact: name, phone, relation, aliases
    users/{uid}/memories/{id}   -> Fact: text, created_at

How the Coordinator uses it (app/agents/coordinator.py):
- Before each LLM call, contacts and facts that match what the owner just said are put in the
  context for free (no extra LLM call), so "call Amma" already comes with Amma's number.
- memory_tools() gives the Coordinator save_contact / find_contact / delete_contact /
  remember / recall / forget for everything else.

Recall is keyword-based for now, which is plenty for a few hundred facts. Firestore vector search
can replace `_score` later without changing anything outside this file.
"""

from __future__ import annotations

import asyncio
import difflib
import re
import time
import unicodedata
import uuid
from dataclasses import asdict, dataclass, field, fields
from typing import Protocol

from app.agents.base import Tool, params

DEFAULT_USER = "owner"
MAX_RESULTS = 5
MOST_LISTED = 20  # "what do you remember about me?"

STOPWORDS = {
    "the", "and", "for", "you", "your", "are", "was", "what", "when", "where", "who", "how", "can",
    "please", "with", "that", "this", "have", "has", "from", "about", "tell", "call", "ask", "my",
    "me", "is", "it", "to", "of", "in", "on", "a", "an", "do", "did", "does", "remember", "know",
}

# Case endings people glue to a name when typing Telugu/Hindi in English letters:
# Ammaki, Ammaku, Ravitho, Ravini, Amma garu, Mummyko, Papaji ...
SUFFIXES = "|".join(sorted(["ki", "ku", "ko", "ke", "ka", "tho", "to", "ni", "nu", "ne", "se", "di", "garu", "gaaru",
                            "ji", "kosam"], key=len, reverse=True))


@dataclass
class Contact:
    name: str
    phone: str
    relation: str = ""
    aliases: list[str] = field(default_factory=list)
    id: str = field(default_factory=lambda: uuid.uuid4().hex[:12])
    updated_at: float = field(default_factory=time.time)

    def names(self) -> list[str]:
        return [self.name, *self.aliases, *([self.relation] if self.relation else [])]

    def brief(self) -> dict:
        out = {"name": self.name, "phone": self.phone}
        if self.relation:
            out["relation"] = self.relation
        return out

    @classmethod
    def from_dict(cls, data: dict) -> Contact:
        known = {f.name for f in fields(cls)}
        return cls(**{k: v for k, v in data.items() if k in known})


@dataclass
class Fact:
    text: str
    id: str = field(default_factory=lambda: uuid.uuid4().hex[:12])
    created_at: float = field(default_factory=time.time)

    @classmethod
    def from_dict(cls, data: dict) -> Fact:
        known = {f.name for f in fields(cls)}
        return cls(**{k: v for k, v in data.items() if k in known})


class MemoryStore(Protocol):
    async def list_contacts(self, user_id: str) -> list[Contact]: ...
    async def save_contact(self, user_id: str, contact: Contact) -> None: ...
    async def delete_contact(self, user_id: str, contact_id: str) -> None: ...
    async def list_facts(self, user_id: str) -> list[Fact]: ...
    async def save_fact(self, user_id: str, fact: Fact) -> None: ...
    async def delete_fact(self, user_id: str, fact_id: str) -> None: ...


class InMemoryStore:
    """For tests and runs without Firestore (forgets everything on restart)."""

    def __init__(self) -> None:
        self.contacts: dict[str, dict[str, Contact]] = {}
        self.facts: dict[str, dict[str, Fact]] = {}

    async def list_contacts(self, user_id: str) -> list[Contact]:
        return list(self.contacts.get(user_id, {}).values())

    async def save_contact(self, user_id: str, contact: Contact) -> None:
        self.contacts.setdefault(user_id, {})[contact.id] = contact

    async def delete_contact(self, user_id: str, contact_id: str) -> None:
        self.contacts.get(user_id, {}).pop(contact_id, None)

    async def list_facts(self, user_id: str) -> list[Fact]:
        return list(self.facts.get(user_id, {}).values())

    async def save_fact(self, user_id: str, fact: Fact) -> None:
        self.facts.setdefault(user_id, {})[fact.id] = fact

    async def delete_fact(self, user_id: str, fact_id: str) -> None:
        self.facts.get(user_id, {}).pop(fact_id, None)


class FileMemoryStore(InMemoryStore):
    """Without Firestore on one laptop: InMemoryStore kept in <data dir>/memory.json, so contacts and
    facts survive a restart. Written whole and atomically after every change (a few hundred items)."""

    def __init__(self, name: str = "memory.json") -> None:
        super().__init__()
        from app.tools._shell import JsonStore

        self._file = JsonStore(name, {"contacts": {}, "facts": {}})
        data = self._file.load()
        for user_id, items in (data.get("contacts") or {}).items():
            self.contacts[user_id] = {c["id"]: Contact.from_dict(c) for c in items if c.get("id")}
        for user_id, items in (data.get("facts") or {}).items():
            self.facts[user_id] = {f["id"]: Fact.from_dict(f) for f in items if f.get("id")}

    async def _write(self) -> None:
        data = {"contacts": {u: [asdict(c) for c in cs.values()] for u, cs in self.contacts.items()},
                "facts": {u: [asdict(f) for f in fs.values()] for u, fs in self.facts.items()}}
        await asyncio.to_thread(self._file.save, data)

    async def save_contact(self, user_id: str, contact: Contact) -> None:
        await super().save_contact(user_id, contact)
        await self._write()

    async def delete_contact(self, user_id: str, contact_id: str) -> None:
        await super().delete_contact(user_id, contact_id)
        await self._write()

    async def save_fact(self, user_id: str, fact: Fact) -> None:
        await super().save_fact(user_id, fact)
        await self._write()

    async def delete_fact(self, user_id: str, fact_id: str) -> None:
        await super().delete_fact(user_id, fact_id)
        await self._write()


class FirestoreMemoryStore:
    """users/{uid}/contacts and users/{uid}/memories. The client is sync, so calls run in a thread."""

    def __init__(self, client) -> None:
        self._db = client

    def _col(self, user_id: str, name: str):
        return self._db.collection("users").document(user_id).collection(name)

    async def _list(self, user_id: str, name: str) -> list[dict]:
        return await asyncio.to_thread(lambda: [d.to_dict() for d in self._col(user_id, name).limit(1000).stream()])

    async def list_contacts(self, user_id: str) -> list[Contact]:
        return [Contact.from_dict(d) for d in await self._list(user_id, "contacts")]

    async def save_contact(self, user_id: str, contact: Contact) -> None:
        await asyncio.to_thread(self._col(user_id, "contacts").document(contact.id).set, asdict(contact))

    async def delete_contact(self, user_id: str, contact_id: str) -> None:
        await asyncio.to_thread(self._col(user_id, "contacts").document(contact_id).delete)

    async def list_facts(self, user_id: str) -> list[Fact]:
        return [Fact.from_dict(d) for d in await self._list(user_id, "memories")]

    async def save_fact(self, user_id: str, fact: Fact) -> None:
        await asyncio.to_thread(self._col(user_id, "memories").document(fact.id).set, asdict(fact))

    async def delete_fact(self, user_id: str, fact_id: str) -> None:
        await asyncio.to_thread(self._col(user_id, "memories").document(fact_id).delete)


class Memory:
    def __init__(self, store: MemoryStore) -> None:
        self.store = store

    # ---- context for the Coordinator (no LLM call) ---------------------------------

    async def context_for(self, user_id: str, text: str) -> dict:
        """Contacts mentioned in `text` and facts that look relevant to it (no facts while memory is off)."""
        from app.brain import memory_settings

        contacts, facts = await asyncio.gather(self.store.list_contacts(user_id), self.facts(user_id))
        out: dict = {}
        mentioned = [c.brief() for c in contacts if any(_mentions(text, n) for n in c.names())]
        if mentioned:
            out["known_contacts"] = mentioned[:MAX_RESULTS]
        relevant = _rank(text, facts)[:3] if memory_settings.is_on() else []
        if relevant:
            out["remembered_facts"] = [f.text for f in relevant]
        return out

    # ---- contacts --------------------------------------------------------------------------

    async def find_contacts(self, user_id: str, name: str) -> list[Contact]:
        contacts = await self.store.list_contacts(user_id)
        key = _norm(name)
        exact = [c for c in contacts if any(_norm(n) == key for n in c.names())]
        if exact:
            return exact
        close = []
        for c in contacts:
            best = max(difflib.SequenceMatcher(None, key, _norm(n)).ratio() for n in c.names())
            if best >= 0.75 or any(key and key in _norm(n) for n in c.names()):
                close.append((best, c))
        return [c for _, c in sorted(close, key=lambda x: -x[0])][:MAX_RESULTS]

    async def save_contact(self, user_id: str, name: str, phone: str, relation: str = "",
                           aliases: list[str] | None = None) -> Contact:
        existing = [c for c in await self.store.list_contacts(user_id) if _norm(c.name) == _norm(name)]
        contact = existing[0] if existing else Contact(name=name.strip(), phone=phone)
        contact.phone = phone
        contact.relation = relation.strip() or contact.relation
        contact.aliases = sorted({*contact.aliases, *(a.strip() for a in aliases or [] if a.strip())})
        contact.updated_at = time.time()
        await self.store.save_contact(user_id, contact)
        return contact

    # ---- facts ---------------------------------------------------------------------------------

    async def facts(self, user_id: str) -> list[Fact]:
        """The remembered facts, without those older than the owner's keep_days (they are deleted here)."""
        from app.brain import memory_settings

        facts = await self.store.list_facts(user_id)
        days = memory_settings.keep_days()
        if not days:
            return facts
        cutoff = time.time() - days * 86400
        for old in [f for f in facts if f.created_at < cutoff]:
            await self.store.delete_fact(user_id, old.id)
        return [f for f in facts if f.created_at >= cutoff]

    async def remember(self, user_id: str, text: str) -> Fact:
        fact = Fact(text=text.strip())
        await self.store.save_fact(user_id, fact)
        return fact

    async def same_thing(self, user_id: str, text: str) -> Fact | None:
        """The fact this one replaces: same subject, another value ("my project folder is ..." said again)."""
        subject = _subject(text)
        facts = await self.store.list_facts(user_id) if subject else []
        return next((f for f in facts if _subject(f.text) == subject), None)

    async def forget_everything(self, user_id: str) -> int:
        """Every remembered fact (contacts stay: they are deleted one by one)."""
        facts = await self.store.list_facts(user_id)
        for fact in facts:
            await self.store.delete_fact(user_id, fact.id)
        return len(facts)

    async def recall(self, user_id: str, query: str) -> list[Fact]:
        facts = await self.facts(user_id)
        if not query.strip():
            return sorted(facts, key=lambda f: -f.created_at)[:MOST_LISTED]
        return _rank(query, facts)[:MAX_RESULTS]


def memory_tools(memory: Memory, user_id: str = DEFAULT_USER) -> list[Tool]:
    """Tools the Coordinator uses directly (no delegation hop)."""

    async def save_contact(name: str, phone: str, relation: str = "", aliases: list[str] | None = None) -> dict:
        number = normalize_phone(phone)
        if not number:
            return {"error": "Phone number needs the country code, e.g. +919876543210."}
        c = await memory.save_contact(user_id, name, number, relation, aliases)
        return {"saved": c.brief()}

    async def find_contact(name: str) -> dict:
        found = await memory.find_contacts(user_id, name)
        return {"contacts": [c.brief() for c in found]} if found else {"error": f"No contact called {name}."}

    async def delete_contact(name: str) -> dict:
        found = await memory.find_contacts(user_id, name)
        exact = [c for c in found if any(_norm(n) == _norm(name) for n in c.names())]
        if len(exact) != 1:
            return {"error": f"Say the exact contact to delete; matches: {[c.name for c in found]}"}
        await memory.store.delete_contact(user_id, exact[0].id)
        return {"deleted": exact[0].name}

    async def remember(fact: str) -> dict:
        from app.brain import memory_settings

        if not memory_settings.is_on():
            return {"error": "My memory is switched off, so I didn't save that. Say 'you can remember things again' "
                             "to switch it on."}
        if holds_secret(fact):
            return {"error": "I don't save passwords, PINs, OTPs or card / Aadhaar numbers, even when asked: "
                             "they'd sit in plain text and be read out on recall. Keep them in a password manager. "
                             "I can remember where it's kept instead."}
        old = await memory.same_thing(user_id, fact)
        if old is not None and _norm(old.text) == _norm(fact):
            return {"remembered": old.text, "note": "it was already remembered"}
        f = await memory.remember(user_id, fact)
        if old is not None:  # "my project folder is D:\\work now": the old one would contradict it
            await memory.store.delete_fact(user_id, old.id)
            return {"remembered": f.text, "instead_of": old.text}
        return {"remembered": f.text}

    async def recall(query: str = "") -> dict:
        from app.brain import memory_settings

        if not memory_settings.is_on():
            return {"facts": [], "note": "my memory is switched off; the owner can switch it on again"}
        facts = await memory.recall(user_id, query)
        if not facts:
            return {"facts": [], "note": "nothing remembered about that"}
        total = len(await memory.store.list_facts(user_id))
        return {"facts": [f.text for f in facts], **({"remembered_in_all": total} if not query.strip() else {})}

    async def forget_everything() -> dict:
        return {"forgot_facts": await memory.forget_everything(user_id), "kept": "contacts, reminders and notes"}

    async def save_nickname(nickname: str, chat: str) -> dict:
        from app.tools import whatsapp

        if re.fullmatch(r"(?:this|the open)(?: chat| one)?", chat.strip(), re.I):
            chat = whatsapp.opened["chat"]
        if not nickname.strip() or not chat.strip():
            return {"error": "Say the nickname and the chat's name as it is saved in WhatsApp."}
        whatsapp.save_nickname(nickname, chat)
        return {"nickname": nickname.strip(), "chat": chat.strip()}

    async def memory_choice(on: bool | None = None, keep_days: int | None = None) -> dict:
        from app.brain import memory_settings

        if on is None and keep_days is None:
            return {"memory_on": memory_settings.is_on(), "keep_days": memory_settings.keep_days()}
        if keep_days is not None and not 0 <= int(keep_days) <= 3650:
            return {"error": "Say a number of days up to 3650, or 0 to keep facts until you say forget."}
        return await asyncio.to_thread(memory_settings.set_choice, on, keep_days)

    async def export_memory() -> dict:
        import json as _json
        from datetime import datetime

        from app.tools._shell import data_dir

        facts = await memory.facts(user_id)
        contacts = await memory.store.list_contacts(user_id)
        folder = data_dir() / "exports"
        lines = [f"What Jarvis remembers, {datetime.now():%d %B %Y %H:%M}", "", "Facts:"]
        lines += [f"- {f.text}  ({datetime.fromtimestamp(f.created_at):%d %b %Y})" for f in facts] or ["- (none)"]
        lines += ["", "Contacts:"] + ([f"- {c.name}: {c.phone}" + (f" ({c.relation})" if c.relation else "")
                                       for c in contacts] or ["- (none)"])

        def write():
            folder.mkdir(parents=True, exist_ok=True)
            stamp = f"{datetime.now():%Y-%m-%d-%H%M}"
            text_file = folder / f"jarvis-memory-{stamp}.txt"
            text_file.write_text("\n".join(lines) + "\n", encoding="utf-8")
            (folder / f"jarvis-memory-{stamp}.json").write_text(_json.dumps(
                {"facts": [{"text": f.text, "created_at": f.created_at} for f in facts],
                 "contacts": [c.brief() for c in contacts]}, ensure_ascii=False, indent=1), encoding="utf-8")
            return text_file

        path = await asyncio.to_thread(write)
        return {"saved_to": str(path), "facts": len(facts), "contacts": len(contacts)}

    async def forget(fact: str) -> dict:
        matches = await memory.recall(user_id, fact)
        if not matches or _score(fact, matches[0]) == 0:
            return {"error": "I don't have anything like that remembered."}
        await memory.store.delete_fact(user_id, matches[0].id)
        return {"forgot": matches[0].text}

    return [
        Tool("save_contact", "Save or update one of the owner's contacts so they can later say "
             "'call Amma'. Use when the owner gives a name with a phone number.",
             params(["name", "phone"],
                    name={"type": "string", "description": "how the owner refers to them, e.g. 'Amma', 'Ravi'"},
                    phone={"type": "string", "description": "with country code, e.g. +919876543210"},
                    relation={"type": "string", "description": "e.g. mother, friend, boss"},
                    aliases={"type": "array", "items": {"type": "string"},
                             "description": "other names, e.g. 'Mom', 'అమ్మ'"}),
             save_contact),
        Tool("find_contact", "Look up a contact's phone number by name or relation, when it is not "
             "already in Context.known_contacts.",
             params(["name"], name={"type": "string"}), find_contact),
        Tool("delete_contact", "Delete one of the owner's contacts, only when the owner clearly asks.",
             params(["name"], name={"type": "string"}), delete_contact,
             confirm="Delete the contact {name}?"),
        Tool("remember", "Save a lasting fact or preference the owner tells you, e.g. 'my wifi password "
             "is on the fridge', 'I prefer Telugu', 'my sister's birthday is 3 May'. Also to change one: "
             "say the new fact in the same words and it replaces the old one.",
             params(["fact"], fact={"type": "string", "description": "one self-contained sentence"}), remember),
        Tool("recall", "Search what the owner asked you to remember. Empty query = all of it, newest first "
             "('what do you remember about me?').",
             params(query={"type": "string"}), recall),
        Tool("forget", "Delete a remembered fact, only when the owner clearly asks you to forget it.",
             params(["fact"], fact={"type": "string", "description": "what to forget"}), forget),
        Tool("forget_everything", "Delete every remembered fact at once ('forget everything you know about me', "
             "'delete all your memories'). Contacts, notes and reminders stay.",
             params(), forget_everything,
             confirm="Delete everything I remember about you? Your contacts, notes and reminders stay."),
        Tool("memory_choice",
             "Switch Jarvis's memory off or on, or say how long facts are kept: 'stop remembering things' (on=false), "
             "'you can remember things again' (on=true), 'forget facts after 90 days' (keep_days=90; 0 = until I "
             "say forget), 'is your memory on?' (nothing). Off: nothing new is saved or used; contacts stay.",
             params(on={"type": "boolean"}, keep_days={"type": "integer", "description": "0-3650"}),
             memory_choice),
        Tool("export_memory",
             "Save everything Jarvis remembers (facts and contacts) to a file the owner can read or keep "
             "('export your memory', 'save what you know about me to a file').",
             params(), export_memory),
        Tool("save_nickname", "What the owner calls a WhatsApp chat: 'when I say Mummy I mean the chat Amma Jio', "
             "'remember that boss means this chat'. Used whenever that name is said for WhatsApp.",
             params(["nickname", "chat"], nickname={"type": "string"},
                    chat={"type": "string", "description": "the chat's name as saved, or 'this chat' for the open one"}),  # noqa: E501
             save_nickname),
    ]


# ---- helpers --------------------------------------------------------------------------------

# "my PIN is 4321" / "password: hunter2" hold the secret itself; "my wifi password is on the fridge" doesn't.
# "pin(?! ?code)": a postal PIN code isn't a secret
_SECRET_WORD = r"(?:password|passcode|pass code|pin(?! ?code)|m-?pin|upi pin|otp|cvv|cvc|security code)"
_WHERE_WORDS = (r"on|in|at|under|inside|behind|with|written|saved|stored|kept|noted|the|my|same|in the|"
                r"taped|stuck|from|near")
_SECRET_VALUE = re.compile(
    rf"\b{_SECRET_WORD}\b[^.?!]*?(?:\b(?:is|was|are)\b|[=:])\s*[\"']?(?!(?:{_WHERE_WORDS})\b)\S+", re.I)
_SECRET_DIGITS = re.compile(rf"\b{_SECRET_WORD}\b\D{{0,20}}\d{{3,}}", re.I)


_SUBJECT = re.compile(r"^(?:remember\s+(?:that\s+)?)?(?:the\s+owner'?s?\s+|my\s+|owner'?s?\s+)?(?P<what>[\w' ]{3,50}?)\s+"  # noqa: E501
                      r"(?:is|are|was|=)\s+(?:now\s+)?\S", re.I)
_VAGUE = frozenset("it this that there he she they what who i we you today tomorrow yesterday".split())


def _subject(text: str) -> str:
    """'My project folder is D:\\work' -> 'project folder'; '' when the sentence has no plain "X is Y"."""
    m = _SUBJECT.match(" ".join((text or "").split()))
    what = _norm(m["what"]) if m else ""
    what = re.sub(r"^(?:the|my) ", "", what)
    return "" if not what or what.split()[0] in _VAGUE else what


def holds_secret(text: str) -> bool:
    """True if the text contains a password / PIN / OTP value, or a real card or Aadhaar number."""
    from app.agents.privacy import mask_text

    return bool(_SECRET_VALUE.search(text) or _SECRET_DIGITS.search(text)) or mask_text(text) != text


def normalize_phone(phone: str) -> str | None:
    """'+91 98765-43210' -> '+919876543210'. A bare 10-digit Indian mobile gets +91."""
    digits = re.sub(r"\D", "", phone or "")
    if (phone or "").strip().startswith("+") and 8 <= len(digits) <= 15:
        return "+" + digits
    if len(digits) == 10 and digits[0] in "6789":
        return "+91" + digits
    if len(digits) == 12 and digits.startswith("91") and digits[2] in "6789":
        return "+" + digits
    return None


def _norm(text: str) -> str:
    return " ".join(unicodedata.normalize("NFC", text or "").casefold().split())


def _mentions(text: str, name: str) -> bool:
    name, text = _norm(name), _norm(text)
    if len(name) < 2:
        return False
    if name.isascii():  # whole word, optionally with a Telugu/Hindi ending typed in English: Ammaki, Ravitho
        if re.search(rf"(?<!\w){re.escape(name)}(?:{SUFFIXES})?(?!\w)", text):
            return True
        return _sounds_like(text, name)
    return name in text  # Telugu/Hindi attach suffixes (అమ్మకి), so match inside words


NEAR_MATCH = 0.85  # "Hemant" ~ "Hemanth" (0.92); "Ravish" !~ "Ravi" (0.8), "Rajesh" !~ "Ramesh" (0.83)
NEAR_MIN_LEN = 5  # short names are too easy to confuse (Arun / Arjun), so they must match exactly


def _sounds_like(text: str, name: str) -> bool:
    """Speech-to-text drops or swaps a letter in names: "Hemant" for "Hemanth", "Sunita" for "Sunitha"."""
    if " " in name or len(name) < NEAR_MIN_LEN:
        return False
    for word in re.findall(r"\w+", text):
        stem = re.sub(rf"(?:{SUFFIXES})$", "", word) if len(word) > len(name) else word
        for w in {word, stem}:
            if len(w) >= NEAR_MIN_LEN and difflib.SequenceMatcher(None, w, name).ratio() >= NEAR_MATCH:
                return True
    return False


def _words(text: str) -> set[str]:
    return {w for w in re.findall(r"\w+", _norm(text)) if len(w) >= 3 and w not in STOPWORDS}


def _score(query: str, fact: Fact) -> int:
    q, f = _words(query), _words(fact.text)
    # same word, or the same stem: tablet/tablets, birthday/birthdays (not her/weather)
    return len(q & f) + sum(1 for a in q for b in f
                            if a != b and min(len(a), len(b)) >= 4 and (a.startswith(b) or b.startswith(a)))


def _rank(query: str, facts: list[Fact]) -> list[Fact]:
    scored = [(s, f) for f in facts if (s := _score(query, f)) > 0]
    return [f for _, f in sorted(scored, key=lambda x: (-x[0], -x[1].created_at))]
