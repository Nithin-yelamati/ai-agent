#!/usr/bin/env python3
"""pariksha-pr-review: the data side of a Pariksha code review. Your coding agent does the thinking.

    python pariksha.py collect                          # your branch vs main: diff, risk signals, risk level
    python pariksha.py collect --base develop --checks  # also run the linter and tests found in the repo
    python pariksha.py collect --pr 42                  # a GitHub pull request (repo from the git remote)
    python pariksha.py verify findings.json             # drop findings that don't point at changed lines
    python pariksha.py render findings.json             # the Pariksha report, as markdown
    python pariksha.py post findings.json --pr 42       # show what would be posted on the PR
    python pariksha.py post findings.json --pr 42 --yes # really post it (summary + inline comments)

`collect` writes .pariksha/collect.json: every changed file with its added line numbers, the patch,
and signals worth a reviewer's eye (possible secrets, risky calls like eval or shell commands, changed
workflows, auth or payment code, dependency changes, code changed without tests, leftover debug
prints, TODOs), plus a Low / Medium / High risk level with reasons. The agent then reviews the diff
as Pariksha's team does (bugs, security, quality, then a verifier pass) and writes findings.json:

    {"summary": "...", "verdict": "...",
     "findings": [{"file": "app/x.py", "line": 12, "severity": "high|medium|low",
                   "agent": "bugs|security|quality", "title": "...", "explanation": "...",
                   "suggestion": "..."}]}

Settings: GITHUB_TOKEN (or a signed-in `gh` CLI) for --pr and post. Network: only GitHub's REST API, and
only for --pr and post. Python 3.9+, standard library only. git must be installed.
"""

from __future__ import annotations

import argparse
import json
import os
import re
import shutil
import ssl
import subprocess
import sys
import urllib.error
import urllib.parse
import urllib.request
from pathlib import Path

OUT_DIR = Path(".pariksha")
SEVERITIES = ("high", "medium", "low")
ICON = {"high": "🔴", "medium": "🟠", "low": "🟡"}
AGENT_LABEL = {"bugs": "🐞 Bug", "security": "🔐 Security", "quality": "✨ Quality"}
MAX_PATCH = 12_000  # characters of patch kept per file
MAX_FINDINGS = 15
CHECK_TIMEOUT = 300

# ---- signals ------------------------------------------------------------------------------------

SECRET_PATTERNS = [
    (re.compile(r"AKIA[0-9A-Z]{16}"), "an AWS access key"),
    (re.compile(r"gh[pousr]_[A-Za-z0-9]{36,}"), "a GitHub token"),
    (re.compile(r"xox[abprs]-[A-Za-z0-9-]{10,}"), "a Slack token"),
    (re.compile(r"-----BEGIN (?:RSA |EC |OPENSSH |DSA )?PRIVATE KEY-----"), "a private key"),
    (re.compile(r"\b\d{8,10}:AA[\w-]{30,}"), "a Telegram bot token"),
    (re.compile(r"\bAC[0-9a-f]{32}\b"), "a Twilio Account SID"),
    (re.compile(r"AIza[0-9A-Za-z_-]{35}"), "a Google API key"),
    (re.compile(r"sk-[A-Za-z0-9]{20,}"), "an OpenAI-style secret key"),
    (re.compile(r"""(?i)\b(?:password|passwd|secret|api_?key|token)\s*[:=]\s*["']([^"'\s…]{8,})["']"""),
     "a hard-coded password or key"),
]
RISKY_CODE = [
    (re.compile(r"\beval\s*\(|\bexec\s*\("), "high", "eval/exec on code"),
    (re.compile(r"shell\s*=\s*True|\bos\.system\s*\(|\bos\.popen\s*\("), "high", "a shell command (injection risk)"),
    (re.compile(r"pickle\.loads?\s*\(|marshal\.loads\s*\("), "medium", "unpickling data (unsafe on untrusted input)"),
    (re.compile(r"yaml\.load\s*\((?![^)]*SafeLoader)"), "medium", "yaml.load without SafeLoader"),
    (re.compile(r"verify\s*=\s*False|rejectUnauthorized\s*:\s*false|InsecureSkipVerify\s*:\s*true"), "high",
     "TLS certificate checks turned off"),
    (re.compile(r"\.innerHTML\s*=|dangerouslySetInnerHTML|document\.write\s*\("), "medium",
     "HTML from strings (XSS risk)"),
    (re.compile(r"""(?:execute|query|raw)\s*\(\s*f?["'][^"']*\b(?:select|insert|update|delete)\b[^"']*["']\s*"""
                r"""(?:%|\+|\.format)|\bf["'][^"']*\b(?:select|insert|update|delete)\b[^"']*\{""", re.I), "high",
     "SQL built from strings (injection risk)"),
    (re.compile(r"\bmd5\s*\(|\bsha1\s*\(|hashlib\.(?:md5|sha1)\s*\("), "low",
     "a weak hash (fine for checksums, not passwords)"),
    (re.compile(r"except\s*:\s*(?:pass)?\s*$|except\s+Exception\s*:\s*pass\b"), "low", "an error silently swallowed"),
]
# Not print(): command-line scripts print on purpose. These are almost always left over from debugging.
DEBUG = re.compile(r"^\s*(?:console\.(?:log|debug)\(|debugger;?|breakpoint\(\)|import pdb|pdb\.set_trace\(|"
                   r"dd\(|var_dump\(|binding\.pry)")
