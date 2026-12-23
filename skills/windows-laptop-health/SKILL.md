---
name: windows-laptop-health
description: Find out why a Windows laptop or PC is slow, hot or out of space, with one read-only report (memory, processor, disk space, biggest folders, startup apps, battery health, days since restart, power plan, virus protection), most likely cause first, each with a safe next step. Use when the user says "my laptop is slow", "why is my PC lagging", "what is using my memory", "my disk is full", "check my laptop", "is my battery OK" or asks for a health check of their Windows computer.
summary: "Ask \"why is my laptop slow?\" and get one read-only health report for Windows: memory, processor, disk space, biggest folders, startup apps, battery health, days since restart, power plan and virus protection. The most likely cause comes first, each with a safe next step."
version: 1.0.0
tags:
  - windows
  - performance
  - diagnostics
  - pc-health
  - troubleshooting
keywords:
  - laptop slow
  - pc lagging
  - disk full
  - battery health
  - startup apps
  - what is using my memory
use_cases:
  - Find out why a Windows laptop is slow or hot
  - See what is filling the disk
  - Check battery wear and virus protection in one go
---

# Windows laptop health

One command answers "why is my laptop slow?" in plain English. It only looks; it never closes, changes or deletes
anything, and it needs no admin rights.

## When to use it

- The user says their Windows laptop or PC is slow, lagging, hot, full, or asks what is using memory, the processor,
  the disk or the battery.
- Before suggesting a clean-up, to see what is actually wrong.

Not for Mac or Linux: say so and suggest their own tools (Activity Monitor, `top`, `df -h`).

## How to use it

```bash
python <skill-dir>/scripts/health.py          # the report, to show or summarise for the user
python <skill-dir>/scripts/health.py --json   # the same as JSON, if you want to work with the numbers
python <skill-dir>/scripts/health.py --quick  # skip folder sizes (a few seconds faster)
```

It takes about 10-15 seconds (`--quick`: about 5). It starts with a health score out of 100 ("88/100 (OK), 1 thing
to look at"); each problem comes with a "What to do". Tell the user the score and the top one or two problems in a
sentence each; don't paste the whole report unless they ask. If Windows is too slow to answer, a shorter check runs
and the report says what it left out.

## Safety

- The script only reads. If you go on to fix something (close a program, delete files, change startup apps), **ask
  the user first and name exactly what will change**. Never delete a file the user didn't name; prefer the Recycle Bin.
- Never close a program without telling the user it may lose unsaved work.
- The report shows program names and folder sizes, not file contents or personal data.

## Network and data

No network at all: everything is read on the computer and printed for the user.

## What it writes

Nothing that stays. To read battery wear without admin rights it may save Windows' own battery report
to a temporary file and delete it straight away.

## Requirements

Windows 10 or 11, Python 3.9+, standard library only (it asks Windows through PowerShell, which every Windows has).
