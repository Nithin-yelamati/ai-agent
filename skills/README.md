# Agent skills for Agensi: plan and checklist

We're packaging small pieces of Jarvis as **agent skills** and listing them on
[Agensi](https://www.agensi.io/sell), a marketplace for skills used by Claude Code, Codex, Cursor,
Gemini CLI and other coding agents.

A Jarvis feature can't be listed as it is: Jarvis is a whole Windows app (mic, wake word, tray icon).
A skill is one small job a coding agent learns: a `SKILL.md` that tells the agent when and how to do
it, plus a small script that runs on the buyer's computer.

**Owners:** Nithin (calls, Telegram, listing on Agensi), Jai Surya (laptop and file skills).
Tick a box in a PR when it's done.

## What Agensi told us (Joeri, 18 Dec 2026)

- Scripts run on the **buyer's machine**; `SKILL.md` must list the requirements and say how to run them.
- No answer yet on calls through **Twilio**: the buyer brings their own Twilio account, calls stay optional.
- Agensi has voices (ElevenLabs, MiniMax, HeyGen) "on their keys"; Telugu support unknown.
- Payouts to India: **USDC on Solana through Zoneless**, 14 days after a sale, $3.50 minimum, we keep
  70%, no split between team members. **A free listing needs no payout setup**, so we start free.

## Skill 1: notify-when-done (Nithin) - built

"Run the tests and ping me when they're done": Telegram message with success or the error, optional
phone call in English, Telugu or Hindi. Folder: `skills/notify-when-done/`.

- [x] `SKILL.md`, `scripts/notify.py`, `.env.example`, README (PR #75)
- [x] Tests (`tests/test_skill_notify.py`) and the certificate fix for fresh Windows (PR #76)
- [ ] Nithin: real test on Windows with Telegram (`python notify.py setup`, then `run -- ping -n 5 google.com`)
- [ ] Nithin: real test of `--call` with Twilio in Telugu (`NOTIFY_LANGUAGE=te-IN`)
- [ ] Jai Surya: test it inside a coding agent: copy the folder to `~/.claude/skills/` (or Cursor's skills
      folder), ask "run the tests and ping me when done", check the agent uses the script by itself
- [ ] Jai Surya: a 20-second demo GIF or video and 2 screenshots (terminal + Telegram message) for the listing
- [ ] Nithin: create the Agensi account and list it **free** (title, short description, tags:
      notifications, telegram, long-running jobs, Telugu), upload `notify-when-done.zip`
- [ ] Nithin: share the listing link in the main README and on LinkedIn

## Skill 2: telugu-reminder-call (Nithin) - next

"Call me (or Amma) at 6 and remind me to take the tablets": the agent places a one-way call that
reads the reminder in Telugu, Hindi or English. Reuses `call_twiml` from notify-when-done and
`app/tools/notify.ps1`.

- [ ] Nithin: `SKILL.md` (when to use it, Twilio setup, never call numbers the user didn't give)
- [ ] Nithin: `scripts/remind_call.py` (now, or at a time with the OS scheduler), standard library only
- [ ] Nithin: tests with Twilio faked
- [ ] Nithin: real test call, then list free on Agensi

## Skill 3: windows-laptop-health (Jai Surya)

"Why is my laptop slow?": disk space, battery health, big folders, startup apps, as one short report
the agent can act on. Reuses the checks in `app/tools/diagnostics.py` and `app/tools/doctor.py` (the System Doctor).

- [ ] Jai Surya: pick the checks that work without admin rights, as `scripts/health.py` (stdlib + PowerShell);
      report only, no fixes (the fixes in `doctor.py` need Jarvis's confirmation flow)
- [ ] Jai Surya: `SKILL.md` (Windows only; read-only: it reports, the agent asks before deleting anything)
- [ ] Jai Surya: tests with the PowerShell output faked
- [ ] Jai Surya: real run on two laptops, then hand the zip to Nithin to list

## Skill 4: organize-downloads (Jai Surya)

"Clean up my Downloads": sorts files into folders by type and date, with undo. The sorting is new;
the safe moves, protected folders and undo come from `app/tools/files.py` (`move_file`, `protected`,
`undo_file_change`).

- [ ] Jai Surya: `scripts/organize.py` with a dry run first (shows what will move) and an undo file
- [ ] Jai Surya: `SKILL.md` (always dry run first and ask; never deletes)
- [ ] Jai Surya: tests on a temporary folder
- [ ] Jai Surya: real run, then hand the zip to Nithin to list

## Later (after the free listings get users)

- [ ] Nithin: two-way phone-call skill ("call Hemanth and ask if he's free, tell me the answer"). Needs a
      web server and tunnel on the buyer's machine, so only if the first skills get downloads.
- [ ] Both, with Hemanth: decide on paid listings (crypto payouts, tax, how we split it).

## How to make a skill (checklist for every new one)

1. Folder `skills/<name>/` with `SKILL.md`, `README.md`, `scripts/`, and `scripts/.env.example` if it
   needs keys. The real `.env` is git-ignored; never put keys in the folder.
2. `SKILL.md` starts with this header (the agent decides when to use the skill from the description):

   ```
   ---
   name: <name, same as the folder>
   description: <what it does and when to use it, with the words a user would say>
   ---
   ```

   Then: when to use it, how to run the script (exact commands), one-time setup, safety rules,
   requirements.
3. Script: Python 3.9+, **standard library only** if at all possible (buyers shouldn't need to install
   anything), works on Windows, hides tokens in its error messages.
4. Tests in `tests/test_skill_<name>.py`, with every network call faked.
5. Test it for real, then test it inside a coding agent.
6. Zip the folder (without `.env`): `notify-when-done.zip` has the folder at the top level.
7. List free on agensi.io/sell; add the link to this file.
