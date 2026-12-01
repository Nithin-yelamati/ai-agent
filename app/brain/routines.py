"""Routines (Hemanth): "every night at 10, close everything and set an alarm".

A routine is a name, a time, the days it runs and the steps in plain language. A background loop
(Scheduler) checks every 30 s and hands a due routine to the Coordinator, which does the steps with
its agents, the same as if the owner had asked.

Safety: creating a routine always asks first and reads back exactly what will run on its own
("Every day at 22:00 I'll do this on my own: ... Save this routine?"). That yes approves the
routine's steps, so when it runs nobody has to confirm. Routines can't be created on a phone call
(the phone coordinator doesn't get these tools).

Firestore: users/{uid}/routines/{id}, plus routine_runs/{uid}_{id}_{date} created once per run, so
a routine runs once even when the server and the laptop app are both running.

Times are the machine's local time.
"""

from __future__ import annotations

import asyncio
import datetime as dt
import logging
import re
import time
import uuid
from collections.abc import Awaitable, Callable
from dataclasses import asdict, dataclass, field, fields
from typing import Protocol

from app.agents.base import Tool, params

log = logging.getLogger(__name__)

WEEK = ["mon", "tue", "wed", "thu", "fri", "sat", "sun"]
DAY_GROUPS = {"daily": WEEK, "everyday": WEEK, "every day": WEEK, "weekdays": WEEK[:5], "weekends": WEEK[5:]}
GRACE = dt.timedelta(minutes=10)  # still run if we were busy or just started; later than this = skipped
CHECK_EVERY = 30.0  # seconds


@dataclass
class Routine:
    name: str
    time: str  # "22:00", 24-hour local time
    days: list[str]  # subset of WEEK
    steps: str  # what to do, in plain language
    id: str = field(default_factory=lambda: uuid.uuid4().hex[:12])
    enabled: bool = True
    created_at: float = field(default_factory=time.time)
    last_run: str = ""  # date of the last run, "2026-12-01"
    last_result: str = ""

    def brief(self) -> dict:
        return {"name": self.name, "time": self.time, "days": describe_days(self.days), "steps": self.steps}

    def due(self, now: dt.datetime) -> bool:
        if not self.enabled or WEEK[now.weekday()] not in self.days or self.last_run == now.date().isoformat():
            return False
        hour, minute = map(int, self.time.split(":"))
        at = now.replace(hour=hour, minute=minute, second=0, microsecond=0)
        return at <= now < at + GRACE

    @classmethod
    def from_dict(cls, data: dict) -> Routine:
        known = {f.name for f in fields(cls)}
        return cls(**{k: v for k, v in data.items() if k in known})


# ---- parsing -----------------------------------------------------------------------------------


def parse_time(text: str) -> str | None:
    """"22:00", "10 pm", "10:30pm", "7am", "07.15" -> "HH:MM"; None if it isn't a time."""
    m = re.fullmatch(r"\s*(\d{1,2})(?:[:.](\d{2}))?\s*(am|pm|a\.m\.|p\.m\.)?\s*", (text or "").lower())
    if not m:
        return None
    hour, minute, half = int(m.group(1)), int(m.group(2) or 0), (m.group(3) or "").replace(".", "")
    if half:
        if not 1 <= hour <= 12:
            return None
        hour = hour % 12 + (12 if half == "pm" else 0)
    if hour > 23 or minute > 59:
        return None
    return f"{hour:02d}:{minute:02d}"


def parse_days(items: list[str] | str) -> list[str] | None:
    """"daily", "weekdays", "monday, wed", ["sat", "sun"] -> sorted subset of WEEK."""
    found: set[str] = set()
    if isinstance(items, str):
        one = items.strip().lower()
        items = [one] if one in DAY_GROUPS else re.split(r"\s*(?:,|\band\b)\s*", one)
    for item in items:
        key = (item or "").strip().lower()
        if key in DAY_GROUPS:
            found.update(DAY_GROUPS[key])
        elif key[:3] in WEEK:
            found.add(key[:3])
        else:
            return None
    return [d for d in WEEK if d in found] or None


