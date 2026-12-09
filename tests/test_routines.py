"""Routines: parsing, when they're due, the scheduler, tools, Coordinator flow and API (fake LLM, no keys)."""

import asyncio
import datetime as dt

from app.agents.base import LLMResponse, ToolCall
from app.agents.coordinator import CoordinatorBrain
from app.agents.tool_contract import check_tools
from app.brain.routines import (
    InMemoryRoutineStore,
    Routine,
    Scheduler,
    parse_days,
    parse_time,
    routine_tools,
)
from app.contracts import CallContext
from tests.test_coordinator import FakeAgent, ScriptedLLM, call, collect, local, say

U = "owner"
TUE_2200 = dt.datetime(2026, 12, 1, 22, 0, 5)  # a Tuesday


def run(coro):
    return asyncio.run(coro)


def use(tool: str, **args) -> LLMResponse:
    """Like call(), but the tool may have a parameter called `name`."""
    return LLMResponse(tool_calls=[ToolCall(id="c1", name=tool, args=args)], model="fake")


def night(**kw) -> Routine:
    return Routine(**{"name": "night routine", "time": "22:00", "days": parse_days("daily"),
                      "steps": "Close all apps and set an alarm for 6 am.", **kw})


# ---- parsing --------------------------------------------------------------------------------------


def test_parse_time():
    assert [parse_time(t) for t in ["22:00", "10 pm", "10:30pm", "7am", "07.15", "12 am", "12 pm"]] == [
        "22:00", "22:00", "22:30", "07:00", "07:15", "00:00", "12:00"]
    assert [parse_time(t) for t in ["25:00", "13 pm", "soon", "", "10:61"]] == [None] * 5


def test_parse_days():
    assert parse_days("daily") == ["mon", "tue", "wed", "thu", "fri", "sat", "sun"]
    assert parse_days("Weekdays") == ["mon", "tue", "wed", "thu", "fri"]
    assert parse_days("monday, friday") == ["mon", "fri"]
    assert parse_days("sat and sun") == ["sat", "sun"]
    assert parse_days(["Wednesday"]) == ["wed"]
    assert parse_days("someday") is None


def test_due_window_and_once_a_day():
    r = night()
    assert r.due(TUE_2200)
    assert r.due(TUE_2200 + dt.timedelta(minutes=9))  # started a bit late: still runs
    assert not r.due(TUE_2200 + dt.timedelta(minutes=11))  # too late: skipped
    assert not r.due(TUE_2200 - dt.timedelta(minutes=1))
    assert not night(days=["mon"]).due(TUE_2200)
    assert not night(enabled=False).due(TUE_2200)
    assert not night(last_run="2026-12-01").due(TUE_2200)  # already ran today


# ---- scheduler ------------------------------------------------------------------------------------


def test_scheduler_runs_due_routines_once_and_saves_the_result():
    store, ran = InMemoryRoutineStore(), []
    run(store.save(U, night()))
    run(store.save(U, night(name="morning", time="07:00")))

    async def do(routine):
        ran.append(routine.name)
        return "Closed 3 apps, alarm set for 6 am."

    s = Scheduler(store, U, do, clock=lambda: TUE_2200)
    assert run(s.tick()) == ["night routine"]
    assert run(s.tick()) == []  # not twice
    (r,) = [x for x in run(store.list(U)) if x.name == "night routine"]
    assert (r.last_run, r.last_result) == ("2026-12-01", "Closed 3 apps, alarm set for 6 am.")
    assert ran == ["night routine"]


def test_two_schedulers_sharing_a_store_run_it_once():
    """Server and laptop app both running: the run claim stops a double run."""
    store, ran = InMemoryRoutineStore(), []
    run(store.save(U, night()))

    async def do(routine):
        ran.append(1)
        return "ok"

    a, b = Scheduler(store, U, do, clock=lambda: TUE_2200), Scheduler(store, U, do, clock=lambda: TUE_2200)
    run(store.save(U, night(id=run(store.list(U))[0].id)))  # b sees a fresh copy (last_run empty)
    run(a.tick())
    for r in run(store.list(U)):
        r.last_run = ""  # pretend b loaded it before a saved
    run(b.tick())
    assert ran == [1]


def test_failed_routine_is_recorded():
    store = InMemoryRoutineStore()
    run(store.save(U, night()))

    async def boom(routine):
        raise RuntimeError("laptop asleep")

    run(Scheduler(store, U, boom, clock=lambda: TUE_2200).tick())
    assert run(store.list(U))[0].last_result == "Failed: laptop asleep"


# ---- tools ----------------------------------------------------------------------------------------


def tools(store, run_now=None):
    async def default(r):
        return "done"

    return {t.name: t for t in routine_tools(store, U, run_now or default)}


def test_routine_tools_follow_contract_3():
    assert check_tools(list(tools(InMemoryRoutineStore()).values())) == []


