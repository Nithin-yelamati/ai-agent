"""'Call me when it's done' (Nithin): watch a job on the laptop and tell the owner when it finishes.

    "call me when the download is done"            -> watch the Downloads folder
    "call me when the render is done / VLC closes"  -> watch a running program until it exits
    "run train.py and call me when it's done"       -> run a command, report success or the error

When the job ends the owner gets a Telegram message and (if Twilio is set up and they asked for a
call) a phone call in CALL_LANGUAGE (Telugu by default) that reads it out. Watches run inside Jarvis,
so they stop if Jarvis is closed.
"""

from __future__ import annotations

import asyncio
import logging
import time
from dataclasses import dataclass, field
from pathlib import Path
from xml.sax.saxutils import escape, quoteattr

log = logging.getLogger(__name__)

DONE_WORDS = {  # what the call says: intro, the news, "once again", the news
    "te-IN": ("సార్, మీ ల్యాప్‌టాప్‌లో పని అయిపోయింది.", "మళ్ళీ చెప్తున్నాను."),
    "hi-IN": ("सर, आपके लैपटॉप पर काम पूरा हो गया।", "फिर से।"),
    "en-IN": ("Sir, the work on your laptop is done.", "Once again."),
}


def call_twiml(text: str, language: str | None = None) -> str:
    """The call that reads `text` out twice in CALL_LANGUAGE, then hangs up (no web server needed)."""
    from app.config import get_settings
    from app.voice.languages import get_language

    lang = get_language(language or get_settings().call_language or "te-IN")
    intro, again = DONE_WORDS.get(lang.code, DONE_WORDS["en-IN"])
    say = "".join(f"<Say voice={quoteattr(lang.twilio_voice)} language={quoteattr(lang.code)}>{escape(line)}</Say>"
                  '<Pause length="1"/>' for line in (intro, text, again, text))
    return f'<?xml version="1.0" encoding="UTF-8"?><Response>{say}<Hangup/></Response>'


async def notify_owner(text: str, call: bool = True) -> dict:
    """Telegram message always (if set up); a phone call too when `call` and Twilio is set up."""
    from app.tools import telegram
    from app.tools.reminders import calls_ready

    out: dict = {"message": text}
    sent = await telegram.send_text(f"✅ {text}")
    out["telegram"] = "error" not in sent
    if call and calls_ready():
        from app.config import get_settings
        from app.voice.twilio_rest import TwilioRest

        s = get_settings()
        try:
            await TwilioRest(s.twilio_account_sid, s.twilio_auth_token, s.twilio_phone_number).create_call(
                s.owner_phone_number, twiml=call_twiml(text))
            out["called"] = True
        except Exception as exc:  # no credit, no internet...
            log.warning("when_done: call failed: %s", exc)
            out["called"] = False
    return out


# ---- watching a download -------------------------------------------------------------------------

# Files browsers write while downloading: Chrome/Edge/Brave .crdownload, Firefox .part, Opera .opdownload
PARTIAL = (".crdownload", ".part", ".partial", ".download", ".opdownload", ".tmp")
POLL = 5.0  # seconds between checks
QUIET = 10.0  # a finished file must not change for this long
MAX_WAIT = 12 * 3600.0  # give up after 12 hours


def downloads_folder() -> Path:
    from app.tools._shell import home, known_folder

    return known_folder("downloads") or home() / "Downloads"


def partial_files(folder: Path) -> list[Path]:
    try:
        return [p for p in folder.iterdir() if p.is_file() and p.suffix.lower() in PARTIAL]
    except OSError:
        return []


def newest_file(folder: Path, since: float) -> Path | None:
    """The most recently changed finished file in `folder`, changed after `since` (epoch seconds)."""
    try:
        files = [p for p in folder.iterdir() if p.is_file() and p.suffix.lower() not in PARTIAL]
    except OSError:
        return None
    files = [p for p in files if p.stat().st_mtime >= since]
    return max(files, key=lambda p: p.stat().st_mtime, default=None)


async def wait_download(folder: Path | None = None, *, poll: float = POLL, quiet: float = QUIET,
                        max_wait: float = MAX_WAIT, clock=time.time, sleep=asyncio.sleep) -> dict:
    """Wait until nothing in Downloads is still downloading and the newest file has stopped
    changing for `quiet` seconds. Returns {"file": name} or {"error": ...}."""
    folder = folder or downloads_folder()
    started = clock()
    since = started - 120  # a download that finished just before the owner asked still counts
    last: tuple[str, int] | None = None
    still_since = started
    while clock() - started < max_wait:
        if partial_files(folder):
            last = None
        else:
            newest = newest_file(folder, since)
            if newest is not None:
                try:
                    now_state = (newest.name, newest.stat().st_size)
                except OSError:
                    now_state = None
                if now_state != last:
                    last, still_since = now_state, clock()
                elif clock() - still_since >= quiet:
                    return {"file": newest.name}
        await sleep(poll)
    return {"error": "No download finished in 12 hours."}


