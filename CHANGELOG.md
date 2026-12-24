# Changelog

## 24 December 2026: the master prompt (PR #86 and the next PR)

**Measured**
- `python -m app.desktop.benchmark`, a read-only benchmark from Jarvis's own log; the window's Performance screen.
- `docs/AUDIT.md` (audit, baseline, plan, results), `docs/BENCHMARK_REPORT.md`, `docs/TEST_REPORT.md`.

**Faster and better understood**
- More plain commands without the AI: the volume "in the video", English said in Telugu letters, Telugu "play from
  the beginning", "remove what you typed".
- "Don't open Notepad" (and "చేయకు", "मत करो") is never done; "don't shut down" cancels a shutdown.
- 150 new test sentences in five ways of speaking (`brain/dataset/held_out_2.jsonl`).
- Weather kept for 15 minutes and news for 10.
- Results of the new tools said at once, without a second AI call.

**Safer**
- A risk level 1–4 for every tool, with a test that every risky tool asks first (deleting a contact now asks).
- Stop everything: the tray, the window, Ctrl+Alt+S.
- The same message isn't sent twice by mistake.
- AI: use per day, a warning before Gemini's limit, caps you set (`AI_DAILY_CAPS`), cost with `AI_PRICES`; Grok only
  with `BACKUP_PAID=on`, laptop models only with `LOCAL_LLM_MODELS`.
- Keys in Windows Credential Manager (setup).

**New things to say**
- "Start my development environment": workflows by name, continued from a failed step.
- "Collect today's invoices into an Excel report", "total sales by month in sales.xlsx", "save it as a Word file".
- "Does my resume match this job?", "which of these jobs suit me best".
- "Check my laptop" ends with a health score and checks the apps that start with Windows.
- "Delete the message I sent to …" on WhatsApp.
- "How much AI did you use today?", "stop remembering things", "export your memory", "check for updates".

**Jarvis's own window** (tray > Open Jarvis): home, chat, activity, laptop health, memory and permissions,
performance, settings; dark and light.

**Install**
- `install_jarvis.bat` finds Python, makes `.venv`, installs, runs setup, sets up autostart; `/dry` shows the steps.
- `docs/USER_GUIDE.md`; licences and a privacy policy draft in `docs/`.

Earlier: see the pull requests on GitHub (#80–#85).