TODO = re.compile(r"\b(?:TODO|FIXME|HACK|XXX)\b")
SENSITIVE_PATHS = [
    (re.compile(r"^\.github/workflows/"), "a CI workflow (runs with repo secrets)"),
    (re.compile(r"(?i)(?:^|/)(?:Dockerfile|docker-compose[^/]*\.ya?ml)$"), "the container setup"),
    (re.compile(r"(?i)(?:auth|login|password|session|token|oauth|permission|acl)"), "auth / permissions code"),
    (re.compile(r"(?i)(?:payment|billing|invoice|checkout|stripe|razorpay|wallet)"), "payments code"),
    (re.compile(r"(?i)(?:^|/)migrations?/|\.sql$"), "a database migration"),
    (re.compile(r"(?i)(?:^|/)\.env(?:\.(?!example$|sample$|template$|dist$)|$)|\.pem$|\.key$|id_rsa"),
     "a secrets file"),
]
DEPENDENCY_FILES = re.compile(r"(?i)(?:^|/)(?:requirements[^/]*\.txt|pyproject\.toml|setup\.py|package\.json|"
                              r"poetry\.lock|package-lock\.json|yarn\.lock|pnpm-lock\.yaml|go\.mod|Cargo\.toml|"
                              r"Gemfile|pom\.xml|build\.gradle)$")
TEST_FILE = re.compile(r"(?i)(?:^|/)(?:tests?|__tests__|spec)/|(?:^|/)test_[^/]+\.py$|_test\.(?:py|go)$|"
                       r"\.(?:test|spec)\.[jt]sx?$")
CODE_FILE = re.compile(r"\.(?:py|js|jsx|ts|tsx|go|rs|java|kt|rb|php|cs|c|cc|cpp|h|swift|dart|scala|vue|svelte)$")
SKIP_FILE = re.compile(r"(?i)(?:\.lock|-lock\.json|\.min\.(?:js|css)|\.svg|\.png|\.jpe?g|\.gif|\.ico|\.pdf|\.woff2?)$")


def mask(text: str) -> str:
    """Show only the start of anything that looks like a secret."""
    out = text
    for pattern, _ in SECRET_PATTERNS:
        def hide(m: re.Match) -> str:
            if m.groups():  # `password = "..."`: hide only the value
                start, end = m.span(1)
                return m.string[m.start():start] + m.group(1)[:2] + "…" + "•" * 4 + m.string[end:m.end()]
            return m.group(0)[:4] + "…" + "•" * 4
        out = pattern.sub(hide, out)
    return out


