# AI Personal Assistant

An advanced personal assistant you can chat with **and** that can make and take phone calls
(English, Hindi, Telugu), built by Nithin, Hemanth and Jai Surya.

```
 Phone call / App chat
        │
  ┌─────▼──────┐     ┌──────────────┐     ┌─────────────────┐
  │ Voice/Call │◄───►│ Agent Brain  │◄───►│ Tools &         │
  │ (Nithin)   │     │ (Hemanth)    │     │ Integrations    │
  └────────────┘     └──────────────┘     │ (Jai Surya)     │
        │                   │             └─────────────────┘
        └──────── Firebase (Firestore + Auth) ──────┘
```

See [docs/ARCHITECTURE.md](docs/ARCHITECTURE.md) for who owns what and the shared contracts.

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
