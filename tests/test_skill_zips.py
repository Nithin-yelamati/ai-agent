"""skills/make_zips.py: the check that works like Agensi's security scan, and the zips it makes."""

import importlib.util
import zipfile
from pathlib import Path

import pytest

SKILLS = Path(__file__).resolve().parents[1] / "skills"
GOOD_HEADER = ('---\nname: {name}\ndescription: Does one small useful thing when the user asks for it.\n'
               'summary: "A short summary."\nversion: 1.0.0\ntags:\n  - files\n---\n\n# Title\n')


@pytest.fixture
def mz(monkeypatch, tmp_path):
    spec = importlib.util.spec_from_file_location("make_zips_skill", SKILLS / "make_zips.py")
    mod = importlib.util.module_from_spec(spec)
    spec.loader.exec_module(mod)
    monkeypatch.setattr(mod, "HERE", tmp_path)
    monkeypatch.setattr(mod, "OUT", tmp_path / "dist")
    return mod


def make_skill(root: Path, name: str = "tidy-things", script: str = "print('hi')\n", **extra: str) -> Path:
    folder = root / name
    (folder / "scripts").mkdir(parents=True)
    (folder / "SKILL.md").write_text(GOOD_HEADER.format(name=name), encoding="utf-8")
    (folder / "scripts" / "run.py").write_text(script, encoding="utf-8")
    for rel, text in extra.items():
        (folder / rel).write_text(text, encoding="utf-8")
    return folder


@pytest.mark.parametrize("name", ["notify-when-done", "telugu-reminder-call", "windows-laptop-health",
                                  "organize-downloads"])
def test_every_real_skill_passes_the_check(name):
    spec = importlib.util.spec_from_file_location("make_zips_real", SKILLS / "make_zips.py")
    mod = importlib.util.module_from_spec(spec)
    spec.loader.exec_module(mod)
    assert mod.check(SKILLS / name) == []
    meta = mod.header((SKILLS / name / "SKILL.md").read_text(encoding="utf-8"))
    assert len(meta["summary"]) <= 300 and meta["tags"] and meta["use_cases"]


def test_a_clean_skill_is_zipped_with_its_folder_on_top(mz, tmp_path):
    make_skill(tmp_path, **{".env": "TOKEN=x\n"})
    assert mz.main([]) == 0
    with zipfile.ZipFile(tmp_path / "dist" / "tidy-things.zip") as z:
        assert sorted(z.namelist()) == ["tidy-things/SKILL.md", "tidy-things/scripts/run.py"]  # no .env


def test_shell_true_and_os_system_are_caught(mz, tmp_path):
    folder = make_skill(tmp_path, script="import os, subprocess\nsubprocess.run('dir', shell=True)\nos.system('x')\n")
    problems = mz.check(folder)
    assert any("run.py:2: shell=True" in p for p in problems) and any("run.py:3: os.system" in p for p in problems)


def test_a_key_in_a_file_is_caught(mz, tmp_path):
    folder = make_skill(tmp_path, script="TOKEN = '123456789:AA" + "b" * 33 + "'\n")
    assert any("looks like a key" in p for p in mz.check(folder))


def test_links_are_caught_but_the_api_a_script_calls_is_fine(mz, tmp_path):
    folder = make_skill(tmp_path, script="URL = 'https://api.telegram.org/bot'\nHELP = 'https://example.com'\n",
                        **{"README.md": "More at github.com/me/repo\n"})
    problems = mz.check(folder)
    assert any("README.md:1: a link" in p for p in problems) and any("run.py:2: a link" in p for p in problems)
    assert not any("run.py:1:" in p for p in problems)


def test_programs_and_a_bad_header_are_caught_and_nothing_is_zipped(mz, tmp_path, capsys):
    folder = make_skill(tmp_path, **{"tool.exe": "MZ"})
    (folder / "SKILL.md").write_text("---\nname: Other Name\n---\n", encoding="utf-8")
    problems = mz.check(folder)
    assert any("tool.exe" in p for p in problems)
    assert any("name should be" in p for p in problems) and any("summary missing" in p for p in problems)
    assert mz.main([]) == 1 and not (tmp_path / "dist" / "tidy-things.zip").exists()
    assert "not zipped" in capsys.readouterr().out


def test_the_demo_folder_never_clears_a_real_downloads_folder(tmp_path):
    spec = importlib.util.spec_from_file_location("demo_downloads", SKILLS / "demo" / "make_demo_downloads.py")
    demo = importlib.util.module_from_spec(spec)
    spec.loader.exec_module(demo)
    real = tmp_path / "home" / "Downloads"
    real.mkdir(parents=True)
    (real / "my photo.jpg").write_bytes(b"precious")
    with pytest.raises(SystemExit):
        demo.make(tmp_path / "home")
    assert (real / "my photo.jpg").read_bytes() == b"precious"
    made = demo.make(tmp_path / "demo")
    assert len([p for p in made.iterdir() if not p.name.startswith(".")]) == 29
    demo.make(tmp_path / "demo")  # its own folder: made fresh again