def file_signals(f: dict) -> list[dict]:
    path, signals = f["path"], []
    for pattern, what in SENSITIVE_PATHS:
        if pattern.search(path):
            signals.append({"level": "medium", "kind": "sensitive_path", "file": path, "line": None,
                            "text": f"Changes {what}."})
            break
    if DEPENDENCY_FILES.search(path):
        signals.append({"level": "medium", "kind": "dependencies", "file": path, "line": None,
                        "text": "Dependencies changed: check new packages are real, maintained and needed."})
    if f["status"] == "removed" and TEST_FILE.search(path):
        signals.append({"level": "medium", "kind": "tests_removed", "file": path, "line": None,
                        "text": "A test file was deleted."})
    for line_no, text in f.get("added", []):
        for pattern, what in SECRET_PATTERNS:
            if pattern.search(text):
                signals.append({"level": "high", "kind": "secret", "file": path, "line": line_no,
                                "text": f"Looks like {what} in the code: {mask(text.strip())[:120]}"})
                break
        if TEST_FILE.search(path):
            continue  # eval or prints in tests are normal
        for pattern, level, what in RISKY_CODE:
            if pattern.search(text):
                signals.append({"level": level, "kind": "risky_code", "file": path, "line": line_no,
                                "text": f"Uses {what}: {mask(text.strip())[:120]}"})
                break
        if CODE_FILE.search(path) and DEBUG.search(text):
            signals.append({"level": "low", "kind": "debug", "file": path, "line": line_no,
                            "text": f"Leftover debug output? {text.strip()[:100]}"})
        if TODO.search(text):
            signals.append({"level": "low", "kind": "todo", "file": path, "line": line_no,
                            "text": f"New TODO/FIXME: {text.strip()[:100]}"})
    return signals


def overall_signals(files: list[dict]) -> list[dict]:
    signals = []
    code = [f for f in files
            if CODE_FILE.search(f["path"]) and not TEST_FILE.search(f["path"]) and f["status"] != "removed"]
    tests = [f for f in files if TEST_FILE.search(f["path"])]
    changed_code = sum(f["additions"] + f["deletions"] for f in code)
    if code and not tests and changed_code >= 20:
        signals.append({"level": "medium", "kind": "no_tests", "file": None, "line": None,
                        "text": f"{changed_code} lines of code changed in {len(code)} file(s), but no tests changed."})
    total = changed_code  # docs, tests and lock files don't make a change hard to review
    if total > 1000:
        signals.append({"level": "high", "kind": "size", "file": None, "line": None,
                        "text": f"{total} lines of code changed: too big to review well. Suggest splitting it."})
    elif total > 400:
        signals.append({"level": "medium", "kind": "size", "file": None, "line": None,
                        "text": f"{total} lines of code changed: a large change, review in parts."})
    return signals


def risk(signals: list[dict]) -> dict:
    weight = {"high": 5, "medium": 2, "low": 0.5}
    score = sum(weight[s["level"]] for s in signals)
    serious = any(s["kind"] == "secret" or (s["kind"] == "risky_code" and s["level"] == "high") for s in signals)
    level = "High" if score >= 8 or serious else "Medium" if score >= 3 else "Low"
    reasons = []
    for s in sorted(signals, key=lambda s: SEVERITIES.index(s["level"])):
        if s["level"] != "low" and s["text"] not in reasons:
            reasons.append(s["text"])
    return {"level": level, "score": round(score, 1), "reasons": reasons[:6]}


# ---- diffs ---------------------------------------------------------------------------------------


HUNK = re.compile(r"^@@ -(\d+)(?:,(\d+))? \+(\d+)(?:,(\d+))? @@")


def parse_patch(patch: str) -> tuple[list[list], list[int]]:
    """(added lines as [line number, text], every new-side line number shown in the patch)."""
    added, visible = [], []
    new_line = 0
    for line in patch.splitlines():
        m = HUNK.match(line)
        if m:
            new_line = int(m.group(3))
            continue
        if line.startswith("+") and not line.startswith("+++"):
            added.append([new_line, line[1:]])
            visible.append(new_line)
            new_line += 1
        elif line.startswith(" "):
            visible.append(new_line)
            new_line += 1
        # "-" lines and "\ No newline" don't move the new side
    return added, visible


