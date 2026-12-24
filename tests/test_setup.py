"""First-time setup (app/desktop/setup.py) and keys kept in Credential Manager (secrets_store.py), with stand-ins:
no real key is checked online and the real Credential Manager is never read or written."""

import types

import httpx
import pytest

from app.desktop import secrets_store, setup

GOOD_GEMINI = "AIza" + "x" * 35
GOOD_GROQ = "gsk_" + "y" * 40


class FakeHttp:
    """The providers' answers by URL: 200 for a good key, 401 for a wrong one."""

    def __init__(self, good=(GOOD_GEMINI, GOOD_GROQ), offline=False):
        self.good, self.offline, self.asked = set(good), offline, []

    def get(self, url, params=None, headers=None):
        if self.offline:
            raise httpx.ConnectError("no internet")
        sent = " ".join((headers or {}).values()) + url
        self.asked.append(url.split("/")[2])
        return types.SimpleNamespace(status_code=200 if any(k in sent for k in self.good) else 401)


@pytest.fixture
def store(monkeypatch, tmp_path):
    kept = {}
    monkeypatch.setattr(secrets_store, "available", lambda: True)
    monkeypatch.setattr(secrets_store, "save", lambda n, v: kept.__setitem__(n, v) or True)
    monkeypatch.setattr(secrets_store, "load", lambda n: kept.get(n))
    for key in setup.KEYS:
        monkeypatch.delenv(key.name, raising=False)
    monkeypatch.setattr(setup, "ENV", tmp_path / ".env")
    return kept


def answers(*said):
    it = iter(said)
    return lambda prompt, secret=True: next(it, "")


def test_setup_keeps_good_keys_in_credential_manager_not_in_a_file(store, tmp_path):
    out, http = [], FakeHttp()
    code = setup.setup(out.append, answers(GOOD_GEMINI, GOOD_GROQ), http=http)
    assert code == 0 and store == {"GEMINI_API_KEY": GOOD_GEMINI, "GROQ_API_KEY": GOOD_GROQ}
    assert not (tmp_path / ".env").exists()
    assert http.asked == ["generativelanguage.googleapis.com", "api.groq.com"]  # each key only to its own provider
    assert not any(GOOD_GEMINI in line for line in out)  # never printed


def test_a_wrong_or_odd_key_is_not_kept(store):
    out = []
    wrong = "AIza" + "z" * 35
    code = setup.setup(out.append, answers(wrong, "hello"), http=FakeHttp())
    assert code == 1 and store == {}
    assert any("wrong or switched off" in line for line in out)
    assert any("doesn't look like this key" in line for line in out)
    assert "Still needed: GEMINI_API_KEY" in out[-1]


def test_offline_a_good_looking_key_is_kept(store):
    assert setup.setup(lambda s: None, answers(GOOD_GEMINI), http=FakeHttp(offline=True)) == 0
    assert store["GEMINI_API_KEY"] == GOOD_GEMINI


def test_dot_env_on_request_keeps_the_other_lines(store, tmp_path):
    env = tmp_path / ".env"
    env.write_text("OWNER_NAME=Jai\nGEMINI_API_KEY=old\n", encoding="utf-8")
    setup.setup(lambda s: None, answers(GOOD_GEMINI), to_env=True, http=FakeHttp())
    assert env.read_text(encoding="utf-8") == f"OWNER_NAME=Jai\nGEMINI_API_KEY={GOOD_GEMINI}\n"
    assert store == {}


def test_check_says_set_or_empty_and_works_never_the_key(store, monkeypatch):
    monkeypatch.setenv("GEMINI_API_KEY", GOOD_GEMINI)
    store["GROQ_API_KEY"] = "gsk_" + "w" * 40  # saved, but wrong
    out = []
    assert setup.report(out.append, http=FakeHttp()) == 0  # Groq isn't needed
    text = "\n".join(out)
    assert "GEMINI_API_KEY         set, works" in text and "GROQ_API_KEY           set, the provider says" in text
    assert "DEEPGRAM_API_KEY       empty" in text and GOOD_GEMINI not in text


def test_no_keyboard_no_waiting(monkeypatch, capsys):
    monkeypatch.setattr(setup, "can_type", lambda: False)
    assert setup.main([]) == 2
    assert "run it in a terminal window yourself" in capsys.readouterr().out


def test_saved_keys_become_settings_but_env_wins(monkeypatch):
    saved = {"GEMINI_API_KEY": "from-credential-manager", "GROQ_API_KEY": "groq-saved"}
    monkeypatch.setattr(secrets_store, "load", lambda n: saved.get(n))
    env = {"GEMINI_API_KEY": "from-dot-env"}
    assert secrets_store.load_into_env(environ=env) == ["GROQ_API_KEY"]
    assert env == {"GEMINI_API_KEY": "from-dot-env", "GROQ_API_KEY": "groq-saved"}


def test_formats():
    assert setup.looks_right(setup.KEYS[0], GOOD_GEMINI) and not setup.looks_right(setup.KEYS[0], "AIzashort")
    telegram = next(k for k in setup.KEYS if k.name == "TELEGRAM_BOT_TOKEN")
    assert setup.looks_right(telegram, "123456789:" + "A" * 35)
