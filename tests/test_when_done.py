"""'Call me when it's done': notifying the owner, watching downloads, programs and commands.
No Windows, no network: the checks and the notifier are faked."""

import asyncio
import os
import sys

import pytest

from app.tools import when_done


def run(coro):
    return asyncio.run(coro)


@pytest.fixture(autouse=True)
def data(tmp_path, monkeypatch):
    monkeypatch.setenv("AGENT_DATA_DIR", str(tmp_path))
    return tmp_path


# ---- telling the owner ---------------------------------------------------------------------------


def test_the_call_reads_the_news_twice_in_telugu_and_hangs_up():
    twiml = when_done.call_twiml("Download finished: video.mp4", "te-IN")
    assert twiml.count("Download finished: video.mp4") == 2
    assert "పని అయిపోయింది" in twiml and 'language="te-IN"' in twiml and twiml.endswith("<Hangup/></Response>")


def test_the_call_escapes_odd_file_names():
    twiml = when_done.call_twiml("done: a<b>&c.txt", "en-IN")
    assert "a&lt;b&gt;&amp;c.txt" in twiml and "<b>" not in twiml


def test_notify_sends_telegram_and_skips_the_call_without_twilio(monkeypatch):
    from app.tools import reminders, telegram

    sent = []

    async def fake_send(text):
        sent.append(text)
        return {"sent_to_phone": True}

    monkeypatch.setattr(telegram, "send_text", fake_send)
    monkeypatch.setattr(reminders, "calls_ready", lambda: False)
    out = run(when_done.notify_owner("Script finished"))
    assert sent == ["✅ Script finished"] and out["telegram"] and "called" not in out


# ---- downloads -----------------------------------------------------------------------------------


def test_partial_files_are_the_ones_still_downloading(tmp_path):
    (tmp_path / "movie.mp4.crdownload").write_text("x")
    (tmp_path / "song.mp3.part").write_text("x")
    (tmp_path / "done.pdf").write_text("x")
    assert sorted(p.name for p in when_done.partial_files(tmp_path)) == ["movie.mp4.crdownload", "song.mp3.part"]
    assert when_done.partial_files(tmp_path / "missing") == []


def test_newest_finished_file_ignores_partials_and_old_files(tmp_path):
    import os

    old, new = tmp_path / "old.zip", tmp_path / "new.zip"
    old.write_text("x")
    new.write_text("x")
    (tmp_path / "next.zip.crdownload").write_text("x")
    os.utime(old, (1000, 1000))
    os.utime(new, (5000, 5000))
    assert when_done.newest_file(tmp_path, since=0).name == "new.zip"
    assert when_done.newest_file(tmp_path, since=6000) is None


class FakeClock:
    """time.time + asyncio.sleep that move together, so a 12-hour wait runs instantly."""

    def __init__(self, on_tick=None):
        self.now, self.on_tick, self.ticks = 10_000.0, on_tick, 0

    def time(self):
        return self.now

    async def sleep(self, seconds):
        self.now += seconds
        self.ticks += 1
        if self.on_tick:
            self.on_tick(self.ticks)


def test_download_is_done_when_nothing_is_partial_and_the_file_stops_changing(tmp_path):
    import os

    partial = tmp_path / "movie.mp4.crdownload"
    partial.write_text("x")

    def browser(tick):  # the browser finishes the download on the 3rd check
        if tick == 3:
            partial.rename(tmp_path / "movie.mp4")
            os.utime(tmp_path / "movie.mp4", (clock.now, clock.now))

    clock = FakeClock(browser)
    out = run(when_done.wait_download(tmp_path, clock=clock.time, sleep=clock.sleep))
    assert out == {"file": "movie.mp4"}
    assert clock.ticks >= 5  # waited for it to stay the same, not just for the rename


def test_download_wait_gives_up_after_the_limit(tmp_path):
    (tmp_path / "stuck.zip.part").write_text("x")
    clock = FakeClock()
    out = run(when_done.wait_download(tmp_path, clock=clock.time, sleep=clock.sleep, max_wait=60))
    assert "error" in out


# ---- programs ------------------------------------------------------------------------------------


def test_program_names_become_process_names():
    assert when_done.process_image("VS Code") == "Code.exe"
    assert when_done.process_image("vlc") == "vlc.exe"
    assert when_done.process_image("handbrake.exe") == "handbrake.exe"


def test_program_wait_ends_when_the_process_exits():
    checks = iter([True, True, True, False])

    async def running(image):
        return next(checks)

    clock = FakeClock()
    out = run(when_done.wait_program("blender.exe", running=running, clock=clock.time, sleep=clock.sleep))
    assert out == {"closed": "blender.exe", "minutes": 0}


def test_program_wait_needs_the_program_running():
    async def running(image):
        return False

    assert "isn't running" in run(when_done.wait_program("x.exe", running=running))["error"]


# ---- commands ------------------------------------------------------------------------------------


def test_command_success_keeps_the_last_lines(tmp_path):
    out = run(when_done.run_command("echo one && echo two", str(tmp_path)))
    assert out["ok"] and out["exit_code"] == 0 and out["last_output"] == ["one", "two"]


def test_command_failure_reports_the_exit_code_and_error():
    out = run(when_done.run_command("echo boom && exit 3"))
    assert not out["ok"] and out["exit_code"] == 3 and out["last_output"] == ["boom"]


def test_command_needs_a_real_folder(tmp_path):
    assert "no folder" in run(when_done.run_command("echo hi", str(tmp_path / "nope")))["error"]


def test_command_that_runs_too_long_is_stopped():
    out = run(when_done.run_command("sleep 5", max_wait=0.3))
    assert "stopped it" in out["error"]