def parse_git_diff(text: str) -> list[dict]:
    """`git diff` output -> files, like GitHub's PR files list."""
    files, current, patch = [], None, []

    def close() -> None:
        if current is not None:
            current["patch"] = "\n".join(patch)
            files.append(current)

    for line in text.splitlines():
        if line.startswith("diff --git "):
            close()
            m = re.match(r"diff --git a/(.+?) b/(.+)$", line)
            current, patch = {"path": m.group(2) if m else line, "status": "modified", "previous": None}, []
            if m and m.group(1) != m.group(2):
                current["previous"] = m.group(1)
                current["status"] = "renamed"
        elif current is None:
            continue
        elif line.startswith("new file mode"):
            current["status"] = "added"
        elif line.startswith("deleted file mode"):
            current["status"] = "removed"
        elif line.startswith("Binary files"):
            current["binary"] = True
        elif line.startswith(("index ", "--- ", "+++ ", "similarity index", "rename from", "rename to", "old mode",
                              "new mode")):
            continue
        else:
            patch.append(line)
    close()
    return files


def shape(files: list[dict]) -> list[dict]:
    out = []
    for f in files:
        patch = f.get("patch") or ""
        added, visible = parse_patch(patch)
        additions = f.get("additions", len(added))
        removed = sum(1 for ln in patch.splitlines() if ln.startswith("-") and not ln.startswith("---"))
        deletions = f.get("deletions", removed)
        item = {"path": f["path"], "status": f.get("status", "modified"), "additions": additions,
                "deletions": deletions, "added": added, "visible_lines": visible}
        if f.get("previous"):
            item["previous"] = f["previous"]
        if f.get("binary") or not patch:
            item["note"] = "binary or no text diff"
        if SKIP_FILE.search(f["path"]):
            item["note"] = "generated / lock / asset file: skim only"
            item["patch"] = ""
        else:
            item["patch"] = patch if len(patch) <= MAX_PATCH else patch[:MAX_PATCH] + "\n… (patch cut, read the file)"
        out.append(item)
    return out


def git(*args: str, cwd: str | None = None) -> str:
    out = subprocess.run(["git", *args], cwd=cwd, capture_output=True, text=True, encoding="utf-8", errors="replace")
    if out.returncode != 0:
        raise RuntimeError(out.stderr.strip() or f"git {' '.join(args)} failed")
    return out.stdout


def default_base() -> str:
    for name in ("origin/main", "origin/master", "main", "master"):
        try:
            git("rev-parse", "--verify", "--quiet", name)
            return name
        except RuntimeError:
            continue
    return "HEAD~1"


def local_files(base: str) -> tuple[list[dict], str]:
    merge_base = git("merge-base", base, "HEAD").strip()
    text = git("diff", "--no-color", "--unified=3", "--find-renames", merge_base)
    return parse_git_diff(text), merge_base


# ---- GitHub --------------------------------------------------------------------------------------


def tls_context() -> ssl.SSLContext:
    ctx = ssl.create_default_context()
    try:
        import certifi

        ctx.load_verify_locations(certifi.where())
    except (ImportError, OSError):
        pass
    return ctx


def github_token() -> str:
    token = os.environ.get("GITHUB_TOKEN", "").strip() or os.environ.get("GH_TOKEN", "").strip()
    if token:
        return token
    if shutil.which("gh"):
        out = subprocess.run(["gh", "auth", "token"], capture_output=True, text=True)
        if out.returncode == 0:
            return out.stdout.strip()
    return ""


