# Agensi listings: ready to copy

How to list one skill:

1. Run `python skills/make_zips.py`. It checks each skill the way Agensi's security scan does and only zips the
   ones that pass (`skills/dist/<name>.zip`).
2. On agensi.io, go to Sell and upload the zip. The name, summary, version and tags come from the `SKILL.md` header.
3. Paste the fields below, choose **Free**, upload the logo (`skills/logos/<name>.png`, 512×512) and the screenshots
   (`skills/screenshots/`).
4. Submit. A person reviews every new listing, usually within a few hours (up to 48).

Agensi's rules followed here:

- No links to other websites anywhere in the text.
- "What it does" has 3 to 6 points, each starting with a verb.
- "Who it's for" has up to 4 entries.
- Summary is up to 300 characters.
- Up to 3 categories: pick the closest from Agensi's list.
- A YouTube or Loom video can be added later instead of a GIF.

---

## 1. notify-when-done

**Name** (60 max): Notify When Done: Telegram or Phone Call When a Job Ends

**Summary** (300 max): Run any long command through your coding agent and get a Telegram message the moment it ends:
success or failure, how long it took and the last lines of output. Add --call and your phone rings and reads the
result in English, Telugu or Hindi.

**What it does**
- Sends a Telegram message when a build, test run, install, deploy or training run finishes
- Shows success or failure, how long it took, and the first error lines, even when they scrolled far up
- Rings your phone and reads the result in English, Telugu or Hindi, if you ask for a call
- Keeps quick successes quiet with --min-seconds, while failures always notify
- Connects your Telegram in one command that finds your chat by itself
- Sends "still running" updates for jobs that take hours, so you know nothing froze

**Who it's for:** Developers with long builds and test suites · ML engineers training models · DevOps engineers
running deploys · Anyone who walks away while a job runs

**Categories:** Developer Tools · Productivity · Automation

**Description**

Say "run the tests and ping me when they're done" and walk away. Your agent runs the job through a small script,
and when it ends you get a Telegram message: success or failure, how long it took, which computer it ran on, and the
last five lines it printed, which is where the error usually is.

Want more than a message? Add a phone call. Your phone rings and a voice reads the result in English, Telugu or
Hindi, using your own Twilio account.

Setup takes about two minutes. Make a bot with Telegram's BotFather, run `notify.py setup`, paste the token (it
stays hidden), and send your bot "hi". Setup finds your chat by itself and saves the settings in your own settings
folder.

**What makes it nice to use**
- When a job fails, you see the first lines that look like an error as well as the last lines. You can often tell
  what went wrong without opening the laptop.
- For long training runs or overnight builds, add `--every-minutes 60` to get a "still running" message every hour.
- If the internet is down when the job ends, the message is kept and sent, marked as late, with the next one.
- The command's output still shows as usual.
- The exit code is passed straight through, so your agent carries on exactly as if it had run the command itself.
- Every problem comes with one plain sentence saying what to do.
- Tokens never appear in its messages.

**Network:** it talks only to Telegram and, for calls, Twilio, using your own keys.

**Requirements:** Python 3.9 or newer, standard library only. Works on Windows, macOS and Linux.

**Requirements (short):** Python 3.9+. A free Telegram bot. Optional: a Twilio account for phone calls.

**Screenshots:** `skills/screenshots/notify-when-done-terminal.png` (the run in a terminal) and
`skills/screenshots/notify-when-done-telegram.png` (a real message from a real run).

**Demo GIF:** `skills/screenshots/notify-when-done-demo.gif` (16 s, from a real run; Agensi also takes a video link).

---

## 2. telugu-reminder-call

**Name** (60 max): Reminder Phone Call in Telugu, Hindi or English

**Summary** (300 max): Your agent places a real phone call that reads a reminder out loud in Telugu, Hindi or
English, now or at a set time, and tries again if nobody answers. Made for parents and grandparents who miss
notifications. Uses your own Twilio account.

