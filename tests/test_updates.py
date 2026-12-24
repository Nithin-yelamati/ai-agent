"""Updating Jarvis (app/desktop/updates.py) with a stand-in git: nothing is fetched, pulled or installed."""

import types

import pytest

from app.desktop import updates


class Git:
    """Answers like git would, by the command asked."""

    def __init__(self, behind=2, ahead=0, dirty="", upstream=True, fetch_ok=True, pull_ok=True):
        self.behind, self.ahead, self.dirty = behind, ahead, dirty
        self.upstream, self.fetch_ok, self.pull_ok = upstream, fetch_ok, pull_ok
        self.asked = []

    def __call__(self, argv, **kw):
        args = argv[3:]  # after git -C <folder>
        self.asked.append(args[0])
        out = lambda text="", code=0: types.SimpleNamespace(stdout=text, stderr="", returncode=code)  # noqa: E731
        if args[:2] == ["rev-parse", "--abbrev-ref"] and "@{u}" not in args:
            return out("main\n")
        if "@{u}" in args and args[0] == "rev-parse":
            return out("origin/main\n") if self.upstream else out("", 128)
        if args[0] == "fetch":
            return out(code=0 if self.fetch_ok else 1)
        if args[0] == "rev-list":
            return out(f"{self.ahead}\t{self.behind}\n")
        if args[0] == "log":
            return out("Jarvis window\nWorkflows by name\n")
        if args[0] == "status":
            return out(self.dirty)
        if args[0] == "pull":
            return out(code=0 if self.pull_ok else 1)
        raise AssertionError(args)


@pytest.fixture(autouse=True)
def a_git_copy(monkeypatch, tmp_path):
    (tmp_path / ".git").mkdir()
    (tmp_path / "requirements-desktop.txt").write_text("", encoding="utf-8")
    monkeypatch.setattr(updates, "ROOT", tmp_path)
    monkeypatch.setattr(updates.shutil, "which", lambda name: "git")


def test_check_says_whats_new_and_changes_nothing():
    git = Git()
    out = updates.check(run=git)
    assert out["say"] == "2 updates waiting." and out["whats_new"] == ["Jarvis window", "Workflows by name"]
    assert "pull" not in git.asked


def test_up_to_date_and_offline():
    assert updates.check(run=Git(behind=0))["say"] == "Jarvis is up to date."
    assert "couldn't reach GitHub" in updates.check(run=Git(fetch_ok=False))["error"]
    assert "doesn't follow a branch" in updates.check(run=Git(upstream=False))["error"]


def test_update_only_as_a_fast_forward_and_installs_in_the_background():
    git, started = Git(), []
    out = updates.update(run=git, python="py", popen=lambda argv, **kw: started.append(argv))
    assert out["updated"] and "restart Jarvis" in out["say"]
    assert git.asked.count("pull") == 1 and started[0][:4] == ["py", "-m", "pip", "install"]


@pytest.mark.parametrize("git", [Git(ahead=1), Git(dirty=" M app/x.py")])
def test_a_copy_with_its_own_changes_isnt_touched(git):
    out = updates.update(run=git, popen=lambda *a, **k: None)
    assert out.get("own_changes") and "pull" not in git.asked


def test_not_a_git_copy(tmp_path, monkeypatch):
    monkeypatch.setattr(updates, "ROOT", tmp_path / "plain")
    assert "isn't a git copy" in updates.check(run=Git())["error"]


def test_the_update_asks_first():
    from app.agents import risk

    tools = {t.name: t for t in updates.get_tools()}
    assert tools["update_jarvis"].confirm and not tools["check_for_updates"].confirm
    assert risk.level("check_for_updates") == 1
