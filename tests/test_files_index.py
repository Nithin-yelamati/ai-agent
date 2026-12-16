"""find_file asks Windows' search index first (fast, the whole home folder), then walks the folders."""

import asyncio
import sys
import types

import pytest

from app.tools import files

REAL_INDEX_SEARCH = files.index_search  # taken at import, before conftest swaps in a stand-in for each test


@pytest.fixture
def index(monkeypatch):
    """The real index_search, with PowerShell replaced by a recorder."""
    module = types.SimpleNamespace(index_search=REAL_INDEX_SEARCH, INDEX_SCRIPT=files.INDEX_SCRIPT)
    calls = {}

    def fake_run(cmd, **kw):
        calls["cmd"], calls["env"] = cmd, kw["env"]
        return types.SimpleNamespace(returncode=calls.get("code", 0), stdout=calls.get("out", ""), stderr="")

    monkeypatch.setattr(files.sys, "platform", "win32")
    monkeypatch.setattr(files.subprocess, "run", fake_run)
    return module, calls


def test_words_reach_powershell_only_through_the_environment(index, tmp_path):
    module, calls = index
    hit = tmp_path / "ai-agent"
    hit.mkdir()
    calls["out"] = f"{hit}\n{tmp_path / 'node_modules' / 'ai-agent'}\n{tmp_path / 'other'}\n"
    found = module.index_search(["ai", "agent"], [tmp_path])
    assert found == [hit]  # node_modules skipped; 'other' doesn't match; missing paths dropped
    assert calls["env"]["ARG_WORDS"] == "ai\nagent" and calls["env"]["ARG_SCOPES"] == str(tmp_path)
    assert calls["cmd"][-1] == files.INDEX_SCRIPT  # the script is fixed text: the words are never pasted in
    assert "-replace \"'\", \"''\"" in module.INDEX_SCRIPT  # quotes doubled for the SQL


def test_sql_specials_are_removed_and_failures_fall_back(index, tmp_path):
    module, calls = index
    module.index_search(["o'brien%"], [tmp_path])
    assert calls["env"]["ARG_WORDS"] == "obrien"
    calls["code"] = 1  # the search service is off
    assert module.index_search(["cv"], [tmp_path]) is None


def test_find_file_uses_the_index_then_the_walk(monkeypatch, tmp_path):
    (tmp_path / "budget 2026.xlsx").write_text("x")
    monkeypatch.setattr(files, "search_roots", lambda folder="": [tmp_path])
    monkeypatch.setattr(files, "index_search", lambda words, roots: [tmp_path / "budget 2026.xlsx"])
    out = asyncio.run(files.find_file("budget"))
    assert out["total_found"] == 1 and "note" not in out
    monkeypatch.setattr(files, "index_search", lambda words, roots: [])  # not indexed yet: walk
    out = asyncio.run(files.find_file("budget"))
    assert out["files"][0]["name"] == "budget 2026.xlsx"


@pytest.mark.skipif(sys.platform != "win32", reason="Windows Search")
def test_real_index_answers_quickly_or_says_it_cant(tmp_path):
    import time

    start = time.monotonic()
    result = REAL_INDEX_SEARCH(["zzqx", "nothing", "here"], [tmp_path])
    assert result in ([], None) and time.monotonic() - start < files.INDEX_SECONDS + 1