**What it does**
- Calls a number and reads your reminder twice, in Telugu, Hindi or English
- Schedules the call for a set time, a date, or in a few minutes, with nothing left running
- Tries again if nobody answers, and tells you on Telegram if the call was still missed
- Skips a reminder that would be more than 30 minutes late, instead of calling at the wrong time
- Shows who, which number, when and the exact words, and calls only after you say yes

**Who it's for:** People looking after parents or grandparents · Families who speak Telugu or Hindi · Anyone who
misses notifications · Busy people who need a spoken nudge

**Categories:** Productivity · Personal · Automation

**Description**

"Call Amma at 9 tonight and remind her to take her tablets." Your agent writes the reminder the way a family member
would say it, in Telugu script for Telugu and not English words read by a Telugu voice. It shows you the plan and
calls only after you say yes.

**On the call**
- The voice says "Hello, this is a reminder from (your name)", then the reminder, then "once again", then the
  reminder.
- If nobody picks up, it tries again five minutes later.
- If notify-when-done is set up, you get a Telegram message when a call still wasn't answered.

**Timed calls**
- They go to Windows Task Scheduler, or `at` on macOS and Linux, so nothing has to keep running.
- The skill keeps its own copy of the script, so a reminder set for tomorrow still runs tomorrow.
- A reminder that would be more than 30 minutes late (the laptop was off) is skipped rather than made at the wrong
  time, and you are told.

**Commands:** list the reminders still to come, or cancel one by its id.

**Setup:** one command (`remind_call.py setup`) asks for your Twilio Account SID, auth token (hidden) and Twilio
number.

**Network:** it talks only to Twilio and, if set up, Telegram.

**Requirements:** Python 3.9 or newer, standard library only.

**Requirements (short):** Python 3.9+. Your own Twilio account and number (each call costs a little Twilio credit).
Optional: Telegram, through notify-when-done.

**Screenshots:** `skills/screenshots/telugu-reminder-call-plan.png` (the `--dry-run` plan, from a real run; its
"Twilio isn't set up yet" note is left out). Still to take after the real test call: the reminder list.

---

## 3. windows-laptop-health

**Name** (60 max): Why Is My Laptop Slow? Windows Health Report

**Summary** (300 max): Ask "why is my laptop slow?" and get one read-only health report for Windows: memory,
processor, disk space, biggest folders, startup apps, battery health, days since restart, power plan and virus
protection. The most likely cause comes first, each with a safe next step.

**What it does**
- Gives the laptop a health score out of 100 and names the most likely cause of slowness first
- Shows which programs use the most memory and processor, counting all of Chrome's processes as one Chrome
- Finds the biggest folders, including a Downloads or Documents folder moved to another drive
- Checks battery wear, startup apps, days since restart, power plan and virus protection
- Gives a safe next step for every finding, without changing anything

**Who it's for:** Windows laptop owners with a slow or hot machine · People who help family with their PCs ·
Students on older laptops · IT helpers doing a quick check

**Categories:** Productivity · System Administration · Personal

**Description**

Ask "why is my laptop slow?" and get an answer, not a lecture. In about 10 to 15 seconds, one read-only report
covers memory, processor, disk space and health, the biggest folders, startup apps, battery health, days since the
last restart, the power plan and Windows virus protection.

**What you get**
- A health score out of 100 at the top, such as "88/100 (OK), 1 thing to look at".
- Findings sorted by how likely they are to be the cause.
- Real numbers, such as "Memory is nearly full: Chrome 3.1 GB, VS Code 1.2 GB".
- A safe next step for each finding.

**How it works**
- It only looks: nothing is closed, changed or deleted, and no admin rights are needed.
- It knows where Windows really keeps Downloads and Documents, even when they were moved to another drive.
- It reads battery wear from Windows' own battery report.
- On a very busy laptop where Windows is slow to answer, it still gives a shorter report and says what it left out.
- The power plan check works on Windows in any language.
- Agents also get the same report as JSON, so they can explain it and help with the fix after asking you.