# ---- watching a program --------------------------------------------------------------------------


def process_image(name: str) -> str:
    """'VS Code' -> 'Code.exe', 'vlc' -> 'vlc.exe' (the name tasklist shows)."""
    from app.tools.apps import KNOWN_APPS, normalize

    key = normalize(name)
    known = KNOWN_APPS.get(key)
    if known:
        return known.process
    image = key.replace(" ", "")
    return image if image.endswith(".exe") else image + ".exe"


async def is_running(image: str) -> bool:
    from app.tools._shell import run as run_cmd

    out = await run_cmd(["tasklist", "/FI", f"IMAGENAME eq {image}", "/FO", "CSV", "/NH"])
    return image.lower() in out.stdout.lower()


async def wait_program(image: str, *, running=None, poll: float = 10.0, max_wait: float = MAX_WAIT,
                       clock=time.time, sleep=asyncio.sleep) -> dict:
    """Wait until no process called `image` is running. Errors at once if it isn't running now."""
    running = running or is_running
    if not await running(image):
        return {"error": f"{image} isn't running, so there's nothing to wait for."}
    started = clock()
    while clock() - started < max_wait:
        await sleep(poll)
        if not await running(image):
            return {"closed": image, "minutes": round((clock() - started) / 60)}
    return {"error": f"{image} was still running after 12 hours."}


# ---- running a command ---------------------------------------------------------------------------

TAIL_LINES = 5  # last lines of output kept for the report


async def _stop(proc) -> None:
    """End the command and everything it started, then reap it. On Windows killing the shell (cmd.exe) leaves
    the program it ran going, so the whole tree goes (taskkill /T)."""
    import subprocess
    import sys

    if proc.returncode is None:
        try:
            if sys.platform == "win32":
                await asyncio.to_thread(subprocess.run, ["taskkill", "/T", "/F", "/PID", str(proc.pid)],
                                        capture_output=True, timeout=10,
                                        creationflags=getattr(subprocess, "CREATE_NO_WINDOW", 0))
            else:
                proc.kill()
        except (OSError, subprocess.TimeoutExpired, ProcessLookupError):
            log.debug("couldn't stop the command", exc_info=True)
    try:
        await asyncio.wait_for(proc.wait(), 5)  # reap it: no leaked process handle or pipe
    except (TimeoutError, ProcessLookupError):
        log.warning("the command didn't stop within 5 s")


async def run_command(command: str, folder: str = "", *, max_wait: float = MAX_WAIT) -> dict:
    """Run `command` in a shell (cmd on Windows) in `folder` and wait for it. Returns the exit code,
    whether it worked, and the last few lines it printed (errors usually end up there)."""
    import subprocess

    cwd = Path(folder).expanduser() if folder else None
    if cwd is not None and not cwd.is_dir():
        return {"error": f"There's no folder {folder!r}."}
    started = time.time()
    proc = await asyncio.create_subprocess_shell(
        command, cwd=cwd, stdout=asyncio.subprocess.PIPE, stderr=asyncio.subprocess.STDOUT,
        creationflags=getattr(subprocess, "CREATE_NO_WINDOW", 0))
    tail: list[str] = []
    try:
        async with asyncio.timeout(max_wait):
            async for raw in proc.stdout:
                line = raw.decode("utf-8", "replace").rstrip()
                if line:
                    tail = (tail + [line])[-TAIL_LINES:]
            code = await proc.wait()
    except TimeoutError:
        await _stop(proc)
        return {"error": "It was still running after 12 hours, so I stopped it.", "last_output": tail}
    except asyncio.CancelledError:  # the owner said "stop watching": don't leave it running unseen
        await _stop(proc)
        raise
    return {"ok": code == 0, "exit_code": code, "minutes": round((time.time() - started) / 60),
            "last_output": tail}


# ---- jobs in the background ----------------------------------------------------------------------

@dataclass
class Job:
    id: str
    what: str  # "the download", "Blender", "python train.py"
    call: bool
    task: asyncio.Task | None = None
    started: float = field(default_factory=time.time)


JOBS: dict[str, Job] = {}


