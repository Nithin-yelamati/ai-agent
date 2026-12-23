---
name: organize-downloads
description: Tidy a messy Downloads folder (or any folder of loose files) into folders by type such as PDFs, Images, Videos, Documents, Installers and Archives, optionally by month, always with a preview first and a one-command undo. Never deletes anything; also points out exact duplicate files and old installers. Use when the user says "clean up my Downloads", "organize my downloads folder", "sort these files", "my downloads is a mess", or wants files grouped by type.
summary: "Tidy a messy Downloads folder into PDFs, Images, Videos, Documents, Installers and more, optionally by month. It always shows a preview first, never deletes anything, and one command undoes it all. It also points out exact duplicates and old installers."
version: 1.0.0
tags:
  - files
  - organization
  - productivity
  - downloads
  - cleanup
keywords:
  - organize downloads
  - clean up downloads
  - sort files by type
  - messy folder
  - duplicate files
  - undo file moves
use_cases:
  - Sort a cluttered Downloads folder by file type in seconds
  - Group files by month for easier finding
  - Spot duplicate files and old installers safely
---

# Organize Downloads

Sorts the loose files of a folder (the user's Downloads by default) into folders by type. It always shows a preview
first, does exactly what the preview showed, and can put everything back.

## When to use it

- "Clean up / organize / sort my Downloads", "my Downloads is a mess", "put my files in folders".
- Any other folder of loose files the user names ("organize D:/Phone photos").

## How to use it (always in this order)

1. **Preview** (moves nothing):

   ```bash
   python <skill-dir>/scripts/organize.py
   python <skill-dir>/scripts/organize.py --folder "D:/some folder"     # another folder
   python <skill-dir>/scripts/organize.py --by-month                    # Images/2026-12, PDFs/2026-11 ...
   ```

2. **Show the user the preview** in a few lines (how many files go where) and **ask** "Shall I go ahead?".
3. Only after a clear yes, apply exactly that preview:

   ```bash
   python <skill-dir>/scripts/organize.py --apply          # (same --folder if one was given)
   ```

4. If the user doesn't like it: `python <skill-dir>/scripts/organize.py --undo`.

Add `--json` to any of these to get the result as JSON.

## What it does and doesn't do

- Folders: PDFs, Documents, Spreadsheets, Presentations, Images, Videos, Music, Archives, Installers, Code, Other.
- **Never deletes and never overwrites**: a name that is taken gets "(2)" added.
- Leaves alone: files still downloading (.crdownload, .part, changed in the last 2 minutes), hidden files, shortcuts,
  and all sub-folders.
- Refuses whole drives, the home folder, Windows and program folders, and project folders (with .git, package.json...).
- `--apply` only works within an hour of the preview, skips any file that changed since, and saves an undo record.
- A file that is open in another program is skipped (it says which); everything else still moves. Undo does the same.
- Online-only OneDrive files move without being downloaded, and are never read (so not checked for duplicates).
- After `--apply` it says how many loose files there were and how many are left.
- Points out exact duplicates (with the space the extra copies take) and installers older than 30 days. **Don't delete them yourself**: tell the user; delete
  only the files they name, and only after they say yes.

## Network and data

No network at all.

## What it writes

Only inside the folder it tidies: the type folders it moves files into, and a hidden
`.organize-downloads` folder with the last preview and one undo record per tidy-up (that is what makes
`--undo` possible). Nothing anywhere else.

## Requirements

Python 3.9+, standard library only. Works on Windows, macOS and Linux (on Windows it finds Downloads even when it was
moved to another drive). The preview and undo records are kept in a hidden `.organize-downloads` folder inside the
organised folder.
