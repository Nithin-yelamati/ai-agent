---
name: pariksha-pr-review
description: Review a pull request or your current branch the way the Pariksha multi-agent reviewer does - a planner, then bug, security and quality passes, then a strict verifier - and produce a plain-English report with a Low/Medium/High risk level and inline comments, optionally posted on the GitHub PR. Use when the user says "review my PR", "review this branch before I merge", "is this PR safe to merge?", "check PR #42", or wants a second pair of eyes on a diff.
summary: "Your agent reviews a pull request like a team: a planner, then bug, security and quality passes, then a strict verifier that throws out false alarms. You get a plain-English report with a risk level and line-by-line comments, and can post it on the GitHub PR. No extra AI key needed."
version: 1.0.0
tags:
  - code-review
  - pull-request
  - github
  - security
  - developer-tools
  - quality
keywords:
  - pr review
  - code review
  - review pull request
  - security review
  - github pr comments
  - merge risk
use_cases:
  - Review your branch before opening a pull request
  - Review a teammate's GitHub PR and post inline comments
  - Get a quick risk level (Low / Medium / High) and verdict before merging
---

# Pariksha PR review

Pariksha (పరీక్ష, "examination") reviews a change the way a small review team would. This skill is
its agent version: **you** are the team, and `scripts/pariksha.py` does the mechanical parts - the
diff, risk signals, checking your findings point at changed lines, the report and posting it. No
extra AI key is needed.

## Steps

1. **Collect.** From the repo folder:
   ```bash
   python <skill-dir>/scripts/pariksha.py collect                  # this branch vs origin/main (or main/master)
   python <skill-dir>/scripts/pariksha.py collect --base develop   # another base
   python <skill-dir>/scripts/pariksha.py collect --checks         # also run the repo's linter + tests
   python <skill-dir>/scripts/pariksha.py collect --pr 42          # a GitHub PR (needs GITHUB_TOKEN or `gh`)
   ```
   It writes `.pariksha/collect.json`: each changed file with its `patch`, `added` lines as
   `[new line number, text]`, `visible_lines`, plus `signals` (possible secrets, eval / shell commands /
   SQL built from strings, TLS checks off, changed workflows, auth or payment code, dependency changes,
   code without tests, debug leftovers, TODOs) and a `risk` level with reasons. Read it.
   Use `--checks` only on the user's own branch, never on someone else's PR code.

2. **Plan** (one minute): in 1-2 sentences, what does this change do? Which files matter most? Read up
   to 3 unchanged files if you need context (callers of a changed function, a config it reads).

3. **Review in three passes**, each only on **changed lines**, using the new-file line numbers:
   - 🐞 **Bugs:** logic errors, crashes, wrong edge cases (empty, None, zero, unicode, time zones),
     broken error handling, off-by-one, race conditions, resources not closed, code that will fail the
     tests or linter results in `checks`.
   - 🔐 **Security:** hard-coded secrets, injection (SQL, shell, path traversal), unsafe
     deserialization, missing auth checks, insecure randomness, TLS checks off, sensitive data in
     logs or URLs, new dependencies that look wrong. Every `secret` and `risky_code` signal must be
     either a finding or consciously dismissed.
   - ✨ **Quality:** confusing logic, dead or duplicated code, misleading names, missing input
     validation, performance problems that matter, missing tests for new behaviour. Ignore pure style.

4. **Verify** - be strict; a wrong comment is worse than a missed minor one. Drop any finding that is
   not supported by the code shown, is about unchanged code, duplicates another, is pure style, or is
   speculative. Keep at most 15. Give each a severity:
   - `high`: will break, lose data or open a security hole.
   - `medium`: likely bug or real risk in some cases.
   - `low`: worth fixing, not urgent.

5. **Write `findings.json`** (an empty list is a fine answer):
   ```json
   {"summary": "What this PR does, 1-2 sentences.",
    "verdict": "1-2 sentence overall assessment: merge / fix first / needs rework.",
    "findings": [
      {"file": "app/payments.py", "line": 88, "severity": "high", "agent": "security",
       "title": "Amount comes from the request without a check",
       "explanation": "A user can send a negative amount and get credited.",
       "suggestion": "Reject amounts <= 0 before creating the charge."}
    ]}
   ```
   `agent` is `bugs`, `security` or `quality`. `line` is the new-file line number from `added`.

6. **Check and show:**
   ```bash
   python <skill-dir>/scripts/pariksha.py verify findings.json   # keeps findings on changed lines, moves others to notes
   python <skill-dir>/scripts/pariksha.py render findings.json   # the report, as markdown
   ```
   Show the user the report. Explain each high finding in plain words and offer to fix it.

7. **Post (only if the user asks):**
   ```bash
   python <skill-dir>/scripts/pariksha.py post findings.json --pr 42          # shows what would be posted
   python <skill-dir>/scripts/pariksha.py post findings.json --pr 42 --yes    # posts it
   ```
   Posting is public: show the report first and post only after the user says yes. It posts one
   review (event COMMENT, never "approve" or "request changes") with the summary and an inline
   comment per finding.

## Rules

- Review what changed, not the whole codebase. Facts from the diff, not guesses.
- No praise padding and no nitpicks about formatting.
- Never paste a secret you find into the report: name the file and line, and say to revoke it.
- Never approve or block a PR on the user's behalf; the review is a comment.

## Setup

- Local branches: nothing to set up (git must be installed).
- GitHub PRs and posting: a token with read access (and `pull-requests: write` to post), as
  `GITHUB_TOKEN`, or a signed-in GitHub CLI (`gh auth login`). The token is never printed.

## Network and data

- Local review: no network at all.
- `--pr` and `post`: only GitHub's REST API, with the user's own token. What is sent: the review text
  and comments, to that PR.

## What it writes

`.pariksha/collect.json` in the repo folder (add `.pariksha/` to `.gitignore`), and the
`findings.json` you write. Nothing else.

## Requirements

Python 3.9+, standard library only (`certifi` used if installed), git. Optional: `gh`, and the repo's
own linter / test runner for `--checks` (ruff or flake8, pytest, npm scripts).