**Network:** none. Everything stays on the computer.

**Requirements:** Windows 10 or 11 and Python 3.9 or newer. Nothing to install.

**Requirements (short):** Windows 10 or 11, Python 3.9+.

**Screenshots:** `skills/screenshots/windows-laptop-health-report.png`

---

## 4. organize-downloads

**Name** (60 max): Organize Downloads: Preview First, Undo Anytime

**Summary** (300 max): Tidy a messy Downloads folder into PDFs, Images, Videos, Documents, Installers and more,
optionally by month. It always shows a preview first, never deletes anything, and one command undoes it all. It also
points out exact duplicates and old installers.

**What it does**
- Sorts loose files into folders by type: PDFs, Documents, Images, Videos, Music, Archives, Installers and more
- Shows a preview of every move before anything changes
- Undoes a whole tidy-up with one command
- Points out exact duplicates, with the space they take, and installers older than 30 days, without deleting them
- Groups files by month as well, if you like

**Who it's for:** Anyone with a cluttered Downloads folder · Students and office workers · People who are careful
about their files · Agents tidying a folder on a user's behalf

**Categories:** Productivity · File Management · Personal

**Description**

Say "clean up my Downloads" and see exactly what would happen first: how many files go into PDFs, Images, Videos,
Documents, Installers, Archives and the rest. Nothing moves until you say yes, and then it does exactly what the
preview showed.

**Built to be safe**
- It never deletes and never overwrites: a name that is taken gets "(2)".
- It skips files that are still downloading or changed since the preview.
- It refuses to work on system folders, whole drives or project folders.
- One command undoes the whole tidy-up.
- A file that is open in another program is skipped and named; everything else still moves.
- Online-only OneDrive files are moved without being downloaded.
- Exact duplicates (with the space they take) and old installers are pointed out, so you can decide what to remove.
- When it's done, it says how many loose files there were and how many are left.

**Also:** it finds your real Downloads folder even if it was moved to another drive, and can sort into month
folders too.

**Network:** none.

**Requirements:** Python 3.9 or newer, standard library only. Works on Windows, macOS and Linux.

**Requirements (short):** Python 3.9+.

**Screenshots:** `skills/screenshots/organize-downloads-preview.png`, `skills/screenshots/organize-downloads-apply-undo.png`

---

## 5. ai-phone-caller

**Name** (60 max): AI Phone Caller in Telugu, Hindi or English

**Summary** (300 max): Your agent makes a real phone call in Telugu, Hindi or English: an AI asks your questions,
listens, asks again if it didn't hear, and sends you the answers. Fixed questions or a natural back-and-forth with
Gemini. Uses your own Twilio account.

**What it does**

- Calls one person (up to 5, one after another) and asks your questions in Telugu, Hindi or English
- Listens to each answer with Twilio speech recognition and asks once more if nobody spoke
- Holds a natural conversation with --ai: answers "who is this?", asks follow-ups and ends once it has what you need
- Sends you the answers in the terminal, as a saved file and on Telegram
- Lets you rehearse the whole call in the terminal with --dry-run before anyone is called
- Says it is an AI calling on your behalf, and never asks for OTPs, passwords or bank details

**Who it's for:** People checking on parents or grandparents · Freelancers and small clinics confirming appointments
· Families who speak Telugu or Hindi · Busy people who need a quick answer from someone

**Categories:** Productivity · Automation · Personal

**Description**

Say "call Amma and ask if she took her evening tablets" and get the answer without making the call yourself. Your
agent writes the question in Telugu (or Hindi or English), shows you the plan, and an AI phones her. It introduces
itself as an AI assistant calling on your behalf, asks, listens, asks again if it didn't hear, thanks her and hangs
up. You get her answer in the terminal, in a saved file and on Telegram.

