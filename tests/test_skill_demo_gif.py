"""The notify-when-done demo GIF and screenshot (skills/demo/make_notify_gif.py): drawn only from a run's output."""

from __future__ import annotations

import importlib.util
import shutil
from pathlib import Path

import pytest

pytest.importorskip("PIL")
from PIL import Image  # noqa: E402

ROOT = Path(__file__).resolve().parents[1]


@pytest.fixture
def maker(tmp_path, monkeypatch):
    spec = importlib.util.spec_from_file_location("make_notify_gif", ROOT / "skills" / "demo" / "make_notify_gif.py")
    module = importlib.util.module_from_spec(spec)
    spec.loader.exec_module(module)
    shots = tmp_path / "screenshots"
    shots.mkdir()
    shutil.copy(ROOT / "skills" / "screenshots" / "notify-when-done-telegram.png", shots)
    monkeypatch.setattr(module, "SHOTS", shots)
    return module, shots


def test_the_gif_and_screenshot_come_from_the_run(maker, tmp_path):
    module, shots = maker
    run = tmp_path / "run.txt"
    run.write_text("Loading dataset: 12,000 images\nepoch 1/2  loss 1.000\nepoch 2/2  loss 0.500\nSaved model.pt\n\n"
                   "real\t0m11.369s\nuser\t0m0.015s\nsys\t0m0.015s\n", encoding="utf-8")
    assert module.main([str(run)]) == 0
    gif = Image.open(shots / "notify-when-done-demo.gif")
    assert gif.n_frames == 1 + 4 + 1 + 1  # the command, each output line, done, the phone
    assert Image.open(shots / "notify-when-done-terminal.png").size == (module.WIDTH, module.HEIGHT)


def test_the_time_is_the_runs_own(maker):
    module, _ = maker
    frames, shown = module.frames(["Saved model.pt"], "11 s")
    assert shown[-2] == ("Saved model.pt", module.GOOD) and len(frames) == 4


def test_no_run_file_shows_how(maker, capsys):
    module, _ = maker
    assert module.main([]) == 2 and "make_notify_gif.py run.txt" in capsys.readouterr().out
