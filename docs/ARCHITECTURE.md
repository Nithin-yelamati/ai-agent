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

## Contract 3: Brain ⇄ Tools (done)

A tool is a plain Python function wrapped in a `Tool` (`app/agents/base.py`). The LLM only sees the
name, description and parameters; the agent framework calls the function and hands back the dict.

**1. One module per area** in `app/tools/` (`apps.py`, `system.py`, `files.py`, `screen.py`, ...), each
with a `get_tools() -> list[Tool]`:

```python
# app/tools/apps.py
from app.agents.base import Tool, params

async def open_app(name: str, maximized: bool = False) -> dict:
    ...                                         # do the real work
    return {"opened": name}                     # small dict of facts

async def close_app(name: str) -> dict:
    ...
    return {"closed": name}

def get_tools() -> list[Tool]:
    return [
        Tool("open_app", "Open an application by name, e.g. 'VS Code', 'Chrome', 'Notepad'.",
             params(["name"], name={"type": "string", "description": "app name as the user said it"},
                    maximized={"type": "boolean"}),
             open_app),
        Tool("close_app", "Close a running application by name. Unsaved work may be lost.",
             params(["name"], name={"type": "string"}), close_app,
             confirm="Close {name}? Unsaved work may be lost."),
    ]
```

**2. The agent** is a `ToolLoopAgent` over those tools (see [AGENTS.md](AGENTS.md)), and is registered
in `CoordinatorBrain.from_settings` (`app/agents/coordinator.py`, marked spot):

```python
# app/agents/laptop.py
from app.agents.base import ToolLoopAgent
from app.tools import apps, files, system

class LaptopAgent(ToolLoopAgent):
    def __init__(self, llm, usage=None):
        super().__init__(name="laptop",
                         description="Controls the laptop: opens/closes apps, files, volume, screen, typing.",
                         instructions="You control the owner's Windows laptop. Reply in one short sentence.",
                         tools=apps.get_tools() + files.get_tools() + system.get_tools(), llm=llm, usage=usage)
```

**Rules** (✔ = checked automatically by `tests/test_tools_contract.py` on every PR):

| Rule | |
|---|---|
| Names are snake_case verbs: `open_app`, `set_volume`, `find_file`; unique | ✔ |
| Description says what it does and when to use it, with an example; the LLM picks tools only from this | ✔ (length) |
| `parameters` built with `params(...)`; every property has a JSON type; arrays have `items` | ✔ |
| Function arguments match `parameters` exactly; optional ones have defaults | ✔ |
| `confirm="..."` on anything that deletes, sends, buys, shuts down, or can lose work; placeholders must be parameters | ✔ (placeholders) |
| `timeout` ≤ 120 s (default 30) | ✔ |
| Importing the module works on the server / CI: import Windows-only packages (`pyautogui`, `pycaw`, ...) **inside** the function, and add them to `requirements-desktop.txt` | ✔ |
| Return a small dict of facts (`{"opened": "VS Code"}`), never big text; trim lists to ~10 items | review |
| Expected failure → `return {"error": "No app called Foo"}`; unexpected → just raise (the framework catches it, tells the LLM, logs it) | review |
| No LLM calls inside tools, no `input()` / GUI prompts; anything slow should be async or use `asyncio.to_thread` | review |
| A tool that needs to phone someone uses Contract 2, never Twilio directly | review |
| Tests for the plain functions (mock the OS calls); the agent itself is tested with a scripted fake LLM like `tests/test_agents.py` | review |

Check your tools any time with `pytest tests/test_tools_contract.py`, or in code:
`from app.agents.tool_contract import check_tools; print(check_tools(get_tools()))`.

## Brain API (for the app, done)

`app/brain/routes.py`, same `X-API-Key` header as `/calls`. Chat goes through the same Brain as the
laptop and phone (`BRAIN_IMPL`), so all three behave the same.

| Endpoint | Body → reply |
|---|---|
| `POST /brain/chat` | `{"text", "session_id"?, "language"?}` → `{"session_id", "reply", "ended"}` |
| `DELETE /brain/chat/{session_id}` | forget the conversation |
| `GET / POST /brain/contacts` | list / save `{"name", "phone", "relation"?, "aliases"?}` (updates by name) |
| `DELETE /brain/contacts/{id}` | |
| `GET / POST /brain/memories` | list (newest first) / save `{"text"}` |
| `DELETE /brain/memories/{id}` | |
| `GET / POST /brain/routines` | list / save `{"name", "time", "days", "steps"}` (updates by name) |
| `DELETE /brain/routines/{id}` | |
| `POST /brain/routines/{id}/run` | run it now → `{"result"}` |

- Send back the `session_id` you got: it keeps the conversation (last 40 turns, 30 min idle), so a
  "yes" to "Should I call Amma?" works. `ended: true` means start a new session.
- Phone numbers are normalised to `+country code`; anything else is a 422.
- Contacts, memories and routines need `BRAIN_IMPL=app.agents.coordinator:CoordinatorBrain` (else 501).
- Routines run in whichever process has the brain (server, or the laptop app after its first request),
  checked every 30 s in local time. A routine missed by more than 10 minutes is skipped, not run late.

## Firestore collections

