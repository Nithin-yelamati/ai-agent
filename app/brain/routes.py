"""Brain API (Hemanth): text chat with the assistant + the owner's contacts and memories.

All endpoints need the same `X-API-Key` header as /calls. The API key holder is the owner.

    POST   /brain/chat                  {"text", "session_id"?, "language"?} -> {"session_id", "reply", "ended"}
    DELETE /brain/chat/{session_id}     forget a conversation
    GET    /brain/contacts              list contacts
    POST   /brain/contacts              {"name", "phone", "relation"?, "aliases"?} -> saved contact (update by name)
    DELETE /brain/contacts/{id}
    GET    /brain/memories              list remembered facts, newest first
    POST   /brain/memories              {"text"} -> saved fact
    DELETE /brain/memories/{id}

Chat goes through the same Brain the laptop and phone use (BRAIN_IMPL), so the app, laptop and phone
behave the same. Keep sending the returned session_id: it holds the conversation, so a "yes" to a
confirmation question works. Contacts and memories need BRAIN_IMPL=app.agents.coordinator:CoordinatorBrain.
"""

from __future__ import annotations

import asyncio
import re
import secrets
import time
from dataclasses import asdict, dataclass, field

from fastapi import APIRouter, Depends, HTTPException
from pydantic import BaseModel, Field

from app.brain.memory import Memory, normalize_phone
from app.contracts import HANGUP, CallContext, Turn
from app.voice.container import VoiceContainer, get_container
from app.voice.languages import get_language
from app.voice.routes import require_api_key

router = APIRouter(prefix="/brain", dependencies=[Depends(require_api_key)])

SESSION_ID = re.compile(r"^[A-Za-z0-9_-]{6,64}$")


class ChatIn(BaseModel):
    text: str = Field(min_length=1, max_length=2000)
    session_id: str | None = None
    language: str | None = None  # en-IN | hi-IN | te-IN; default DEFAULT_LANGUAGE


class ChatOut(BaseModel):
    session_id: str
    reply: str
    ended: bool = False  # the brain said goodbye; start a new session next time


class ContactIn(BaseModel):
    name: str = Field(min_length=1, max_length=100)
    phone: str = Field(min_length=5, max_length=30)
    relation: str = Field(default="", max_length=100)
    aliases: list[str] = Field(default_factory=list, max_length=20)


class FactIn(BaseModel):
    text: str = Field(min_length=1, max_length=1000)


# ---- chat sessions ------------------------------------------------------------------------


@dataclass
class _Session:
    language: str
    history: list[Turn] = field(default_factory=list)
    last_used: float = field(default_factory=time.monotonic)
    lock: asyncio.Lock = field(default_factory=asyncio.Lock)


class ChatSessions:
    """Recent conversations, in memory. Old or excess sessions are dropped."""

    ttl = 30 * 60.0  # seconds without a message before a session is forgotten
    max_sessions = 500
    max_turns = 40  # turns kept per session (and sent to the brain)

    def __init__(self) -> None:
        self._sessions: dict[str, _Session] = {}

    def get(self, session_id: str | None, language: str) -> tuple[str, _Session]:
        self._purge()
        if session_id and session_id in self._sessions:
            s = self._sessions[session_id]
            s.last_used = time.monotonic()
            return session_id, s
        if session_id and not SESSION_ID.match(session_id):
            raise HTTPException(status_code=422, detail="session_id must be 6-64 letters, digits, - or _")
        sid = session_id or "app_" + secrets.token_hex(8)
        self._sessions[sid] = _Session(language=language)
        return sid, self._sessions[sid]

    def drop(self, session_id: str) -> bool:
        return self._sessions.pop(session_id, None) is not None

    def _purge(self) -> None:
        now = time.monotonic()
        for sid in [k for k, s in self._sessions.items() if now - s.last_used > self.ttl]:
            del self._sessions[sid]
        while len(self._sessions) >= self.max_sessions:
            oldest = min(self._sessions, key=lambda k: self._sessions[k].last_used)
            del self._sessions[oldest]


