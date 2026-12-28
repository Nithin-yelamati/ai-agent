"""pariksha-pr-review skill (Nithin): diff parsing, risk signals, verify, report, GitHub posting."""

import importlib.util
import io
import json
import subprocess
import sys
from pathlib import Path

import pytest

SCRIPT = Path(__file__).resolve().parents[1] / "skills" / "pariksha-pr-review" / "scripts" / "pariksha.py"
spec = importlib.util.spec_from_file_location("pariksha", SCRIPT)
pk = importlib.util.module_from_spec(spec)
sys.modules["pariksha"] = pk
spec.loader.exec_module(pk)

PATCH = """@@ -10,4 +10,5 @@ def pay(amount):
     total = 0
-    total += amount
+    total += abs(amount)
+    log(total)
     return total
@@ -40,2 +41,3 @@
 x = 1
+y = 2
"""


def file(path, added=(), status="modified", additions=None, deletions=0, patch=""):
    added = [list(a) for a in added]
    return {"path": path, "status": status, "added": added, "visible_lines": [a[0] for a in added],
            "additions": len(added) if additions is None else additions, "deletions": deletions, "patch": patch}


# ---- diffs ----

def test_parse_patch_gives_new_side_line_numbers():
    added, visible = pk.parse_patch(PATCH)
    assert added == [[11, "    total += abs(amount)"], [12, "    log(total)"], [42, "y = 2"]]
    assert visible == [10, 11, 12, 13, 41, 42]


def test_parse_git_diff_statuses():
    text = """diff --git a/new.py b/new.py
new file mode 100644
index 0000000..1111111
--- /dev/null
+++ b/new.py
@@ -0,0 +1,2 @@
+a = 1
+b = 2
diff --git a/old.py b/old.py
deleted file mode 100644
--- a/old.py
+++ /dev/null
@@ -1 +0,0 @@
-gone = True
diff --git a/a.py b/b.py
similarity index 90%
rename from a.py
rename to b.py
diff --git a/logo.png b/logo.png
Binary files a/logo.png and b/logo.png differ
"""
    files = {f["path"]: f for f in pk.parse_git_diff(text)}
    assert files["new.py"]["status"] == "added" and "+a = 1" in files["new.py"]["patch"]
    assert files["old.py"]["status"] == "removed"
    assert files["b.py"]["status"] == "renamed" and files["b.py"]["previous"] == "a.py"
    assert files["logo.png"].get("binary")
    shaped = {f["path"]: f for f in pk.shape(list(files.values()))}
    assert shaped["new.py"]["additions"] == 2 and shaped["new.py"]["added"] == [[1, "a = 1"], [2, "b = 2"]]
    assert shaped["old.py"]["deletions"] == 1
    assert shaped["logo.png"]["note"].startswith("generated") and shaped["logo.png"]["patch"] == ""


def test_long_patches_are_cut():
    big = "@@ -1 +1,2000 @@\n" + "\n".join(f"+line {i}" for i in range(2000))
    item = pk.shape([{"path": "a.py", "patch": big}])[0]
    assert len(item["patch"]) < pk.MAX_PATCH + 100 and item["patch"].endswith("read the file)")
    assert len(item["added"]) == 2000  # line numbers are still all there


# ---- signals ----

def kinds(signals):
    return sorted({s["kind"] for s in signals})


def test_secrets_are_found_and_masked():
    token = "ghp_" + "a" * 36
    sig = pk.file_signals(file("app/settings.py", [(3, f'TOKEN = "{token}"')]))
    secret = [s for s in sig if s["kind"] == "secret"][0]
    assert secret["level"] == "high" and secret["line"] == 3 and token not in secret["text"]
    assert "ghp_" in secret["text"] and "a GitHub token" in secret["text"]
    password = pk.file_signals(file("app/db.py", [(1, 'password = "hunter2hunter2"')]))[0]["text"]
    assert "hunter2hunter2" not in password and 'password = "hu…' in password
    assert pk.risk(sig)["level"] == "High"


