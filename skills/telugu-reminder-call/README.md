# telugu-reminder-call (agent skill)

An agent skill (SKILL.md standard, for Claude Code, Codex, Cursor, Gemini CLI and others) taken from
the reminder calls of ai-agent / Jarvis.

Ask your coding agent "call Amma at 9 tonight and remind her to take her tablets": it writes the
reminder in Telugu (or Hindi or English), shows you the plan, and at 9 her phone rings and the
reminder is read out twice. If she doesn't pick up it tries again, and tells you on Telegram if she
still didn't answer.

- `SKILL.md`: what the agent reads.
- `scripts/remind_call.py`: the script it runs (Python standard library only).
- Settings: `remind_call.py setup` asks for your Twilio keys (or fill in `scripts/.env.example` by hand).

Install: copy this folder into your agent's skills directory (for Claude Code: `~/.claude/skills/`),
then do the one-time setup in SKILL.md.

Made by Nithin Yelamati, Hemanth Reddy and Jai Surya Kunchala.