def github(path: str, body: dict | None = None, token: str = "", request=None) -> object:
    """GitHub REST call; the JSON answer, or {"error": ...}."""
    if request is not None:
        return request(path, body)
    url = "https://api.github.com" + path
    headers = {"Accept": "application/vnd.github+json", "User-Agent": "pariksha-pr-review",
               "X-GitHub-Api-Version": "2022-11-28"}
    if token:
        headers["Authorization"] = f"Bearer {token}"
    data = json.dumps(body).encode() if body is not None else None
    if data:
        headers["Content-Type"] = "application/json"
    req = urllib.request.Request(url, data=data, headers=headers, method="POST" if data else "GET")
    try:
        with urllib.request.urlopen(req, timeout=30, context=tls_context()) as resp:
            return json.loads(resp.read().decode() or "{}")
    except urllib.error.HTTPError as exc:
        text = exc.read().decode(errors="replace")[:300]
        hint = {401: "the token is wrong or expired", 403: "the token can't do this (needs pull-requests: write)",
                404: "no such repo or PR, or the token can't see it", 422: "GitHub refused it"}.get(exc.code, "")
        said = f"GitHub said {exc.code}{': ' + hint if hint else ''}. {text}"
        return {"error": said.replace(token or "\0", "<hidden>")}
    except (urllib.error.URLError, TimeoutError, OSError) as exc:
        return {"error": f"Couldn't reach GitHub ({getattr(exc, 'reason', exc)})."}


def repo_from_remote() -> str:
    try:
        url = git("remote", "get-url", "origin").strip()
    except RuntimeError:
        return ""
    m = re.search(r"github\.com[:/]([^/]+/[^/]+?)(?:\.git)?/?$", url)
    return m.group(1) if m else ""


def pr_files(repo: str, number: int, token: str, request=None) -> tuple[list[dict], dict] | str:
    pr = github(f"/repos/{repo}/pulls/{number}", token=token, request=request)
    if isinstance(pr, dict) and "error" in pr:
        return pr["error"]
    files: list[dict] = []
    for page in range(1, 11):  # GitHub lists up to 3000 files, 100 a page
        batch = github(f"/repos/{repo}/pulls/{number}/files?per_page=100&page={page}", token=token, request=request)
        if isinstance(batch, dict) and "error" in batch:
            return batch["error"]
        files += [{"path": f["filename"], "status": f.get("status", "modified"), "additions": f.get("additions", 0),
                   "deletions": f.get("deletions", 0), "patch": f.get("patch", ""),
                   "previous": f.get("previous_filename")} for f in batch]
        if len(batch) < 100:
            break
    info = {"title": pr.get("title", ""), "author": (pr.get("user") or {}).get("login", ""),
            "base": (pr.get("base") or {}).get("ref", ""), "head": (pr.get("head") or {}).get("ref", ""),
            "head_sha": (pr.get("head") or {}).get("sha", ""), "body": (pr.get("body") or "")[:2000]}
    return files, info


# ---- checks --------------------------------------------------------------------------------------


def find_checks(root: Path) -> list[tuple[str, list[str]]]:
    """Linters and tests the repo itself uses, as (name, command)."""
    checks = []
    py = any(root.glob("*.py")) or (root / "pyproject.toml").exists() or (root / "setup.py").exists()
    if py and shutil.which("ruff"):
        checks.append(("ruff", ["ruff", "check", "."]))
    elif py and shutil.which("flake8"):
        checks.append(("flake8", ["flake8", "."]))
    if py and ((root / "tests").is_dir() or (root / "pytest.ini").exists() or list(root.glob("test_*.py"))):
        checks.append(("pytest", [sys.executable, "-m", "pytest", "-q", "-x", "--no-header", "-p", "no:cacheprovider"]))
    pkg = root / "package.json"
    if pkg.exists() and shutil.which("npm"):
        try:
            scripts = json.loads(pkg.read_text(encoding="utf-8")).get("scripts", {})
        except ValueError:
            scripts = {}
        if "lint" in scripts:
            checks.append(("npm lint", ["npm", "run", "--silent", "lint"]))
        if "test" in scripts and "no test specified" not in scripts["test"]:
            checks.append(("npm test", ["npm", "test", "--silent"]))
    return checks