@pytest.mark.parametrize("code, level", [
    ("subprocess.run(cmd, shell=True)", "high"),
    ("result = eval(user_input)", "high"),
    ("requests.get(url, verify=False)", "high"),
    ('cur.execute("SELECT * FROM users WHERE id=" + uid)', "high"),
    ('cur.execute(f"SELECT * FROM users WHERE id={uid}")', "high"),
    ("data = pickle.loads(blob)", "medium"),
    ("cfg = yaml.load(text)", "medium"),
    ("el.innerHTML = name", "medium"),
    ("h = hashlib.md5(pw)", "low"),
])
def test_risky_code(code, level):
    sig = [s for s in pk.file_signals(file("app/x.py", [(5, code)])) if s["kind"] == "risky_code"]
    assert sig and sig[0]["level"] == level


def test_safe_code_and_tests_are_not_flagged():
    assert pk.file_signals(file("app/x.py", [(1, "cfg = yaml.load(text, Loader=yaml.SafeLoader)"),
                                             (2, 'cur.execute("SELECT * FROM t WHERE id=%s", (uid,))'),
                                             (3, 'print("Saved", path)')])) == []
    assert pk.file_signals(file("tests/test_x.py", [(1, "assert eval('1+1') == 2")])) == []


def test_path_signals():
    assert kinds(pk.file_signals(file(".github/workflows/ci.yml", [(1, "x")]))) == ["sensitive_path"]
    assert kinds(pk.file_signals(file("requirements.txt", [(1, "requests")]))) == ["dependencies"]
    assert kinds(pk.file_signals(file("app/payments/charge.py", [(1, "x = 1")]))) == ["sensitive_path"]
    assert kinds(pk.file_signals(file("tests/test_pay.py", status="removed"))) == ["tests_removed"]
    assert pk.file_signals(file("scripts/.env.example", [(1, "KEY=")])) == []
    assert kinds(pk.file_signals(file("deploy/.env", [(1, "KEY=x")]))) == ["sensitive_path"]


def test_debug_and_todo():
    sig = pk.file_signals(file("web/app.js", [(1, "console.log(user)"), (2, "// TODO: remove hack")]))
    assert kinds(sig) == ["debug", "todo"]


def test_no_tests_and_size():
    code = [file("app/a.py", [(i, "x") for i in range(30)])]
    assert kinds(pk.overall_signals(code)) == ["no_tests"]
    assert pk.overall_signals(code + [file("tests/test_a.py", [(1, "x")])]) == []
    big = [file("app/a.py", additions=700), file("tests/test_a.py", additions=5)]
    assert [s["level"] for s in pk.overall_signals(big) if s["kind"] == "size"] == ["medium"]
    docs = [file("README.md", additions=3000)]
    assert pk.overall_signals(docs) == []  # docs don't make a change hard to review


def test_risk_levels():
    assert pk.risk([])["level"] == "Low"
    med = [{"level": "medium", "kind": "dependencies", "text": "deps"}] * 2
    assert pk.risk(med)["level"] == "Medium" and pk.risk(med)["reasons"] == ["deps"]
    assert pk.risk([{"level": "high", "kind": "risky_code", "text": "a"}] * 2)["level"] == "High"


# ---- verify / render / payload ----

COLLECT = {"files": [file("app/x.py", [(11, "a"), (12, "b")]), file(".github/workflows/ci.yml", [(3, "run: x")])],
           "risk": {"level": "Medium", "reasons": ["Changes a CI workflow."]},
           "checks": [{"name": "pytest", "ok": False, "tail": "1 failed"}],
           "pr": {"repo": "me/repo", "number": 7, "head_sha": "abc123"}}


def finding(**kw):
    base = {"file": "app/x.py", "line": 11, "severity": "medium", "agent": "bugs", "title": "Off by one",
            "explanation": "why", "suggestion": "fix"}
    return {**base, **kw}


def test_verify_keeps_changed_lines_and_moves_the_rest_to_notes():
    out = pk.verify({"summary": "s", "findings": [
        finding(), finding(),  # duplicate
        finding(file="./.github/workflows/ci.yml", line=3, severity="HIGH", agent="security", title="Secret in log"),
        finding(line=99, title="Not in the diff"), finding(file="other.py", title="Other file"),
        finding(title=""), finding(severity="critical", agent="style", title="Odd labels", line="12"),
    ]}, COLLECT)
    assert [(f["file"], f["line"], f["severity"]) for f in out["findings"]] == [
        (".github/workflows/ci.yml", 3, "high"), ("app/x.py", 11, "medium"), ("app/x.py", 12, "low")]
    assert out["findings"][2]["agent"] == "quality"
    assert sorted(n["why_not_inline"] for n in out["notes"]) == ["file not in this change", "line not in the diff"]
    again = pk.verify(out, COLLECT)  # verify, then render: notes survive
    assert len(again["notes"]) == 2 and len(again["findings"]) == 3


