"""A routine whose step failed tries once more 5 minutes later, told what is already done, so nothing is done twice."""

import asyncio
import datetime as dt

from app.agents.base import STEPS
from app.agents.coordinator import CoordinatorBrain
from app.brain.routines import InMemoryRoutineStore, Routine, Scheduler, routine_instruction, step_text

U = "owner"
AT = dt.datetime(2026, 12, 1, 22, 0, 5)  # a Tuesday


def run(coro):
    return asyncio.run(coro)


def night() -> Routine:
    return Routine(name="night", time="22:00", days=["tue"], steps="close everything, set an alarm for 6, message Ravi")


def test_a_failed_step_is_tried_again_once_without_redoing_the_rest():
    store = InMemoryRoutineStore()
    run(store.save(U, night()))
    seen = []

    async def do(routine):
        seen.append(routine_instruction(routine, "Jai"))
        if routine.tries == 1:
            routine.done_steps = ["close_app name=Chrome", "set_alarm time=06:00"]
            routine.failed_steps = ["send_whatsapp_to name=Ravi: WhatsApp isn't open"]
            return "The message to Ravi failed."
        routine.done_steps += ["send_whatsapp_to name=Ravi"]
        routine.failed_steps = []
        return "Sent it to Ravi."

    now = [AT]
    s = Scheduler(store, U, do, clock=lambda: now[0])
    assert run(s.tick()) == ["night"]
    r = run(store.list(U))[0]
    assert r.retry_at == "2026-12-01T22:05" and r.tries == 1
    now[0] = AT + dt.timedelta(minutes=3)
    assert run(s.tick()) == []  # not yet
    now[0] = AT + dt.timedelta(minutes=5)
    assert run(s.tick()) == ["night"]
    assert "DONE already, so don't do them again: close_app name=Chrome; set_alarm time=06:00" in seen[1]
    assert "it failed: send_whatsapp_to name=Ravi: WhatsApp isn't open" in seen[1]
    r = run(store.list(U))[0]
    assert r.retry_at == "" and r.last_result == "Sent it to Ravi."
    now[0] = AT + dt.timedelta(minutes=30)
    assert run(s.tick()) == []  # done for today


def test_only_one_more_try():
    store = InMemoryRoutineStore()
    run(store.save(U, night()))

    async def fails(routine):
        routine.failed_steps = ["open_app name=Spotify: not installed"]
        return "Spotify isn't installed."

    now = [AT]
    s = Scheduler(store, U, fails, clock=lambda: now[0])
    run(s.tick())
    now[0] = AT + dt.timedelta(minutes=5)
    assert run(s.tick()) == ["night"]
    now[0] = AT + dt.timedelta(minutes=10)
    assert run(s.tick()) == []  # it stops: the owner hears what failed
    assert run(store.list(U))[0].retry_at == ""


def test_a_new_day_starts_from_the_first_step():
    store = InMemoryRoutineStore()
    r = night()
    r.last_run, r.done_steps, r.tries = "2026-11-24", ["close_app name=Chrome"], 2
    run(store.save(U, r))
    seen = []

    async def do(routine):
        seen.append((list(routine.done_steps), routine.tries))
        return "Done."

    run(Scheduler(store, U, do, clock=lambda: AT).tick())
    assert seen == [([], 1)]


def test_the_brain_keeps_what_worked_and_what_failed(monkeypatch):
    brain = object.__new__(CoordinatorBrain)
    routine = night()

    async def fake_run(self, r):
        steps = STEPS.get()
        steps.append(("close_app", {"name": "Chrome"}, {"closed": "Chrome"}))
        steps.append(("confirm_action", {"confirmation_id": "x"}, {"ok": True}))
        steps.append(("send_whatsapp_to", {"name": "Ravi", "text": "Good night"}, {"error": "WhatsApp isn't open"}))
        return "Partly done."

    monkeypatch.setattr(CoordinatorBrain, "_run_routine", fake_run)
    assert run(brain.run_routine(routine)) == "Partly done."
    assert routine.done_steps == ["close_app name=Chrome"]
    assert routine.failed_steps == ["send_whatsapp_to name=Ravi, text=Good night: WhatsApp isn't open"]
    assert STEPS.get() is None  # only while a routine runs


def test_step_text_is_short():
    assert step_text("set_alarm", {"time": "06:00", "label": ""}) == "set_alarm time=06:00"
    assert len(step_text("type_text", {"text": "x" * 500})) < 60

