# AI Personal Assistant

A voice-controlled personal assistant for your laptop. You speak to it, it talks back, and it
does what you say: opening and controlling applications, handling your tasks, and making and
taking phone calls for you. Works in English, Hindi and Telugu.
Built by Nithin, Hemanth and Jai Surya.

```
  You speak (laptop mic)          Phone call
          │                           │
  ┌───────▼───────────────────────────▼──────┐
  │ Voice layer: listen + speak     (Nithin) │
  └───────┬──────────────────────────────────┘
          │
  ┌───────▼──────┐     ┌──────────────────────────────┐
  │ Agent Brain  │◄───►│ Tools: laptop & app control, │
  │ (Jai Surya)  │     │ calendar, messages, ...      │
  └───────┬──────┘     │ (Jai Surya)                  │
          │            └──────────────┬───────────────┘
          └──── Firebase (Firestore + Auth) ──┘
```

See [docs/ARCHITECTURE.md](docs/ARCHITECTURE.md) for who owns what and the shared contracts,
[docs/AGENTS.md](docs/AGENTS.md) for the multi-agent brain (Coordinator + Laptop + Daily + Communication agents),
and [docs/TOOLS.md](docs/TOOLS.md) for the laptop/daily tools, Google setup, the widget and offline mode.

## Screenshots

**Jarvis's own window**

![Chat in the Jarvis window: the time, and adding to-dos](docs/images/jarvis-chat.png)

This chat ran in text mode with no AI key, so it shows the basic commands that work offline.

**Every tool has a risk level, and risky ones ask first**

![Communication tools with their risk level and whether they ask first](docs/images/jarvis-permissions.png)

**From our agent skills**

| A Telegram message when a long job ends | Planning a Telugu reminder call (practice run, no call made) |
|---|---|
| ![Telegram message: tests finished](skills/screenshots/notify-when-done-telegram.png) | ![Plan of a Telugu reminder call](skills/screenshots/telugu-reminder-call-plan.png) |

## Features (roadmap)

**Laptop control** (Tools – Jai Surya)
- [x] Open, close and switch apps ("open VS Code", "close Chrome")
- [x] System controls: volume, brightness, Wi-Fi, Bluetooth, lock, sleep, shutdown
- [x] Files: find, open, move ("find my resume PDF")
- [x] Screen reading: "what's on my screen?", "read this error and fix it" (offline OCR)
- [x] Typing / dictation into any app (any language)
- [x] Safe shortcuts in any app: copy, paste, cut, undo, redo, select all, save, find
- [x] "Call me when it's done": a download, a program (render, install) or a command you ask it to run;
      you get a Telugu call + Telegram message with the result