def report(job: Job, result: dict) -> str:
    """One sentence for the owner about how the job ended."""
    if "error" in result:
        return f"{job.what}: {result['error']}"
    if "file" in result:
        return f"Your download finished: {result['file']}."
    if "closed" in result:
        return f"{job.what} has finished (it closed after {result['minutes']} min)."
    if result.get("ok"):
        return f"{job.what} finished successfully after {result['minutes']} min."
    last = (result.get("last_output") or [""])[-1][:150]
    return f"{job.what} failed (exit code {result.get('exit_code')}) after {result['minutes']} min. " \
           + (f"Last line: {last}" if last else "")


def start(what: str, waiter, call: bool = True, notify=None) -> Job:
    """Run `waiter` (a coroutine) in the background; when it ends, tell the owner."""
    from app.tools._shell import new_id

    notify = notify or notify_owner
    job = Job(id=new_id(), what=what, call=call)

    async def watch() -> None:
        try:
            result = await waiter
        except Exception as exc:
            log.exception("when_done: job %s failed", job.id)
            result = {"error": f"watching it failed ({exc})"}
        finally:
            JOBS.pop(job.id, None)
        await notify(report(job, result), call=job.call)

    job.task = asyncio.get_running_loop().create_task(watch(), name=f"when-done-{job.id}")
    JOBS[job.id] = job
    return job


# ---- tools ---------------------------------------------------------------------------------------


async def call_me_when_download_done(call: bool = True) -> dict:
    folder = downloads_folder()
    if not folder.is_dir():
        return {"error": "I can't find your Downloads folder."}
    job = start("the download", wait_download(folder), call)
    return {"watching": "Downloads", "id": job.id, "will_call": call,
            "still_downloading": [p.name for p in partial_files(folder)][:3]}


async def call_me_when_program_done(app: str, call: bool = True) -> dict:
    from app.tools._shell import NOT_WINDOWS, is_windows

    if not is_windows():
        return NOT_WINDOWS
    image = process_image(app)
    if not await is_running(image):
        return {"error": f"{app} isn't running right now, so there's nothing to wait for."}
    job = start(app, wait_program(image), call)
    return {"watching": app, "id": job.id, "will_call": call}


async def run_and_call_me(command: str, folder: str = "", call: bool = True) -> dict:
    if not command.strip():
        return {"error": "What should I run?"}
    if folder and not Path(folder).expanduser().is_dir():
        return {"error": f"There's no folder {folder!r}."}
    job = start(command.strip()[:60], run_command(command, folder), call)
    return {"running": command, "id": job.id, "will_call": call}


async def list_watches() -> dict:
    now = time.time()
    return {"watching": [{"id": j.id, "what": j.what, "minutes_so_far": round((now - j.started) / 60)}
                         for j in JOBS.values()]}


async def cancel_watch(which: str) -> dict:
    key = which.strip().lower()
    found = [j for j in JOBS.values() if j.id == key or (key and key in j.what.lower())]
    if len(found) != 1:
        return {"error": "Say which one; I'm watching: " + (", ".join(j.what for j in JOBS.values()) or "nothing")}
    job = found[0]
    JOBS.pop(job.id, None)
    if job.task and not job.task.done():
        job.task.cancel()
        await asyncio.wait({job.task}, timeout=15)  # until the command is really stopped
    return {"stopped_watching": job.what}


def get_tools():
    from app.agents.base import Tool, params

    call = {"type": "boolean", "description": "phone the owner too (default true); false = Telegram only"}
    return [
        Tool("call_me_when_download_done",
             "Watch the Downloads folder and tell the owner (phone call + Telegram) when the download that's "
             "running finishes, e.g. 'call me when the download is done'.",
             params([], call=call), call_me_when_download_done),
        Tool("call_me_when_program_done",
             "Tell the owner (phone call + Telegram) when a running program finishes and closes: a render, an "
             "installer, a game, a long export, e.g. 'call me when Blender is done'.",
             params(["app"], app={"type": "string", "description": "the program, e.g. 'Blender', 'VLC'"}, call=call),
             call_me_when_program_done),
        Tool("run_and_call_me",
             "Run a command or script on the laptop and tell the owner (phone call + Telegram) when it finishes, "
             "with success or the error, e.g. 'run python train.py in my project folder and call me when done'.",
             params(["command"], command={"type": "string", "description": "exactly what to run"},
                    folder={"type": "string", "description": "optional folder to run it in"}, call=call),
             run_and_call_me, confirm='Run "{command}" and tell you when it finishes?'),
        Tool("list_watches", "What Jarvis is watching for the owner right now (downloads, programs, commands).",
             params(), list_watches),
        Tool("cancel_watch", "Stop watching something, by its id or words ('the download', 'Blender').",
             params(["which"], which={"type": "string"}), cancel_watch),
    ]
