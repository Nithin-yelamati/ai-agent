"""Workflows run by name, with checkpoints (app/brain/workflows.py); stand-in steps, nothing really opens."""

import asyncio

import pytest

from app.brain import workflows
from app.brain.workflows import Workflow, WorkflowStore, run, said_to_run, workflow_tools


def go(coro):
    return asyncio.run(coro)


@pytest.fixture
def setup(tmp_path):
    store = WorkflowStore(tmp_path / "workflows.json")
    done, broken = [], set()

    async def step(text):
        if text in broken:
            return False, "VS Code isn't installed"
        done.append(text)
        return True, f"Did {text}."

    def asks(text):
        return "close_app" if text.startswith("close") else None

    tools = {t.name: t.handler for t in workflow_tools(store, step, asks)}
    return store, tools, done, broken


DEV = ["open VS Code", "open the folder D:\\work", "open github.com"]


def test_make_and_run_by_name(setup):
    store, t, done, _ = setup
    assert go(t["create_workflow"]("development environment", DEV))["say_to_run"] == "start my development environment"
    out = go(t["run_workflow"]("development environment"))
    assert out["say"] == ("Did open VS Code. Did open the folder D:\\work. Did open github.com. "
                          "Done: development environment, 3 steps.") and done == DEV


def test_a_failed_step_stops_and_continue_skips_what_worked(setup):
    store, t, done, broken = setup
    go(t["create_workflow"]("development environment", DEV))
    broken.add("open the folder D:\\work")
    out = go(t["run_workflow"]("development environment"))
    assert out["stopped_at"] == 2 and "continue my workflow" in out["say"] and done == ["open VS Code"]
    broken.clear()
    out = go(t["run_workflow"](resume=True))  # "continue my workflow": the newest one that stopped
    assert out["done_steps"] == 2 and done == DEV  # VS Code wasn't opened twice
    assert "No workflow is waiting" in go(t["run_workflow"](resume=True))["error"]


def test_the_checkpoint_survives_a_restart(setup, tmp_path):
    store, t, done, broken = setup
    go(t["create_workflow"]("morning", ["open outlook", "open teams"]))
    broken.add("open teams")
    go(t["run_workflow"]("morning"))
    again = WorkflowStore(tmp_path / "workflows.json")  # a new Jarvis reads the same file
    flow = go(again.find("morning"))
    assert flow.done == [0] and "stopped at step 2" in flow.last_result


def test_steps_that_need_a_yes_cant_be_saved(setup):
    _, t, _, _ = setup
    out = go(t["create_workflow"]("night", ["close chrome", "set volume to 10"]))
    assert "needs your yes" in out["error"]
    assert "up to" in go(t["create_workflow"]("long", [f"open app {i}" for i in range(20)]))["error"]
    assert "error" in go(t["create_workflow"]("", ["open notepad"]))


def test_names_said_loosely_and_unknown_names(setup):
    store, t, _, _ = setup
    go(t["create_workflow"]("Development Environment", DEV))
    assert go(store.find("my development environment")).name == "Development Environment"
    assert go(store.find("development enviroment")) is not None  # one letter missing: still it
    assert go(store.find("dev")) is None  # not guessed
    assert "There are: Development Environment" in go(t["run_workflow"]("study setup"))["error"]
    assert go(t["list_workflows"]())["workflows"][0]["steps"] == DEV
    assert go(t["delete_workflow"]("development environment")) == {"deleted_workflow": "Development Environment"}


def test_what_starts_a_workflow():
    assert said_to_run("Jarvis, start my development environment") == ("development environment", False)
    assert said_to_run("set up my study workflow") == ("study", False)
    assert said_to_run("continue my workflow") == ("", True)
    assert said_to_run("resume the morning workflow") == ("morning", True)
    assert said_to_run("what's the time") is None


def test_one_step_crashing_is_reported(tmp_path):
    store = WorkflowStore(tmp_path / "w.json")

    async def boom(text):
        raise RuntimeError("no screen")

    out = go(run(store, Workflow("x", ["open notepad"]), boom))
    assert out["stopped_at"] == 1 and "no screen" in out["problem"]


def test_start_my_workflow_runs_without_the_ai(monkeypatch, tmp_path):
    """Through the laptop's own path: 'start my X' is the owner's steps, no AI choosing (OfflineFallbackBrain)."""
    import types

    from app.contracts import CallContext
    from app.desktop.offline import OfflineFallbackBrain

    ran = []

    async def named(text):
        if said_to_run(text) and "development" in text:
            ran.append(text)
            return "Done: development environment, 3 steps."
        return None

    async def online():
        return True

    brain = OfflineFallbackBrain(types.SimpleNamespace(workflow_named=named), is_online=online)
    ctx = CallContext("t", "local", "en-IN", "", "")
    assert go(brain._by_itself(ctx, "start my development environment", False)).startswith("Done")
    assert ran == ["start my development environment"]
    assert workflows.MAX_STEPS == 15


def test_the_brains_own_steps(monkeypatch):
    """CoordinatorBrain.workflow_step: the laptop's rules first; a step needing a yes is refused."""
    from app.tools import system
    from tests.test_coordinator import ScriptedLLM, brain, say

    async def change_volume(by, target=""):
        return {"volume": 60}

    monkeypatch.setattr(system, "change_volume", change_volume)
    b = brain(ScriptedLLM(say("Opened the project.")))
    assert go(b.workflow_step("volume up")) == (True, "Turned it up.")  # no AI call for this
    assert b.step_needs_yes("send hello to Ravi") and b.step_needs_yes("shut down the laptop")
    assert b.step_needs_yes("open notepad") is None
    ok, said = go(b.workflow_step("open my college project in the usual way"))  # not a plain command: the AI
    assert ok and said == "Opened the project."
    assert go(b.workflow_named("start my nothing")) is None  # no such workflow: the usual way
