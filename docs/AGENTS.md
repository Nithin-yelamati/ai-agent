# Multi-agent design

Three agents, one shared framework (`app/agents/base.py`), one Gemini API key in production.

```
          You (laptop mic / phone call / app)
                         │
                ┌────────▼────────┐
                │   Coordinator   │  talks to you, remembers you, splits work,
                │   (Hemanth)     │  answers simple things itself
                └───┬─────────┬───┘
     ask_laptop_agent│         │ask_communication_agent        (both can run at the same time)
        ┌────────────▼──┐   ┌──▼─────────────────────┐
        │ Laptop agent  │   │ Communication agent    │
        │ (Jai Surya)   │   │ (Nithin)               │
        │ apps, files,  │   │ calls, SMS, busy mode, │
        │ screen, typing│   │ messages, reminders    │
        └───────────────┘   └────────────────────────┘
```

| Agent | Owner | File | Status |
|---|---|---|---|
| Coordinator | Hemanth | `app/agents/coordinator.py` | **done**: answers simple things itself, delegates, remembers confirmations per call; `CoordinatorBrain` plugs into voice + laptop |
| Laptop | Jai Surya | `app/agents/laptop.py` | **done**: apps, volume, brightness, Wi-Fi/Bluetooth, power, files, read screen (OCR), screenshot, typing, browser/YouTube ([TOOLS.md](TOOLS.md)) |
| Daily | Jai Surya | `app/agents/daily.py` | **done**: reminders + alarms, notes + to-dos, weather, news, morning briefing, Google Calendar, Gmail, WhatsApp ([TOOLS.md](TOOLS.md)) |
| Communication | Nithin | `app/agents/communication.py` | **done**: place_call, send_sms, set_busy, get_busy_status, list_messages, get_call_result |
| Gemini adapter | Hemanth | `app/agents/gemini.py` | **done** |

## Example

> "Open VS Code and ask Hemanth if he's free at 6."

1. Coordinator calls `ask_laptop_agent("open VS Code")` **and** `ask_communication_agent("call +91… and ask if he's free at 6")` in one step; they run in parallel.
2. Laptop agent runs `open_app("VS Code")` → `"Opened VS Code."`
3. Communication agent wants `place_call`, which needs a yes → returns a confirmation question.
4. Coordinator says: *"VS Code is open. Should I call Hemanth and ask if he's free at 6?"*
5. You: *"yes"* → Coordinator calls `confirm_action(id, approved=true)` → the call is placed.

## How an agent is built

Every agent is a `ToolLoopAgent`: instructions + tools + an LLM. The framework handles the loop:
call the LLM → run the tools it asks for (in parallel) → send results back → repeat until it answers.

```python
from app.agents.base import Tool, ToolLoopAgent, params

async def open_app(name: str) -> dict:
    ...                                   # do the real work
    return {"opened": name}               # always return a small dict

laptop = ToolLoopAgent(
    name="laptop",
    description="Controls the laptop: opens/closes apps, files, volume, screen.",  # coordinator reads this
    instructions="You control Nithin's Windows laptop. Reply in one short sentence.",
    tools=[
        Tool("open_app", "Open an application by name, e.g. 'VS Code', 'Chrome'.",
             params(["name"], name={"type": "string"}), open_app),
        Tool("delete_file", "Delete a file.", params(["path"], path={"type": "string"}), delete_file,
             confirm="Delete {path}?"),       # risky → asks the user first
    ],
    llm=gemini, usage=usage,
)
```

`app/agents/communication.py` is a complete working example.

## Rules every agent follows

1. **Short spoken replies.** `summary` is read aloud: one or two sentences, no lists or markdown.
2. **Ask before anything risky.** Set `confirm="..."` on tools that contact people, spend money,
   delete or send things. The framework pauses, returns `needs_confirmation`, and only runs the
   tool after `confirm(id, approved=True)`. Confirmations expire after 5 minutes and can't be replayed.
3. **Tools return small dicts** (`{"opened": "VS Code"}`), never huge text. Errors are fine:
   the framework catches exceptions and timeouts and tells the LLM, so it can recover or explain.
