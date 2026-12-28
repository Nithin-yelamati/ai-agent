# ai-phone-caller (agent skill)

An agent skill (SKILL.md standard: Claude Code, Codex, Cursor, Gemini CLI and others) built from the
calls of ai-agent / Jarvis.

Tell your agent "call Amma and ask if she took her evening tablets": it writes the question in
Telugu (or Hindi or English), shows you the plan, and an AI phones her, asks, listens, asks again if
it didn't hear, and sends you her answer. With `--ai` and a free Gemini key it holds a natural
conversation instead of fixed questions.

- `SKILL.md`: what the agent reads.
- `scripts/caller.py`: the script it runs (Python standard library only).
- Settings: `caller.py setup` asks for your Twilio keys (or fill in `scripts/.env.example` by hand).
- Practise without calling anyone: add `--dry-run` and type the answers yourself.

Install: copy this folder into your agent's skills directory (for Claude Code: `~/.claude/skills/`),
then do the one-time setup in SKILL.md.

Made by Nithin Yelamati.