def test_create_routine_validates_and_updates_by_name():
    store = InMemoryRoutineStore()
    t = tools(store)
    create = t["create_routine"].handler
    assert "time" in run(create(name="x", time="soon", days="daily", steps="do it"))["error"]
    assert "days" in run(create(name="x", time="22:00", days="someday", steps="do it"))["error"]
    assert run(create(name="Night routine", time="10 pm", days="daily", steps="Close all apps."))["saved"] == {
        "name": "Night routine", "time": "22:00", "days": "every day", "steps": "Close all apps."}
    run(create(name="night routine", time="10:30 pm", days="weekdays", steps="Close all apps, lock."))
    (r,) = run(store.list(U))
    assert (r.time, r.days, r.steps) == ("22:30", ["mon", "tue", "wed", "thu", "fri"], "Close all apps, lock.")


def test_create_routine_asks_first_with_the_exact_steps():
    t = tools(InMemoryRoutineStore())
    assert t["create_routine"].confirm.format(days="daily", time="22:00", steps="Close all apps.") == (
        'daily at 22:00, I\'ll do this on my own: "Close all apps.". Save this routine?')
    assert t["run_routine_now"].confirm  # running on demand asks too


def test_list_delete_and_run_now():
    store = InMemoryRoutineStore()
    run(store.save(U, night()))

    async def now(r):
        return f"ran {r.name}"

    t = tools(store, now)
    assert run(t["list_routines"].handler())["routines"][0]["last_run"] == "never"
    assert run(t["run_routine_now"].handler(name="night"))["result"] == "ran night routine"
    assert "error" in run(t["delete_routine"].handler(name="nope"))
    assert run(t["delete_routine"].handler(name="night routine")) == {"deleted": "night routine"}
    assert run(store.list(U)) == []


# ---- through the Coordinator ---------------------------------------------------------------------------


def brain(llm, agents=None, store=None):
    return CoordinatorBrain(llm=llm, agents=agents if agents is not None else [FakeAgent()], owner_name="Hemanth",
                            routines=store or InMemoryRoutineStore(), clock=lambda: TUE_2200)


def test_creating_a_routine_needs_a_yes():
    store = InMemoryRoutineStore()
    llm = ScriptedLLM(
        use("create_routine", name="night routine", time="22:00", days="daily",
             steps="Close all apps and set an alarm for 6 am."),
        call("confirm_action", confirmation_id="PLACEHOLDER", approved=True),
        say("Saved. I'll do it every night at 10."),
    )
    b = brain(llm, store=store)
    (question,) = collect(b.respond(local(), [], "Every night at 10 close everything and set an alarm for 6"))
    assert question == ('daily at 22:00, I\'ll do this on my own: "Close all apps and set an alarm for 6 am.". '
                        "Save this routine?")
    assert run(store.list(U)) == []  # nothing saved before the yes

    cid = b._get_pending("local_1")["confirmation_id"]
    llm.responses[0].tool_calls[0].args["confirmation_id"] = cid
    assert collect(b.respond(local(), [], "yes")) == ["Saved. I'll do it every night at 10."]
    (r,) = run(store.list(U))
    assert (r.name, r.time, r.days[0]) == ("night routine", "22:00", "mon")
    assert b._get_pending("local_1") is None


def test_saying_no_saves_nothing():
    store = InMemoryRoutineStore()
    llm = ScriptedLLM(use("create_routine", name="r", time="22:00", days="daily", steps="Close all apps."),
                      call("confirm_action", confirmation_id="X", approved=False), say("Okay, not saved."))
    b = brain(llm, store=store)
    collect(b.respond(local(), [], "every night close apps"))
    llm.responses[0].tool_calls[0].args["confirmation_id"] = b._get_pending("local_1")["confirmation_id"]
    collect(b.respond(local(), [], "no"))
    assert run(store.list(U)) == []


def test_running_a_routine_approves_its_steps_automatically():
    comm = FakeAgent()  # asks to confirm, like place_call
    llm = ScriptedLLM(
        call("ask_communication_agent", instruction="Call +919812345678 and ask if she had dinner"),
        say("Should I call Amma?"),
        say("Called Amma to ask about dinner."),
    )
    b = brain(llm, [comm])
    result = run(b.run_routine(night(steps="Call Amma (+919812345678) and ask if she had dinner.")))
    assert result == "Called Amma to ask about dinner."
    assert comm.confirmed == [("conf1", True)]  # approved when the routine was saved
    first = llm.requests[0]
    assert "approved these steps in advance" in first["messages"][0].content
    assert not {"create_routine", "delete_routine"} & {t["name"] for t in first["tools"]}  # no routines in routines


