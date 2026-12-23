# notify-when-done (agent skill)

An agent skill (SKILL.md standard, for Claude Code, Codex, Cursor, Gemini CLI and others) taken from
the "call me when it's done" feature of ai-agent / Jarvis.

Ask your coding agent "run the tests and ping me when they're done" and walk away: you get a
Telegram message with success or the error, and optionally a phone call in English, Telugu or Hindi.

- `SKILL.md`: what the agent reads.
- `scripts/notify.py`: the script it runs (Python standard library only).
- Settings: `notify.py setup` asks for them and keeps them in your own settings folder
  (`scripts/.env.example` lists them all).

Install: copy this folder into your agent's skills directory (for Claude Code: `~/.claude/skills/`),
then do the one-time setup in SKILL.md.

Made by Nithin Yelamati, Hemanth Reddy and Jai Surya Kunchala.