def describe_days(days: list[str]) -> str:
    for name, group in DAY_GROUPS.items():
        if name in ("everyday", "every day"):
            continue
        if days == group:
            return {"daily": "every day"}.get(name, name)
    return ", ".join(days)


# ---- storage --------------------------------------------------------------------------------------


class RoutineStore(Protocol):
    async def list(self, user_id: str) -> list[Routine]: ...
    async def save(self, user_id: str, routine: Routine) -> None: ...
    async def delete(self, user_id: str, routine_id: str) -> None: ...
    async def claim_run(self, user_id: str, routine_id: str, day: str) -> bool: ...


class InMemoryRoutineStore:
    def __init__(self) -> None:
        self.routines: dict[str, dict[str, Routine]] = {}
        self._claimed: set[str] = set()

    async def list(self, user_id: str) -> list[Routine]:
        return list(self.routines.get(user_id, {}).values())

    async def save(self, user_id: str, routine: Routine) -> None:
        self.routines.setdefault(user_id, {})[routine.id] = routine

    async def delete(self, user_id: str, routine_id: str) -> None:
        self.routines.get(user_id, {}).pop(routine_id, None)

    async def claim_run(self, user_id: str, routine_id: str, day: str) -> bool:
        key = f"{user_id}_{routine_id}_{day}"
        if key in self._claimed:
            return False
        self._claimed.add(key)
        return True


class FirestoreRoutineStore:
    def __init__(self, client) -> None:
        self._db = client

    def _col(self, user_id: str):
        return self._db.collection("users").document(user_id).collection("routines")

    async def list(self, user_id: str) -> list[Routine]:
        docs = await asyncio.to_thread(lambda: [d.to_dict() for d in self._col(user_id).limit(200).stream()])
        return [Routine.from_dict(d) for d in docs]

    async def save(self, user_id: str, routine: Routine) -> None:
        await asyncio.to_thread(self._col(user_id).document(routine.id).set, asdict(routine))

    async def delete(self, user_id: str, routine_id: str) -> None:
        await asyncio.to_thread(self._col(user_id).document(routine_id).delete)

    async def claim_run(self, user_id: str, routine_id: str, day: str) -> bool:
        from google.api_core.exceptions import AlreadyExists

        lock = self._db.collection("routine_runs").document(f"{user_id}_{routine_id}_{day}")
        try:
            await asyncio.to_thread(lock.create, {"ts": time.time()})
            return True
        except AlreadyExists:
            return False


# ---- running ------------------------------------------------------------------------------------

RunRoutine = Callable[[Routine], Awaitable[str]]


class Scheduler:
    """Checks every CHECK_EVERY seconds and runs routines that are due."""

    def __init__(self, store: RoutineStore, user_id: str, run: RunRoutine,
                 clock: Callable[[], dt.datetime] = dt.datetime.now) -> None:
        self.store, self.user_id, self.run, self.clock = store, user_id, run, clock
        self._task: asyncio.Task | None = None

    def start(self) -> None:
        if self._task is None or self._task.done():
            self._task = asyncio.get_running_loop().create_task(self._loop(), name="routines")
            log.info("routines scheduler started")

    async def stop(self) -> None:
        if self._task:
            self._task.cancel()
            await asyncio.gather(self._task, return_exceptions=True)
            self._task = None

    async def _loop(self) -> None:
        while True:
            try:
                await self.tick()
            except Exception:
                log.exception("routines check failed")
            await asyncio.sleep(CHECK_EVERY)

    async def tick(self) -> list[str]:
        """Run every routine that is due now. Returns their names."""
        now = self.clock()
        ran = []
        for routine in await self.store.list(self.user_id):
            if routine.due(now) and await self.store.claim_run(self.user_id, routine.id, now.date().isoformat()):
                await self.run_one(routine, now)
                ran.append(routine.name)
        return ran

    async def run_one(self, routine: Routine, now: dt.datetime | None = None) -> str:
        now = now or self.clock()
        log.info("running routine %r", routine.name)
        try:
            result = await self.run(routine)
        except Exception as exc:
            log.exception("routine %r failed", routine.name)
            result = f"Failed: {exc}"
        routine.last_run, routine.last_result = now.date().isoformat(), result
        await self.store.save(self.user_id, routine)
        return result


