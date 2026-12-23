# Agensi listings: ready to copy

For each skill: run `python skills/make_zips.py`, then on [agensi.io/sell](https://www.agensi.io/sell) upload
`skills/dist/<name>.zip` and paste the fields below. All four are **free** (no payout setup needed).
Screenshots are in `skills/screenshots/`.

---

## 1. notify-when-done

- **Title:** Notify When Done: Telegram ping (and phone call) when a long job ends
- **Short description:** Your agent runs the build, tests or training and pings you on Telegram with the result or the
  error. Optional phone call in English, Telugu or Hindi.
- **Tags:** notifications, telegram, long-running jobs, phone call, telugu, hindi, productivity
- **Description:**
  Say "run the tests and ping me when they're done" and walk away. When the job ends you get a Telegram message:
  success or failure, how long it took, which computer and folder, and the last lines it printed (where the error
  usually is). Add a phone call that reads the result out in English, Telugu or Hindi (your own Twilio account).
  Quick successes can stay quiet; failures always notify. Setup is one command: it asks for your bot token and finds
  your chat by itself. Python standard library only, Windows, macOS and Linux. Tokens never appear in its messages.
- **Requirements:** Python 3.9+. A Telegram bot token (free, from @BotFather). Optional: a Twilio account for calls.
- **Screenshots:** a terminal running a job through it, and the Telegram message (to be taken after the real test).

## 2. telugu-reminder-call

- **Title:** Reminder Call in Telugu, Hindi or English
- **Short description:** "Call Amma at 9 and remind her to take her tablets": a phone call that says the reminder twice,
  now or at a set time, and tries again if nobody answers.
- **Tags:** reminders, phone call, telugu, hindi, family, medicine, twilio, scheduling
- **Description:**
  For people who don't read notifications: parents, grandparents, anyone driving. The agent writes the reminder in
  the right language (Telugu in Telugu script), shows you who, which number, when and the exact words, and calls only
  after you say yes. The call says the reminder, "once again", and the reminder. If nobody answers it tries again
  5 minutes later and messages you on Telegram if it still wasn't answered. Timed calls use Windows Task Scheduler (or
  `at`), so nothing keeps running; a reminder more than 30 minutes late is skipped, not made at the wrong time.
- **Requirements:** Python 3.9+, your own Twilio account and number (calls cost a little Twilio credit). Optional:
  Telegram for "didn't answer" messages.
- **Screenshots:** the `--dry-run` plan, and the call log (after the real test call).

## 3. windows-laptop-health

- **Title:** Why Is My Laptop Slow? Windows health report
- **Short description:** One read-only report: memory, processor, disk space, biggest folders, startup apps, battery
  health, restarts, power plan and virus protection, the most likely cause first, each with a safe next step.
- **Tags:** windows, performance, slow laptop, disk space, battery, troubleshooting, system health
- **Description:**
  Ask "why is my laptop slow?" and get an answer, not a lecture. The report names the most likely cause first, with
  real numbers ("Memory is nearly full: Chrome 3.1 GB, VS Code 1.2 GB"), and a safe next step for each finding. It
  only looks: nothing is closed, changed or deleted, and no admin rights are needed. It knows where Windows really
  keeps Downloads and Documents (often moved to D:), counts Chrome's 30 processes as one Chrome, and reads battery
  health from Windows' own battery report. About 10-15 seconds. Agents get `--json` too.
- **Requirements:** Windows 10 or 11, Python 3.9+. Nothing to install.
- **Screenshots:** `skills/screenshots/windows-laptop-health-report.png`

## 4. organize-downloads

- **Title:** Organize Downloads: preview first, undo always, never deletes
- **Short description:** Tidies a messy Downloads folder into PDFs, Images, Videos, Documents, Installers and more,
  optionally by month. Shows a preview first, applies exactly that, and undoes in one command.
- **Tags:** files, downloads, organize, cleanup, declutter, windows, mac, linux
- **Description:**
  Say "clean up my Downloads". You see a preview of what goes where, and nothing moves until you say yes. It never
  deletes and never overwrites (a taken name gets "(2)"), leaves files that are still downloading alone, skips
  hidden files, shortcuts and sub-folders, and refuses system and project folders. It points out exact duplicates and
  old installers for you to decide on. Changed your mind? One command puts everything back. Finds your real
  Downloads folder even when Windows moved it to another drive.
- **Requirements:** Python 3.9+, nothing to install. Windows, macOS and Linux.
- **Screenshots:** `skills/screenshots/organize-downloads-preview.png`, `organize-downloads-apply-undo.png`
