# Architecture & team split

## Tracks

| Track | Owner | Folder | Also owns |
|---|---|---|---|
| Voice & Calls | Nithin | `app/voice/` | repo setup, CI, `.env`, deployment |
| Agent Brain & Memory | Hemanth | `app/brain/` | backend API, Firestore schema, Firebase Auth |
| Tools & Integrations | Jai Surya | `app/tools/` | scheduler, frontend app |

> The brain is a team of 3 agents (Coordinator, Laptop, Communication): see [AGENTS.md](AGENTS.md).

## Contract 1: Voice ⇄ Brain (`app/contracts.py`, done)

The voice layer calls the brain; the brain never touches Twilio.

```python
class Brain(Protocol):
    def opening(self, ctx: CallContext) -> AsyncIterator[str | HANGUP]
    def respond(self, ctx, history: list[Turn], user_text: str) -> AsyncIterator[str | HANGUP]
    async def summarize(self, ctx, history: list[Turn]) -> CallResult
```

- **Stream** text chunks (e.g. straight from the LLM stream). The voice layer cuts
  them into sentences and starts speaking the first one immediately.
- Yield `HANGUP` to end the call after the reply is spoken.
- `ctx.task` is set on outbound calls ("ask if she took her tablets"); the brain should
  phrase the question naturally in `ctx.language` and yield `HANGUP` once it has the answer.
- `summarize` runs once after every call; put structured answers in `CallResult.data`.
- Plug in your class with `BRAIN_IMPL=app.brain.agent:AgentBrain` (optional
  `from_settings(settings)` classmethod). `app/brain/stub.py` works until then.

## Contract 2: Tools → Voice (done)

Any tool that needs to phone someone:

```python
from app.voice.calls import OutboundRequest
from app.voice.container import get_container

rec = await get_container().outbound.place_call(
    OutboundRequest(to="+91...", task="Did you take your evening tablets?", language="te-IN")
)
```

or over HTTP: `POST /calls` with `X-API-Key`.

Busy mode for the app / laptop: `GET|PUT /owner/status`, messages taken: `GET /messages`.

## Contract 3: Brain ⇄ Tools (Hemanth to define, week 1)

Suggested shape: each tool has `name`, `description`, a JSON-schema `parameters`, and
`async def run(**kwargs) -> dict`, so the brain can pass them straight to the LLM's tool calling.

## Firestore collections

| Collection | Owner | Notes |
|---|---|---|
| `calls/{call_id}` + `turns/` | Voice | call record, transcript, result |
| `call_finalize_locks/{call_id}` | Voice | makes call finalisation run once |
| `users/{uid}` | Brain | profile, preferences, language |
| `memories/{id}` | Brain | long-term facts + `embedding` (Firestore vector search) |
| `reminders/{id}` | Tools | scheduled tasks, e.g. daily reminder calls |
| `settings/owner_status` | Voice | busy / available switch (`PUT /owner/status`) |

## Voice modes

| | realtime | simple |
|---|---|---|
| How | Twilio Media Stream → Deepgram STT → Brain → ElevenLabs TTS | Twilio `<Gather>` + `<Say>` per turn |
| Needs | Twilio + Deepgram + ElevenLabs keys | Twilio only |
| Latency | low, streaming | ~1–2 s per turn |
| Interrupting | yes (barge-in) | no |
| Languages | en-IN, hi-IN | en-IN, hi-IN, te-IN |

Calls fall back to simple mode automatically when realtime keys are missing or the
language has no streaming STT configured (`stt_code=None` in `app/voice/languages.py`).

## Voice track roadmap (Nithin)

- [x] Inbound + outbound calls, realtime and simple modes, barge-in
- [x] Outbound "ask and report back" by SMS or call
- [x] Firestore call logs + transcripts, Twilio signature checks
- [x] Laptop voice loop (`app/desktop/`): wake word, push-to-talk, follow-ups, interrupting, text mode
- [x] Answer calls when busy: forward to owner, else take a message + SMS (`app/voice/messages.py`)
- [ ] Test the laptop loop with a real mic; tune `WAKE_THRESHOLD` / follow-up time
- [ ] Test on real calls; tune `endpointing` / latency
- [ ] Realtime Telugu: pick a streaming STT/TTS that handles Telugu well and add a provider
- [ ] Call recording consent message + optional recording
- [ ] Deploy (Cloud Run fits with Firebase), move `StreamTokens` to Firestore if >1 instance
