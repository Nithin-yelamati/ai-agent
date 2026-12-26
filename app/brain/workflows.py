"""Workflows: the owner's own list of steps, run by name whenever they ask (Jai Surya; master prompt phase 11).

    "make a workflow called development environment: open VS Code, open the folder D:\\work, open github.com"
    "start my development environment"        -> the steps in order, at once, without a time set
    "continue my workflow"                    -> after a step failed: from that step on, the ones done stay done

Unlike routines (app/brain/routines.py) they have no time: they run when asked. Each step is a plain command and is
done the fastest way that works (CoordinatorBrain.workflow_step): the laptop's own rules first, the AI only for a
step the rules don't know. What is done is saved after every step (a checkpoint), so a failed or interrupted run
never repeats the steps that worked.

A step that needs the owner's yes (sending, deleting, closing, switching off) can't be in a workflow: it is refused
when the workflow is made, and if the AI reaches one while running, the workflow stops there and says so.
Kept in <data dir>/workflows.json.
"""

from __future__ import annotations

import asyncio
import json
import re
import time
import uuid
from collections.abc import Awaitable, Callable
from dataclasses import asdict, dataclass, field, fields
from difflib import SequenceMatcher
from pathlib import Path

from app.agents.base import Tool, params

MAX_STEPS = 15
FILE = "workflows.json"
# What "start my X" can be: the words around the workflow's name that aren't part of it
_RUN = re.compile(r"^\W*(?:(?:ok|okay|hey jarvis|jarvis|please|now)\W+)*(?:start|run|open|begin|launch|do|set up|"
                  r"get|load)\s+(?:up\s+)?(?:my\s+|the\s+)?(?P<name>.+?)(?:\s+(?:workflow|routine|setup|please|now))?"
                  r"\W*$", re.I)
_CONTINUE = re.compile(r"^\W*(?:(?:ok|okay|jarvis|please|now)\W+)*(?:continue|resume|finish|carry on with)\s+"
                       r"(?:my\s+|the\s+)?(?:(?P<name>.+?)\s+)?workflow\W*$", re.I)


@dataclass
class Workflow:
    name: str
    steps: list[str]
    id: str = field(default_factory=lambda: uuid.uuid4().hex[:10])
    created_at: float = field(default_factory=time.time)
    done: list[int] = field(default_factory=list)  # steps done in the run that stopped (the checkpoint)
    last_run: float = 0.0
    last_result: str = ""

    @classmethod
    def from_dict(cls, data: dict) -> Workflow:
        known = {f.name for f in fields(cls)}
        return cls(**{k: v for k, v in data.items() if k in known})

    def brief(self) -> dict:
        stopped = {"stopped_at_step": len(self.done) + 1} if self.done else {}
        return {"name": self.name, "steps": self.steps, **stopped}


def _norm(text: str) -> str:
    return " ".join(re.sub(r"[^\w\s]", " ", (text or "").lower()).split())


class WorkflowStore:
    def __init__(self, path: Path | None = None) -> None:
        self._path = path

    def path(self) -> Path:
        if self._path is not None:
            return self._path
        from app.tools._shell import data_dir

        return data_dir() / FILE

    def _read(self) -> list[Workflow]:
        try:
            return [Workflow.from_dict(d) for d in json.loads(self.path().read_text(encoding="utf-8"))]
        except (OSError, ValueError, TypeError):
            return []

    def _write(self, flows: list[Workflow]) -> None:
        path = self.path()
        tmp = path.with_suffix(".tmp")
        tmp.write_text(json.dumps([asdict(f) for f in flows], ensure_ascii=False, indent=1), encoding="utf-8")
        tmp.replace(path)

    async def list(self) -> list[Workflow]:
        return await asyncio.to_thread(self._read)

    async def save(self, flow: Workflow) -> None:
        def write():
            flows = [f for f in self._read() if f.id != flow.id and _norm(f.name) != _norm(flow.name)]
            self._write([*flows, flow])
        await asyncio.to_thread(write)

    async def delete(self, flow_id: str) -> None:
        await asyncio.to_thread(lambda: self._write([f for f in self._read() if f.id != flow_id]))

    async def find(self, name: str) -> Workflow | None:
        """By name: exactly, or very nearly ("dev environment" for "development environment" isn't guessed)."""
        want = _norm(name).removeprefix("my ").removesuffix(" workflow")
        flows = await self.list()
        exact = [f for f in flows if _norm(f.name) == want]
        if exact:
            return exact[0]
        close = sorted(((SequenceMatcher(None, want, _norm(f.name)).ratio(), f) for f in flows), key=lambda x: -x[0])
        return close[0][1] if close and close[0][0] >= 0.85 else None


Step = Callable[[str], Awaitable[tuple[bool, str]]]