def run_checks(root: Path, runner=None) -> list[dict]:
    results = []
    for name, cmd in find_checks(root):
        try:
            if runner is not None:
                code, output = runner(cmd)
            else:
                out = subprocess.run(cmd, cwd=root, capture_output=True, text=True, encoding="utf-8",
                                     errors="replace", timeout=CHECK_TIMEOUT)
                code, output = out.returncode, (out.stdout + out.stderr)
        except subprocess.TimeoutExpired:
            code, output = -1, f"stopped after {CHECK_TIMEOUT} s"
        except OSError as exc:
            code, output = -1, str(exc)
        results.append({"name": name, "ok": code == 0, "tail": "\n".join(output.strip().splitlines()[-25:])})
    return results


# ---- findings: verify, render, post -------------------------------------------------------------


def load_json(path: str) -> dict:
    try:
        return json.loads(Path(path).read_text(encoding="utf-8"))
    except (OSError, ValueError) as exc:
        raise SystemExit(f"Couldn't read {path}: {exc}") from None


def verify(findings: dict, collected: dict) -> dict:
    """The verifier's mechanical half: keep findings on lines this change shows, normalise them, drop
    duplicates; findings elsewhere become "notes" (the agent may still mention them, not as inline comments)."""
    visible = {f["path"]: set(f.get("visible_lines", [])) for f in collected.get("files", [])}
    kept, notes, seen = [], [], set()
    # Notes from an earlier verify are checked again too, so running verify then render keeps them.
    for f in [*findings.get("findings", []), *findings.get("notes", [])]:
        sev = str(f.get("severity", "low")).lower()
        path = str(f.get("file", "")).replace("\\", "/")
        while path.startswith("./"):  # not lstrip: that would eat the dot of ".github/..."
            path = path[2:]
        f = {"file": path, "line": f.get("line"), "severity": sev if sev in SEVERITIES else "low",
             "agent": f.get("agent", "quality") if f.get("agent") in AGENT_LABEL else "quality",
             "title": " ".join(str(f.get("title", "")).split())[:120],
             "explanation": str(f.get("explanation", "")).strip(),
             "suggestion": str(f.get("suggestion", "")).strip()}
        key = (f["file"], f["line"], f["title"].lower())
        if not f["title"] or key in seen:
            continue
        seen.add(key)
        try:
            f["line"] = int(f["line"])
        except (TypeError, ValueError):
            f["line"] = None
        if f["file"] in visible and f["line"] in visible[f["file"]]:
            kept.append(f)
        else:
            f["why_not_inline"] = "file not in this change" if f["file"] not in visible else "line not in the diff"
            notes.append(f)
    kept.sort(key=lambda f: (SEVERITIES.index(f["severity"]), f["file"], f["line"] or 0))
    return {**findings, "findings": kept[:MAX_FINDINGS], "notes": notes,
            "dropped_over_limit": max(0, len(kept) - MAX_FINDINGS)}


def render(findings: dict, collected: dict) -> str:
    kept = findings.get("findings", [])
    counts = {s: sum(1 for f in kept if f["severity"] == s) for s in SEVERITIES}
    r = collected.get("risk", {})
    lines = ["## 🧪 Pariksha AI Review", "",
             f"**What this PR does:** {findings.get('summary') or 'n/a'}",
             f"**Risk:** {r.get('level', 'n/a')} · **Agents:** 🐞 Bug, 🔐 Security, ✨ Quality → ✅ Verifier", ""]
    if findings.get("verdict"):
        lines += [f"**Verdict:** {findings['verdict']}", ""]
    lines += ["| 🔴 High | 🟠 Medium | 🟡 Low | Not inline |", "|---|---|---|---|",
              f"| {counts['high']} | {counts['medium']} | {counts['low']} | {len(findings.get('notes', []))} |"]
    if kept:
        lines += ["", "### Findings"]
        for f in kept:
            lines.append(f"- {ICON[f['severity']]} `{f['file']}:{f['line']}` - {f['title']}")
    else:
        lines += ["", "✅ No problems worth flagging were found."]
    if findings.get("notes"):
        lines += ["", "### Other notes"]
        for f in findings["notes"]:
            where = f"`{f['file']}`" if f["file"] else "General"
            lines.append(f"- {ICON[f['severity']]} {where} - {f['title']}")
    if r.get("reasons"):
        lines += ["", "<details><summary>Why this risk level</summary>", ""] + [f"- {x}" for x in r["reasons"]]
        lines += ["", "</details>"]
    checks = collected.get("checks") or []
    if checks:
        lines += ["", "<details><summary>Linter & test results</summary>", ""]
        for c in checks:
            lines += [f"**{c['name']}**: {'✅ passed' if c['ok'] else '❌ failed'}", "```", c["tail"][:2500], "```"]
        lines += ["</details>"]
    lines += ["", "<sub>Pariksha review · AI can be wrong - treat comments as suggestions.</sub>"]
    return "\n".join(lines)


