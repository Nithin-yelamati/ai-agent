# ruff: noqa: E501  (test tables)
"""The windows-laptop-health agent skill (skills/windows-laptop-health): its script, with Windows' answers faked."""

import importlib.util
import json
import os
import types
from datetime import UTC, datetime, timedelta
from pathlib import Path

import pytest

SKILL = Path(__file__).resolve().parents[1] / "skills" / "windows-laptop-health"
GB = 1024 ** 3
NOW = datetime(2026, 12, 23, 13, 0, tzinfo=UTC)


@pytest.fixture
def health():
    spec = importlib.util.spec_from_file_location("health_skill", SKILL / "scripts" / "health.py")
    mod = importlib.util.module_from_spec(spec)
    spec.loader.exec_module(mod)
    return mod


def windows(**changes):
    """What the PowerShell probe answers on a healthy laptop, with some things changed."""
    data = {"computer": "TEST-PC", "ram_total": 16 * GB, "ram_free": 8 * GB, "booted": (NOW - timedelta(days=1)).isoformat(),
            "cpu_load": 12, "cpu_name": "x", "startup": ["OneDrive"], "recycle_bin": 0,
            "procs": [{"name": "chrome", "cpu": 4, "mb": 900}, {"name": "chrome#1", "cpu": 2, "mb": 600},
                      {"name": "Code", "cpu": 1, "mb": 700}, {"name": "svchost", "cpu": 1, "mb": 999}],
            "disks": [{"drive": "C:", "size": 250 * GB, "free": 120 * GB}],
            "physical": [{"name": "NVMe", "media": "SSD", "health": "Healthy"}],
            "battery": {"percent": 80, "plugged": True, "design": 50000, "full": 46000},
            "defender": {"on": True, "days_old": 1}, "power_plan": "Balanced"}
    data.update(changes)
    return data


def test_the_skill_file_has_the_standard_header():
    text = (SKILL / "SKILL.md").read_text(encoding="utf-8")
    assert text.startswith("---\nname: windows-laptop-health\ndescription: ") and "scripts/health.py" in text


def test_a_healthy_laptop_says_so(health):
    problems, fine = health.findings(windows(), [], cores=8, now=NOW)
    assert problems == [] and "memory (50% used)" in fine and "battery health (92%)" in fine and "virus protection" in fine
    text = health.report(windows(), [], problems, fine, now=NOW)
    assert "Nothing looks wrong" in text and "Nothing was changed" in text


def test_programs_are_counted_once_and_system_ones_left_out(health):
    apps = health.programs(windows()["procs"])
    assert apps[0] == {"name": "Chrome", "mb": 1500, "cpu": 6, "count": 2} and [a["name"] for a in apps] == ["Chrome", "VS Code"]


def test_full_memory_comes_first_with_who_uses_it(health):
    data = windows(ram_free=1 * GB, disks=[{"drive": "C:", "size": 250 * GB, "free": 5 * GB}], recycle_bin=3 * GB)
    problems, _ = health.findings(data, [{"name": "Downloads", "gb": 40.0, "complete": True}], cores=8, now=NOW)
    assert problems[0]["problem"].startswith("Memory is nearly full") and "Chrome 1.5 GB" in problems[0]["why"]
    disk = problems[1]
    assert "C: is almost full" in disk["problem"] and "Downloads 40 GB" in disk["why"] and "3.0 GB" in disk["why"]
    assert "ask the owner before deleting" in disk["do"]


@pytest.mark.parametrize("changes, said", [
    ({"cpu_load": 95, "procs": [{"name": "MsMpEng", "cpu": 300, "mb": 200}]}, "Windows Defender (virus scan) (38%)"),
    ({"booted": (NOW - timedelta(days=12)).isoformat()}, "hasn't restarted for 12 days"),
    ({"startup": [f"app{n}" for n in range(11)]}, "11 programs start with Windows"),
    ({"battery": {"percent": 50, "design": 50000, "full": 30000}}, "only 60%"),
    ({"power_plan": "Power saver"}, "Power saver"),
    ({"defender": {"on": False, "days_old": 0}}, "real-time protection is off"),
    ({"physical": [{"name": "WD Blue", "media": "HDD", "health": "Healthy"}]}, "spinning hard disk"),
    ({"physical": [{"name": "WD Blue", "media": "SSD", "health": "Warning"}]}, "isn't healthy")])
