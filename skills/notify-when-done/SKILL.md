---
name: notify-when-done
description: Tell the user on Telegram (and optionally by a phone call in English, Telugu or Hindi) when a long-running command finishes, with success or the error. Use when the user says "tell me / ping me / call me when it's done", is stepping away during a long build, test run, install, training run, deploy or download, or asks to be notified about a job.
---

# Notify when done

Long jobs finish while people are away from the screen. This skill runs the job through a small
script that sends the user a Telegram message when it ends: success or failure, how long it took,
and the last lines it printed (where the error usually is). With `--call`, their phone also rings
and reads the result out, in English, Telugu or Hindi.

## When to use it

- The user asks to be told when something finishes ("ping me when the build is done", "call me when
  training ends", "I'm going for lunch, let me know").
- A command will clearly take minutes or more (full test suite, docker build, model training, large
  install or download) and the user has said they'll be away.

Don't wrap short commands, and don't add a phone call unless the user asked for a call.

## How to use it

Run the command through the script instead of directly. Everything after `--` is the command:

```bash
python <skill-dir>/scripts/notify.py run --name "the build" -- npm run build
python <skill-dir>/scripts/notify.py run --name "training" --call -- python train.py --epochs 50
```

- `--name` is what the message calls the job; keep it short and human ("the build", "the tests").
- `--call` also phones the user (needs Twilio, see setup). Use it only when they asked for a call.
- The command's output still shows as usual, and the script exits with the command's own exit code,
  so you can read the result and continue exactly as if you had run it directly.
- For a job you can't wrap (already running, or in another terminal), send a message when you see
  it end: `python <skill-dir>/scripts/notify.py send "Deploy finished"` (add `--call` if asked).

If the script prints `notify: Telegram: Set TELEGRAM_BOT_TOKEN...`, the user hasn't set it up yet:
tell them the setup steps below once, then carry on with the job.

## One-time setup (the user does this)

1. In Telegram, open **@BotFather**, send `/newbot`, and copy the token it gives.
2. Open the new bot, press **Start** and send it "hi".
3. Put the token in `<skill-dir>/scripts/.env` (or the environment), then run
   `python <skill-dir>/scripts/notify.py setup` and add the `TELEGRAM_CHAT_ID=...` line it prints:

```
TELEGRAM_BOT_TOKEN=123456:ABC...
TELEGRAM_CHAT_ID=123456789
```

4. Optional, for phone calls: a Twilio account and number, then:

```
TWILIO_ACCOUNT_SID=AC...
TWILIO_AUTH_TOKEN=...
TWILIO_FROM=+1...          # your Twilio number
NOTIFY_PHONE=+91...        # the phone to ring
NOTIFY_LANGUAGE=te-IN      # en-IN (default), te-IN or hi-IN
```

5. Test it: `python <skill-dir>/scripts/notify.py send "Hello from my agent"`.

## Safety

- Never print, log or commit the `.env` file or the tokens in it; the script hides them in its own
  error messages.
- The Telegram message includes the last 5 lines of output. If the job prints secrets, run it with
  output redirected to a file and use `send` with a plain summary instead.
- Only the chat id in `TELEGRAM_CHAT_ID` gets messages, and only `NOTIFY_PHONE` gets calls.

If it prints `CERTIFICATE_VERIFY_FAILED` (common on a freshly installed Windows), run
`python -m pip install certifi` once; the script then uses certifi's certificate list too.

Requirements: Python 3.9+, standard library only (`certifi` optional, see above).
