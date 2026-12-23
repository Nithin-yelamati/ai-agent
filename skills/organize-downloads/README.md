# organize-downloads (agent skill)

Ask your coding agent **"clean up my Downloads"**. It shows you a preview, asks, and only then moves anything:

```
Preview for D:\Downloads: 192 files would move into 10 folders. Nothing has moved yet.

  PDFs (77, 51 MB): bank letter.pdf, notes unit 2.pdf, ticket.pdf and 74 more
  Images (57, 56 MB): passphoto.jpeg, screenshot 1.png and 55 more
  Archives (21, 3.1 GB): project.zip, dataset.7z and 19 more
  Videos (11, 1.9 GB): IMG_6318.MOV and 10 more
  ...

Exact duplicates (you may delete the extra copies yourself; I don't delete anything):
  report.pdf = report (1).pdf

To do it: organize.py --apply    To undo later: organize.py --undo
```

- **Preview first, undo always, never deletes, never overwrites.**
- Skips files still downloading, hidden files, shortcuts and sub-folders; refuses system and project folders.
- Optional `--by-month`: Images/2026-12.
- Nothing to install: Python standard library only. Windows, macOS and Linux.

Files: `SKILL.md` (what the agent reads), `scripts/organize.py` (the script).

Install: copy this folder into your agent's skills folder (Claude Code: `~/.claude/skills/`), then ask "organize my
Downloads". Try it yourself first: `python scripts/organize.py` (only shows a preview).

Made by Jai Surya Kunchala, Nithin Yelamati and Hemanth Reddy, from the safe file moves in Jarvis
(github.com/Nithin-yelamati/ai-agent).