- [x] Browser tasks: search, open sites, play on YouTube
- [x] Fill in web forms (in the assistant's own browser window; asks before submitting), including custom
      dropdowns and "Upload resume" buttons
- [x] Laptop health, disk space, battery (even while locked), "undo that" for file moves, activity log
- [x] Job applications: remembers each one and warns before applying twice

**Daily assistant** (Tools – Jai Surya)
- [x] Reminders and alarms by voice (work even when the assistant is off)
- [x] Calendar: "what's my day look like?", "schedule a meeting at 4" (Google Calendar, one-time login)
- [x] Gmail: read out and reply by voice
- [x] WhatsApp: send messages (reading them needs an API WhatsApp doesn't offer)
- [x] Morning briefing: weather, calendar, email, reminders, to-dos, news
- [x] Notes and to-dos (no duplicates, remove items, clear finished ones)
- [x] Cancel a reminder by its words ("cancel the Amma reminder"); finished ones clean themselves up
- [x] Weather for tomorrow ("will it rain tomorrow?")

**Voice & calls** (Voice – Nithin)
- [x] Make and take phone calls (realtime + simple modes, barge-in)
- [x] "Call X, ask Y, report back to me" in English, Hindi, Telugu
- [x] Laptop mic + speaker voice loop (follow-ups, interrupting, text mode)
- [x] Wake word for hands-free use ("hey jarvis", offline)
- [x] Talk key: Ctrl+Alt+J does what "hey jarvis" does, from any app
- [x] Hears you offline too (Vosk on the laptop: English, Telugu, Hindi) when the internet is down
- [x] Pauses the video / lowers the music while it listens, and ignores people talking nearby
- [x] Answer calls when busy: ring you first, else take a message and SMS it to you
- [x] Calls are in Telugu by default (`CALL_LANGUAGE`), with a real back-and-forth: answers "who is this?",
      takes messages for you, asks "anything else?" before hanging up, and sends you the result on Telegram
- [x] "Call me at 6 to ..." rings your own phone and reads the reminder out
- [x] Scheduled calls to others: "call Hemanth at 6 pm and ask if he's free" (one-off routine)
- [x] Keeps talking when ElevenLabs credits run out: free Microsoft voices on the laptop, Twilio's voice on calls
- [ ] Book things by phone ("book a table for 4 at 8")
- [ ] Live call translation (Telugu ⇄ English)
- [ ] Voice recognition so only the owner can control it

**Use it from your phone** (Voice – Nithin)
- [x] Telegram bot inside Jarvis: text it or send a voice note, it does the job and answers by text + voice
- [x] Works for anything the laptop assistant does, including "call Hemanth and tell him I'm busy"
- [x] Works with the laptop off: server mode, `python -m app.server` ([docs/SERVER_MODE.md](docs/SERVER_MODE.md)); real-VM test still to do

**Brain & memory** (Brain – Jai Surya; Hemanth's until 19 Dec)
- [x] Remembers preferences and people ("call Amma" knows the number)
- [x] Multi-step tasks ("save Ravi's number and text him I'm late"; steps in order, one confirmation)
- [x] Mixed Telugu/Hindi + English ("Ammaki phone chey", "Mummy ko call karo"; misheard names like "Hemant")
- [x] Routines ("every night at 10, close everything and set an alarm"; asks once when you save it)
- [x] Confirms before risky actions (deleting files, sending messages, calling)

**App** (Jai Surya)
- [x] Floating desktop widget showing what it heard and what it's doing (`--widget`)
- [x] Offline fallback for basic commands (when the AI service is unreachable), incl. pause / next song
      and copy / paste / undo / save
- [x] Tabs, windows, folders and "do this and that" by voice with no AI, each checked before saying it's done
- [x] Never says something was done when no tool ran; half-heard words never become a message or a memory
- [x] Offline commands said any way you like, in English, Telugu and Hindi, with no model (see below)

## Next: GAIA-inspired upgrades (5-day plan)

Ideas taken from the open-source assistant [GAIA](https://github.com/theexperiencecompany/gaia)
(see its `ARCHITECTURE.md`). GAIA is under the PolyForm Noncommercial 1.0.0 license, so this
project stays **personal / non-commercial**. Rule: re-write ideas in our own code. If we ever copy
a GAIA file, it goes in `third_party/gaia/` with their `LICENSE` and a "modified by us" note at the top.

We keep everything Jarvis already does (wake word, laptop control, calls, Telugu + English,
calls you "sir", interrupting, Firebase). These are the additions:

**Brain upgrades** (Brain – Jai Surya; Hemanth's until 19 Dec)
- [x] 1. Keeps talking while it works: a *talker* agent answers at once ("Yes sir") and hands the
      job to a *doer* agent that runs in the background (`asyncio` task, no Redis)
- [x] 2. Add work mid-task: "also open Spotify" goes into an inbox (`asyncio.Queue`) that the doer
      reads before its next step
- [x] 3. "Jarvis, stop" cancels the running task, not just the speech
- [x] 4. Faster, more accurate tool use: the model gets only `find_tool` + `run_tool` and looks up
      the one tool it needs (instead of every tool at once)
- [x] 5. Learns about you by itself: a step at the end of each conversation saves new
      preferences to Firestore memory

**Tools upgrades** (Tools – Jai Surya)
- [x] 6. Safety check before risky actions ("Shall I proceed, sir?") – already done
- [x] 7. Website automation: multi-step click-through on sites (web agent, `app/agents/web.py`; form filling already done)

**Voice upgrades** (Voice – Nithin)
- [x] 8. Reminders to your phone for free through a Telegram bot (Twilio calls stay for later /
      trial account)
- [ ] 9. Custom wake word trained on our own voices and accents (Telugu + Indian English).
      Kit ready ([docs/WAKE_WORD.md](docs/WAKE_WORD.md)): record, `check`, `pack`/`import` between laptops, `evaluate`,
      train the verifier, optional Colab model via `export`. Still to do: Nithin, Hemanth and Jai Surya record

### 5-day schedule

| Day | Nithin (voice) | Hemanth (brain) | Jai Surya (tools) |
|-----|----------------|-----------------|-------------------|
| 1 | Telegram bot reminders (#8) | Talker / doer split (#1) | Tool registry: `find_tool` + `run_tool` (#4) |
| 2 | Record voice clips, start wake-word training on Colab (#9) | Inbox for mid-task work (#2) | Website click-through automation (#7) |
| 3 | Twilio trial calls for reminders | "Jarvis, stop" cancels tasks (#3) | Website automation tests |
| 4 | Swap in the custom wake word (#9) | Auto-learning memory (#5) | Check every risky tool asks first (#6) |
| 5 | **Everyone:** join all parts, test on the laptop, fix bugs | | |

Each item: its own branch + PR, with a GitHub Issue (labels `voice`, `brain`, `tools`).

## Quick start

```bash
git clone https://github.com/Nithin-yelamati/ai-agent.git
cd ai-agent
python -m venv .venv && source .venv/bin/activate   # Windows: .venv\Scripts\activate
pip install -r requirements-dev.txt
cp .env.example .env        # fill in your keys
pytest -q                   # should be all green
uvicorn app.main:app --reload
```

## Jarvis: starts by itself when you turn on the laptop

One-time setup on Windows (your keys must already be in `.env`):

1. Double-click **`install_jarvis.bat`** in the project folder.
2. That's it. A round icon appears near the clock; say **"hey Jarvis"**.

From then on Jarvis starts on its own every time you log in: no terminals, no commands.

- **Icon colours:** green = waiting for "hey Jarvis", blue = listening, orange = answering,
  grey = muted, red = a problem.
- **Right-click the icon:** *Mute* (stops listening, e.g. in a meeting), *Open log* (what went
  wrong), *Quit Jarvis*.
- Right after login the mic or the internet may not be ready yet: Jarvis waits and retries by itself.
- To stop it starting with Windows: double-click **`uninstall_jarvis.bat`**.
- Same thing by hand: `python -m app.desktop.autostart install | uninstall | status`, or run it once
  in the background with `pythonw -m app.desktop --background`. Log file: `%LOCALAPPDATA%\ai-agent\jarvis.log`.

## Talk to it on your laptop

```bash
pip install -r requirements-desktop.txt     # mic, speakers, wake word (once)
python -m app.desktop --mode text --silent  # 1. no keys needed: type, it prints replies
python -m app.desktop --mode text           # 2. type, it speaks (ElevenLabs keys)
python -m app.desktop --mode push           # 3. press Enter, speak (+ Deepgram key)
python -m app.desktop                       # 4. hands-free: say "hey jarvis", then speak
```

- After it answers it keeps listening for 8 s, so you can ask a follow-up without the wake word.
- It ignores the mic while it speaks, so it never answers itself through the speakers.
  Say "hey jarvis" to cut it off. With headphones, set `LOCAL_BARGE_IN=true` to interrupt by talking.
- Wrong mic or speaker? `python -m app.desktop --list-devices`, then `--input-device 3 --output-device 5`.
- Wakes up by itself / doesn't hear you? Raise / lower `WAKE_THRESHOLD` in `.env`.
- The wake word runs offline (free). Speech-to-text is only connected while it listens, to keep cost low.
- Telugu: `python -m app.desktop --language te-IN` (or `LOCAL_LANGUAGE=te-IN`). Deepgram Nova-3 hears
  Telugu; the voice uses `ELEVENLABS_TELUGU_MODEL` (`eleven_v3`), because the fast Flash model doesn't
  speak Telugu. Expect Telugu replies to start a little slower than English or Hindi.
- **Offline commands**: with no internet, or when Gemini's free limit is used up, simple commands (volume, brightness,
  apps, websites, alarms, reminders, notes, to-dos, screenshots...) still work in English, Telugu, Hindi and mixed.
  It's on by default, needs no download and no extra memory; `OFFLINE_BRAIN=off` in `.env` switches it off. Sending,
  deleting, closing and shutting down are never done offline. Ordinary talk gets a short answer from a small model on
  the laptop (0.8 GB, downloaded once; `OFFLINE_CHAT=off` switches it off). Details: [docs/TOOLS.md](docs/TOOLS.md).
- Saved routines ("every night at 10 ...") run while the laptop app is open, as well as on the server.

## Use Jarvis from your phone (Telegram)

1. In Telegram, open **@BotFather** → `/newbot` → copy the token into `TELEGRAM_BOT_TOKEN` in `.env`.
2. Open your new bot and press **Start**, then run `python -m app.tools.telegram` once (it saves your chat).
3. Start Jarvis. Now text the bot or send it a voice note, in English, Telugu or Hindi:
   - "remind me at 5 to call Amma", "what's on my calendar today?"
   - "call Hemanth and tell him I'm busy, ask if he has a message for me" (it asks "Should I call...?" first)
   - "call Hemanth at 6 pm and ask if he's free" (saved as a one-off routine; runs at 6)
   - "call me in 10 minutes to check the oven" (your phone rings)
4. Call results come back to the same chat.
5. Quick commands answer instantly, with no AI call: `/status` (is it running, where, what's on), `/reminders`,
   `/version`, `/help`.

Jarvis has to be running on the laptop for this, or on an always-on machine in server mode
([docs/SERVER_MODE.md](docs/SERVER_MODE.md)). Only your own chat is answered.

## Phone calls from the laptop (Twilio)

1. Get a Twilio account + phone number, put the SID / token / number and `OWNER_PHONE_NUMBER` in `.env`.
2. Install cloudflared once: `winget install --id Cloudflare.cloudflared`. Leave `PUBLIC_BASE_URL=auto`:
   when Jarvis starts it opens a free Cloudflare tunnel and points its calls at it. Nothing else to run.
3. Calls to India need the India geo permission (Twilio console → Voice → Geo permissions).
4. Without ElevenLabs credits, calls run in **simple mode** (Twilio's speech recognition + Google Telugu voice).
   Each reply takes about 3–4 s today; the log shows `replied in N.Ns` for Jarvis's part of it.

## Try a real phone call on a server

1. Get a Twilio account + phone number, put the SID / token / number in `.env`.
2. Expose your server: `ngrok http 8000`, put the https URL in `PUBLIC_BASE_URL`.
3. Twilio console → Phone Numbers → your number → Voice:
   - *A call comes in*: `POST {PUBLIC_BASE_URL}/voice/incoming`
   - *Call status changes*: `POST {PUBLIC_BASE_URL}/voice/status`
4. Call your Twilio number. Without Deepgram/ElevenLabs keys it runs in **simple mode**
   (Twilio's own speech recognition + voices). Add the keys for **realtime mode**
   (streaming, natural voice, you can interrupt it).

### Answer calls when you're busy

Give people the **Twilio number** as your assistant's number. When someone calls it:

- **You're available** → it rings your phone (`OWNER_PHONE_NUMBER`) for 20 s.
  No answer / you decline → the assistant takes a message.
- **You're busy** → the assistant answers straight away and takes a message.
- You get an SMS: *"Message from +91…: Hi, this is Ravi, call me back about…"*,
  and it's saved in Firestore (`GET /messages`).
- Other callers only ever get the message taker, never your assistant or its tools.

### Calling your assistant from your own phone

Caller ID can be faked, so your number alone is not trusted. Set `OWNER_PIN` in `.env`:

- Call from `OWNER_PHONE_NUMBER` → it asks for your PIN. Say it ("four three two one",
  in English, Hindi or Telugu) or type it on the keypad and press `#`.
- Right PIN → your assistant, but **phone tools only**: calls, SMS, busy mode, messages and
  contact lookup. Laptop and daily tools (apps, files, email, WhatsApp, reminders) and your
  saved notes are never available on a call; use the laptop for those.
- 3 wrong tries → it hangs up and texts you a warning that someone may be using your number.
- No `OWNER_PIN` set → calls from your number just leave a message, like anyone else.
- The PIN is never saved in call transcripts (stored as `[PIN]`).

Switch busy mode (same `X-API-Key` header):

```bash
curl -X PUT http://localhost:8000/owner/status -H "X-API-Key: $API_KEY" \
  -H "Content-Type: application/json" -d '{"busy": true, "minutes": 60, "note": "in class"}'
curl -X PUT http://localhost:8000/owner/status -H "X-API-Key: $API_KEY" \
  -H "Content-Type: application/json" -d '{"busy": false}'
curl http://localhost:8000/messages -H "X-API-Key: $API_KEY"
```

> If your phone is switched off, your network's voicemail may pick up the forwarded call
> before the assistant does. Set busy mode, or turn off `FORWARD_CALLS`, to avoid that.

### Make the assistant call someone and report back

```bash
curl -X POST http://localhost:8000/calls \
  -H "X-API-Key: $API_KEY" -H "Content-Type: application/json" \
  -d '{"to": "+91XXXXXXXXXX", "task": "Did you take your evening tablets?",
       "language": "te-IN", "report_via": "sms"}'
```

It calls the number, asks, waits for the answer, hangs up, and sends the result to
`OWNER_PHONE_NUMBER` by SMS (or `"report_via": "call"` to phone you and read it out).
Check a call: `GET /calls/{call_id}` (same API key header).

> On a Twilio trial account you can only call numbers you have verified in the console.

## Agent skills (for Claude Code, Codex, Cursor...)

Parts of Jarvis packaged as agent skills (SKILL.md standard), in `skills/`:

- **windows-laptop-health**: "why is my laptop slow?", one read-only report, most likely cause first.
- **organize-downloads**: "clean up my Downloads", by type, with a preview first and an undo; never deletes.
- **notify-when-done**: "run the tests and ping me when they're done". Telegram message with success
  or the error, optionally a phone call in English, Telugu or Hindi. Python standard library only.
- **telugu-reminder-call**: "call Amma at 9 tonight and remind her to take her tablets". A call that
  reads the reminder twice in Telugu, Hindi or English, now or at a set time, with a retry.
- **ai-phone-caller**: "call Amma and ask if she took her tablets". An AI phones the person in Telugu,
  Hindi or English, asks your questions (or chats naturally with `--ai`), listens and sends you the answers.
- **pariksha-pr-review**: "review my branch before I merge". The agent version of Pariksha: bug,
  security and quality passes plus a strict verifier, a risk level, and inline comments on the GitHub PR.

We're listing these on [Agensi](https://www.agensi.io/sell). Full plan and how-to: [skills/README.md](skills/README.md).

**Nithin**
- [x] notify-when-done: SKILL.md, script, tests, certificate fix (#75, #76)
- [ ] notify-when-done: real test with Telegram, and a Telugu `--call` with Twilio (Telegram part done by Jai on
      23 and 26 Dec; the call needs `TWILIO_ACCOUNT_SID` and `TWILIO_AUTH_TOKEN`, empty on 26 Dec)
- [ ] Create the Agensi account and list notify-when-done for free
- [x] notify-when-done v2: guided setup, test command, plain-English errors, Telugu/Hindi call wording
- [x] Skill 2, telugu-reminder-call: SKILL.md, script, tests
- [ ] Skill 2: real test call, then list free (26 Dec: the `--dry-run` plan works and is the listing screenshot;
      the call needs the Twilio keys)
- [x] Skill 5, ai-phone-caller: script (questions or `--ai` chat, signed Twilio webhooks, tunnel), SKILL.md, tests
- [ ] Skill 5: one real call to your own phone (and one with `--ai`), then list it
- [x] Skill 6, pariksha-pr-review: script (diff, risk signals, verify, report, posting), SKILL.md, tests
- [ ] Skill 6: try it on a real PR here, then list it

**Jai Surya**
- [x] Test notify-when-done inside a coding agent (Claude Code or Cursor) and make the demo GIF + screenshots
      (23 Dec: tested in Claude Code; 26 Dec: GIF and terminal screenshot from a real run, `skills/screenshots/`)
- [ ] windows-laptop-health: real run on a second laptop (26 Dec: done on the first, read-only, score and causes
      right), then hand the zip to Nithin
- [x] Skill 3, windows-laptop-health: report from `diagnostics.py` / `doctor.py`, SKILL.md, tests
- [x] Skill 4, organize-downloads: dry run + undo, using the safe moves in `files.py`, SKILL.md, tests

## Known limits (honest status)

Built and tested on real use: laptop text mode, Telegram text + voice notes, Telugu calls to others and to
yourself, reminder calls, scheduled calls. Built but **not yet tested enough**, or not built:

- **Laptop off:** Telegram, calls, reminders and routines keep working only if server mode runs on an
  always-on machine ([docs/SERVER_MODE.md](docs/SERVER_MODE.md), free Google Cloud e2-micro). Voice and
  laptop tasks still need the laptop. Not yet tried on a real VM.
- **Call delay** of about 3–4 s per reply in simple mode, and Twilio's Telugu recognition sometimes gets
  words wrong. `CALL_ENGINE=live` sends calls Jarvis makes for you through Gemini Live (speech in, speech
  out, one model; see docs/ARCHITECTURE.md "Voice modes"). Built and tested with a fake Gemini; still to be
  tried on a real Telugu call. Each call report now ends with how long replies took (`⏱ ...`), and
  `python -m app.voice.latency` compares modes, so the gain can be measured.
- **Wake word** uses the stock `hey_jarvis` model; a model trained on our own voices is still to do (#9).
- **Real mic + speaker** testing of the hands-free loop is still pending. Recent help: the mic opens in
  Windows' speech mode (WASAPI), a new headset is picked up, people talking nearby are ignored, and
  Ctrl+Alt+J works like "hey Jarvis".
- **Telugu voice notes** are sometimes misheard by Deepgram (short clips). When the text comes back in
  the wrong script, Jarvis now asks you to say it again instead of acting on it.
- **Not possible / not built:** reading personal WhatsApp messages (no API), call recording, live call
  translation, booking things by phone, voice recognition of the owner.
- **Now built** (were limits before): custom dropdowns and "Upload resume" buttons in web forms, and
  offline listening with Vosk in English, Telugu and Hindi (see docs/TOOLS.md for the models to install).

## Firebase

Already set up: project **agent** (`gen-lang-client-0022262906`), Firestore `(default)` in
`asia-south1` (Mumbai), production rules (no client access; the backend uses the Admin SDK).
Nithin is Owner; Hemanth and Jai Surya are Editors.
[Open console](https://console.firebase.google.com/project/gen-lang-client-0022262906/overview)

Connect from your laptop (no key files to share):

1. Install the [Google Cloud CLI](https://cloud.google.com/sdk/docs/install).
2. `gcloud auth application-default login` (sign in with the Gmail that was invited).
3. `gcloud auth application-default set-quota-project gen-lang-client-0022262906`
4. `.env` from `.env.example` already has `USE_FIRESTORE=true` and the project ID.

For a deployed server, use a service-account key in `FIREBASE_CREDENTIALS` instead
(**never commit it**, it's gitignored).

Shared helper for every track: `from app.db.firebase import get_firestore`.

## Workflow

- Never push to `main`. Branch: `voice/...`, `brain/...`, `tools/...`, `app/...`
- Open a PR, someone else reviews, CI (ruff + pytest) must be green.
- [Pariksha](https://github.com/Nithin-yelamati/pariksha) gives every PR a first AI review (bug, security and
  quality agents plus a verifier) as inline comments. Treat its comments as suggestions; a person still approves.
- Tasks live in GitHub Issues with labels `voice`, `brain`, `tools`, `app`.

## License

**All rights reserved.** © 2026-2027 Nithin Yelamati, Jai Surya Kunchala and Hemanth Reddy.
This code is public so you can read it, not so you can reuse it: copying, modifying, using it in your own
projects or selling any part of it (including the agent skills) needs our written permission. See
[LICENSE](LICENSE). Third-party parts keep their own licenses ([docs/THIRD_PARTY_LICENSES.md](docs/THIRD_PARTY_LICENSES.md)).

## Project layout

```
app/
  contracts.py      shared interfaces (Brain, CallContext, Turn, CallResult)  ← agree before changing
  config.py         settings from .env
  main.py           FastAPI app
  db/               Firebase init + call storage
  voice/            Nithin: Twilio calls, realtime + simple voice, outbound calls
  desktop/          Nithin: laptop assistant (mic, speakers, wake word)
  agents/           multi-agent brain: shared framework + one file per agent (docs/AGENTS.md)
  brain/            Jai Surya (Hemanth's until 19 Dec): LLM + memory, workflows
  tools/            Jai Surya: laptop tools + reminders, notes, briefing, Google, WhatsApp (docs/TOOLS.md)
frontend/           Jai Surya: app UI
tests/
```
