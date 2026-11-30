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
  │ (Hemanth)    │     │ calendar, messages, ...      │
  └───────┬──────┘     │ (Jai Surya)                  │
          │            └──────────────┬───────────────┘
          └──── Firebase (Firestore + Auth) ──┘
```

See [docs/ARCHITECTURE.md](docs/ARCHITECTURE.md) for who owns what and the shared contracts.

## Features (roadmap)

**Laptop control** (Tools – Jai Surya)
- [ ] Open, close and switch apps ("open VS Code", "close Chrome")
- [ ] System controls: volume, brightness, Wi-Fi, Bluetooth, lock, sleep, shutdown
- [ ] Files: find, open, move ("find my resume PDF")
- [ ] Screen reading: "what's on my screen?", "read this error and fix it"
- [ ] Typing / dictation into any app
- [ ] Browser tasks: search, play on YouTube, fill forms

**Daily assistant** (Tools – Jai Surya)
- [ ] Reminders and alarms by voice
- [ ] Calendar: "what's my day look like?", "schedule a meeting at 4"
- [ ] WhatsApp, SMS, Gmail: read out and reply by voice
- [ ] Morning briefing: weather, calendar, messages, news
- [ ] Notes and to-dos

**Voice & calls** (Voice – Nithin)
- [x] Make and take phone calls (realtime + simple modes, barge-in)
- [x] "Call X, ask Y, report back to me" in English, Hindi, Telugu
- [ ] Laptop mic + speaker voice loop
- [ ] Wake word for hands-free use
- [ ] Answer calls when busy, take a message, summarize it
- [ ] Book things by phone ("book a table for 4 at 8")
- [ ] Live call translation (Telugu ⇄ English)
- [ ] Voice recognition so only the owner can control it

**Brain & memory** (Brain – Hemanth)
- [ ] Remembers preferences and people ("call Amma" knows the number)
- [ ] Multi-step tasks ("find cheap flights and add the best one to my calendar")
- [ ] Mixed Telugu + English understanding
- [ ] Routines ("every night at 10, close everything and set an alarm")
- [ ] Confirms before risky actions (deleting files, sending messages, calling)

**App** (Jai Surya)
- [ ] Floating desktop widget showing what it heard and what it's doing
- [ ] Offline fallback for basic commands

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

## Try a real phone call

1. Get a Twilio account + phone number, put the SID / token / number in `.env`.
2. Expose your server: `ngrok http 8000`, put the https URL in `PUBLIC_BASE_URL`.
3. Twilio console → Phone Numbers → your number → Voice:
   - *A call comes in*: `POST {PUBLIC_BASE_URL}/voice/incoming`
   - *Call status changes*: `POST {PUBLIC_BASE_URL}/voice/status`
4. Call your Twilio number. Without Deepgram/ElevenLabs keys it runs in **simple mode**
   (Twilio's own speech recognition + voices). Add the keys for **realtime mode**
   (streaming, natural voice, you can interrupt it).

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

## Firebase setup (once, by one person)

1. [console.firebase.google.com](https://console.firebase.google.com) → create project → add all 3 of us as members.
2. Build → Firestore Database → create (region `asia-south1`, Mumbai).
3. Project settings → Service accounts → *Generate new private key* → save as
   `firebase-service-account.json` in the repo root (**gitignored, share privately, never commit**).
4. In `.env`: `USE_FIRESTORE=true`, `FIREBASE_PROJECT_ID=...`.

Shared helper for every track: `from app.db.firebase import get_firestore`.

## Workflow

- Never push to `main`. Branch: `voice/...`, `brain/...`, `tools/...`, `app/...`
- Open a PR, someone else reviews, CI (ruff + pytest) must be green.
- Tasks live in GitHub Issues with labels `voice`, `brain`, `tools`, `app`.

## Project layout

```
app/
  contracts.py      shared interfaces (Brain, CallContext, Turn, CallResult)  ← agree before changing
  config.py         settings from .env
  main.py           FastAPI app
  db/               Firebase init + call storage
  voice/            Nithin: Twilio calls, realtime + simple voice, outbound calls
  brain/            Hemanth: LLM + memory (stub.py is a placeholder)
  tools/            Jai Surya: calendar, Gmail, reminders, WhatsApp, ...
frontend/           Jai Surya: app UI
tests/
```
