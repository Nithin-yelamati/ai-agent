# Jarvis audit, baseline and upgrade plan (24 Dec 2026)

Phase 1 of the master prompt: what Jarvis is today, measured, before anything is changed. It combines the five reports
the prompt asks for (project audit, architecture, tool inventory, performance baseline, upgrade plan) so they stay in
one place. The full tool list is in [TOOL_INVENTORY.md](TOOL_INVENTORY.md); how the parts fit together is in
[ARCHITECTURE.md](ARCHITECTURE.md) and [AGENTS.md](AGENTS.md); what Jarvis can do, in plain words, is in
[JARVIS_NOW.md](JARVIS_NOW.md).

Every number here was measured; none is estimated. No key, password or personal detail is in this report.

## 1. The project in numbers

| | |
|---|---|
| Code | 126 Python files in `app/`, about 31,000 lines |
| Tools the AI can use | 142 in 27 modules (`app/tools/`), plus 8 for memory and contacts and the agents' own |
| Tests | 98 test files, 2,740 tests passing on Windows (`.venv`) and 2,716 on the CI setup |
| Test sentences for the laptop's own rules | 5,371 for building them, 434 kept apart for checking (`brain/dataset/`) |
| Entry points | `python -m app.desktop` (the laptop assistant; `install_jarvis.bat` starts it with Windows), `uvicorn app.main:app` (the server for calls, Telegram and the app) |

## 2. How a spoken request goes through Jarvis

1. **Wake word** (`app/desktop/wakeword.py`): openWakeWord on the laptop; a weak match is checked again by the speech
   service before Jarvis wakes.
2. **Hearing** (`app/voice/`): Deepgram turns speech into text; Vosk on the laptop when there is no internet.
3. **Clean-up** (`app/desktop/offline.py`, `plainly.py`, `misheard.py`): false starts and extra words removed,
   commands heard wrong put right, or "Did you mean...?".
4. **The laptop's own rules**, in order (no AI, about 1 ms): follow-ups ("do it again", "undo"), several commands in
   one sentence, typing in the open window, System Doctor words, window and tab words, the fast commands, opening a
   WhatsApp chat, and the rule-based command reader (`offline_commands.py`) for its INSTANT tools.
5. **The AI brain** (`app/agents/coordinator.py`): one brain that sees only the tools the words point to. Groq picks
   the tool for short English requests; Gemini does Telugu, Hindi, longer requests and talking. A slow Gemini model
   gets a second one alongside after 2.5 s and Groq after 6 s; with no AI at all, a small model on the laptop answers.
6. **Asking first**: every tool that sends, deletes, buys, closes or switches off has a question (`Tool.confirm`), and
   the yes must be clear. Sends are capped at 20 messages and 6 calls an hour (`app/agents/limits.py`).
7. **Doing and checking**: tools return facts; "sent" is said only after the message is seen in the chat.
8. **Speaking** (`app/voice/`): ElevenLabs, a free voice as backup, and the laptop's own voice if both are slow.

## 3. Baseline: speed and reliability

Measured with `python -m app.desktop.benchmark` (added in this phase; read-only) over Jarvis's real log, 1-24 December
2026: **529 spoken requests**. "Median" is the typical time; "p95" means only 5 requests in 100 took longer.