def comment_body(f: dict) -> str:
    body = f"{ICON[f['severity']]} **{f['title']}** · _{AGENT_LABEL[f['agent']]} agent_"
    if f["explanation"]:
        body += f"\n\n{f['explanation']}"
    if f["suggestion"]:
        body += f"\n\n**Suggested fix:**\n{f['suggestion']}"
    return body


def review_payload(findings: dict, collected: dict) -> dict:
    payload = {"body": render(findings, collected), "event": "COMMENT",
               "comments": [{"path": f["file"], "line": f["line"], "side": "RIGHT", "body": comment_body(f)}
                            for f in findings.get("findings", [])]}
    sha = (collected.get("pr") or {}).get("head_sha")
    if sha:
        payload["commit_id"] = sha
    return payload


# ---- commands ------------------------------------------------------------------------------------


def cmd_collect(args, request=None) -> int:
    info: dict = {}
    if args.pr:
        repo = args.repo or repo_from_remote()
        if not repo:
            print("✗ Say which repo: --repo owner/name (no GitHub remote found here).")
            return 2
        got = pr_files(repo, args.pr, github_token(), request)
        if isinstance(got, str):
            print(f"✗ {got}")
            return 1
        raw, info = got
        info.update(repo=repo, number=args.pr)
        source = f"PR #{args.pr} in {repo}"
    else:
        base = args.base or default_base()
        try:
            raw, merge_base = local_files(base)
        except RuntimeError as exc:
            print(f"✗ {exc}")
            return 1
        source = f"this branch vs {base} (from {merge_base[:8]})"
    files = shape(raw)
    if not files:
        print(f"Nothing changed in {source}.")
        return 0
    signals = [s for f in files for s in file_signals(f)] + overall_signals(files)
    collected = {"source": source, "pr": info or None, "files": files,
                 "totals": {"files": len(files), "additions": sum(f["additions"] for f in files),
                            "deletions": sum(f["deletions"] for f in files)},
                 "signals": signals, "risk": risk(signals), "checks": []}
    if args.checks:
        if args.pr:
            print("(--checks runs only on your own local branch: a PR's code could be anyone's.)")
        else:
            collected["checks"] = run_checks(Path.cwd())
    out = Path(args.out)
    out.parent.mkdir(parents=True, exist_ok=True)
    out.write_text(json.dumps(collected, ensure_ascii=False, indent=1), encoding="utf-8")
    t, r = collected["totals"], collected["risk"]
    plural = "s" if t["files"] != 1 else ""
    print(f"Collected {source}: {t['files']} file{plural}, +{t['additions']} -{t['deletions']}.")
    print(f"Risk: {r['level']}" + (f" - {r['reasons'][0]}" if r["reasons"] else ""))
    for s in sorted(signals, key=lambda s: SEVERITIES.index(s["level"]))[:12]:
        where = f"{s['file']}:{s['line']}" if s.get("line") else (s.get("file") or "overall")
        print(f"  {ICON[s['level']]} {where}: {s['text']}")
    for c in collected["checks"]:
        print(f"  {'✅' if c['ok'] else '❌'} {c['name']}")
    print(f"Saved {out}. Next: review the diff, write findings.json, then `verify` and `render`.")
    return 0


