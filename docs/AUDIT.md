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