async def run(store: WorkflowStore, flow: Workflow, do_step: Step, resume: bool = False) -> dict:
    """Do the steps in order (from the checkpoint when resuming); stop at the first that fails."""
    start = len(flow.done) if resume else 0
    if not resume:
        flow.done = []
    said = []
    for i in range(start, len(flow.steps)):
        try:
            ok, reply = await do_step(flow.steps[i])
        except Exception as exc:  # one step's trouble is reported, never the whole Jarvis
            ok, reply = False, f"that didn't work: {exc}"
        if not ok:
            flow.last_run, flow.last_result = time.time(), f"stopped at step {i + 1}: {reply}"
            await store.save(flow)  # the checkpoint: the steps before this one stay done
            return {"workflow": flow.name, "done_steps": len(flow.done), "stopped_at": i + 1, "step": flow.steps[i],
                    "problem": reply, "say": f"Step {i + 1}, {flow.steps[i]}, didn't work: {reply}. "
                                          f"Say 'continue my workflow' to go on from there."}
        flow.done.append(i)
        said.append(reply)
        await store.save(flow)
    flow.done, flow.last_run, flow.last_result = [], time.time(), "done"
    await store.save(flow)
    n = len(flow.steps) - start
    # what each step found or did, so "the weather" is told (24 Dec: only "Done: morning, 2 steps" came back, and
    # the reply was "checking the weather now")
    told = " ".join(r.strip() for r in said if r and r.strip() not in ("", "Done."))
    return {"workflow": flow.name, "done_steps": n, "steps_said": said,
            "say": f"{told} Done: {flow.name}, {n} step{'s' * (n != 1)}.".strip()}


def workflow_tools(store: WorkflowStore, do_step: Step, needs_yes: Callable[[str], str | None]) -> list[Tool]:
    """needs_yes(step) -> the tool that would ask first, or None: such steps can't be saved."""
    last = {"name": ""}

    async def create_workflow(name: str, steps: list[str]) -> dict:
        name = (name or "").strip()
        steps = [s.strip() for s in steps or [] if s and s.strip()]
        if not name or not steps:
            return {"error": "Say the workflow's name and its steps, e.g. 'open VS Code, open github.com'."}
        if len(steps) > MAX_STEPS:
            return {"error": f"A workflow can have up to {MAX_STEPS} steps."}
        asks = [(s, t) for s in steps if (t := needs_yes(s))]
        if asks:
            step, tool = asks[0]
            return {"error": f"'{step}' needs your yes each time ({tool.replace('_', ' ')}), so it can't be in a "
                             "workflow. Leave it out and say it yourself."}
        old = await store.find(name)
        flow = Workflow(name, steps, id=old.id if old and _norm(old.name) == _norm(name) else uuid.uuid4().hex[:10])
        await store.save(flow)
        return {"saved_workflow": name, "steps": steps, "say_to_run": f"start my {name}"}

    async def run_workflow(name: str = "", resume: bool = False) -> dict:
        flow = await store.find(name) if name else None
        if flow is None and resume:
            stopped = [f for f in await store.list() if f.done]
            flow = max(stopped, key=lambda f: f.last_run) if stopped else None
            if flow is None:
                return {"error": "No workflow is waiting to be continued."}
        if flow is None:
            names = [f.name for f in await store.list()]
            return {"error": f"There's no workflow called {name!r}." + (f" There are: {', '.join(names)}." if names
                                                                        else " Make one first.")}
        last["name"] = flow.name
        return await run(store, flow, do_step, resume=resume and bool(flow.done))

    async def list_workflows() -> dict:
        flows = await store.list()
        return {"workflows": [f.brief() for f in flows]} if flows else {"workflows": [], "note": "No workflows yet."}

    async def delete_workflow(name: str) -> dict:
        flow = await store.find(name)
        if flow is None:
            return {"error": f"There's no workflow called {name!r}."}
        await store.delete(flow.id)
        return {"deleted_workflow": flow.name}

    step_list = {"type": "array", "items": {"type": "string"}, "description": "plain commands, in order"}
    return [
        Tool("create_workflow", "Save a workflow: steps run in order whenever the owner asks by its name, with no set "
             "time ('make a workflow called development environment: open VS Code, open the folder D:\\work, open "
             "github.com'). For a set time use create_routine.",
             params(["name", "steps"], name={"type": "string"}, steps=step_list), create_workflow),
        Tool("run_workflow", "Run a saved workflow now ('start my development environment'); resume=true continues "
             "the one that stopped from the failed step ('continue my workflow').",
             params(name={"type": "string"}, resume={"type": "boolean"}), run_workflow, timeout=120),
        Tool("list_workflows", "List the owner's workflows and their steps.", params(), list_workflows),
        Tool("delete_workflow", "Delete a workflow by name, when the owner clearly asks.",
             params(["name"], name={"type": "string"}), delete_workflow, confirm="Delete the workflow {name}?"),
    ]


def said_to_run(text: str) -> tuple[str, bool] | None:
    """('development environment', False) for "start my development environment"; ('', True) for "continue my
    workflow". Only the words: whether such a workflow exists is the store's to say."""
    if m := _CONTINUE.match(text or ""):
        return (m["name"] or "").strip(), True
    if m := _RUN.match(text or ""):
        return m["name"].strip(), False
    return None