def test_phone_calls_never_get_routine_tools():
    llm = ScriptedLLM(say("Hi"))
    b = brain(llm)
    phone = CallContext("CA1", "inbound", "en-IN", "+919999999999", "+15550001111")
    collect(b.respond(phone, [], "every night close everything"))
    assert not any(t["name"].endswith("routine") or t["name"] == "list_routines" for t in llm.requests[0]["tools"])


# ---- API --------------------------------------------------------------------------------------------


def test_routines_api():
    from tests.test_brain_api import KEY, make_client

    async def fake_run(r):
        return f"did {r.name}"

    b = brain(ScriptedLLM())
    b.scheduler.run = fake_run
    client, _ = make_client(b)
    try:
        assert client.post("/brain/routines", json={"name": "Night", "time": "nope", "steps": "x"},
                           headers=KEY).status_code == 422
        r = client.post("/brain/routines", json={"name": "Night", "time": "10 pm", "days": "weekdays",
                                                 "steps": "Close all apps."}, headers=KEY).json()["routine"]
        assert (r["time"], r["days"]) == ("22:00", ["mon", "tue", "wed", "thu", "fri"])
        assert [x["name"] for x in client.get("/brain/routines", headers=KEY).json()["routines"]] == ["Night"]
        assert client.post(f"/brain/routines/{r['id']}/run", headers=KEY).json() == {"result": "did Night"}
        assert client.get("/brain/routines", headers=KEY).json()["routines"][0]["last_result"] == "did Night"
        assert client.delete(f"/brain/routines/{r['id']}", headers=KEY).json() == {"deleted": r["id"]}
        assert client.delete(f"/brain/routines/{r['id']}", headers=KEY).status_code == 404
    finally:
        from app.main import app

        app.dependency_overrides.clear()


def test_routines_api_needs_the_coordinator():
    from app.brain.stub import StubBrain
    from app.main import app
    from tests.test_brain_api import KEY, make_client

    client, _ = make_client(StubBrain())
    try:
        assert client.get("/brain/routines", headers=KEY).status_code == 501
    finally:
        app.dependency_overrides.clear()


# ---- one-off scheduled tasks ("call Hemanth at 6 pm and ask ...") ------------------------------------


def test_one_off_routine_runs_once_on_its_date_then_switches_off():
    store, ran = InMemoryRoutineStore(), []
    run(store.save(U, Routine(name="call Hemanth", time="22:00", days=[], date="2026-12-01",
                              steps="Call Hemanth (+919812345678) and ask if he is free.")))

    async def do(routine):
        ran.append(routine.name)
        return "Called Hemanth."

    assert run(Scheduler(store, U, do, clock=lambda: TUE_2200 - dt.timedelta(days=1)).tick()) == []  # other day
    assert run(Scheduler(store, U, do, clock=lambda: TUE_2200).tick()) == ["call Hemanth"]
    (r,) = run(store.list(U))
    assert not r.enabled and r.last_result == "Called Hemanth."
    assert run(Scheduler(store, U, do, clock=lambda: TUE_2200 + dt.timedelta(days=7)).tick()) == []
    assert ran == ["call Hemanth"]


def test_create_routine_today_or_tomorrow_is_a_one_off():
    store = InMemoryRoutineStore()
    now = dt.datetime(2026, 12, 1, 17, 0)  # Tuesday 5 pm

    async def run_now(r):
        return "ran"

    tools = {t.name: t for t in routine_tools(store, U, run_now, clock=lambda: now)}
    create = tools["create_routine"].handler
    out = run(create(name="call Hemanth", time="6 pm", days="today",
                     steps="Call Hemanth (+919812345678) and ask if he is free."))
    assert out["saved"]["days"] == "once, 2026-12-01"
    (r,) = run(store.list(U))
    assert (r.date, r.time, r.days) == ("2026-12-01", "18:00", [])
    assert r.due(dt.datetime(2026, 12, 1, 18, 0, 10)) and not r.due(dt.datetime(2026, 12, 8, 18, 0, 10))

    out = run(create(name="call Amma", time="9 am", days="tomorrow", steps="Call Amma (+919800000000)."))
    assert out["saved"]["days"] == "once, 2026-12-02"
    assert "already past" in run(create(name="x", time="4 pm", days="today", steps="Call x."))["error"]
    assert run(create(name="weekly", time="4 pm", days="monday", steps="Call x."))["saved"]["days"] == "mon"


def test_finished_one_offs_are_hidden_from_the_list():
    store = InMemoryRoutineStore()
    run(store.save(U, night()))
    run(store.save(U, Routine(name="done call", time="10:00", days=[], date="2026-11-30", enabled=False,
                              steps="Call x.")))

    async def run_now(r):
        return "ran"

    tools = {t.name: t for t in routine_tools(store, U, run_now)}
    names = [r["name"] for r in run(tools["list_routines"].handler())["routines"]]
    assert names == ["night routine"]