def test_verify_limit():
    many = [finding(title=f"issue {i}", line=11) for i in range(20)]
    out = pk.verify({"findings": many}, COLLECT)
    assert len(out["findings"]) == pk.MAX_FINDINGS and out["dropped_over_limit"] == 5


def test_render_is_the_pariksha_report():
    out = pk.verify({"summary": "Adds X.", "verdict": "Fix first.",
                     "findings": [finding(severity="high"), finding(line=99, title="Note one")]}, COLLECT)
    md = pk.render(out, COLLECT)
    assert md.startswith("## 🧪 Pariksha AI Review")
    assert "**What this PR does:** Adds X." in md and "**Risk:** Medium" in md and "**Verdict:** Fix first." in md
    assert "| 1 | 0 | 0 | 1 |" in md and "- 🔴 `app/x.py:11` - Off by one" in md
    assert "### Other notes" in md and "Changes a CI workflow." in md and "❌ failed" in md
    empty = pk.render(pk.verify({"summary": "Docs."}, COLLECT), {"risk": {"level": "Low"}})
    assert "✅ No problems worth flagging were found." in empty


def test_review_payload_has_inline_comments_on_the_head_commit():
    out = pk.verify({"summary": "s", "findings": [finding(severity="high", agent="security")]}, COLLECT)
    payload = pk.review_payload(out, COLLECT)
    assert payload["event"] == "COMMENT" and payload["commit_id"] == "abc123"
    c = payload["comments"][0]
    assert (c["path"], c["line"], c["side"]) == ("app/x.py", 11, "RIGHT")
    assert c["body"].startswith("🔴 **Off by one** · _🔐 Security agent_") and "**Suggested fix:**\nfix" in c["body"]


# ---- commands ----

def run(argv):
    out = io.StringIO()
    old = sys.stdout
    sys.stdout = out
    try:
        code = pk.main(argv)
    finally:
        sys.stdout = old
    return code, out.getvalue()


@pytest.fixture
def repo(tmp_path, monkeypatch):
    def git(*a):
        subprocess.run(["git", *a], cwd=tmp_path, check=True, capture_output=True)

    git("init", "-q", "-b", "main")
    git("config", "user.email", "t@t")
    git("config", "user.name", "t")
    (tmp_path / "app.py").write_text("def pay(a):\n    return a\n")
    git("add", ".")
    git("commit", "-q", "-m", "first")
    git("checkout", "-q", "-b", "feature")
    code = "import subprocess\n\ndef pay(a):\n    subprocess.run(a, shell=True)\n    return a\n"
    (tmp_path / "app.py").write_text(code)
    (tmp_path / "requirements.txt").write_text("requests\n")
    git("add", ".")
    git("commit", "-q", "-m", "feature")
    monkeypatch.chdir(tmp_path)
    return tmp_path


def test_collect_a_real_branch(repo):
    code, out = run(["collect", "--base", "main"])
    assert code == 0 and "2 files" in out and "Risk: High" in out and "shell command" in out
    data = json.loads((repo / ".pariksha" / "collect.json").read_text(encoding="utf-8"))
    app = [f for f in data["files"] if f["path"] == "app.py"][0]
    assert [1, "import subprocess"] in app["added"] and 4 in app["visible_lines"]
    assert {"risky_code", "dependencies"} <= {s["kind"] for s in data["signals"]}


def test_whole_flow_verify_render_post_dry_run(repo):
    run(["collect", "--base", "main"])
    (repo / "findings.json").write_text(json.dumps({"summary": "Runs payments through a shell.", "findings": [
        {"file": "app.py", "line": 4, "severity": "high", "agent": "security", "title": "Shell injection",
         "explanation": "a comes from the caller.", "suggestion": "Pass a list, no shell."}]}), encoding="utf-8")
    assert run(["verify", "findings.json"])[0] == 0
    code, md = run(["render", "findings.json"])
    assert code == 0 and "- 🔴 `app.py:4` - Shell injection" in md
    code, out = run(["post", "findings.json", "--pr", "3", "--repo", "me/repo"])
    assert code == 0 and "Nothing was posted" in out and "1 inline comment" in out


