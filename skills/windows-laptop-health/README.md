# windows-laptop-health (agent skill)

Ask your coding agent **"why is my laptop slow?"** and get a short answer instead of a lecture:

```
Laptop health: MY-LAPTOP, 23 Dec 2026, 13:50

Why it may be slow (most likely first):
  1. Memory is nearly full: 13.9 GB of 15.2 GB in use (91%).
     Biggest: Chrome 3.1 GB, VS Code 1.2 GB, Teams 0.9 GB.
     What to do: Close programs or browser tabs you aren't using; a restart frees memory too.
  2. Drive C: is almost full: 6.2 GB free of 237.0 GB.
     Biggest folders: Downloads 18 GB, Videos 9 GB, Temporary files 4 GB. The Recycle Bin holds 2.1 GB.
     What to do: Free some space: empty the Recycle Bin, move videos to another drive, clear old downloads.

Fine: processor (12%), battery health (91%), virus protection.

Nothing was changed. Ask before closing programs or deleting files.
```

- **Read-only, no admin rights, nothing to install** (Python standard library + Windows' own PowerShell).
- Knows where Windows really keeps your Downloads and Documents (often moved to D:).
- Each finding has a safe next step the agent can offer; the agent asks before doing anything.

Files: `SKILL.md` (what the agent reads), `scripts/health.py` (the script).

Install: copy this folder into your agent's skills folder (Claude Code: `~/.claude/skills/`), then ask "why is my
laptop slow?". Try it yourself first: `python scripts/health.py`.

Made by Jai Surya Kunchala, Nithin Yelamati and Hemanth Reddy, from the System Doctor in Jarvis
(github.com/Nithin-yelamati/ai-agent).