# ---- background jobs -----------------------------------------------------------------------------


def test_report_sentences():
    job = when_done.Job("j1", "python train.py", call=True)
    assert when_done.report(job, {"file": "a.zip"}) == "Your download finished: a.zip."
    assert "finished successfully after 3 min" in when_done.report(job, {"ok": True, "exit_code": 0, "minutes": 3})
    failed = when_done.report(job, {"ok": False, "exit_code": 1, "minutes": 2,
                                    "last_output": ["ModuleNotFoundError: x"]})
    assert "failed (exit code 1)" in failed and "ModuleNotFoundError" in failed
    assert "closed after 7 min" in when_done.report(when_done.Job("j2", "Blender", True), {"closed": "b", "minutes": 7})


def test_a_job_runs_in_the_background_then_tells_the_owner_once():
    told = []

    async def notify(text, call):
        told.append((text, call))

    async def scenario():
        release = asyncio.Event()

        async def waiter():
            await release.wait()
            return {"file": "movie.mp4"}

        job = when_done.start("the download", waiter(), call=False, notify=notify)
        await asyncio.sleep(0)
        assert job.id in when_done.JOBS and told == []  # still waiting
        release.set()
        await job.task
        assert job.id not in when_done.JOBS

    run(scenario())
    assert told == [("Your download finished: movie.mp4.", False)]


def test_a_crashing_watch_still_tells_the_owner():
    told = []

    async def notify(text, call):
        told.append(text)

    async def broken():
        raise OSError("disk gone")

    async def scenario():
        await when_done.start("Blender", broken(), notify=notify).task

    run(scenario())
    assert told and "watching it failed" in told[0]


# ---- tools ---------------------------------------------------------------------------------------


def test_tools_follow_the_contract_and_running_commands_asks_first():
    from app.agents.tool_contract import check_tools

    tools = {t.name: t for t in when_done.get_tools()}
    assert check_tools(list(tools.values())) == []
    assert tools["run_and_call_me"].confirm and not tools["call_me_when_download_done"].confirm


def test_run_and_call_me_then_list_and_cancel(monkeypatch):
    told = []

    async def notify(text, call=True):
        told.append(text)

    monkeypatch.setattr(when_done, "notify_owner", notify)

    async def scenario():
        out = await when_done.run_and_call_me("sleep 5", call=False)
        assert out["will_call"] is False
        await asyncio.sleep(0.2)  # it has started
        listed = (await when_done.list_watches())["watching"]
        assert [w["what"] for w in listed] == ["sleep 5"]
        assert (await when_done.cancel_watch("sleep"))["stopped_watching"] == "sleep 5"
        assert (await when_done.list_watches())["watching"] == []

    run(scenario())
    assert told == []  # cancelled: nobody is phoned


def test_finished_command_is_reported(monkeypatch):
    told = []

    async def notify(text, call=True):
        told.append(text)

    monkeypatch.setattr(when_done, "notify_owner", notify)

    async def scenario():
        await when_done.run_and_call_me("exit 2")
        await asyncio.gather(*[j.task for j in when_done.JOBS.values()])

    run(scenario())
    assert told and "failed (exit code 2)" in told[0]


def test_download_tool_names_what_is_still_downloading(monkeypatch, tmp_path):
    (tmp_path / "big.iso.crdownload").write_text("x")
    monkeypatch.setattr(when_done, "downloads_folder", lambda: tmp_path)

    async def scenario():
        out = await when_done.call_me_when_download_done()
        await asyncio.sleep(0)
        for j in list(when_done.JOBS.values()):
            j.task.cancel()
        when_done.JOBS.clear()
        return out

    assert run(scenario())["still_downloading"] == ["big.iso.crdownload"]


def test_app_watch_is_windows_only(monkeypatch):
    from app.tools import _shell

    monkeypatch.setattr(_shell, "is_windows", lambda: False)
    assert "Windows" in run(when_done.call_me_when_program_done("Blender"))["error"]



def test_tool_search_finds_the_right_watch():
    from app.agents.tool_search import ToolIndex

    index = ToolIndex({t.name: t for t in when_done.get_tools()})
    assert index.search("call me when the download is done")[0] == "call_me_when_download_done"
    assert index.search("call me when Blender is done")[0] == "call_me_when_program_done"
    assert index.search("run python train.py and call me when it finishes")[0] == "run_and_call_me"
    assert index.search("డౌన్‌లోడ్ అయిపోయాక కాల్ చెయ్")[0] == "call_me_when_download_done"


@pytest.mark.skipif(sys.platform != "win32", reason="Windows process tree")
def test_cancel_stops_the_program_the_shell_started_too(monkeypatch):
    import subprocess

    async def notify(text, call=True):
        pass

    monkeypatch.setattr(when_done, "notify_owner", notify)
    # an address only this test pings, to find its ping.exe (its own in each run: two may run side by side)
    marker = f"127.0.{os.getpid() % 250 + 1}.42"

    def pings() -> int:
        out = subprocess.run(["powershell", "-NoProfile", "-Command",
                              "@(Get-CimInstance Win32_Process | Where-Object { $_.Name -eq 'PING.EXE' -and "
                              f"$_.CommandLine -like '*{marker}*' }}).Count"],
                             capture_output=True, text=True, timeout=30)
        return int(out.stdout.strip() or 0)

    async def scenario():
        await when_done.run_and_call_me(f"ping -n 30 {marker}", call=False)
        await asyncio.sleep(1.5)
        assert pings() == 1  # cmd.exe started ping
        await when_done.cancel_watch("ping")
        assert pings() == 0  # stopping the shell stopped ping too (it used to keep running unseen)

    run(scenario())
