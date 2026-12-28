# pariksha-pr-review (agent skill)

The agent version of Pariksha, the free multi-agent pull-request reviewer, as an agent skill
(SKILL.md standard: Claude Code, Codex, Cursor, Gemini CLI and others).

Ask your coding agent "review my branch before I merge" or "review PR #42": it collects the diff and
risk signals, reviews it in three passes (bugs, security, quality), throws out its own false alarms
in a strict verifier pass, and gives you a plain-English report with a Low / Medium / High risk
level. If you want, it posts the review on the GitHub PR with inline comments.

- `SKILL.md`: the review process the agent follows.
- `scripts/pariksha.py`: diff, signals, finding checks, report, posting (Python standard library only).
- No extra AI key: your agent does the reviewing.

Install: copy this folder into your agent's skills directory (for Claude Code: `~/.claude/skills/`).

Made by Nithin Yelamati.
