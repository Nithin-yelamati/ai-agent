# Server mode: Jarvis on the phone while the laptop is off (Nithin)

Jarvis normally lives on the laptop. When the laptop sleeps, Telegram goes quiet, scheduled calls
don't ring and reminders wait. **Server mode** runs Jarvis's *phone side* on a small machine that
is always on, so these keep working:

| Works in server mode | Stays on the laptop |
|---|---|
| Telegram texts and voice notes | "Hey Jarvis" by voice |
| Calling people, scheduled calls, call retries | Opening apps, files, volume, screen, WhatsApp desktop |
| Reminders and alarms (Telegram + "call me") | Windows notifications for reminders |
| Routines ("every night at 10 ...") | Excel/Word, downloads, battery |
| Memory and contacts (shared via Firestore) | |

The server's brain has **no laptop agent** (`JARVIS_ROLE=server`), so it never offers to open an
app on a machine in the cloud.

## What you need

- A machine that stays on, running Ubuntu or Debian. The free choice is a Google Cloud
  **e2-micro**: Google's Always Free tier gives one per month in `us-west1`, `us-central1` or
  `us-east1`, with 30 GB of standard disk and 1 GB of outgoing traffic per month
  ([Google's page](https://cloud.google.com/free/docs/compute-getting-started)). Jarvis is mostly
  text, so it fits. A Raspberry Pi or an old laptop at home works the same way.
- Your keys, the same ones as on the laptop: `GEMINI_API_KEY`, the Telegram bot (`TELEGRAM_*`),
  and for calls `TWILIO_*` and `OWNER_PHONE_NUMBER`.
- **Firestore** (`USE_FIRESTORE=true` plus a service-account file) if the laptop and the server
  should share contacts, memories and routines. Without it, each machine keeps its own.

## Set it up (about 15 minutes)

1. **Make the machine.** In Google Cloud, go to Compute Engine and choose *Create instance*:
   - type `e2-micro`
   - region `us-central1` (or one of the two others above)
   - boot disk: Ubuntu 24.04 LTS, *standard* persistent disk, 30 GB (SSD is not free)
   - no static IP (it costs money, and the Cloudflare tunnel doesn't need one)

   Set a budget alert of ₹100 in Billing so any surprise shows up early.
2. **Open its terminal** (the *SSH* button) and get the code:
   ```bash
   git clone https://github.com/Nithin-yelamati/ai-agent.git
   cd ai-agent
   cp .env.example .env
   nano .env
   ```
   Fill in the values yourself, and never paste keys into chats or issues. Set
   `BRAIN_IMPL=app.agents.coordinator:CoordinatorBrain`. For Firestore, upload the
   service-account JSON (with the gear button, *Upload file*) and set `FIREBASE_CREDENTIALS` to its path.
3. **Install and start:**
   ```bash
   bash deploy/server/install.sh
   ```
   This installs Python packages and `cloudflared`, prints a check (what's on and what's
   missing, without secrets), and starts the `jarvis` service. The service restarts after a crash
   and after a reboot.
4. **On the laptop**, add this line to `.env` and restart Jarvis:
   ```
   TELEGRAM_BOT=off
   ```
   Only one copy can read a Telegram bot; two copies give `409 Conflict`. The laptop still does
   voice and laptop tasks.
5. **Test it:** shut the laptop, then text the bot "remind me in 2 minutes to drink water, call me".
   You should get the Telegram message and a phone call.

## Day to day

From your phone, send the bot **/status**: it answers instantly (no AI call), e.g.

```
✅ Jarvis is running on the server (jarvis-vm, Linux 6.8), up 3 h 5 min.
Calls: on. Memory: Firestore (shared).
Reminders checked 12 s ago.
Next: drink water (in 10 minutes)
```

No answer means the server is down: check `journalctl -u jarvis`. **/reminders** lists what's set.


The bot also messages you when the server starts (🟢), stops cleanly (🔴), or **came back after a
crash or reboot** (⚠️), so an outage never goes unnoticed. `SERVER_NOTIFY=off` in `.env` turns that off.

```bash
journalctl -u jarvis -f            # live log (a "still running" line every 15 minutes)
sudo systemctl restart jarvis      # after changing .env
bash deploy/server/update.sh       # update to the latest main, restart, check (then /version)
```

## How it works

- `python -m app.server` (`app/server/__main__.py`) builds the brain, starts routines, and
  starts the call server with its Cloudflare quick tunnel (the same code as on the laptop,
  `app/desktop/call_server.py`), plus the Telegram bot and the reminder runner.
- Reminders: with no Task Scheduler on Linux, `app/tools/reminders.py` only saves them, and
  `app/server/reminder_runner.py` checks `reminders.json` every 15 seconds:
  - When a reminder is due, it sends a Telegram message, plus a Twilio call that reads the saved
    lines (Telugu by default) if the reminder asked for one.
  - A one-off reminder is then removed. A repeating one remembers when it last went off.
  - A reminder more than 30 minutes late (the server was down) gets a "missed" message and no call.
- `SIGTERM` from systemd stops it cleanly: the tunnel closes and the routines stop.

## Limits

- Reminders set **on the laptop** live in the laptop's Task Scheduler; reminders set **through
  Telegram** live on the server. Use Telegram for reminders that must ring while the laptop is off.
- The quick tunnel's address changes on every restart. Jarvis tells Twilio the new address by
  itself, so that's fine for outgoing calls. For a fixed address, set `PUBLIC_BASE_URL` to your own
  Cloudflare named tunnel.
- 1 GB of RAM: no local speech models on the server. Voice notes use the cloud speech-to-text
  service, like the laptop does by default.