**Two ways to talk**
- Fixed questions (no AI key needed): up to 6, asked one by one.
- Natural conversation with --ai and a free Gemini key: it answers questions back, asks follow-ups and ends once it
  has what you asked for, in at most 8 turns.

**Built to be safe**
- Plan first: the agent shows who, which number and the exact questions, and calls only after you say yes.
- Every request from Twilio is checked against Twilio's signature and a secret key, so nobody else can drive the call.
- At most 5 people per run: it is for people you know, not for campaigns.
- Calls stop after 6 minutes at most, and Ctrl+C hangs up.
- Your Twilio token is never printed.

**Setup:** one command (`caller.py setup`) asks for your Twilio Account SID, auth token (hidden), Twilio number and
the name the AI should say. Install cloudflared once (free) so Twilio can reach your computer during the call.

**Network:** Twilio, a temporary Cloudflare tunnel during the call, Gemini only with --ai, and Telegram if set up.

**Requirements:** Python 3.9 or newer, standard library only. cloudflared (free) or your own public address. Windows,
macOS or Linux.

**Requirements (short):** Python 3.9+. Your own Twilio account and number (each call costs a little Twilio credit).
cloudflared. Optional: a free Gemini key.

**Screenshots:** `skills/screenshots/ai-phone-caller-en-IN.png` (a `--dry-run` practice call, from a real run).

**Before listing it paid:** make one real call to your own phone (`caller.py call --to +91<you> --question "Can you
hear me?"`) and one with `--ai`.

---

## 6. pariksha-pr-review

**Name** (60 max): Pariksha PR Review: Risk Level and Line-by-Line Comments

**Summary** (300 max): Your agent reviews a pull request like a team: a planner, then bug, security and quality
passes, then a strict verifier that throws out false alarms. You get a plain-English report with a risk level and
line-by-line comments, and can post it on the GitHub PR. No extra AI key needed.

**What it does**

- Collects your branch's diff or a GitHub PR with risk signals: possible secrets, shell and SQL injection, TLS checks
  off, changed workflows, auth or payment code, new dependencies, code without tests
- Rates the change Low, Medium or High risk and says why
- Reviews the changed lines in three passes: bugs, security and code quality
- Throws out its own false alarms in a strict verifier pass and keeps at most 15 findings
- Writes a plain-English report with a verdict and a suggested fix for each finding
- Posts the review on the GitHub PR with inline comments, only when you ask

**Who it's for:** Solo developers with no one to review their code · Small teams that want a first review before a
human looks · Maintainers reviewing outside contributions · Students learning what good reviews catch

**Categories:** Code Review · Developer Tools · Security

**Description**

Say "review my branch before I merge" or "review PR #42". Your agent collects the diff and the risk signals, then
reviews it the way Pariksha's AI team does: a quick plan, a bug pass, a security pass and a quality pass, each only
on the lines that changed. A strict verifier pass then drops anything not backed by the code: a wrong comment is
worse than a missed minor one.

You get the Pariksha report: what the PR does, its risk level, a verdict, a count of high, medium and low findings,
and each finding with the file, line, why it matters and how to fix it. Secrets it finds are never copied into the
report.

**Why it's different**
- No extra AI key or subscription: your own coding agent does the reviewing.
- The script checks every finding points at a line that really changed, so inline comments land in the right place.
- Risk signals come from the diff itself (secrets, injection, TLS off, workflows, payments, dependencies, missing
  tests), so the agent doesn't miss the obvious.
- Runs your own linter and tests too, if you ask (your own branch only).
- Posting is a comment, never an approval: you stay in charge of merging.

**Network:** none for local branches. GitHub's API only for PRs and posting, with your own token.

**Requirements:** Python 3.9 or newer, standard library only, and git. For GitHub PRs: a token or the gh CLI.

**Requirements (short):** Python 3.9+ and git. Optional: GitHub token or gh CLI for PRs and posting.

**Screenshots:** `skills/screenshots/pariksha-pr-review.png` (a real run on a demo repo: the signals, and the report).
