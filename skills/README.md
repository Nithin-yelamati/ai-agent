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
- [x] v2: `setup` asks for the token and saves the token and chat id itself, `test` command, plain-English
      errors (wrong token, blocked bot, Jarvis reading the same bot, Twilio trial/geo/auth), Telugu and Hindi
      wording on calls, `--min-seconds`, computer name in messages, one retry on a dropped connection
- [x] Nithin: real test on Windows with Telegram (`python notify.py setup`, `python notify.py test`, then
      `python notify.py run --name "test" -- ping -n 5 google.com`). Done by Jai Surya on 23 Dec: setup, a
      success and a failure message both arrived
- [ ] Nithin: real test of the call in Telugu (`NOTIFY_LANGUAGE=te-IN`, then `python notify.py test --call`)
- [x] Jai Surya: test it inside a coding agent: copy the folder to `~/.claude/skills/` (or Cursor's skills
      folder), ask "run the tests and ping me when done", check the agent uses the script by itself.
      Done 23 Dec in Claude Code: it found the skill by itself; the test caught a bug (.venv/Scripts/python
      not found on Python 3.10), fixed
- [x] Jai Surya: a 20-second demo GIF or video and 2 screenshots (terminal + Telegram message) for the listing.
      Done 26 Dec: `skills/screenshots/notify-when-done-demo.gif` (16 s) and `notify-when-done-terminal.png`, drawn
      from a real run (`skills/demo/make_notify_gif.py`; the Telegram message arrived), plus the real Telegram
      screenshot from 23 Dec. The 30-second videos in `VIDEO_SCRIPTS.md` still need a screen recording
- [ ] Nithin: create the Agensi account and list it **free** (title, short description, tags:
      notifications, telegram, long-running jobs, Telugu), upload `notify-when-done.zip`
- [ ] Nithin: share the listing link in the main README and on LinkedIn

## Skill 2: telugu-reminder-call (Nithin) - built

"Call Amma at 9 tonight and remind her to take her tablets": the agent writes the reminder in Telugu
(or Hindi or English), shows the plan, and the call reads it out twice. Folder: `skills/telugu-reminder-call/`.

- [x] Nithin: `SKILL.md` (number with country code from the user only, reminder written in the call's
      language, `--dry-run` plan shown and confirmed before calling)
- [x] Nithin: `scripts/remind_call.py`: call now, `--at 9pm --date tomorrow` or `--in-minutes 30` through
      Windows Task Scheduler (or `at`), `list`, `cancel`, `test`; one retry if nobody answers; Telegram
      message if still not answered; reminders more than 30 min late are skipped, not made at a wrong time
- [x] Nithin: 17 tests with Twilio, the scheduler and the clock faked (`tests/test_skill_reminder_call.py`)
- [ ] Nithin: real test: `python remind_call.py test --to +91<your number>`, then a timed call 2 minutes ahead
- [ ] Nithin: list free on Agensi (`telugu-reminder-call.zip`)

## Skill 3: windows-laptop-health (Jai Surya)

"Why is my laptop slow?": disk space, battery health, big folders, startup apps, as one short report
the agent can act on. Reuses the checks in `app/tools/diagnostics.py` and `app/tools/doctor.py` (the System Doctor).

