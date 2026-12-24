"""Storage for calls and their transcripts.

Firestore layout:
    calls/{call_id}                 -> CallRecord fields + result
    calls/{call_id}/turns/{auto}    -> Turn (role, text, ts, interrupted)
    call_finalize_locks/{call_id}   -> created once, makes finalisation run exactly once
    settings/{key}                  -> small shared settings, e.g. settings/owner_status
"""

from __future__ import annotations

import asyncio
import time
from dataclasses import asdict, dataclass, field, fields
from typing import Protocol

from app.contracts import CallResult, Turn


@dataclass
class CallRecord:
    call_id: str
    direction: str  # inbound | outbound
    to_number: str
    from_number: str
    language: str
    mode: str = "realtime"  # realtime | simple | live (Gemini Live, app/voice/live.py)
    task: str | None = None
    report_to: str | None = None  # who gets the result (outbound task / message taken)
    report_via: str = "sms"  # sms | call | none
    twilio_sid: str | None = None
    status: str = "created"
    created_at: float = field(default_factory=time.time)
    result: dict | None = None
    purpose: str = "assistant"  # assistant | message | forwarded
    attempt: int = 0  # 0 = first try; 1 = the retry after nobody answered

    @classmethod
    def from_dict(cls, data: dict) -> CallRecord:
        known = {f.name for f in fields(cls)}
        return cls(**{k: v for k, v in data.items() if k in known})


class CallStore(Protocol):
    async def create_call(self, record: CallRecord) -> None: ...
    async def get_call(self, call_id: str) -> CallRecord | None: ...
    async def update_call(self, call_id: str, **changes) -> None: ...
    async def add_turn(self, call_id: str, turn: Turn) -> None: ...
    async def get_turns(self, call_id: str) -> list[Turn]: ...
    async def save_result(self, call_id: str, result: CallResult) -> None: ...
    async def claim_finalize(self, call_id: str) -> bool: ...
    async def list_calls(self, purpose: str, limit: int = 20) -> list[CallRecord]: ...
    async def get_setting(self, key: str) -> dict | None: ...
    async def set_setting(self, key: str, value: dict) -> None: ...


class MemoryCallStore:
    """For tests and local runs without Firebase."""

    def __init__(self) -> None:
        self.calls: dict[str, CallRecord] = {}
        self.turns: dict[str, list[Turn]] = {}
        self._finalized: set[str] = set()
        self.settings: dict[str, dict] = {}

    async def create_call(self, record: CallRecord) -> None:
        self.calls[record.call_id] = record
        self.turns.setdefault(record.call_id, [])

    async def get_call(self, call_id: str) -> CallRecord | None:
        return self.calls.get(call_id)

    async def update_call(self, call_id: str, **changes) -> None:
        rec = self.calls.get(call_id)
        if rec:
            for k, v in changes.items():
                setattr(rec, k, v)

    async def add_turn(self, call_id: str, turn: Turn) -> None:
        self.turns.setdefault(call_id, []).append(turn)

    async def get_turns(self, call_id: str) -> list[Turn]:
        return list(self.turns.get(call_id, []))

    async def save_result(self, call_id: str, result: CallResult) -> None:
        await self.update_call(call_id, result=asdict(result))

    async def claim_finalize(self, call_id: str) -> bool:
        if call_id in self._finalized:
            return False
        self._finalized.add(call_id)
        return True

    async def list_calls(self, purpose: str, limit: int = 20) -> list[CallRecord]:
        recs = [r for r in self.calls.values() if r.purpose == purpose]
        return sorted(recs, key=lambda r: r.created_at, reverse=True)[:limit]

    async def get_setting(self, key: str) -> dict | None:
        value = self.settings.get(key)
        return dict(value) if value is not None else None

    async def set_setting(self, key: str, value: dict) -> None:
        self.settings[key] = dict(value)


class FirestoreCallStore:
    """Firestore-backed store. The Firestore client is sync, so calls run in a thread."""

    def __init__(self, client) -> None:
        self._db = client

    def _doc(self, call_id: str):
        return self._db.collection("calls").document(call_id)

    async def create_call(self, record: CallRecord) -> None:
        await asyncio.to_thread(self._doc(record.call_id).set, asdict(record))

    async def get_call(self, call_id: str) -> CallRecord | None:
        snap = await asyncio.to_thread(self._doc(call_id).get)
        return CallRecord.from_dict(snap.to_dict()) if snap.exists else None

    async def update_call(self, call_id: str, **changes) -> None:
        await asyncio.to_thread(self._doc(call_id).set, changes, merge=True)

    async def add_turn(self, call_id: str, turn: Turn) -> None:
        await asyncio.to_thread(self._doc(call_id).collection("turns").add, asdict(turn))

    async def get_turns(self, call_id: str) -> list[Turn]:
        def _load() -> list[Turn]:
            docs = self._doc(call_id).collection("turns").order_by("ts").stream()
            return [Turn(**d.to_dict()) for d in docs]

        return await asyncio.to_thread(_load)

    async def save_result(self, call_id: str, result: CallResult) -> None:
        await self.update_call(call_id, result=asdict(result))

    async def claim_finalize(self, call_id: str) -> bool:
        from google.api_core.exceptions import AlreadyExists

        lock = self._db.collection("call_finalize_locks").document(call_id)
        try:
            await asyncio.to_thread(lock.create, {"ts": time.time()})
            return True
        except AlreadyExists:
            return False

    async def list_calls(self, purpose: str, limit: int = 20) -> list[CallRecord]:
        """Newest first. Filters on one field only, so no composite index is needed."""

        def _load() -> list[CallRecord]:
            query = self._db.collection("calls").where("purpose", "==", purpose).limit(500)
            return [CallRecord.from_dict(d.to_dict()) for d in query.stream()]

        recs = await asyncio.to_thread(_load)
        return sorted(recs, key=lambda r: r.created_at, reverse=True)[:limit]

    async def get_setting(self, key: str) -> dict | None:
        snap = await asyncio.to_thread(self._db.collection("settings").document(key).get)
        return snap.to_dict() if snap.exists else None

    async def set_setting(self, key: str, value: dict) -> None:
        await asyncio.to_thread(self._db.collection("settings").document(key).set, value)