def test_each_problem_is_found_and_says_what_to_do(health, changes, said):
    problems, _ = health.findings(windows(**changes), [], cores=8, now=NOW)
    assert any(said in p["problem"] + p.get("why", "") for p in problems) and all(p["do"] for p in problems)


def test_missing_answers_are_no_problem(health):
    problems, fine = health.findings({"computer": "X"}, [], cores=4, now=NOW)
    assert problems == [] and fine


def test_folder_sizes_stop_in_time(health, tmp_path):
    (tmp_path / "a").mkdir()
    (tmp_path / "a" / "big.bin").write_bytes(b"x" * 5000)
    assert health.folder_size(tmp_path, deadline=float("inf")) == (5000, True)
    assert health.folder_size(tmp_path, deadline=0) == (0, False)
    got = health.big_folders(seconds=5, where={"Downloads": str(tmp_path)})
    assert got[0]["path"] == str(tmp_path) or any(f["path"] == str(tmp_path) for f in got)


def test_json_for_an_agent(health, monkeypatch, capsys):
    monkeypatch.setattr(health, "run_probe", lambda: windows(ram_free=0.5 * GB))
    assert health.main(["--json", "--quick"]) == 0
    out = json.loads(capsys.readouterr().out)
    assert out["problems"][0]["problem"].startswith("Memory") and out["top_memory"][0]["name"] == "Chrome"


def test_when_windows_doesnt_answer(health, monkeypatch, capsys):
    def broken():
        raise RuntimeError("PowerShell didn't answer (TimeoutExpired).")

    monkeypatch.setattr(health, "run_probe", broken)
    assert health.main(["--quick"]) == 1 and "didn't answer" in capsys.readouterr().err


def test_the_probe_is_read_only(health):
    words = health.PROBE.lower()
    assert not any(verb in words for verb in ("stop-process", "set-", "clear-", "new-item", "rename-", "kill", "uninstall"))
    assert words.count("remove-item") == 1 and "remove-item $t" in words  # (only its own temporary battery report)


# ---- the score, a slow Windows, other languages ------------------------------------------------------


def test_a_healthy_laptop_scores_100_and_problems_take_points_off(health):
    problems, _ = health.findings(windows(), [], cores=8, now=NOW)
    assert health.score(problems) == (100, "good")
    busy, _ = health.findings(windows(ram_free=0.5 * GB, startup=["a"] * 12), [], cores=8, now=NOW)
    value, word = health.score(busy)
    assert value == 100 - 30 - 12 and word == "needs some care"


def test_the_report_starts_with_the_score_and_the_main_thing_to_fix(health):
    data = windows(startup=["a"] * 15)
    problems, fine = health.findings(data, [], cores=8, now=NOW)
    text = health.report(data, [], problems, fine)
    assert "Health score: 88/100 (OK), 1 thing to look at." in text and "  1. 15 programs start with Windows." in text


def test_power_saver_is_found_on_windows_in_any_language(health):
    problems, _ = health.findings(windows(power_plan="Energiesparmodus", power_plan_id=health.POWER_SAVER), [], cores=8, now=NOW)
    assert any("Power saver" in p["problem"] for p in problems)


def test_a_slow_windows_still_gets_a_shorter_report(health, monkeypatch, capsys):
    # only the script's own view of the system says Windows (changing os.name itself breaks pathlib on Linux)
    monkeypatch.setattr(health, "os", types.SimpleNamespace(name="nt", environ=os.environ, cpu_count=os.cpu_count))
    asked = []

    def fake_run(cmd, **kw):
        script = cmd[-1]
        asked.append(script)
        if script == health.PROBE:
            raise health.subprocess.TimeoutExpired(cmd, 60)
        basic = {k: v for k, v in windows().items() if k in ("computer", "ram_total", "ram_free", "booted", "cpu_load", "disks")}
        return health.subprocess.CompletedProcess(cmd, 0, json.dumps(basic), "")

    monkeypatch.setattr(health.subprocess, "run", fake_run)
    data = health.run_probe()
    assert asked == [health.PROBE, health.BASIC_PROBE] and data["basic"] and data["computer"] == "TEST-PC"
    problems, fine = health.findings(data, [], cores=8, now=NOW)
    text = health.report(data, [], problems, fine)
    assert "Health score: 100/100 (good) from a short check only, nothing to fix." in text and "a shorter check ran" in text


def test_the_short_check_is_read_only_too(health):
    words = health.BASIC_PROBE.lower()
    assert not any(verb in words for verb in ("stop-process", "set-", "clear-", "new-item", "rename-", "kill", "remove-item"))
