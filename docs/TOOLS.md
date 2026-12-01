# Tools & the desktop app (Jai Surya)

Two specialist agents use the tools in `app/tools/` (one module per area, Contract 3 in
[ARCHITECTURE.md](ARCHITECTURE.md)):

| Agent | Tools |
|---|---|
| **Laptop** (`app/agents/laptop.py`) | `apps` open/close/switch/list · `system` volume, brightness, Wi-Fi, Bluetooth, lock, sleep, shutdown · `files` find/open/move · `screen` screenshot, read the screen (OCR) · `keyboard` type text · `browser` search, open site, play YouTube |
| **Daily** (`app/agents/daily.py`) | `reminders` reminders + alarms · `notes` notes + to-dos · `briefing` weather, news, morning briefing · `google` Calendar + Gmail · `whatsapp` send / open chat |

They're split so that each LLM picks from a short list of tools. Anything that deletes, sends, shuts down or can
lose work asks first (`confirm=`).

## Setup

```bash
pip install -r requirements-desktop.txt   # Pillow (screen), Google client libraries
```

`.env`:

| Setting | What it does |
|---|---|
| `HOME_CITY` | default city for weather and the morning briefing |
| `AGENT_DATA_DIR` | where reminders, notes and the Google login live (default `~/.ai-agent`) |
| `GOOGLE_CLIENT_SECRETS` | path to the Google OAuth client file (default `<data dir>/google_client_secret.json`) |

### Google Calendar + Gmail (once per laptop)

1. [Google Cloud console](https://console.cloud.google.com/) → our project → **APIs & Services**:
   enable **Google Calendar API** and **Gmail API**.
2. **OAuth consent screen**: External, add your Gmail as a *test user*.
3. **Credentials → Create credentials → OAuth client ID → Desktop app**. Download the JSON to
   `~/.ai-agent/google_client_secret.json` (or point `GOOGLE_CLIENT_SECRETS` at it).
4. `python -m app.tools.google` → sign in in the browser. The login is saved to
   `~/.ai-agent/google_token.json`. **Never commit or share either file.**

Scopes: read/write calendar events, read Gmail, send Gmail. Replies always ask first.

## How the tricky bits work

- **Reminders and alarms** are Windows scheduled tasks (Task Scheduler → `AIAgent` folder). At the set time
  they run `app/tools/notify.ps1`, which shows a notification. Reminders are also spoken; alarms ring until
  you dismiss them. They work after a restart and when the assistant isn't running. The text lives in
  `reminders.json`, and the task only gets an id, so nothing the user says ever becomes part of a command.
  If you move the repo folder, set the reminders again.
- **Wi-Fi / Bluetooth** use Windows' radio switches (the same as Quick Settings), so they don't need admin
  rights. Turning Wi-Fi *off* waits 8 s, so the assistant can still say that it did it.
- **Read the screen** takes a screenshot of the main screen, runs Windows' built-in OCR (offline, no key)
  and deletes the image straight away.
- **WhatsApp** has no API for personal accounts. `send_whatsapp` opens the chat with the message typed
  in and presses Enter **only if WhatsApp is the window in front**; otherwise it leaves the message unsent
  and says so. Reading WhatsApp messages isn't possible this way.
- **Weather and news** use free sources with no keys: Open-Meteo, and Google News RSS in en/hi/te.

## Desktop app extras

```bash
python -m app.desktop --widget            # floating always-on-top status window
python -m app.desktop --no-offline        # turn off the offline fallback
```

- **Widget** (`app/desktop/widget.py`): shows what it heard, each tool as it runs, and its reply. You can
  drag it anywhere, and × hides it.
- **Offline fallback** (`app/desktop/offline.py`, on by default): if Gemini can't be reached (no internet,
  outage, quota), basic commands still work without the AI. These are open/switch apps, volume, brightness,
  mute, lock, screenshot, Bluetooth, Wi-Fi on, the time and date, "remind me in/at ...", notes and to-dos.
  Risky commands never run offline. Speech-to-text is a cloud service (Deepgram), so with no internet at
  all use `--mode text`. Offline speech recognition (e.g. Vosk) is a possible next step.

## Not done yet

- Filling in web forms (needs browser automation, e.g. Playwright).
- Reading WhatsApp and SMS aloud (no personal WhatsApp API; SMS goes through Nithin's Communication agent).
- Offline speech-to-text.