def cmd_verify(args) -> int:
    result = verify(load_json(args.findings), load_json(args.collect))
    Path(args.findings).write_text(json.dumps(result, ensure_ascii=False, indent=1), encoding="utf-8")
    over = result["dropped_over_limit"]
    print(f"Kept {len(result['findings'])} inline finding(s); {len(result['notes'])} moved to notes"
          + (f"; {over} over the limit of {MAX_FINDINGS} dropped" if over else "") + ".")
    for f in result["notes"]:
        print(f"  note: {f['file'] or 'general'}:{f['line']} {f['title']} ({f['why_not_inline']})")
    return 0


def cmd_render(args) -> int:
    findings = verify(load_json(args.findings), load_json(args.collect))
    text = render(findings, load_json(args.collect))
    if args.out:
        Path(args.out).write_text(text + "\n", encoding="utf-8")
        print(f"Saved {args.out}")
    else:
        print(text)
    return 0


def cmd_post(args, request=None) -> int:
    collected = load_json(args.collect)
    findings = verify(load_json(args.findings), collected)
    repo = args.repo or (collected.get("pr") or {}).get("repo") or repo_from_remote()
    number = args.pr or (collected.get("pr") or {}).get("number")
    if not repo or not number:
        print("✗ Say which PR: --pr 42 (and --repo owner/name if this folder has no GitHub remote).")
        return 2
    payload = review_payload(findings, collected)
    if not args.yes:
        print(f"Would post on {repo} PR #{number}: the summary below and {len(payload['comments'])} inline comment(s).")
        print("Nothing was posted. Add --yes to post it.\n")
        print(payload["body"])
        return 0
    token = github_token()
    if not token and request is None:
        print("✗ Posting needs GITHUB_TOKEN (pull-requests: write) or a signed-in `gh` CLI (gh auth login).")
        return 1
    out = github(f"/repos/{repo}/pulls/{number}/reviews", payload, token, request)
    if isinstance(out, dict) and "error" in out and payload["comments"]:
        # A line GitHub won't take (e.g. the PR moved on): post the summary alone, findings listed in it.
        out = github(f"/repos/{repo}/pulls/{number}/reviews", {**payload, "comments": []}, token, request)
        if not (isinstance(out, dict) and "error" in out):
            print("(GitHub refused the inline comments, so the review was posted as one summary.)")
    if isinstance(out, dict) and "error" in out:
        print(f"✗ {out['error']}")
        return 1
    print(f"✓ Posted the Pariksha review on {repo} PR #{number}: {out.get('html_url', '')}")
    return 0


def main(argv: list[str] | None = None) -> int:
    p = argparse.ArgumentParser(description="The data side of a Pariksha code review.")
    sub = p.add_subparsers(dest="command", required=True)
    c = sub.add_parser("collect", help="diff + risk signals -> .pariksha/collect.json")
    c.add_argument("--base", help="branch to compare with (default origin/main, then main/master)")
    c.add_argument("--pr", type=int, help="a GitHub pull request number")
    c.add_argument("--repo", help="owner/name (default: the origin remote)")
    c.add_argument("--checks", action="store_true", help="also run the repo's linter and tests (local branch only)")
    c.add_argument("--out", default=str(OUT_DIR / "collect.json"))
    for name, text in (("verify", "keep findings on changed lines"), ("render", "print the Pariksha report"),
                       ("post", "post the review on the PR")):
        s = sub.add_parser(name, help=text)
        s.add_argument("findings", help="findings.json written by the agent")
        s.add_argument("--collect", default=str(OUT_DIR / "collect.json"))
        if name == "render":
            s.add_argument("--out", help="save the markdown here instead of printing it")
        if name == "post":
            s.add_argument("--pr", type=int)
            s.add_argument("--repo")
            s.add_argument("--yes", action="store_true",
                           help="really post (without it, only shows what would be posted)")
    args = p.parse_args(argv)
    if hasattr(sys.stdout, "reconfigure"):
        try:
            sys.stdout.reconfigure(encoding="utf-8")
        except (AttributeError, ValueError):
            pass
    return {"collect": cmd_collect, "verify": cmd_verify, "render": cmd_render, "post": cmd_post}[args.command](args)


if __name__ == "__main__":
    sys.exit(main())
