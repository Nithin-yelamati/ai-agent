"""The benchmark reads a log and replays the words through the laptop's rules, without running anything."""

import json

from app.desktop import benchmark

LOG = """\
2026-12-20 10:00:00,000 INFO app.desktop.wakeword: wake word: heard, checked (0.40, 1 strong) 'hey jarvis'
2026-12-20 10:00:00,150 INFO jarvis: [listening...]
2026-12-20 10:00:00,500 INFO app.desktop.resources: resources cpu=1.5% memory=300MB
2026-12-20 10:00:01,000 INFO jarvis: You: volume up
2026-12-20 10:00:01,400 INFO jarvis: Assistant: Volume up.
2026-12-20 10:00:01,900 INFO app.desktop.assistant: timing voice=0.50s
2026-12-20 10:00:05,000 INFO app.desktop.assistant: timing heard=0.70s after the last new word
2026-12-20 10:00:05,000 INFO jarvis: You: what is the capital of france
2026-12-20 10:00:07,000 INFO app.agents.base: llm call agent=coordinator model=gemini-3.5-flash-lite in=100 out=9
2026-12-20 10:00:08,000 INFO jarvis: Assistant: Paris.
2026-12-20 10:00:20,000 INFO app.desktop.wakeword: wake word: sounded like it (0.30, 0 strong) but wasn't said; heard ''
2026-12-20 10:00:30,000 INFO jarvis: You: open the thing
2026-12-20 10:00:31,000 INFO jarvis: Assistant: Sorry, that didn't work: no such app.
2026-12-20 10:00:40,000 INFO jarvis: You: open the thing
2026-12-19 09:00:00,000 INFO jarvis: You: an older day
"""


def _log(tmp_path):
    path = tmp_path / "jarvis.log"
    path.write_text(LOG, encoding="utf-8")
    return path


def test_measures_the_log(tmp_path):
    report, requests, steps = benchmark.measure([_log(tmp_path)], since="2026-12-20")
    assert report["requests"] == 4  # the older day is left out
    assert report["first_answer_without_ai_s"] == {"count": 2, "median": 0.7, "p95": 1.0}
    assert report["first_answer_with_ai_s"] == {"count": 1, "median": 3.0, "p95": 3.0}
    assert report["voice_start_s"]["median"] == 0.5
    assert report["hearing_end_s"]["median"] == 0.7
    assert report["wake_word"] == {"accepted": 1, "turned_down": 1}
    assert report["wake_to_listening_s"]["median"] == 0.15
    assert report["jarvis_cpu_percent"]["median"] == 1.5 and report["jarvis_memory_mb"]["median"] == 300
    assert report["first_model"] == {"gemini-3.5-flash-lite": 1}
    assert report["no_reply"] == 0.25 and report["failed_replies"] == 0.25 and report["said_again"] == 0.25
    assert steps["volume up"] and steps["what is the capital of france"] is None
    assert report["answers_and_wake_words"] == 0
    assert report["commands_done_by_laptop_rules_now"] == 0.75  # "open the thing" is open_app


def test_prints_numbers_only_unless_asked(tmp_path, capsys):
    assert benchmark.main(["--log", str(_log(tmp_path))]) == 0
    out = capsys.readouterr().out
    assert "First answer, no AI" in out and "capital of france" not in out
    assert benchmark.main(["--log", str(_log(tmp_path)), "--json"]) == 0
    assert json.loads(capsys.readouterr().out)["requests"] == 5


def test_answers_are_counted_apart():
    router = benchmark.Router()
    assert router.step("Yes.") == router.step("S") == router.step("Hey Jarvis") == benchmark.ANSWER
    assert router.step("Restart the laptop.") == "asked here: restart_computer"
    assert router.step("tell me a story about a cat") is None


def test_no_log_yet(tmp_path, capsys):
    assert benchmark.main(["--log", str(tmp_path / "missing.log")]) == 1
    assert "no Jarvis log yet" in capsys.readouterr().out
    assert benchmark.percentile([], 95) is None
    assert benchmark.spread([]) == {"count": 0, "median": None, "p95": None}


def test_jarvis_measures_itself():
    import asyncio
    import types

    from app.desktop import resources

    process = types.SimpleNamespace(cpu_percent=lambda interval=None: 8.0,
                                    memory_info=lambda: types.SimpleNamespace(rss=300 * 1_048_576))
    cpu, memory = resources.sample(process)
    assert memory == 300 and cpu == 8.0 / (__import__("os").cpu_count() or 1)

    async def once():
        task = asyncio.ensure_future(resources.watch(every=0.01))
        await asyncio.sleep(0.05)
        task.cancel()

    asyncio.run(once())  # runs and stops cleanly (with or without psutil)
