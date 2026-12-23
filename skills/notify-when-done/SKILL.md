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
python <skill-dir>/scripts/notify.py run --name "the tests" --min-seconds 60 -- pytest
```

- `--name` is what the message calls the job; keep it short and human ("the build", "the tests").
- `--call` also phones the user (needs Twilio). Use it only when they asked for a call.
- `--min-seconds 60` keeps quick successes quiet; a failure is always reported. Use it when you wrap
  several commands in a row and the user only wants to hear about the slow ones.
- The command's output still shows as usual, and the script exits with the command's own exit code,
  so you can read the result and continue exactly as if you had run it directly.
- For a job you can't wrap (already running, or in another terminal), send a message when you see
  it end: `python <skill-dir>/scripts/notify.py send "Deploy finished"` (add `--call` if asked).

If the script prints `notify: Telegram: Telegram isn't set up yet`, tell the user once to run
`python <skill-dir>/scripts/notify.py setup` themselves (it asks for their bot token, so don't run it
for them), then carry on with the job. Every other problem is printed with what to do about it;
pass that sentence on to the user as it is.

## One-time setup (the user does this, about 2 minutes)

1. In Telegram, open **@BotFather**, send `/newbot`, pick a name, and copy the token it gives.
2. Run `python <skill-dir>/scripts/notify.py setup` and paste the token when asked (it stays hidden).
3. When it says so, open the new bot in Telegram, press **Start** and send it "hi". Setup notices,
   saves everything in `<skill-dir>/scripts/.env`, and the bot says hello.
4. Optional, for phone calls: a Twilio account and number. Add to `.env`:

```
TWILIO_ACCOUNT_SID=AC...
TWILIO_AUTH_TOKEN=...
TWILIO_FROM=+1...          # your Twilio number
NOTIFY_PHONE=+91...        # the phone to ring
NOTIFY_LANGUAGE=te-IN      # en-IN (default), te-IN or hi-IN
```

5. Check everything: `python <skill-dir>/scripts/notify.py test` (add `--call` to test the phone too).

Use a separate bot for this skill if another program (a chat bot, an assistant) already reads your
bot's messages; otherwise setup can't see your "hi".

## Safety

- Never print, log or commit the `.env` file or the tokens in it; the script hides them in its own
  messages.
- The Telegram message includes the last 5 lines of output. If the job prints secrets, run it with
  output redirected to a file and use `send` with a plain summary instead.
- Only the chat in `TELEGRAM_CHAT_ID` gets messages, and only `NOTIFY_PHONE` gets calls.

## Requirements

Python 3.9+, standard library only. If it says `CERTIFICATE_VERIFY_FAILED` (common on a freshly
installed Windows), run `python -m pip install certifi` once; the script then uses that list too.
Works on Windows, macOS and Linux.