4. **Descriptions matter most.** The LLM picks tools and agents only from their descriptions. Be specific.
5. **Only your own tools.** The laptop agent can't call; the communication agent can't touch files.
6. **Callers from outside never reach the agents.** Phone callers who aren't the owner only get
   the message taker (`app/voice/messages.py`).

## The shared interfaces (`app/agents/base.py`)

| Piece | What it is |
|---|---|
| `LLM` | `generate(system, messages, tools) -> LLMResponse(text, tool_calls, tokens)`. Implemented once for Gemini. |
| `Tool` | name, description, JSON-schema `parameters`, `handler`, optional `confirm`, `timeout` |
| `Task` | `instruction` (+ optional `context`) given to an agent |
| `AgentResult` | `ok`, `summary`, `data`, `needs_confirmation`, `error` |
| `ToolLoopAgent` | the loop: parallel tools, argument checks, timeouts, max 6 steps, confirmations |
| `AgentRegistry` | gives the coordinator `ask_<agent>_agent` tools + `confirm_action` |
| `UsageTracker` | LLM calls and tokens **per agent** (one key → the bill can't tell them apart) |

## Plugging into the rest of the app

The voice layer and the laptop assistant only know the `Brain` contract (`app/contracts.py`).
The Coordinator implements it, so **nothing in voice or desktop changes**:

```python
class CoordinatorBrain:                       # Hemanth: app/agents/coordinator.py
    async def respond(self, ctx, history, user_text):
        result = await self.coordinator.run(Task(user_text, {"language": ctx.language, ...}))
        yield result.summary
```

Then set `BRAIN_IMPL=app.agents.coordinator:CoordinatorBrain` in `.env`.

In **server mode** (`JARVIS_ROLE=server`, [SERVER_MODE.md](SERVER_MODE.md)) `default_agents()` leaves out the
Laptop agent: the always-on copy has no laptop to control.

On outbound task calls ("call Amma and ask...") `CoordinatorBrain` talks to someone who is **not** the owner,
so it uses a separate tool-less prompt: it asks the task, ends the call once it has the answer, and
summarises the result into `CallResult.data`. Only the owner ever reaches the Coordinator:

- **Laptop** (`direction == "local"`) → full Coordinator: every agent and all memory tools.
- **Phone** (owner's number + correct `OWNER_PIN`, see `PinGate` in app/voice/messages.py) →
  `phone_coordinator`: only the agents in `PHONE_AGENTS` (Communication) plus `find_contact`, and
  no `remembered_facts` in the context. New agents are laptop-only unless added to `PHONE_AGENTS`;
  only add one there if its tools are safe for someone who might have stolen the owner's phone.

## Models, key and cost

- **One key in production**, stored only in the server's `.env` / secret manager.
- **Each developer uses their own free key** from aistudio.google.com while coding. Never share keys in chat.
- **Cheapest model for specialists** (Gemini Flash-Lite). Use a stronger model for the Coordinator only if it
  makes routing mistakes.
- **Free-tier limits are per key and shared by all three agents**, and one request can use 2–4 LLM calls.
  If you hit 429 errors, move the production key to the paid tier.
- `UsageTracker.summary()` shows calls and tokens per agent.

## Speed budget (voice)

Each LLM hop adds roughly 0.5–1.5 s, so:
- The Coordinator **answers simple questions itself** (time, maths, chit-chat); no delegation.
- It asks for **independent sub-tasks in one step**, so they run in parallel.
- Specialists keep `max_steps` low and replies short.
- Target: simple questions in about 1 s; one delegation in about 2–3 s.

## Build order

1. **Hemanth:** `app/agents/gemini.py` (the `LLM` adapter, tested with a real key), then the Coordinator +
   `CoordinatorBrain`. Until the laptop agent exists, register only the communication agent.
2. **Jai Surya:** laptop tools (`open_app`, `close_app`, `set_volume`, `find_file`, `open_file`, `type_text`,
   `take_screenshot`...) as plain functions with tests, then wrap them in the Laptop agent.
3. **Nithin:** Communication agent is done; next add `reminders` (call or SMS someone at a time),
   and contacts lookup so "call Amma" finds the number.
4. Together: try real requests end to end, then tune descriptions and instructions.

Tests use a scripted fake LLM (`tests/test_agents.py`), so the logic is tested without a key.