def routine_instruction(routine: Routine, owner: str) -> str:
    return (f'It is time for {owner}\'s routine "{routine.name}". {owner} set it up and approved these steps '
            f"in advance, so do them now without asking: {routine.steps}\n"
            f"When done, reply with one short sentence saying what you did and anything that failed.")


# ---- tools for the Coordinator (laptop only) ---------------------------------------------------------


def routine_tools(store: RoutineStore, user_id: str, run_now: Callable[[Routine], Awaitable[str]]) -> list[Tool]:
    async def find(name: str) -> list[Routine]:
        key = name.strip().casefold()
        routines = await store.list(user_id)
        exact = [r for r in routines if r.name.casefold() == key]
        return exact or [r for r in routines if key and key in r.name.casefold()]

    async def create_routine(name: str, time: str, days: str, steps: str) -> dict:
        at, which = parse_time(time), parse_days(days)
        if not at:
            return {"error": f"Couldn't understand the time {time!r}; use e.g. 22:00 or 10 pm."}
        if not which:
            return {"error": f"Couldn't understand the days {days!r}; use daily, weekdays, weekends or day names."}
        existing = await find(name)
        routine = existing[0] if existing and existing[0].name.casefold() == name.strip().casefold() else None
        routine = routine or Routine(name=name.strip(), time=at, days=which, steps=steps.strip())
        routine.time, routine.days, routine.steps, routine.enabled = at, which, steps.strip(), True
        await store.save(user_id, routine)
        return {"saved": routine.brief()}

    async def list_routines() -> dict:
        routines = sorted(await store.list(user_id), key=lambda r: r.time)
        return {"routines": [{**r.brief(), "last_run": r.last_run or "never"} for r in routines]}

    async def delete_routine(name: str) -> dict:
        found = await find(name)
        if len(found) != 1:
            return {"error": f"Say which routine; matches: {[r.name for r in found]}"}
        await store.delete(user_id, found[0].id)
        return {"deleted": found[0].name}

    async def run_routine_now(name: str) -> dict:
        found = await find(name)
        if len(found) != 1:
            return {"error": f"Say which routine; matches: {[r.name for r in found]}"}
        return {"ran": found[0].name, "result": await run_now(found[0])}

    return [
        Tool("create_routine", "Save a routine that runs on its own at a set time on set days, e.g. 'every night "
             "at 10 close everything and set an alarm for 6'. Also updates a routine with the same name.",
             params(["name", "time", "days", "steps"],
                    name={"type": "string", "description": "short name, e.g. 'night routine'"},
                    time={"type": "string", "description": "24-hour local time, e.g. 22:00"},
                    days={"type": "string",
                          "description": "daily, weekdays, weekends, or day names like 'monday, friday'"},
                    steps={"type": "string",
                           "description": "everything to do, as one complete instruction with all details"}),
             create_routine,
             confirm='{days} at {time}, I\'ll do this on my own: "{steps}". Save this routine?'),
        Tool("list_routines", "List the owner's routines with their times and steps.", params(), list_routines),
        Tool("delete_routine", "Delete a routine by name, only when the owner clearly asks.",
             params(["name"], name={"type": "string"}), delete_routine),
        Tool("run_routine_now", "Run one of the owner's routines right now, when they ask to.",
             params(["name"], name={"type": "string"}), run_routine_now,
             confirm='Run the routine "{name}" now?', timeout=110.0),
    ]