- [x] Jai Surya: pick the checks that work without admin rights, as `scripts/health.py` (stdlib + PowerShell);
      report only, no fixes (the fixes in `doctor.py` need Jarvis's confirmation flow)
- [x] Jai Surya: `SKILL.md` (Windows only; read-only: it reports, the agent asks before deleting anything)
- [x] Jai Surya: tests with the PowerShell output faked
- [ ] Jai Surya: real run on two laptops, then hand the zip to Nithin to list. 26 Dec: first laptop done (score
      61/100, busy processor and 15 startup apps found, 33 s, nothing changed); the zip passes `make_zips.py`.
      Second laptop: Nithin runs `python skills/windows-laptop-health/scripts/health.py` on his and shares the
      report

## Skill 4: organize-downloads (Jai Surya)

"Clean up my Downloads": sorts files into folders by type and date, with undo. The sorting is new;
the safe moves, protected folders and undo come from `app/tools/files.py` (`move_file`, `protected`,
`undo_file_change`).

- [x] Jai Surya: `scripts/organize.py` with a dry run first (shows what will move) and an undo file
- [x] Jai Surya: `SKILL.md` (always dry run first and ask; never deletes)
- [x] Jai Surya: tests on a temporary folder
- [x] Jai Surya: real run (23 Dec: a real Downloads folder, 192 files into 10 folders, the rest left alone)
- [ ] List it on Agensi (`organize-downloads.zip`)

## Skill 5: ai-phone-caller (Nithin) - built
## Skill 6: pariksha-pr-review (Nithin) - built

"Review my branch before I merge" / "review PR #42": the agent version of Pariksha. The buyer's own agent
does the planner, bug, security and quality passes and the verifier; `scripts/pariksha.py` collects the
diff and risk signals, checks findings point at changed lines, renders the Pariksha report and posts it
(only when asked). No extra AI key. Folder: `skills/pariksha-pr-review/`.

- [x] Nithin: `scripts/pariksha.py`, SKILL.md (Pariksha's review process), tests
- [x] Nithin: logo, screenshot from a real run, listing text (`LISTINGS.md` #6)
- [ ] Nithin: try it on a real PR in this repo with `post --yes`, then list it on Agensi

## Later (after the free listings get users)

"Call Amma and ask if she took her tablets": an AI phones the person in Telugu, Hindi or English, asks
the questions (or holds a natural chat with `--ai` and Gemini), listens, and reports the answers.
Folder: `skills/ai-phone-caller/`. A small web server and a temporary Cloudflare tunnel run on the
buyer's machine only during the call; every request is checked against Twilio's signature.

- [x] Nithin: `scripts/caller.py` (fixed questions, `--ai`, signed webhooks, tunnel, `--dry-run`), SKILL.md, tests
- [x] Nithin: logo, screenshot from a real `--dry-run`, listing text (`LISTINGS.md` #5)
- [ ] Nithin: one real call to his own phone (and one with `--ai`), then list it on Agensi

## Later (after the free listings get users)

## How to make a skill (checklist for every new one)

1. Folder `skills/<name>/` with `SKILL.md`, `README.md`, `scripts/`, and `scripts/.env.example` if it
   needs keys. The real `.env` is git-ignored; never put keys in the folder.
2. `SKILL.md` starts with this header (the agent decides when to use the skill from the description):

   ```
   ---
   name: <name, same as the folder>
   description: <what it does and when to use it, with the words a user would say>
   summary: "<the Agensi listing summary, up to 300 characters>"
   version: 1.0.0
   tags: / keywords: / use_cases:   (lists, one "- item" per line)
   ---
   ```

   Then: when to use it, how to run the script (exact commands), one-time setup, safety rules,
   requirements.
3. Script: Python 3.9+, **standard library only** if at all possible (buyers shouldn't need to install
   anything), works on Windows, hides tokens in its error messages.
   Agensi's rules for scripts:
   - Agensi runs a script from a temporary file and deletes it afterwards. Keep settings and anything that has to
     last in a settings folder of your own (`%APPDATA%\<name>` on Windows, `~/.config/<name>` elsewhere), and add a
     `setup` command that asks for keys there.
   - Never `shell=True` or `os.system`: pass a list of arguments.
   - No website links in any file of the skill. The API address the script calls is fine.
   - Say in `SKILL.md` which hosts it talks to and what it writes.
4. Tests in `tests/test_skill_<name>.py`, with every network call faked.
5. Test it for real, then test it inside a coding agent.
6. Zip it: `python skills/make_zips.py` checks the skill the way Agensi's security scan does (no `shell=True`,
   keys, links or programs; a full header) and makes `skills/dist/<name>.zip` only if it passes. `--check` only
   checks.
7. List free on agensi.io/sell with the texts in [LISTINGS.md](LISTINGS.md), the logo in `logos/` (512×512) and the
   pictures in `screenshots/`; add the link to this file.