def test_collect_when_nothing_changed(repo):
    subprocess.run(["git", "checkout", "-q", "main"], cwd=repo, check=True)
    assert "Nothing changed" in run(["collect", "--base", "main"])[1]


def test_collect_a_github_pr_with_a_fake_api(tmp_path, monkeypatch):
    monkeypatch.chdir(tmp_path)
    calls = []

    def request(path, body):
        calls.append(path)
        if path == "/repos/me/repo/pulls/5":
            return {"title": "Add login", "user": {"login": "ravi"}, "base": {"ref": "main"},
                    "head": {"ref": "login", "sha": "f00"}, "body": "adds login"}
        return [{"filename": "app/login.py", "status": "added", "additions": 1, "deletions": 0,
                 "patch": "@@ -0,0 +1 @@\n+PASSWORD = \"hunter2hunter2\""}]

    args = pk.argparse.Namespace(pr=5, repo="me/repo", base=None, checks=True, out=str(tmp_path / "c.json"))
    out = io.StringIO()
    monkeypatch.setattr(sys, "stdout", out)
    assert pk.cmd_collect(args, request) == 0
    data = json.loads((tmp_path / "c.json").read_text(encoding="utf-8"))
    assert data["pr"]["head_sha"] == "f00" and data["pr"]["repo"] == "me/repo" and data["checks"] == []
    assert data["risk"]["level"] == "High" and "only on your own local branch" in out.getvalue()
    assert calls[0] == "/repos/me/repo/pulls/5"


def test_post_for_real_with_fallback(tmp_path, monkeypatch):
    monkeypatch.chdir(tmp_path)
    (tmp_path / "c.json").write_text(json.dumps(COLLECT), encoding="utf-8")
    (tmp_path / "f.json").write_text(json.dumps({"summary": "s", "findings": [finding()]}), encoding="utf-8")
    sent = []

    def refuse_inline(path, body):
        sent.append(body)
        if body["comments"]:
            return {"error": "GitHub said 422"}
        return {"html_url": "https://example.test/review/1"}

    args = pk.argparse.Namespace(findings="f.json", collect="c.json", pr=None, repo=None, yes=True)
    out = io.StringIO()
    monkeypatch.setattr(sys, "stdout", out)
    assert pk.cmd_post(args, refuse_inline) == 0
    assert len(sent) == 2 and sent[1]["comments"] == [] and "one summary" in out.getvalue()
    assert "Posted the Pariksha review on me/repo PR #7" in out.getvalue()


def test_post_error_is_reported(tmp_path, monkeypatch):
    monkeypatch.chdir(tmp_path)
    (tmp_path / "c.json").write_text(json.dumps(COLLECT), encoding="utf-8")
    (tmp_path / "f.json").write_text(json.dumps({"summary": "s"}), encoding="utf-8")
    args = pk.argparse.Namespace(findings="f.json", collect="c.json", pr=None, repo=None, yes=True)
    out = io.StringIO()
    monkeypatch.setattr(sys, "stdout", out)
    assert pk.cmd_post(args, lambda p, b: {"error": "GitHub said 403"}) == 1 and "403" in out.getvalue()


def test_checks_are_found_and_run(tmp_path, monkeypatch):
    (tmp_path / "pyproject.toml").write_text("[project]\nname='x'\n")
    (tmp_path / "tests").mkdir()
    monkeypatch.setattr(pk.shutil, "which", lambda name: "/usr/bin/" + name if name in ("ruff", "npm") else None)
    (tmp_path / "package.json").write_text(json.dumps({"scripts": {"test": "jest", "lint": "eslint ."}}))
    names = [n for n, _ in pk.find_checks(tmp_path)]
    assert names == ["ruff", "pytest", "npm lint", "npm test"]
    results = pk.run_checks(tmp_path, runner=lambda cmd: (0, "ok") if cmd[0] == "ruff" else (1, "boom\n2 failed"))
    assert results[0] == {"name": "ruff", "ok": True, "tail": "ok"} and results[1]["tail"].endswith("2 failed")