| Step | Median | p95 | Count |
|---|---|---|---|
| First answer, done without AI | 0.43 s | 7.27 s | 159 |
| First answer, with the AI | 3.27 s | 15.00 s | 312 |
| Voice starts after the answer | 0.98 s | 2.36 s | 158 |
| End of the words noticed (after the last word) | 0.80 s | 2.62 s | 172 |
| Choosing the step (the laptop's rules) | 1.5 ms | 5.9 ms | 529 |

| Reliability | |
|---|---|
| Done without the AI when they were said | 34% |
| Taken by the laptop's rules **today** (the same 529 sentences replayed through the current code) | 37% |
| Replies that say it didn't work | 10.2% |
| No reply (almost all: the owner spoke again, so Jarvis stopped and listened, as it should) | 8.3% |
| The same words said again within 2 minutes | 2.6% |
| AI calls per request that needs the AI | median 1, p95 5 |
| First model used | Gemini 3.5 Flash-Lite 244, Groq 66, Gemini 3.1 Flash-Lite 23 |
| Wake word | 39 accepted; 269 near misses turned down by the second check |

The laptop's command reader, on the sentences kept apart for checking (`python -m brain.evaluate`):

| Set | Right | Missed (left to the AI) | Wrong |
|---|---|---|---|
| test (200) | 99.0% | 1 | 1 |
| check (144) | 99.3% | 0 | 1 |
| real world, English (60) | 95.0% | 3 | 0 |
| real world, Telugu (30) | 96.7% | 0 | 1 |

The master prompt's targets: routing under 100 ms (met: 1.5 ms typical, 6 ms p95) and simple actions started under
200 ms where practical (the median 0.43 s includes doing the action and saying so).

## 4. What the audit found

**Already strong**
- One brain with tool filtering; simple commands never wait for the AI; three AI providers with fallbacks.
- Safety: asks first for every risky tool, a clear yes is needed, hourly send caps, nothing read from windows that
  look like banking, payments, passwords or private browsing, secrets refused by memory ("I don't save passwords...").
- No duplicate tool names; no fixed screen coordinates anywhere; no blocking call inside the voice loop (checked with
  a scan of every async function); tokens are hidden in log lines.
- Memory, contacts and routines are kept in files on the laptop (`memory.json`), so they survive a restart.

**To improve** (each becomes a step of the plan)
1. **63% of requests still go to the AI**, typically 3.3 s instead of 0.4 s. Among them are plain commands the rules
   should know: "K. Now go back", "increase the volume to 100% in video", Telugu "play it from the beginning" and
   "scroll up", numbers said in English inside Telugu ("టూ పర్సెంట్").
2. **The slowest 5% take 15 s or more**: requests that pass through a second agent (`ask_laptop_agent`) or ask the AI
   up to 8 times.
3. **AI use isn't counted per model and per day.** Gemini's free tier allows about 500 requests a day; nothing warns
   before it runs out, and the numbers are lost on restart.
4. **No duplicate guard for messages**: the same words to the same person twice within a minute (for example after
   "I can't see the message in the chat") would be sent twice.
5. **Risk levels are only "asks first" or not.** There is no written level per tool, and no emergency stop in the
   tray or on a key.
6. **Memory** can't be exported, switched off, or set to forget old facts after a while.
7. **Routines** start again from the first step after a failure; there are no checkpoints.
8. **Office work**: Excel, Word and PDF files are read, but there is no Excel or CSV report made from them.
9. **System Doctor** doesn't look at startup apps, and doesn't give one health score.
10. **A sentence is sometimes cut in two** when the owner pauses in the middle ("Can you open" ... "new tab in
    Chrome?"). This is in the voice part (Nithin's), so it is noted here, not changed.

## 5. Upgrade plan

In the master prompt's order of priority. Phases 13 (the separate desktop app) and 17 (selling) are left out for now,
as agreed. Each step is measured with the same benchmark before and after.

| Step | Phases | What |
|---|---|---|
| 1 | 2, 4 | More plain commands done by the laptop's rules (the misses above), with new test sentences from real use, kept apart for checking |
| 2 | 3 | AI use counted per model and per day, kept in a file; a warning before Gemini's daily limit; optional providers (xAI Grok, Ollama on the laptop) only when their key or address is set |
| 3 | 12 | No duplicate messages; clear messages when something fails |
| 4 | 14 | A risk level for every tool, checked by a test; an emergency stop in the tray |
| 5 | 10 | Memory: export to a file, switch off, forget facts older than N days |
| 6 | 11 | Routines continue from the step that failed instead of starting again |
| 7 | 9 | System Doctor: startup apps and one health score |
| 8 | 7, 8 | An Excel/CSV report from files; resume-to-job matching and cover-letter drafts (never sent without a yes) |
| 9 | 5, 6, 15, 16 | Screen reading by button name first (Windows UI Automation), then by look; tool groups with their own rules instead of ten separate AI agents; benchmark and tests for each step |

## 6. How to measure again

```
python -m app.desktop.benchmark                 # the numbers in section 3
python -m app.desktop.benchmark --json > after.json
python -m brain.evaluate                        # the command reader on the test sentences
python -m pytest -q                             # all tests
```

## 7. What was done (24 Dec 2026)

Each step is its own commit on `jai/master-prompt`, with tests. Phases 13 (the separate app) and 17 (selling) were
left out, as agreed.

| Step | Phase | What changed | Measured |
|---|---|---|---|
| 1 | 2, 4 | New laptop rules for misses from real use: the volume "in the video", "K." and "so" as false starts, English said in Telugu letters ("డిక్రీస్ ... టూ పర్సెంట్"), Telugu "play it from the beginning" and "scroll up that video" | Of the 529 real requests, the commands the rules do without the AI: **43% before, 45% after** (answers like yes / no / okay and the wake word, 13%, counted apart). Choosing: 1.5 ms. The command reader's test sets: unchanged (99.0%, 99.3%, 95.0%, 96.7%) |
| 2 | 3 | AI use counted per model and day in `ai_usage.json`; "how much AI did you use today"; a warning at 80% of a daily limit (`AI_DAILY_LIMITS`, Gemini 500 by default); xAI Grok only with `BACKUP_PAID=on`; models on the laptop (Ollama) only with `LOCAL_LLM_MODELS` | Tests: the counts survive in the file, 30 days kept, one warning a day; no provider without its own setting. (`OLLAMA_MODELS` was avoided on purpose: Ollama itself uses that name for its folder, and it is set on this laptop) |
| 3 | 12 | The same message to the same person within 2 minutes isn't sent twice by mistake; asked again, it goes; an interrupted send can still go on its yes | Tests with a stand-in send |
| 4 | 14 | A risk level 1-4 for every tool; a test that every level 3-4 tool asks first (it found `delete_contact` didn't: now it does); "Stop everything now" in the tray | Tests; the stop is checked with every bit of sound (~80 ms) |
| 5 | 10 | Memory: off and on by voice, forget facts after N days, export to a file on the laptop; off means nothing is saved, used or learned (contacts stay) | Tests |
| 6 | 11 | Routines keep what they did: a failed step is tried once more after 5 minutes, and the steps that worked aren't done again | Tests |
| 7 | 9 | System Doctor: apps that start with Windows (8 or more is a problem, with Startup apps settings as the fix) and a health score out of 100 after "check my laptop", in English, Telugu and Hindi | On this laptop: 15 startup apps found in 0.9 s; the whole check 6.7 s |
| 8 | 7, 8 | `make_report`: an Excel (.xlsx) or .csv report of the invoices in a folder (number, date, total, added up), read on the laptop. `match_resume_to_job`: the job's skills the resume has and misses, a match percent | Tests with made-up invoices and a resume; Jarvis reads its own report back |
| 9 | 5 | Clicking prefers the button Windows names (UI Automation: no mouse, right even if the window moved), looked up at the same time as the screen's words | Tests |
| 10 | 6 | The ten "agents" as groups of tools in the one brain (`app/agents/groups.py`): no extra AI calls; every tool in exactly one group | Tests |

| 11 | 4 | A new set of 150 sentences (English, Roman Telugu and Hindi, Telugu and Hindi letters, English in Telugu letters, negations), kept apart for checking: 584 in all | **92.0% right on first sight**, with 9 wrong actions, among them "don't open Notepad" opening it. After the fixes: 99.3% and no wrong action (no longer unseen); the old sets unchanged |
| 12 | 12 | "Remove what you typed" without the AI; the results of the new tools said at once (one AI call less) | Since 21 Dec (the version in use): AI answers 1.7 s typical, 5.5 s p95 (22 requests) |
| 13 | 13 | Jarvis's own window: home, chat, activity, memory and permissions, performance, Stop everything; dark and light; served by Jarvis on 127.0.0.1 with a new key each start, shown in Edge's app mode; no new package | Test client for every screen; headless pictures of each screen; a request without the key or from another host is refused |
| 14 | 17 | Setup asks for each key (hidden), checks it with its own service only, and keeps it in Windows Credential Manager; the installer finds Python 3.11+ (the launcher first: plain `python` is 3.10 on this laptop), makes `.venv`, installs, runs setup and autostart; `/dry` shows what it would do; `docs/USER_GUIDE.md` | Tests with stand-ins; a real Credential Manager save, read and delete with a test name; the installer's dry run |

| 15 | 11 | Workflows by name, with a checkpoint after every step; steps that need a yes can't be in one | Tests, including the brain's own step runner |
| 16 | 13 | The window: Laptop health (check, score, fixes after a confirm) and Settings (language, voice, AI services, shortcuts, updates); editing a remembered fact | Test client; headless pictures |
| 17 | 7, 8 | Sheet totals by month or column; Word files; jobs ranked by the resume, duplicates merged, applied ones marked | Tests with made-up sheets and jobs |
| 18 | 3, 15 | Daily caps that stop a provider; cost with prices; Jarvis's own processor and memory; from "Hey Jarvis" to listening | 0.16 s typical in the log; caps tested with Gemini and the backup |
| 19 | 14, 2, 17 | Ctrl+Alt+S stops everything; weather and news kept briefly; updates only as a fast-forward; licences, privacy policy draft, reports | Tests; licences from the installed packages (piper-tts is GPL) |

**Tests (end of the day):** 2,905 pass on Windows and 2,881 on the CI setup. Before that: 2,864 pass on Windows (`.venv`) and 2,840 on the CI setup after the last steps; earlier: 2,818 pass on Windows (`.venv`, 152 skipped: they need things this laptop doesn't have) and 2,794 on the CI setup (`.venv-ci`); the volume
didn't move during any run; `ruff` is clean.

**Not changed yet, and why**
- Response times in section 3 come from the log, so they move only once the new version has been used for a while:
  run the benchmark again after a few days.
- A sentence cut in two by a pause is in the voice part (Nithin's).
- Testing other screen sizes and display scaling needs a second laptop or a virtual machine.
- The 434 sentences kept apart for checking the command reader stay as they are: new ones from real use went into
  tests (`tests/test_more_local_rules.py`) instead, because labelling them by hand for the data set is still to do.