_sessions = ChatSessions()


def get_sessions() -> ChatSessions:
    return _sessions


@router.post("/chat", response_model=ChatOut)
async def chat(body: ChatIn, c: VoiceContainer = Depends(get_container),
               sessions: ChatSessions = Depends(get_sessions)) -> ChatOut:
    language = get_language(body.language, c.settings.default_language).code
    sid, session = sessions.get(body.session_id, language)
    async with session.lock:  # one message at a time per conversation, in order
        ctx = CallContext(call_id=sid, direction="local", language=session.language,
                          from_number="app", to_number="app")
        chunks, ended = [], False
        async for out in c.brain.respond(ctx, session.history[-sessions.max_turns:], body.text.strip()):
            if out is HANGUP:
                ended = True
            else:
                chunks.append(out)
        reply = " ".join(" ".join(chunks).split())
        session.history += [Turn("user", body.text.strip()), Turn("assistant", reply)]
        del session.history[:-sessions.max_turns]
    if ended:
        sessions.drop(sid)
    return ChatOut(session_id=sid, reply=reply, ended=ended)


@router.delete("/chat/{session_id}")
async def end_chat(session_id: str, sessions: ChatSessions = Depends(get_sessions)) -> dict:
    return {"ended": sessions.drop(session_id)}


# ---- contacts and memories ---------------------------------------------------------------------


def _memory(c: VoiceContainer) -> tuple[Memory, str]:
    brain = getattr(c.brain, "main", c.brain)  # unwrap RoutingBrain
    memory = getattr(brain, "memory", None)
    if not isinstance(memory, Memory):
        raise HTTPException(status_code=501,
                            detail="memory needs BRAIN_IMPL=app.agents.coordinator:CoordinatorBrain")
    return memory, getattr(brain, "user_id", "owner")


@router.get("/contacts")
async def list_contacts(c: VoiceContainer = Depends(get_container)) -> dict:
    memory, uid = _memory(c)
    contacts = sorted(await memory.store.list_contacts(uid), key=lambda x: x.name.casefold())
    return {"contacts": [asdict(x) for x in contacts]}


@router.post("/contacts")
async def save_contact(body: ContactIn, c: VoiceContainer = Depends(get_container)) -> dict:
    memory, uid = _memory(c)
    phone = normalize_phone(body.phone)
    if not phone:
        raise HTTPException(status_code=422, detail="phone needs the country code, e.g. +919876543210")
    contact = await memory.save_contact(uid, body.name, phone, body.relation, body.aliases)
    return {"contact": asdict(contact)}


@router.delete("/contacts/{contact_id}")
async def delete_contact(contact_id: str, c: VoiceContainer = Depends(get_container)) -> dict:
    memory, uid = _memory(c)
    if not any(x.id == contact_id for x in await memory.store.list_contacts(uid)):
        raise HTTPException(status_code=404, detail="contact not found")
    await memory.store.delete_contact(uid, contact_id)
    return {"deleted": contact_id}


@router.get("/memories")
async def list_memories(c: VoiceContainer = Depends(get_container)) -> dict:
    memory, uid = _memory(c)
    facts = sorted(await memory.store.list_facts(uid), key=lambda f: -f.created_at)
    return {"memories": [asdict(f) for f in facts]}


@router.post("/memories")
async def add_memory(body: FactIn, c: VoiceContainer = Depends(get_container)) -> dict:
    memory, uid = _memory(c)
    return {"memory": asdict(await memory.remember(uid, body.text))}


@router.delete("/memories/{fact_id}")
async def delete_memory(fact_id: str, c: VoiceContainer = Depends(get_container)) -> dict:
    memory, uid = _memory(c)
    if not any(f.id == fact_id for f in await memory.store.list_facts(uid)):
        raise HTTPException(status_code=404, detail="memory not found")
    await memory.store.delete_fact(uid, fact_id)
    return {"deleted": fact_id}