| Collection | Owner | Notes |
|---|---|---|
| `calls/{call_id}` + `turns/` | Voice | call record, transcript, result |
| `call_finalize_locks/{call_id}` | Voice | makes call finalisation run once |
| `users/{uid}/contacts/{id}` | Brain | owner's contacts: name, phone (+country code), relation, aliases (`app/brain/memory.py`) |
| `users/{uid}/memories/{id}` | Brain | facts the owner asked it to remember (keyword recall; vector search later) |
| `users/{uid}/routines/{id}` | Brain | routines: name, time, days, steps, last run + result (`app/brain/routines.py`) |
| `routine_runs/{uid}_{id}_{date}` | Brain | created once per run, so a routine runs once even if server + laptop both run |
| `reminders/{id}` | Tools | scheduled tasks, e.g. daily reminder calls |
| `settings/owner_status` | Voice | busy / available switch (`PUT /owner/status`) |

## Voice modes

| | live | realtime | simple |
|---|---|---|---|
| How | Twilio Media Stream ⇄ Gemini Live (speech in, speech out, one model) | Twilio Media Stream → Deepgram STT → Brain → ElevenLabs TTS | Twilio `<Gather>` + `<Say>` per turn |
| Used for | calls Jarvis makes **for** you, with `CALL_ENGINE=live` | all calls when keys are set | everything else |
| Needs | Twilio + `GEMINI_API_KEY` | Twilio + Deepgram + ElevenLabs keys | Twilio only |
| Latency | lowest: no separate STT/TTS hops (to measure on real calls) | low, streaming | ~3–4 s per turn on real Telugu calls (Dec 2026) |
| Interrupting | yes (Gemini's own voice detection) | yes (barge-in) | no |
| Languages | en-IN, hi-IN, te-IN | en-IN, hi-IN, te-IN | en-IN, hi-IN, te-IN |

**Live mode** (`app/voice/live.py`): μ-law 8 kHz from Twilio is turned into 16 kHz PCM for Gemini Live, and its
24 kHz answer back into μ-law (`app/voice/phone_audio.py`, plain Python). Both sides' transcriptions are saved
as turns, so the summary, retry and report to the owner work as before. The model hangs up with an `end_call`
tool after its goodbye, and a call is capped at 5 minutes. If Gemini Live can't start, the call record switches to
simple and the TwiML's `<Redirect>` carries the call on, so the person never gets dead air. The owner's own
calls (PIN, tools) never use live mode.

**Delay meter** (`app/voice/latency.py`): every assistant turn on a live or realtime call records how long the caller
waited (`Turn.delay`, from the end of their words to Jarvis's first sound). The Telegram call report ends with a line
such as `⏱ Replies took about 1.2 s (slowest 2.0 s, live)`, and `python -m app.voice.latency` lists the last 20 calls
(Firestore) with one line per mode, so live and realtime can be compared on real calls.

Calls fall back to simple mode automatically when realtime keys are missing or the
language has no streaming STT configured (`stt_code=None` in `app/voice/languages.py`).
They also fall back when ElevenLabs refuses (no credits / 401), so the caller never hears silence
(`OutboundService._mode`). Telugu calls use Twilio's `Google.te-IN-Chirp3-HD-Charon` voice.
When a reply takes more than `CALL_FILLER_AFTER` seconds (default 1), the caller hears a short
"సరే..." at once and Twilio fetches the answer from `/voice/simple/reply` when it's ready, so there's
no dead air while Gemini thinks.

## Voice track roadmap (Nithin)

- [x] Inbound + outbound calls, realtime and simple modes, barge-in
- [x] Outbound "ask and report back" by SMS or call
- [x] Firestore call logs + transcripts, Twilio signature checks
- [x] Laptop voice loop (`app/desktop/`): wake word, push-to-talk, follow-ups, interrupting, text mode
- [x] Answer calls when busy: forward to owner, else take a message + SMS (`app/voice/messages.py`)
- [ ] Test the laptop loop with a real mic; tune `WAKE_THRESHOLD` / follow-up time ("Hey Jarvis" without
      shouting and the 0.16 s wake-up are in since #85/#86; a session with a headset is still to do)
- [x] Tested on real calls (Telugu, to others and to the owner): conversation, messages, report to Telegram
- [x] Cut call latency: Gemini Live for task calls (`CALL_ENGINE=live`); measure on a real Telugu call next
- [x] Realtime Telugu: Deepgram Nova-3 `te` (calls + laptop), ElevenLabs `eleven_v3` for the Telugu voice
      (`ELEVENLABS_TELUGU_MODEL`); Hindi moved to Nova-3 too (key terms for names)
- [x] Laptop app starts the routines check at startup (stops it on exit)
- [x] Jarvis mode: starts with Windows (`install_jarvis.bat`), runs in the background with a tray icon
      (mute / log / quit), one copy at a time, retries until mic + internet are ready
- [ ] Call recording consent message + optional recording
- [x] Telegram bot inside Jarvis (`app/tools/telegram_voice.py`): text + voice notes, answers by text + voice
- [x] Call server + free Cloudflare quick tunnel started by the laptop app (`app/desktop/call_server.py`)
- [x] Reminder calls to the owner (`notify.ps1`) and scheduled calls to others (one-off routines)
- [x] Busy / no answer: the call is tried once more after `CALL_RETRY_MINUTES` (5), and the owner is told
- [ ] Deploy (Cloud Run fits with Firebase), move `StreamTokens` to Firestore if >1 instance
      (so Telegram and calls keep working with the laptop off); a single always-on VM is the
      server-mode PR (`python -m app.server`)
